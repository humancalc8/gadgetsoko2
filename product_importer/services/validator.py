
from decimal import Decimal, InvalidOperation

from django.core.validators import URLValidator
from django.core.exceptions import ValidationError

from app.models import Product, Brand, Category
from product_importer.models import ImportItem

class ProductValidator:
    """
    Validates extracted and reviewed products before approval
    or publication to the Gadget Soko catalogue.

    Missing or unconfirmed stock defaults to 10 units.

    Original supplier price and currency remain separate from
    the administrator-approved KSh selling price.

    Foreign currency prices require an explicitly configured
    exchange rate to KSh.
    """

    MAX_PRODUCT_PRICE = Decimal("99999999.99")
    MAX_PRODUCT_NAME_LENGTH = 255
    MAX_STOCK = 2147483647
    DEFAULT_STOCK = 10

    def __init__(self):
        self.url_validator = URLValidator(
            schemes=["http", "https"]
        )

    # =========================================================
    # DECIMAL HELPERS
    # =========================================================

    def _parse_decimal(self, value):
        if value is None or isinstance(value, bool):
            return None

        try:
            number = Decimal(str(value).strip())
        except (InvalidOperation, TypeError, ValueError):
            return None

        if not number.is_finite():
            return None

        return number

    def _parse_price(self, value):
        price = self._parse_decimal(value)

        if price is None or price <= 0:
            return None

        if price > self.MAX_PRODUCT_PRICE:
            return None

        if price.as_tuple().exponent < -2:
            return None

        return price

    # =========================================================
    # PRICING VALIDATION
    # =========================================================

    def _validate_pricing(self, item, for_publication=False):
        errors = []
        warnings = []

        source_price = self._parse_price(item.price)

        currency = (item.currency or "").strip().upper()

        exchange_rate = self._parse_decimal(
            item.exchange_rate_to_kes
        )

        cost_price_kes = self._parse_price(
            item.cost_price_kes
        )

        selling_price_kes = self._parse_price(
            item.selling_price_kes
        )

        margin = self._parse_decimal(
            item.profit_margin_percent
        )

        if source_price is None:
            warnings.append(
                "Original supplier price is missing or invalid."
            )

        if not currency:
            warnings.append(
                "Supplier currency was not identified."
            )

        if currency == "KES":
            if exchange_rate is not None and exchange_rate != Decimal("1"):
                errors.append(
                    "KES products must use an exchange rate of 1."
                )

        elif currency and source_price is not None:
            if exchange_rate is None or exchange_rate <= 0:
                message = (
                    "A positive, explicitly confirmed exchange rate "
                    "to KSh is required for foreign-currency products."
                )

                if for_publication:
                    errors.append(message)
                else:
                    warnings.append(message)

        if margin is not None:
            if margin < 0 or margin >= 100:
                errors.append(
                    "Gross profit margin must be at least 0% "
                    "and less than 100%."
                )

        elif for_publication:
            errors.append(
                "Enter a gross profit margin before publishing."
            )

        if (
            source_price is not None
            and currency
            and (
                currency == "KES"
                or (
                    exchange_rate is not None
                    and exchange_rate > 0
                )
            )
        ):
            effective_rate = (
                Decimal("1")
                if currency == "KES"
                else exchange_rate
            )

            expected_cost = (
                source_price * effective_rate
            ).quantize(Decimal("0.01"))

            if cost_price_kes is not None:
                if cost_price_kes != expected_cost:
                    errors.append(
                        "The KSh cost price does not match the "
                        "supplier price and exchange rate. "
                        "Recalculate the pricing."
                    )

            elif for_publication:
                errors.append(
                    "KSh cost price has not been calculated."
                )

            else:
                warnings.append(
                    "KSh cost price has not been calculated."
                )

            if margin is not None and Decimal("0") <= margin < Decimal("100"):
                expected_selling_price = (
                    expected_cost
                    / (
                        Decimal("1")
                        - margin / Decimal("100")
                    )
                ).quantize(Decimal("0.01"))

                if selling_price_kes is not None:
                    if selling_price_kes != expected_selling_price:
                        errors.append(
                            "The KSh selling price does not match "
                            "the configured gross profit margin. "
                            "Recalculate the pricing."
                        )

                elif for_publication:
                    errors.append(
                        "Final KSh selling price has not been calculated."
                    )

                else:
                    warnings.append(
                        "Final KSh selling price has not been calculated."
                    )

        elif selling_price_kes is None:
            message = (
                "Enter a valid final selling price in KSh."
            )

            if for_publication:
                errors.append(message)
            else:
                warnings.append(message)

        return {
            "errors": errors,
            "warnings": warnings,
            "source_price": source_price,
            "currency": currency,
            "exchange_rate": exchange_rate,
            "cost_price_kes": cost_price_kes,
            "selling_price_kes": selling_price_kes,
            "profit_margin_percent": margin,
        }

    # =========================================================
    # STOCK HELPERS
    # =========================================================

    def _resolve_stock(self, cleaned_data):
        """
        Return a valid stock quantity.

        Missing, blank, or unconfirmed stock defaults to 10.

        Explicitly confirmed quantities, including zero,
        are preserved.
        """

        raw_stock = cleaned_data.get("stock")

        stock_confirmed = cleaned_data.get(
            "stock_confirmed",
            True,
        )

        if (
            raw_stock is None
            or str(raw_stock).strip() == ""
            or stock_confirmed is False
        ):
            cleaned_data["stock"] = self.DEFAULT_STOCK
            cleaned_data["stock_defaulted"] = True

            return self.DEFAULT_STOCK, None

        if isinstance(raw_stock, bool):
            return None, (
                "Stock quantity must be a valid whole number."
            )

        try:
            stock_decimal = Decimal(
                str(raw_stock).strip()
            )

        except (
            InvalidOperation,
            TypeError,
            ValueError,
        ):
            return None, (
                "Stock quantity must be a valid whole number."
            )

        if not stock_decimal.is_finite():
            return None, (
                "Stock quantity must be a finite number."
            )

        if stock_decimal != stock_decimal.to_integral_value():
            return None, (
                "Stock quantity must be a whole number."
            )

        if (
            stock_decimal < 0
            or stock_decimal > self.MAX_STOCK
        ):
            return None, (
                "Stock quantity is outside the permitted range."
            )

        stock = int(stock_decimal)

        cleaned_data["stock"] = stock
        cleaned_data["stock_defaulted"] = False

        return stock, None

    # =========================================================
    # BRAND MATCHING
    # =========================================================

    def _match_brand(self, item):
        if item.selected_brand_id:
            return item.selected_brand

        if item.brand_was_cleared:
            return None

        job = item.job

        if job.selected_brand_id:
            return job.selected_brand

        brand_name = (item.brand_name or "").strip()

        if not brand_name:
            return None

        return Brand.objects.filter(
            name__iexact=brand_name
        ).first()

    # =========================================================
    # CATEGORY MATCHING
    # =========================================================

    def _match_category(self, item):
        if item.selected_category_id:
            return item.selected_category

        job = item.job

        if job.selected_category_id:
            return job.selected_category

        category_name = (
            item.source_category or ""
        ).strip()

        if not category_name:
            return None

        return Category.objects.filter(
            name__iexact=category_name
        ).first()

    # =========================================================
    # IMAGE VALIDATION
    # =========================================================

    def _valid_images(self, image_urls):
        valid_urls = []

        if not isinstance(image_urls, list):
            return valid_urls

        for url in image_urls:
            if not isinstance(url, str):
                continue

            url = url.strip()

            if not url:
                continue

            try:
                self.url_validator(url)
                valid_urls.append(url)

            except ValidationError:
                continue

        return list(dict.fromkeys(valid_urls))

    # =========================================================
    # DUPLICATE DETECTION
    # =========================================================

    def _find_duplicate(self, item):
        title = (item.title or "").strip()

        if not title:
            return None

        products = Product.objects.filter(
            name__iexact=title
        )

        if item.product_id:
            products = products.exclude(
                pk=item.product_id
            )

        return products.first()

    # =========================================================
    # MAIN VALIDATION
    # =========================================================

    def validate(self, item, *, for_publication=False):
        if not isinstance(item, ImportItem):
            raise TypeError(
                "ProductValidator requires an ImportItem instance."
            )

        errors = []
        warnings = []

        title = (item.title or "").strip()
        brand_name = (item.brand_name or "").strip()
        category_name = (item.source_category or "").strip()

        cleaned_data = (
            dict(item.cleaned_data)
            if isinstance(item.cleaned_data, dict)
            else {}
        )

        # -----------------------------------------------------
        # STOCK
        # -----------------------------------------------------

        stock_quantity, stock_error = self._resolve_stock(
            cleaned_data
        )

        if stock_error:
            errors.append(stock_error)

        # -----------------------------------------------------
        # TITLE
        # -----------------------------------------------------

        if not title:
            errors.append("Product title is missing.")

        elif len(title) > self.MAX_PRODUCT_NAME_LENGTH:
            errors.append(
                "Product title exceeds the store's "
                "255-character limit."
            )

        # -----------------------------------------------------
        # PRICING
        # -----------------------------------------------------

        pricing = self._validate_pricing(
            item,
            for_publication=for_publication,
        )

        errors.extend(pricing["errors"])
        warnings.extend(pricing["warnings"])

        # -----------------------------------------------------
        # BRAND
        # -----------------------------------------------------

        matched_brand = self._match_brand(item)

        if not matched_brand and not item.brand_was_cleared:
            if brand_name:
                warnings.append(
                    f"Store brand '{brand_name}' was not found. "
                    "Select an existing brand or intentionally "
                    "leave the product without a brand."
                )
            else:
                warnings.append(
                    "No brand is assigned. You may select a "
                    "brand or publish without one."
                )

        # -----------------------------------------------------
        # CATEGORY
        # -----------------------------------------------------

        matched_category = self._match_category(item)

        if not matched_category:
            if category_name:
                errors.append(
                    f"Store category '{category_name}' was not found. "
                    "Select a valid store category before publishing."
                )
            else:
                errors.append(
                    "A store category must be selected before publishing."
                )

        # -----------------------------------------------------
        # IMAGES
        # -----------------------------------------------------

        valid_image_urls = self._valid_images(
            item.image_urls
        )

        if not valid_image_urls:
            errors.append(
                "At least one valid product image URL is required."
            )

        # -----------------------------------------------------
        # DESCRIPTIONS
        # -----------------------------------------------------

        short_description = (
            item.short_description or ""
        ).strip()

        detailed_description = (
            item.detailed_description or ""
        ).strip()

        if not short_description and not detailed_description:
            warnings.append(
                "No product description was extracted."
            )

        # -----------------------------------------------------
        # SPECIFICATIONS
        # -----------------------------------------------------

        specifications = item.specifications

        if not isinstance(specifications, (dict, list)):
            specifications = {}

        if not specifications:
            warnings.append(
                "No technical specifications were extracted."
            )

        # -----------------------------------------------------
        # DUPLICATES
        # -----------------------------------------------------

        duplicate_product = self._find_duplicate(item)

        if duplicate_product:
            errors.append(
                "A store product with this exact title already exists: "
                f"{duplicate_product.name}"
            )

        # -----------------------------------------------------
        # CLEANED DATA
        # -----------------------------------------------------

        cleaned_data.update({
            "title": title,
            "brand_name": brand_name,
            "source_category": category_name,

            "price": (
                str(pricing["source_price"])
                if pricing["source_price"] is not None
                else ""
            ),

            "currency": pricing["currency"],

            "exchange_rate_to_kes": (
                str(pricing["exchange_rate"])
                if pricing["exchange_rate"] is not None
                else ""
            ),

            "cost_price_kes": (
                str(pricing["cost_price_kes"])
                if pricing["cost_price_kes"] is not None
                else ""
            ),

            "profit_margin_percent": (
                str(pricing["profit_margin_percent"])
                if pricing["profit_margin_percent"] is not None
                else ""
            ),

            "selling_price_kes": (
                str(pricing["selling_price_kes"])
                if pricing["selling_price_kes"] is not None
                else ""
            ),

            "stock": stock_quantity,
            "short_description": short_description,
            "detailed_description": detailed_description,
            "specifications": specifications,
            "image_urls": valid_image_urls,

            "selected_brand_id": (
                matched_brand.pk
                if matched_brand
                else None
            ),

            "selected_category_id": (
                matched_category.pk
                if matched_category
                else None
            ),

            "brand_was_cleared": item.brand_was_cleared,
        })

        # -----------------------------------------------------
        # RESULT
        # -----------------------------------------------------

        return {
            "is_valid": not errors,
            "errors": errors,
            "warnings": warnings,
            "matched_brand": matched_brand,
            "matched_category": matched_category,
            "source_brand_name": brand_name,
            "source_category_name": category_name,
            "valid_image_urls": valid_image_urls,
            "duplicate_item": None,
            "duplicate_product": duplicate_product,
            "cleaned_data": cleaned_data,
        }
        