
import json
from decimal import Decimal, InvalidOperation

from django.core.files.storage import default_storage
from django.db import transaction
from django.utils.text import slugify

from app.models import Product
from product_importer.models import ImportItem, ImportJob

from .validator import ProductValidator
from .image_downloader import ProductImageDownloader


class ProductPublishingError(Exception):
    """Raised when an imported product cannot be published."""


class ProductPublishingService:

    MAX_PRODUCT_PRICE = Decimal("99999999.99")
    MAX_STOCK = 2147483647
    DEFAULT_STOCK = 10
    MAX_SLUG_LENGTH = 50

    def __init__(self, validator=None, image_downloader=None):

        self.validator = validator or ProductValidator()

        self.image_downloader = (
            image_downloader or ProductImageDownloader()
        )

    # =========================================================
    # SLUG GENERATION
    # =========================================================

    def _make_slug(self, name):

        base_slug = (
            slugify(name)[:self.MAX_SLUG_LENGTH]
            or "product"
        )

        slug = base_slug
        counter = 1

        while Product.objects.filter(slug=slug).exists():

            suffix = f"-{counter}"

            slug = (
                f"{base_slug[:self.MAX_SLUG_LENGTH - len(suffix)]}"
                f"{suffix}"
            )

            counter += 1

        return slug

    # =========================================================
    # ERROR RECORDING
    # =========================================================

    def _record_error(self, item, message):

        errors = item.validation_errors or []

        if not isinstance(errors, list):
            errors = []

        message = str(message)

        # Avoid recording the same publishing error repeatedly.
        already_recorded = any(
            isinstance(error, dict)
            and error.get("stage") == "publishing"
            and error.get("message") == message
            for error in errors
        )

        if not already_recorded:
            errors.append({
                "stage": "publishing",
                "message": message,
            })

        item.error_message = message
        item.validation_errors = errors

        item.save(update_fields=[
            "error_message",
            "validation_errors",
            "updated_at",
        ])

    # =========================================================
    # FINAL KSH SELLING PRICE VALIDATION
    # =========================================================

    def _get_valid_price(self, item):
        """
        The store price comes exclusively from selling_price_kes.

        item.price and item.currency remain the original supplier
        price and currency. They are never overwritten here.
        """

        raw_price = item.selling_price_kes

        if raw_price is None:
            raise ProductPublishingError(
                "Enter the final Gadget Soko selling price in KSh "
                "before publishing."
            )

        try:
            price = Decimal(str(raw_price).strip())

        except (
            InvalidOperation,
            TypeError,
            ValueError,
            AttributeError,
        ):
            raise ProductPublishingError(
                "The final KSh selling price is not a valid number."
            )

        if not price.is_finite() or price <= 0:
            raise ProductPublishingError(
                "The final KSh selling price must be greater than zero."
            )

        if price > self.MAX_PRODUCT_PRICE:
            raise ProductPublishingError(
                "The final KSh selling price exceeds the store's "
                "maximum supported price."
            )

        if price.as_tuple().exponent < -2:
            raise ProductPublishingError(
                "The final KSh selling price cannot have more "
                "than two decimal places."
            )

        return price

    # =========================================================
    # STOCK HANDLING
    # =========================================================

    def _get_valid_stock(self, item):
        """
        Use the actual stock quantity when it is supplied and
        confirmed.

        If stock is missing, blank, or explicitly unconfirmed,
        automatically use DEFAULT_STOCK.

        An explicitly supplied valid quantity, including zero,
        is preserved.
        """

        cleaned_data = item.cleaned_data or {}

        if not isinstance(cleaned_data, dict):
            cleaned_data = {}

        raw_stock = cleaned_data.get("stock")

        stock_confirmed = cleaned_data.get(
            "stock_confirmed",
            True,
        )

        # Missing or unconfirmed stock receives the default.
        if (
            raw_stock is None
            or str(raw_stock).strip() == ""
            or stock_confirmed is False
        ):
            stock = self.DEFAULT_STOCK

            cleaned_data["stock"] = stock
            cleaned_data["stock_defaulted"] = True

            item.cleaned_data = cleaned_data

            return stock

        if isinstance(raw_stock, bool):
            raise ProductPublishingError(
                "The stock quantity must be a valid whole number."
            )

        try:
            stock_decimal = Decimal(str(raw_stock).strip())

        except (
            InvalidOperation,
            TypeError,
            ValueError,
            AttributeError,
        ):
            raise ProductPublishingError(
                "The stock quantity must be a valid whole number."
            )

        if not stock_decimal.is_finite():
            raise ProductPublishingError(
                "The stock quantity must be a finite number."
            )

        if stock_decimal != stock_decimal.to_integral_value():
            raise ProductPublishingError(
                "The stock quantity must be a whole number."
            )

        if (
            stock_decimal < 0
            or stock_decimal > self.MAX_STOCK
        ):
            raise ProductPublishingError(
                "The stock quantity is outside the permitted range."
            )

        stock = int(stock_decimal)

        cleaned_data["stock"] = stock
        cleaned_data["stock_defaulted"] = False

        item.cleaned_data = cleaned_data

        return stock

    # =========================================================
    # REMOVE STOCK-ONLY VALIDATION BLOCKERS
    # =========================================================

    def _remove_stock_validation_errors(self, validation):
        """
        Stock is handled by this publishing service.

        Stock confirmation warnings must not prevent publication
        because missing or unconfirmed stock receives DEFAULT_STOCK.

        All unrelated validation errors remain active.
        """

        if not isinstance(validation, dict):
            return validation

        errors = validation.get("errors", [])

        if not isinstance(errors, list):
            return validation

        remaining_errors = []

        for error in errors:

            if isinstance(error, dict):
                message = " ".join(
                    str(value)
                    for value in error.values()
                ).lower()
            else:
                message = str(error).lower()

            is_stock_error = (
                "stock" in message
                or "inventory" in message
            )

            if is_stock_error:
                continue

            remaining_errors.append(error)

        validation["errors"] = remaining_errors
        validation["is_valid"] = not remaining_errors

        return validation

    # =========================================================
    # FLEXIBLE PRODUCT DETAILS
    # =========================================================

    def _get_product_details(self, item):
        """
        Preserve supplier-specific product information.
        """

        details = item.product_details or {}

        if isinstance(details, (dict, list)):
            return details

        return {
            "additional_details": str(details)
        }

    # =========================================================
    # STORAGE CLEANUP
    # =========================================================

    def _cleanup_storage_files(self, file_names):

        for file_name in set(file_names):

            if not file_name:
                continue

            try:
                if default_storage.exists(file_name):
                    default_storage.delete(file_name)

            except Exception:
                pass

    def _collect_image_files(self, product, image_result=None):

        file_names = set()

        if product is not None:

            try:
                if product.image and product.image.name:
                    file_names.add(product.image.name)

            except (ValueError, OSError):
                pass

        if isinstance(image_result, dict):

            results = image_result.get("results", [])

            if isinstance(results, list):

                for result in results:

                    if not isinstance(result, dict):
                        continue

                    filename = result.get("filename")

                    if filename:
                        file_names.add(filename)

        return file_names

    # =========================================================
    # MAIN PUBLICATION PROCESS
    # =========================================================

    def publish_item(self, item, *, allow_draft=False):

        if not isinstance(item, ImportItem):
            raise TypeError(
                "Expected an ImportItem instance."
            )

        if not item.pk:
            raise ProductPublishingError(
                "The import item must be saved before publishing."
            )

        product = None
        image_result = None
        downloaded_files = set()

        try:

            with transaction.atomic():

                # ---------------------------------------------
                # LOCK IMPORT ITEM
                # ---------------------------------------------

                item = (
                    ImportItem.objects
                    .select_for_update()
                    .select_related(
                        "job",
                        "selected_brand",
                        "selected_category",
                        "job__selected_brand",
                        "job__selected_category",
                    )
                    .get(pk=item.pk)
                )

                # ---------------------------------------------
                # PUBLISHING MODE
                # ---------------------------------------------

                if (
                    item.job.publishing_mode
                    != ImportJob.PublishingMode.AUTOMATIC
                    and not allow_draft
                ):
                    raise ProductPublishingError(
                        "This job requires manual review. "
                        "Explicitly approve the item before publishing."
                    )

                # ---------------------------------------------
                # APPROVAL STATUS
                # ---------------------------------------------

                if item.status != ImportItem.Status.APPROVED:
                    raise ProductPublishingError(
                        "Only approved import items can be published."
                    )

                if item.product_id:
                    raise ProductPublishingError(
                        "This import item is already linked to a product."
                    )

                # ---------------------------------------------
                # FINAL KSH SELLING PRICE
                # ---------------------------------------------

                price = self._get_valid_price(item)

                # ---------------------------------------------
                # STOCK
                # ---------------------------------------------

                stock_quantity = self._get_valid_stock(item)

                # ---------------------------------------------
                # VALIDATION
                # ---------------------------------------------

                validation = self.validator.validate(
                    item,
                    for_publication=True,
                )

                validation = self._remove_stock_validation_errors(
                    validation
                )

                if not validation.get("is_valid", False):

                    errors = validation.get("errors", [])

                    raise ProductPublishingError(
                        "Validation failed: "
                        + "; ".join(
                            str(error) for error in errors
                        )
                    )

                # ---------------------------------------------
                # CATEGORY AND BRAND
                # ---------------------------------------------

                category = validation.get("matched_category")
                brand = validation.get("matched_brand")

                if category is None:
                    raise ProductPublishingError(
                        "Select a valid store category before publishing."
                    )

                # ---------------------------------------------
                # PRODUCT TITLE
                # ---------------------------------------------

                title = (item.title or "").strip()

                if not title:
                    raise ProductPublishingError(
                        "A product title is required."
                    )

                if len(title) > 255:
                    raise ProductPublishingError(
                        "Product title exceeds the store's "
                        "255-character limit."
                    )

                # ---------------------------------------------
                # IMAGE URLS
                # ---------------------------------------------

                image_urls = (
                    validation.get("valid_image_urls") or []
                )

                if not image_urls:
                    raise ProductPublishingError(
                        "At least one valid product image URL "
                        "is required."
                    )

                # ---------------------------------------------
                # DUPLICATE CHECK
                # ---------------------------------------------

                duplicate = Product.objects.filter(
                    name__iexact=title
                ).first()

                if duplicate:

                    item.duplicate_product = duplicate
                    item.status = ImportItem.Status.DUPLICATE

                    item.error_message = (
                        "A product with this exact name already "
                        "exists in the store catalogue."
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

                # ---------------------------------------------
                # SPECIFICATIONS
                # ---------------------------------------------

                specifications = item.specifications or {}

                if not isinstance(specifications, (dict, list)):
                    specifications = {
                        "details": str(specifications)
                    }

                specifications_text = json.dumps(
                    specifications,
                    ensure_ascii=False,
                    indent=2,
                    default=str,
                )

                # ---------------------------------------------
                # FLEXIBLE PRODUCT DETAILS
                # ---------------------------------------------

                product_details = self._get_product_details(item)

                # ---------------------------------------------
                # DESCRIPTIONS
                # ---------------------------------------------

                short_description = (
                    item.short_description or ""
                )[:300]

                detailed_description = (
                    item.detailed_description or ""
                )

                # ---------------------------------------------
                # CREATE REAL STORE PRODUCT
                # ---------------------------------------------

                product = Product.objects.create(
                    name=title,
                    slug=self._make_slug(title),

                    price=price,

                    category=category,
                    brand=brand,
                    stock=stock_quantity,

                    short_description=short_description,
                    detailed_description=detailed_description,
                    specifications=specifications_text,

                    product_details=product_details,

                    focus_keyword=title[:255],
                    seo_title=title[:255],

                    meta_description=(
                        short_description or title
                    )[:320],
                )

                # ---------------------------------------------
                # DOWNLOAD PRODUCT IMAGES
                # ---------------------------------------------

                image_result = (
                    self.image_downloader.download_images(
                        product,
                        image_urls,
                    )
                )

                if not isinstance(image_result, dict):
                    raise ProductPublishingError(
                        "The image downloader returned an invalid result."
                    )

                images_saved = image_result.get("images_saved", 0)

                try:
                    images_saved = int(images_saved)
                except (TypeError, ValueError):
                    images_saved = 0

                if images_saved < 1:
                    raise ProductPublishingError(
                        "No product images could be downloaded. "
                        "The product will not be published."
                    )

                product.refresh_from_db()

                if not product.image:
                    raise ProductPublishingError(
                        "The product's main image was not saved."
                    )

                # ---------------------------------------------
                # UPDATE IMPORT ITEM
                # ---------------------------------------------

                final_cleaned_data = (
                    item.cleaned_data or {}
                )

                if not isinstance(final_cleaned_data, dict):
                    final_cleaned_data = {}

                final_cleaned_data.update({

                    "stock": stock_quantity,

                    "selling_price_kes": str(price),

                    "selected_brand_id": (
                        brand.pk if brand else None
                    ),

                    "selected_category_id": category.pk,

                    "brand_was_cleared": item.brand_was_cleared,

                    "published_product_id": product.pk,

                    "images_saved": images_saved,

                })

                item.product = product
                item.status = ImportItem.Status.IMPORTED
                item.error_message = ""
                item.cleaned_data = final_cleaned_data
                item.validation_errors = []

                # Original supplier price and currency remain unchanged.

                item.save(update_fields=[
                    "product",
                    "status",
                    "error_message",
                    "cleaned_data",
                    "validation_errors",
                    "updated_at",
                ])

                downloaded_files.update(
                    self._collect_image_files(
                        product,
                        image_result,
                    )
                )

                result = {
                    "success": True,
                    "duplicate": False,
                    "product_id": product.pk,
                    "product_name": product.name,
                    "selling_price_kes": str(price),
                    "stock": stock_quantity,
                    "images_saved": images_saved,
                    "image_errors": image_result.get("errors", []),
                }

            return result

        except Exception as exc:

            downloaded_files.update(
                self._collect_image_files(
                    product,
                    image_result,
                )
            )

            self._cleanup_storage_files(downloaded_files)

            try:
                self._record_error(item, exc)
            except Exception:
                pass

            if isinstance(exc, ProductPublishingError):
                raise

            raise ProductPublishingError(
                f"Product publication failed: {exc}"
            ) from exc

    # =========================================================
    # CLEANUP
    # =========================================================

    def close(self):

        if self.image_downloader:
            self.image_downloader.close()
