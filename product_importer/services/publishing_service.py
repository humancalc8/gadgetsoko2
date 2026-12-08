import json
import logging

from decimal import Decimal, InvalidOperation
from urllib.parse import urlsplit

from django.core.files.storage import default_storage
from django.db import transaction
from django.utils.text import slugify

from app.models import Product
from product_importer.models import ImportItem, ImportJob

from .validator import ProductValidator
from .image_downloader import ProductImageDownloader


logger = logging.getLogger(__name__)


class ProductPublishingError(Exception):
    """Raised when an imported product cannot be safely published."""


class ProductPublishingService:

    MAX_PRODUCT_PRICE = Decimal("99999999.99")
    MAX_STOCK = 2147483647
    DEFAULT_STOCK = 10
    MAX_SLUG_LENGTH = 50

    CONTENT_FIELDS = (
        "features",
        "benefits",
        "sections",
        "warranty",
        "whats_in_the_box",
        "compatibility",
        "faq",
        "buying_guide",
        "additional_details",
    )

    FEATURE_ALIASES = {
        "features",
        "feature",
        "key_features",
        "key_feature",
        "product_features",
        "product_feature",
        "product_key_features",
        "highlights",
        "product_highlights",
        "key_highlights",
        "selling_points",
        "key_benefits",
        "benefits",
        "product_benefits",
        "bullet_points",
        "feature_list",
        "feature_items",
    }

    def __init__(self, validator=None, image_downloader=None):

        self.validator = validator or ProductValidator()

        self.image_downloader = (
            image_downloader or ProductImageDownloader()
        )

    # =========================================================
    # GENERAL HELPERS
    # =========================================================

    @staticmethod
    def _json_safe(value):

        if value is None:
            return None

        if isinstance(value, Decimal):
            return str(value)

        if isinstance(value, dict):
            return {
                str(key): ProductPublishingService._json_safe(val)
                for key, val in value.items()
                if val is not None
            }

        if isinstance(value, (list, tuple, set)):
            return [
                ProductPublishingService._json_safe(val)
                for val in value
                if val is not None
            ]

        if isinstance(value, float):

            if value != value or value in (
                float("inf"),
                float("-inf"),
            ):
                return str(value)

            return value

        if isinstance(value, (str, int, bool)):
            return value

        return str(value)

    @staticmethod
    def _normalise_key(value):

        return (
            str(value)
            .strip()
            .casefold()
            .replace("-", "_")
            .replace(" ", "_")
        )

    @staticmethod
    def _has_content(value):
        return value not in (None, "", [], {})

    @staticmethod
    def _get_dict(value):

        if isinstance(value, dict):
            return value

        if isinstance(value, str):

            try:
                parsed = json.loads(value)

                if isinstance(parsed, dict):
                    return parsed

            except (ValueError, TypeError):
                pass

        return {}

    @staticmethod
    def _clean_list(value):

        if value is None:
            return []

        if isinstance(value, str):
            value = [value]

        elif isinstance(value, dict):
            value = [value]

        if not isinstance(value, (list, tuple, set)):
            return []

        result = []
        seen = set()

        for entry in value:

            if entry is None or entry == "":
                continue

            entry = ProductPublishingService._json_safe(entry)

            marker = json.dumps(
                entry,
                ensure_ascii=False,
                sort_keys=True,
                default=str,
            )

            if marker not in seen:
                seen.add(marker)
                result.append(entry)

        return result

    @staticmethod
    def _clean_mapping(value):

        if isinstance(value, dict):
            return ProductPublishingService._json_safe(value)

        if isinstance(value, list):
            return {
                "sections": ProductPublishingService._json_safe(value)
            }

        if value is None or value == "":
            return {}

        if isinstance(value, str):

            try:
                parsed = json.loads(value)

                if isinstance(parsed, dict):
                    return ProductPublishingService._json_safe(parsed)

                if isinstance(parsed, list):
                    return {"sections": parsed}

            except (ValueError, TypeError):
                pass

            return {"additional_information": value}

        return {}

    @staticmethod
    def _first_content(*values):

        for value in values:

            if ProductPublishingService._has_content(value):
                return value

        return None

    # =========================================================
    # MODEL FIELD COMPATIBILITY
    # =========================================================

    @staticmethod
    def _get_model_field_names(instance):

        return {
            field.name
            for field in instance._meta.concrete_fields
        }

    @classmethod
    def _get_existing_field_value(
        cls,
        instance,
        field_names,
        default=None,
    ):

        available = cls._get_model_field_names(instance)

        for field_name in field_names:

            if field_name in available:
                return getattr(instance, field_name, default)

        return default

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

        message = str(message)

        # Refresh before recording the error so that we do not
        # overwrite newer validation information with stale data.
        try:
            item.refresh_from_db()
        except Exception:
            pass

        errors = item.validation_errors or []

        if not isinstance(errors, list):
            errors = []

        # Remove an identical previous publishing error.
        errors = [
            error
            for error in errors
            if not (
                isinstance(error, dict)
                and error.get("stage") == "publishing"
                and error.get("message") == message
            )
        ]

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
    # FINAL KSH SELLING PRICE
    # =========================================================

    def _get_valid_price(self, item):
        """
        The public store price must come exclusively from
        selling_price_kes.

        Supplier prices are retained separately and must never
        silently become the public store price.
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
    # SUPPLIER PRICE AND CURRENCY
    # =========================================================

    def _get_supplier_information(self, item):
        """
        Read the supplier's original price and currency.

        These values are informational. They are not used as
        the public Gadget Soko selling price.
        """

        supplier_price = self._get_existing_field_value(
            item,
            ("original_price", "price"),
        )

        supplier_currency = self._get_existing_field_value(
            item,
            ("original_currency", "currency"),
            "",
        )

        return {
            "supplier_original_price": (
                str(supplier_price)
                if supplier_price is not None
                else None
            ),
            "supplier_original_currency": (
                str(supplier_currency or "").strip().upper()
            ),
        }

    # =========================================================
    # STOCK HANDLING
    # =========================================================

    def _get_valid_stock(self, item):
        """
        Missing, blank or unconfirmed stock defaults to 10.

        Explicit quantities, including zero, are preserved.
        """

        cleaned_data = self._get_dict(item.cleaned_data)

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

            item.cleaned_data = cleaned_data

            return self.DEFAULT_STOCK

        if isinstance(raw_stock, bool):
            raise ProductPublishingError(
                "The stock quantity must be a valid whole number."
            )

        try:
            stock_decimal = Decimal(
                str(raw_stock).replace(",", "").strip()
            )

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
    # SPECIFICATION NORMALIZATION
    # =========================================================

    def _get_specifications_data(
        self,
        item,
        validated_data=None,
    ):

        validated_data = (
            validated_data
            if isinstance(validated_data, dict)
            else {}
        )

        cleaned_data = self._get_dict(item.cleaned_data)
        extracted_data = self._get_dict(item.extracted_data)

        specifications = self._first_content(
            validated_data.get("specifications"),
            cleaned_data.get("specifications"),
            item.specifications,
            extracted_data.get("specifications"),
        )

        if isinstance(specifications, str):

            raw = specifications.strip()

            if raw:

                try:
                    specifications = json.loads(raw)

                except (ValueError, TypeError):
                    specifications = {"details": raw}

            else:
                specifications = {}

        if isinstance(specifications, list):
            specifications = {
                "specifications": specifications
            }

        if not isinstance(specifications, dict):
            specifications = {}

        return self._json_safe(specifications)

    def _get_specifications_text(
        self,
        item,
        validated_data=None,
    ):
        """
        Product.specifications is a TextField.

        Store structured specifications as readable JSON text.
        """

        specifications = self._get_specifications_data(
            item,
            validated_data,
        )

        return json.dumps(
            specifications,
            ensure_ascii=False,
            indent=2,
            default=str,
        )

    # =========================================================
    # NORMALIZED PRODUCT CONTENT
    # =========================================================

    def _get_product_details(
        self,
        item,
        validated_data=None,
    ):
        """
        Combine supplier extraction, AI normalization,
        cleaned content and validator output.

        Supplier-specific information is preserved.
        """

        details = self._clean_mapping(item.product_details)

        extracted_data = self._get_dict(item.extracted_data)
        cleaned_data = self._get_dict(item.cleaned_data)

        validated_data = (
            validated_data
            if isinstance(validated_data, dict)
            else {}
        )

        sources = [
            self._clean_mapping(
                extracted_data.get("product_details", {})
            ),
            self._clean_mapping(
                cleaned_data.get("product_details", {})
            ),
            self._clean_mapping(
                validated_data.get("product_details", {})
            ),
        ]

        # Merge supplier, AI-cleaned and validated details.
        for source in sources:

            for key, value in source.items():

                if self._has_content(value):
                    details[key] = value

        # Recover content saved in separate fields.
        for field in self.CONTENT_FIELDS:

            value = self._first_content(
                validated_data.get(field),
                cleaned_data.get(field),
                extracted_data.get(field),
            )

            if self._has_content(value):
                details[field] = value

        # Support alternative feature names.
        if not details.get("features"):

            for source in (
                validated_data,
                cleaned_data,
                extracted_data,
            ):

                for key, value in source.items():

                    if (
                        self._normalise_key(key)
                        in self.FEATURE_ALIASES
                        and self._has_content(value)
                    ):

                        details["features"] = self._clean_list(value)
                        break

                if details.get("features"):
                    break

        # Recover features stored inside specifications.
        specifications = self._get_specifications_data(
            item,
            validated_data,
        )

        if isinstance(specifications, dict):

            for key, value in specifications.items():

                if self._normalise_key(key) in self.FEATURE_ALIASES:

                    existing = self._clean_list(
                        details.get("features", [])
                    )

                    details["features"] = self._clean_list(
                        existing + self._clean_list(value)
                    )

        # Normalize list-based content.
        for field in (
            "features",
            "benefits",
            "whats_in_the_box",
            "compatibility",
            "faq",
            "buying_guide",
        ):

            details[field] = self._clean_list(
                details.get(field, [])
            )

        # Normalize sections.
        sections = details.get("sections", [])

        if isinstance(sections, dict):

            sections = [
                {
                    "title": title,
                    "items": (
                        items if isinstance(items, list)
                        else [items]
                    ),
                }
                for title, items in sections.items()
            ]

        clean_sections = []

        for section in self._clean_list(sections):

            if not isinstance(section, dict):
                continue

            title = str(
                section.get("title", "")
            ).strip()

            items = section.get("items", [])

            if not self._has_content(items):
                items = section.get("content", [])

            if isinstance(items, str):
                items = [items]

            items = self._clean_list(items)

            if title and items:

                clean_sections.append({
                    "title": title,
                    "items": items,
                })

        details["sections"] = clean_sections

        # Normalize warranty.
        warranty = details.get("warranty", "")

        if isinstance(warranty, (dict, list)):
            details["warranty"] = self._json_safe(warranty)

        else:
            details["warranty"] = str(
                warranty or ""
            ).strip()

        # Preserve additional information.
        details["additional_details"] = self._clean_mapping(
            details.get("additional_details", {})
        )

        # Keep specifications accessible in product_details too.
        details["specifications"] = specifications

        return self._json_safe(details)

    # =========================================================
    # DESCRIPTION FALLBACKS
    # =========================================================

    def _get_descriptions(self, item):

        cleaned_data = self._get_dict(item.cleaned_data)
        extracted_data = self._get_dict(item.extracted_data)

        short_description = self._first_content(
            item.short_description,
            cleaned_data.get("short_description"),
            extracted_data.get("short_description"),
        )

        detailed_description = self._first_content(
            item.detailed_description,
            cleaned_data.get("detailed_description"),
            cleaned_data.get("description"),
            extracted_data.get("detailed_description"),
            extracted_data.get("description"),
        )

        if not short_description and detailed_description:
            short_description = str(detailed_description)[:300]

        if not detailed_description and short_description:
            detailed_description = short_description

        return {
            "short_description": str(
                short_description or ""
            )[:300],

            "detailed_description": str(
                detailed_description or ""
            ),
        }

    # =========================================================
    # IMAGE URL COLLECTION
    # =========================================================

    def _get_validated_images(self, validation):

        image_urls = validation.get("valid_image_urls") or []

        if isinstance(image_urls, str):
            image_urls = [image_urls]

        if not isinstance(image_urls, (list, tuple)):
            return []

        result = []
        seen = set()

        for image_url in image_urls:

            if not isinstance(image_url, str):
                continue

            image_url = image_url.strip()

            if not image_url:
                continue

            parsed = urlsplit(image_url)

            if (
                parsed.scheme not in ("http", "https")
                or not parsed.hostname
            ):
                continue

            normalized = image_url.split("#", 1)[0]

            if normalized not in seen:
                seen.add(normalized)
                result.append(normalized)

        return result

    # =========================================================
    # DUPLICATE HANDLING
    # =========================================================

    def _mark_duplicate(self, item, duplicate):

        item.duplicate_product = duplicate
        item.status = ImportItem.Status.DUPLICATE

        item.error_message = (
            "A product with this exact name already exists "
            "in the store catalogue."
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
                logger.exception(
                    "Could not clean up publication image %s",
                    file_name,
                )

    def _collect_image_files(self, product, image_result=None):

        file_names = set()

        if product is not None:

            try:

                if product.image and product.image.name:
                    file_names.add(product.image.name)

            except (ValueError, OSError):
                pass

            try:

                for additional_image in product.images.all():

                    if (
                        additional_image.image
                        and additional_image.image.name
                    ):
                        file_names.add(
                            additional_image.image.name
                        )

            except Exception:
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
        product_created = False

        try:

            with transaction.atomic():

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

                # -------------------------------------------------
                # PUBLISHING MODE
                # -------------------------------------------------

                if (
                    item.job.publishing_mode
                    != ImportJob.PublishingMode.AUTOMATIC
                    and not allow_draft
                ):

                    raise ProductPublishingError(
                        "This job requires manual review. "
                        "Explicitly approve the item before publishing."
                    )

                # -------------------------------------------------
                # APPROVAL STATUS
                # -------------------------------------------------

                if item.status != ImportItem.Status.APPROVED:

                    raise ProductPublishingError(
                        "Only approved import items can be published."
                    )

                if item.product_id:

                    raise ProductPublishingError(
                        "This import item is already linked to a product."
                    )

                # -------------------------------------------------
                # FINAL SELLING PRICE
                # -------------------------------------------------

                price = self._get_valid_price(item)

                # -------------------------------------------------
                # STOCK
                # -------------------------------------------------

                stock_quantity = self._get_valid_stock(item)

                # -------------------------------------------------
                # VALIDATION
                # -------------------------------------------------

                validation = self.validator.validate(
                    item,
                    for_publication=True,
                )

                if not isinstance(validation, dict):

                    raise ProductPublishingError(
                        "The product validator returned an invalid result."
                    )

                duplicate = validation.get("duplicate_product")

                if duplicate:
                    return self._mark_duplicate(item, duplicate)

                if not validation.get("is_valid", False):

                    errors = validation.get("errors", [])

                    if not isinstance(errors, list):
                        errors = [str(errors)]

                    raise ProductPublishingError(
                        "Validation failed: "
                        + "; ".join(
                            str(error) for error in errors
                        )
                    )

                validated_data = validation.get(
                    "cleaned_data",
                    {},
                )

                if not isinstance(validated_data, dict):
                    validated_data = {}

                # -------------------------------------------------
                # BRAND AND CATEGORY
                # -------------------------------------------------

                category = validation.get("matched_category")
                brand = validation.get("matched_brand")

                if category is None:

                    raise ProductPublishingError(
                        "Select a valid store category before publishing."
                    )

                # -------------------------------------------------
                # TITLE
                # -------------------------------------------------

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

                # -------------------------------------------------
                # IMAGES
                # -------------------------------------------------

                image_urls = self._get_validated_images(validation)

                if not image_urls:

                    raise ProductPublishingError(
                        "At least one valid product image URL "
                        "is required."
                    )

                # -------------------------------------------------
                # PRODUCT CONTENT
                # -------------------------------------------------

                specifications_text = self._get_specifications_text(
                    item,
                    validated_data,
                )

                product_details = self._get_product_details(
                    item,
                    validated_data,
                )

                descriptions = self._get_descriptions(item)

                short_description = descriptions["short_description"]
                detailed_description = descriptions["detailed_description"]

                # -------------------------------------------------
                # SUPPLIER INFORMATION
                # -------------------------------------------------

                supplier_information = (
                    self._get_supplier_information(item)
                )

                # -------------------------------------------------
                # CREATE STORE PRODUCT
                # -------------------------------------------------

                product = Product.objects.create(
                    name=title,
                    slug=self._make_slug(title),

                    # Public price is the approved KSh selling price.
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

                product_created = True

                # -------------------------------------------------
                # DOWNLOAD PRODUCT IMAGES
                # -------------------------------------------------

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

                try:
                    images_saved = int(
                        image_result.get("images_saved", 0)
                    )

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

                # -------------------------------------------------
                # PRESERVE FINAL IMPORT DATA
                # -------------------------------------------------

                final_cleaned_data = self._get_dict(
                    item.cleaned_data
                ).copy()

                final_cleaned_data.update(validated_data)

                final_cleaned_data.update({
                    "stock": stock_quantity,
                    "selling_price_kes": str(price),

                    "supplier_original_price": (
                        supplier_information[
                            "supplier_original_price"
                        ]
                    ),

                    "supplier_original_currency": (
                        supplier_information[
                            "supplier_original_currency"
                        ]
                    ),

                    "selected_brand_id": (
                        brand.pk if brand else None
                    ),

                    "selected_category_id": category.pk,

                    "brand_was_cleared": item.brand_was_cleared,

                    "published_product_id": product.pk,

                    "images_saved": images_saved,

                    "stock_defaulted": bool(
                        final_cleaned_data.get(
                            "stock_defaulted",
                            False,
                        )
                    ),

                    "published_product_details": product_details,
                })

                # -------------------------------------------------
                # LINK IMPORT ITEM
                # -------------------------------------------------

                item.product = product
                item.status = ImportItem.Status.IMPORTED
                item.error_message = ""

                item.cleaned_data = self._json_safe(
                    final_cleaned_data
                )

                item.validation_errors = []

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

                    "supplier_original_price": (
                        supplier_information[
                            "supplier_original_price"
                        ]
                    ),

                    "supplier_original_currency": (
                        supplier_information[
                            "supplier_original_currency"
                        ]
                    ),

                    "stock": stock_quantity,
                    "images_saved": images_saved,

                    "image_errors": image_result.get(
                        "errors",
                        [],
                    ),
                }

            return result

        except Exception as exc:

            logger.exception(
                "Product publication failed for ImportItem %s",
                item.pk,
            )

            # Database transactions cannot roll back files written
            # to external storage. Remove files from this failed
            # publication attempt.
            if product_created and product is not None:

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
                logger.exception(
                    "Could not record publishing error for ImportItem %s",
                    item.pk,
                )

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

            close_method = getattr(
                self.image_downloader,
                "close",
                None,
            )

            if callable(close_method):

                try:
                    close_method()

                except Exception:
                    logger.exception(
                        "Error closing product image downloader."
                    )