
import json
from decimal import Decimal, InvalidOperation

from django.core.files.storage import default_storage
from django.db import transaction
from django.utils.text import slugify
from app.models import Product, Category
from app.models import Product
from product_importer.models import ImportItem, ImportJob

from .validator import ProductValidator
from .image_downloader import ProductImageDownloader


class ProductPublishingError(Exception):
    """Raised when an imported product cannot be published."""


class ProductPublishingService:

    MAX_PRODUCT_PRICE = Decimal("99999999.99")

    def __init__(self, validator=None, image_downloader=None):
        self.validator = validator or ProductValidator()
        self.image_downloader = (
            image_downloader or ProductImageDownloader()
        )

    def _make_slug(self, name):
        base_slug = slugify(name)[:180] or "product"
        slug = base_slug
        counter = 1

        while Product.objects.filter(slug=slug).exists():
            suffix = f"-{counter}"
            slug = f"{base_slug[:180 - len(suffix)]}{suffix}"
            counter += 1

        return slug

    def _record_error(self, item, message):
        errors = item.validation_errors or []

        if not isinstance(errors, list):
            errors = []

        errors.append({
            "stage": "publishing",
            "message": str(message),
        })

        item.error_message = str(message)
        item.validation_errors = errors

        item.save(update_fields=[
            "error_message",
            "validation_errors",
            "updated_at",
        ])

    def _get_valid_price(self, item):
        try:
            price = Decimal(str(item.price))
        except (InvalidOperation, TypeError, ValueError):
            raise ProductPublishingError(
                "The product price is not a valid number."
            )

        if not price.is_finite() or price <= Decimal("0"):
            raise ProductPublishingError(
                "A valid positive product price is required."
            )

        if price > self.MAX_PRODUCT_PRICE:
            raise ProductPublishingError(
                "The product price exceeds the store's maximum "
                "supported price of 99,999,999.99."
            )

        if price.as_tuple().exponent < -2:
            raise ProductPublishingError(
                "The product price cannot have more than "
                "two decimal places."
            )

        return price

    def _delete_product_and_files(self, product):
        """
        Remove the Product, related ProductImage records,
        and their stored image files.
        """
        if product is None:
            return

        file_names = set()

        # Main product image.
        if product.image:
            file_names.add(product.image.name)

        # Additional product images.
        for product_image in product.images.all():
            if product_image.image:
                file_names.add(product_image.image.name)

        # Delete database records first.
        product.delete()

        # Delete stored files separately.
        for file_name in file_names:
            try:
                if file_name and default_storage.exists(file_name):
                    default_storage.delete(file_name)
            except Exception:
                # Do not hide the original publishing error.
                pass

    def publish_item(self, item, *, allow_draft=False):
        if not isinstance(item, ImportItem):
            raise TypeError("Expected an ImportItem instance.")

        # Check the job mode BEFORE creating any store product.
        if (
            item.job.publishing_mode != ImportJob.PublishingMode.AUTOMATIC
            and not allow_draft
):
            raise ProductPublishingError(
            "This import job is configured for draft review. "
            "Manual publishing requires explicit approval."
    )

        if item.status != ImportItem.Status.APPROVED:
            raise ProductPublishingError(
                "Only approved import items can be published."
            )

        if item.product_id:
            raise ProductPublishingError(
                "This import item is already linked to a product."
            )

        validation = self.validator.validate(item)

        if not validation["is_valid"]:
            raise ProductPublishingError(
                "Validation failed: "
                + "; ".join(validation["errors"])
            )

        # Never silently convert another currency into KES.
        if (item.currency or "").strip().upper() != "KES":
            raise ProductPublishingError(
                "The product currency must be explicitly confirmed "
                "as KES before publishing."
            )

        category = validation.get("matched_category")
        brand = validation.get("matched_brand")

        if not category:
            category, _ = Category.objects.get_or_create(
                name="Uncategorized"
    )

        price = self._get_valid_price(item)

        title = (item.title or "").strip()

        if not title:
            raise ProductPublishingError(
                "A product title is required."
            )

        if len(title) > 255:
            raise ProductPublishingError(
                "Product title exceeds the store's 255-character limit."
            )

        image_urls = validation.get("valid_image_urls") or []

        if not image_urls:
            raise ProductPublishingError(
                "No valid external product images are available."
            )

        # Check for an existing product before creating anything.
        duplicate = Product.objects.filter(
            name__iexact=title
        ).first()

        if duplicate:
            item.duplicate_product = duplicate
            item.status = ImportItem.Status.DUPLICATE
            item.error_message = (
                "A product with this name already exists."
            )

            item.save(update_fields=[
                "duplicate_product",
                "status",
                "error_message",
                "updated_at",
            ])

            return {
                "success": False,
                "duplicate": True,
                "product_id": duplicate.pk,
                "message": item.error_message,
            }

        specifications = item.specifications or {}

        if not isinstance(specifications, (dict, list)):
            specifications = {
                "details": str(specifications)
    }

        if isinstance(specifications, dict):
            specifications = dict(specifications)
            specifications["Imported Source Category"] = (
                validation.get("source_category_name") or "Not provided"
    )

        if not isinstance(specifications, (dict, list)):
            specifications = {
                "details": str(specifications)
            }

        specifications_text = json.dumps(
            specifications,
            ensure_ascii=False,
            indent=2,
        )

        short_description = (
            item.short_description or ""
        )[:300]

        product = None

        try:
            # Create the store product.
            with transaction.atomic():
                product = Product.objects.create(
                    name=title,
                    slug=self._make_slug(title),
                    price=price,
                    category=category,
                    brand=brand,
                    stock=20,
                    short_description=short_description,
                    detailed_description=(
                        item.detailed_description or ""
                    ),
                    specifications=specifications_text,
                    focus_keyword=title[:255],
                    seo_title=title[:255],
                    meta_description=(
                        item.short_description or title
                    )[:320],
                )

            # Download images from the validated external URLs.
            image_result = self.image_downloader.download_images(
                product,
                image_urls,
            )

            images_saved = image_result.get("images_saved", 0)

            if images_saved < 1:
                raise ProductPublishingError(
                    "No product images could be downloaded. "
                    "The product and its stored files will be removed."
                )

            # Link the imported item to the published product.
            with transaction.atomic():
                item.product = product
                item.status = ImportItem.Status.IMPORTED
                item.error_message = ""

                item.cleaned_data = {
                    **(item.cleaned_data or {}),
                    "published_product_id": product.pk,
                    "images_saved": images_saved,
                }

                item.save(update_fields=[
                    "product",
                    "status",
                    "error_message",
                    "cleaned_data",
                    "updated_at",
                ])

            return {
                "success": True,
                "duplicate": False,
                "product_id": product.pk,
                "product_name": product.name,
                "images_saved": images_saved,
                "image_errors": image_result.get("errors", []),
            }

        except Exception as exc:
            # Remove the product and downloaded files if anything fails.
            if product is not None:
                try:
                    self._delete_product_and_files(product)
                except Exception:
                    pass

            self._record_error(item, exc)
            raise

    def close(self):
        self.image_downloader.close()
