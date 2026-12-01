
import re
from decimal import Decimal, InvalidOperation
from urllib.parse import urlparse

from django.db.models import Q

from app.models import Product, Brand, Category


class ProductValidationError(Exception):
    pass


class ProductValidator:
    """
    Validates extracted product information before it can be
    approved for import into the Gadget Soko catalogue.
    """

    MIN_TITLE_LENGTH = 3
    MAX_TITLE_LENGTH = 255
    MAX_SHORT_DESCRIPTION = 300
    MAX_META_DESCRIPTION = 320
    MAX_IMAGES = 20

    def validate(self, item):
        errors = []
        warnings = []

        title = (item.title or "").strip()

        # 1. Product title
        if not title:
            errors.append("Product title is missing.")
        elif len(title) < self.MIN_TITLE_LENGTH:
            errors.append("Product title is too short.")
        elif len(title) > self.MAX_TITLE_LENGTH:
            errors.append("Product title exceeds 255 characters.")

        # 2. Product price
        price = self._validate_price(item.price)

        if price is None:
            errors.append("A valid product price is required.")
        elif price <= Decimal("0"):
            errors.append("Product price must be greater than zero.")

        # 3. Currency
        currency = (item.currency or "").strip().upper()

        if not currency:
            warnings.append("Currency was not detected.")
        elif len(currency) > 10:
            errors.append("Currency value is invalid.")

        # 4. Short description
        short_description = (item.short_description or "").strip()

        if not short_description:
            warnings.append("Short description is missing.")
        elif len(short_description) > self.MAX_SHORT_DESCRIPTION:
            errors.append("Short description exceeds 300 characters.")

        # 5. Detailed description
        detailed_description = (
            item.detailed_description or ""
        ).strip()

        if not detailed_description:
            warnings.append("Detailed description is missing.")

        # 6. Specifications
        specifications = item.specifications

        if not isinstance(specifications, (dict, list)):
            warnings.append("Specifications must be structured data.")

        # 7. Image URLs
        image_urls = item.image_urls or []

        if not isinstance(image_urls, list):
            errors.append("Image URLs must be a list.")
            image_urls = []

        valid_images = []

        for image_url in image_urls[:self.MAX_IMAGES]:
            if self._valid_image_url(image_url):
                valid_images.append(image_url)
            else:
                warnings.append(
                    f"Invalid image URL skipped: {str(image_url)[:150]}"
                )

        if not valid_images:
            warnings.append("No valid product image URLs were found.")

        if len(image_urls) > self.MAX_IMAGES:
            warnings.append(
                f"Only the first {self.MAX_IMAGES} images will be considered."
            )

        # 8. Brand matching
        brand_name = (item.brand_name or "").strip()
        brand = self._match_brand(brand_name)

        if brand_name and not brand:
            warnings.append(
                f"Brand '{brand_name}' does not exist in the store."
            )
        elif not brand_name:
            warnings.append("Brand was not detected.")

        # 9. Category matching
        category_name = (item.source_category or "").strip()
        category = self._match_category(category_name)

        if category_name and not category:
            warnings.append(
                f"Category '{category_name}' needs manual matching."
            )
        elif not category_name:
            warnings.append("Category was not detected.")

        # 10. Duplicate detection
        duplicate = self._find_duplicate(
            title=title,
            external_id=item.external_id,
            exclude_item=item,
        )

        if duplicate:
            warnings.append(
                f"Possible duplicate import item: {duplicate.title}"
            )

        # Final result
        return {
            "is_valid": len(errors) == 0,
            "errors": errors,
            "warnings": warnings,
            "matched_brand": brand,
            "matched_category": category,
            "valid_image_urls": valid_images,
            "duplicate_item": duplicate,
            "cleaned_data": {
                "title": title,
                "price": str(price) if price is not None else None,
                "currency": currency,
                "short_description": short_description,
                "detailed_description": detailed_description,
                "specifications": specifications,
                "image_urls": valid_images,
                "brand_name": brand.name if brand else brand_name,
                "category_name": (
                    category.name if category else category_name
                ),
            },
        }

    @staticmethod
    def _validate_price(value):
        if value in (None, ""):
            return None

        try:
            price = Decimal(str(value).replace(",", "").strip())

            if not price.is_finite():
                return None

            return price

        except (InvalidOperation, ValueError, TypeError):
            return None

    @staticmethod
    def _valid_image_url(value):
        if not isinstance(value, str):
            return False

        value = value.strip()

        if len(value) > 2048:
            return False

        try:
            parsed = urlparse(value)

            return (
                parsed.scheme in ("http", "https")
                and bool(parsed.hostname)
                and not parsed.username
                and not parsed.password
            )

        except (ValueError, TypeError):
            return False

    @staticmethod
    def _match_brand(name):
        if not name:
            return None

        return Brand.objects.filter(
            name__iexact=name.strip()
        ).first()

    @staticmethod
    def _match_category(name):
        if not name:
            return None

        return Category.objects.filter(
            name__iexact=name.strip()
        ).first()

    @staticmethod
    def _find_duplicate(title, external_id, exclude_item=None):
        """
        Finds an existing product using exact title matching.
        External IDs are checked against existing importer records
        separately in the importer integration stage.
        """

        if not title:
            return None

        product = Product.objects.filter(
            name__iexact=title
        ).first()

        if product:
            return product

        return None
