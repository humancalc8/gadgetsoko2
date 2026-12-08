
import json
import logging

from decimal import Decimal, InvalidOperation
from urllib.parse import urlsplit

from django.db import transaction
from django.utils import timezone

from product_importer.models import ImportJob, ImportItem

from .page_importer import ProductPageImportService
from .ai_product_normalizer import AIProductNormalizer


logger = logging.getLogger(__name__)


class ProductItemProcessor:
    """
    Extract supplier product information and save it to ImportItem.

    Extraction and publishing remain separate operations.

    Original supplier information is preserved in extracted_data.
    AI-organized content is stored in cleaned_data and product_details.

    The processor never:
    - Sets the administrator-approved KSh selling price.
    - Publishes products.
    - Automatically converts supplier prices.
    - Changes administrator-controlled stock.
    """

    MAX_STOCK = 2147483647
    MAX_IMAGES = 100
    MAX_TEXT_LENGTH = 100000

    TITLE_FIELDS = (
        "title",
        "name",
        "product_name",
        "product_title",
        "headline",
    )

    BRAND_FIELDS = (
        "brand",
        "brand_name",
        "manufacturer",
        "vendor",
        "make",
    )

    CATEGORY_FIELDS = (
        "category",
        "category_name",
        "product_category",
        "product_type",
    )

    PRICE_FIELDS = (
        "price",
        "original_price",
        "sale_price",
        "current_price",
        "regular_price",
        "amount",
        "product_price",
    )

    CURRENCY_FIELDS = (
        "currency",
        "price_currency",
        "currency_code",
        "original_currency",
    )

    SHORT_DESCRIPTION_FIELDS = (
        "short_description",
        "short_desc",
        "summary",
        "excerpt",
        "subtitle",
    )

    DESCRIPTION_FIELDS = (
        "detailed_description",
        "description",
        "product_description",
        "long_description",
        "full_description",
        "overview",
    )

    FEATURE_FIELDS = (
        "features",
        "key_features",
        "product_features",
        "highlights",
        "key_highlights",
        "selling_points",
        "bullet_points",
        "feature_list",
    )

    BENEFIT_FIELDS = (
        "benefits",
        "product_benefits",
        "selling_benefits",
        "advantages",
    )

    FAQ_FIELDS = (
        "faq",
        "faqs",
        "frequently_asked_questions",
        "questions_and_answers",
    )

    BUYING_GUIDE_FIELDS = (
        "buying_guide",
        "purchase_guide",
        "buying_advice",
    )

    DETAIL_FIELDS = (
        "sections",
        "product_details",
        "product_information",
        "additional_information",
        "additional_details",
        "technical_details",
        "technical_information",
        "warranty",
        "warranty_information",
        "what_is_in_the_box",
        "whats_in_the_box",
        "included_items",
        "included_accessories",
        "compatibility",
        "dimensions",
        "weight",
        "materials",
        "colours",
        "colors",
        "model",
        "model_number",
        "sku",
        "connectivity",
        "ports",
        "certifications",
        "variants",
        "downloads",
    )

    SPECIFICATION_FIELDS = (
        "specifications",
        "technical_specifications",
        "technical_details",
        "product_attributes",
        "attributes",
        "specs",
        "specification",
    )

    IMAGE_FIELDS = (
        "image_urls",
        "images",
        "gallery",
        "gallery_images",
        "product_images",
        "image_gallery",
        "media",
        "photos",
        "image",
        "main_image",
        "featured_image",
        "thumbnail",
    )

    STOCK_FIELDS = (
        "stock",
        "stock_quantity",
        "quantity",
        "available_quantity",
        "inventory_quantity",
        "inventory",
        "units_in_stock",
        "qty",
    )

    AVAILABILITY_FIELDS = (
        "availability",
        "stock_status",
        "availability_status",
        "in_stock",
        "available",
    )

    EXTERNAL_ID_FIELDS = (
        "external_id",
        "product_id",
        "item_id",
        "id",
    )

    SKU_FIELDS = (
        "sku",
        "product_sku",
        "seller_sku",
        "model_number",
    )

    PLATFORM_FIELDS = (
        "source_platform",
        "platform",
        "provider",
    )

    # =========================================================
    # INITIALIZATION
    # =========================================================

    def __init__(self, page_importer=None, ai_normalizer=None):

        self.page_importer = (
            page_importer or ProductPageImportService()
        )

        self.ai_normalizer = (
            ai_normalizer or AIProductNormalizer()
        )

    # =========================================================
    # GENERAL HELPERS
    # =========================================================

    @staticmethod
    def _as_dict(value):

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
    def _get_value(source, field):

        if isinstance(source, dict):
            return source.get(field)

        return getattr(source, field, None)

    @staticmethod
    def _first_value(sources, fields):

        for source in sources:

            if source is None:
                continue

            for field in fields:

                value = ProductItemProcessor._get_value(
                    source,
                    field,
                )

                if value is None:
                    continue

                if isinstance(value, str):

                    value = value.strip()

                    if not value:
                        continue

                return value

        return None

    @staticmethod
    def _clean_text(value, max_length=None):

        if value is None:
            return ""

        if isinstance(value, (dict, list)):

            value = json.dumps(
                value,
                ensure_ascii=False,
                default=str,
            )

        value = str(value).strip()

        if max_length:
            value = value[:max_length]

        return value

    @staticmethod
    def _json_safe(value):

        if value is None:
            return None

        if isinstance(value, Decimal):
            return str(value)

        if isinstance(value, dict):

            return {
                str(key): ProductItemProcessor._json_safe(val)
                for key, val in value.items()
                if val is not None
            }

        if isinstance(value, (list, tuple, set)):

            return [
                ProductItemProcessor._json_safe(val)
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
    def _has_value(value):

        return value not in (None, "", [], {})

    # =========================================================
    # MODEL FIELD COMPATIBILITY
    # =========================================================

    @staticmethod
    def _get_model_fields(instance):

        return {
            field.name
            for field in instance._meta.concrete_fields
        }

    @classmethod
    def _set_existing_model_field(
        cls,
        instance,
        field_names,
        value,
    ):

        available = cls._get_model_fields(instance)

        for field_name in field_names:

            if field_name in available:

                setattr(instance, field_name, value)

                return field_name

        return None

    @classmethod
    def _set_all_existing_model_fields(
        cls,
        instance,
        field_names,
        value,
    ):
        """
        Populate every existing alias.

        This is important because the validator reads item.price
        and item.currency, while some installations may also have
        original_price and original_currency.
        """

        available = cls._get_model_fields(instance)

        updated = []

        for field_name in field_names:

            if field_name in available:

                setattr(instance, field_name, value)

                updated.append(field_name)

        return updated

    @staticmethod
    def _save_job_fields(job, fields):

        available = {
            field.name
            for field in job._meta.concrete_fields
        }

        update_fields = [
            field
            for field in fields
            if field in available
        ]

        if "updated_at" in available:
            if "updated_at" not in update_fields:
                update_fields.append("updated_at")

        if update_fields:
            job.save(update_fields=update_fields)
        else:
            job.save()

    def _set_job_error(self, job, message):

        return self._set_existing_model_field(
            job,
            ("error_message", "error"),
            message,
        )

    # =========================================================
    # SOURCE COLLECTION
    # =========================================================

    def _get_sources(self, product):

        if product is None:
            return []

        sources = [product]

        raw_data = self._get_value(
            product,
            "raw_data",
        )

        if isinstance(raw_data, str):

            try:
                raw_data = json.loads(raw_data)

            except (ValueError, TypeError):
                raw_data = {}

        if isinstance(raw_data, dict):

            sources.append(raw_data)

            for key in (
                "product",
                "data",
                "details",
                "attributes",
                "item",
                "product_details",
                "extracted_product",
            ):

                nested = raw_data.get(key)

                if isinstance(nested, dict):
                    sources.append(nested)

        return sources

    # =========================================================
    # EXTRACTION RESULT
    # =========================================================

    def _get_first_product(self, result):

        if result is None:

            raise ValueError(
                "The supplier extraction returned no product."
            )

        if isinstance(result, dict):

            if result.get("success") is False:

                raise ValueError(
                    result.get(
                        "error",
                        "Supplier extraction failed.",
                    )
                )

            for key in (
                "product",
                "data",
                "extracted_product",
            ):

                candidate = result.get(key)

                if isinstance(candidate, dict):
                    return candidate

                if candidate is not None:
                    return candidate

            products = result.get("products")

            if isinstance(products, list) and products:
                return products[0]

        return result

    def _extract_product(self, product_url):

        parsed = urlsplit(product_url)

        if parsed.scheme not in ("http", "https"):

            raise ValueError(
                "The product URL must use HTTP or HTTPS."
            )

        if not parsed.hostname:

            raise ValueError(
                "The product URL does not contain a valid hostname."
            )

        result = self.page_importer.extract_url(product_url)

        return self._get_first_product(result)

    # =========================================================
    # PRICE EXTRACTION
    # =========================================================

    def _get_price(self, sources):

        raw_price = self._first_value(
            sources,
            self.PRICE_FIELDS,
        )

        if isinstance(raw_price, dict):

            raw_price = (
                raw_price.get("amount")
                or raw_price.get("value")
                or raw_price.get("price")
            )

        if raw_price is None or isinstance(raw_price, bool):
            return None

        try:

            cleaned = (
                str(raw_price)
                .replace(",", "")
                .replace(" ", "")
                .strip()
            )

            price = Decimal(cleaned)

            if not price.is_finite() or price < 0:
                return None

            return price

        except (
            InvalidOperation,
            TypeError,
            ValueError,
            AttributeError,
        ):
            return None

    # =========================================================
    # CURRENCY EXTRACTION
    # =========================================================

    def _get_currency(self, sources):

        currency = self._first_value(
            sources,
            self.CURRENCY_FIELDS,
        )

        if isinstance(currency, dict):

            currency = (
                currency.get("code")
                or currency.get("currency")
            )

        if currency:

            return str(currency).strip().upper()[:10]

        return ""

    # =========================================================
    # STOCK EXTRACTION
    # =========================================================

    def _get_stock(self, sources):

        raw_stock = self._first_value(
            sources,
            self.STOCK_FIELDS,
        )

        if isinstance(raw_stock, dict):

            raw_stock = (
                raw_stock.get("quantity")
                if raw_stock.get("quantity") is not None
                else raw_stock.get("available")
                if raw_stock.get("available") is not None
                else raw_stock.get("stock")
            )

        if raw_stock is None or isinstance(raw_stock, bool):
            return None

        try:

            stock_decimal = Decimal(
                str(raw_stock).replace(",", "").strip()
            )

            if not stock_decimal.is_finite():
                return None

            if stock_decimal != stock_decimal.to_integral_value():
                return None

            if (
                stock_decimal < 0
                or stock_decimal > self.MAX_STOCK
            ):
                return None

            return int(stock_decimal)

        except (
            InvalidOperation,
            TypeError,
            ValueError,
            AttributeError,
        ):
            return None

    # =========================================================
    # AVAILABILITY
    # =========================================================

    def _get_availability(self, sources):

        availability = self._first_value(
            sources,
            self.AVAILABILITY_FIELDS,
        )

        if availability is None:
            return None

        return self._json_safe(availability)

    # =========================================================
    # IMAGE EXTRACTION
    # =========================================================

    def _get_images(self, sources):
        """
        Collect unique HTTP/HTTPS image URLs.

        Supports:
        - Plain image URLs
        - Image dictionaries
        - Lists of image dictionaries
        - Nested supplier gallery structures
        """

        collected = []
        seen = set()

        def add_url(value):

            if not isinstance(value, str):
                return

            value = value.strip()

            if not value:
                return

            if value.startswith("//"):
                value = "https:" + value

            parsed = urlsplit(value)

            if (
                parsed.scheme not in ("http", "https")
                or not parsed.hostname
            ):
                return

            normalized = value.split("#", 1)[0]

            if normalized in seen:
                return

            seen.add(normalized)
            collected.append(normalized)

        def walk(value, depth=0):

            if depth > 8 or value is None:
                return

            if isinstance(value, str):

                add_url(value)
                return

            if isinstance(value, dict):

                image_keys = (
                    "url",
                    "src",
                    "image",
                    "image_url",
                    "original",
                    "large",
                    "full",
                    "href",
                )

                for key in image_keys:

                    candidate = value.get(key)

                    if isinstance(candidate, str):
                        add_url(candidate)

                    elif isinstance(candidate, (dict, list)):
                        walk(candidate, depth + 1)

                for key, nested in value.items():

                    if key in image_keys:
                        continue

                    if isinstance(nested, (dict, list, tuple)):
                        walk(nested, depth + 1)

                return

            if isinstance(value, (list, tuple, set)):

                for entry in value:
                    walk(entry, depth + 1)

        for source in sources:

            if source is None:
                continue

            for field in self.IMAGE_FIELDS:

                value = self._get_value(source, field)

                if value is not None:
                    walk(value)

        return collected[:self.MAX_IMAGES]

    # =========================================================
    # DESCRIPTIONS
    # =========================================================

    def _get_descriptions(self, sources):

        short_description = self._clean_text(
            self._first_value(
                sources,
                self.SHORT_DESCRIPTION_FIELDS,
            ),
            10000,
        )

        detailed_description = self._clean_text(
            self._first_value(
                sources,
                self.DESCRIPTION_FIELDS,
            ),
            self.MAX_TEXT_LENGTH,
        )

        if not short_description and detailed_description:
            short_description = detailed_description[:300]

        if not detailed_description and short_description:
            detailed_description = short_description

        return {
            "short_description": short_description,
            "detailed_description": detailed_description,
        }

    # =========================================================
    # SPECIFICATIONS
    # =========================================================

    def _get_specifications(self, sources):

        specifications = self._first_value(
            sources,
            self.SPECIFICATION_FIELDS,
        )

        if specifications is None:
            return {}

        if isinstance(specifications, str):

            try:
                specifications = json.loads(specifications)

            except (ValueError, TypeError):

                specifications = {
                    "details": specifications
                }

        if isinstance(specifications, list):

            return {
                "specifications": self._json_safe(
                    specifications
                )
            }

        if isinstance(specifications, dict):
            return self._json_safe(specifications)

        return {
            "details": str(specifications)
        }

    # =========================================================
    # FEATURES AND PRODUCT DETAILS
    # =========================================================

    def _collect_fields(self, sources, fields):

        result = {}

        for source in sources:

            if source is None:
                continue

            for field in fields:

                value = self._get_value(source, field)

                if value is None or value == "":
                    continue

                normalized = self._normalise_key(field)

                if normalized not in result:

                    result[normalized] = self._json_safe(
                        value
                    )

        return result

    def _get_product_features(self, sources):

        feature_data = self._collect_fields(
            sources,
            self.FEATURE_FIELDS,
        )

        features = []
        seen = set()

        for value in feature_data.values():

            if isinstance(value, str):
                entries = [value]

            elif isinstance(value, dict):

                entries = [
                    {
                        "title": key,
                        "value": val,
                    }
                    for key, val in value.items()
                ]

            elif isinstance(value, list):
                entries = value

            else:
                continue

            for entry in entries:

                if entry is None or entry == "":
                    continue

                marker = json.dumps(
                    entry,
                    ensure_ascii=False,
                    sort_keys=True,
                    default=str,
                )

                if marker not in seen:

                    seen.add(marker)
                    features.append(entry)

        return features

    def _get_product_details(self, sources):

        return self._collect_fields(
            sources,
            self.DETAIL_FIELDS,
        )

    def _get_content_field(
        self,
        sources,
        fields,
        default=None,
    ):

        value = self._first_value(sources, fields)

        if value is None:
            return default

        return self._json_safe(value)

    # =========================================================
    # RAW SOURCE DATA
    # =========================================================

    def _get_raw_data(self, product):

        raw_data = self._get_value(
            product,
            "raw_data",
        )

        if isinstance(raw_data, dict):
            return self._json_safe(raw_data)

        if isinstance(raw_data, str):

            try:

                parsed = json.loads(raw_data)

                if isinstance(parsed, dict):
                    return self._json_safe(parsed)

            except (ValueError, TypeError):
                pass

            return {
                "raw_text": raw_data[:self.MAX_TEXT_LENGTH]
            }

        return {}

    # =========================================================
    # EXTRACTION ERROR
    # =========================================================

    @staticmethod
    def _get_extraction_error(product):

        if isinstance(product, dict):

            return (
                product.get("error")
                or product.get("error_message")
            )

        return (
            getattr(product, "error", None)
            or getattr(product, "error_message", None)
        )

    # =========================================================
    # CONTENT MERGING
    # =========================================================

    @staticmethod
    def _unique_values(*groups):

        result = []
        seen = set()

        for group in groups:

            if group is None:
                continue

            if isinstance(group, str):
                group = [group]

            elif isinstance(group, dict):
                group = [group]

            if not isinstance(group, (list, tuple)):
                continue

            for value in group:

                if value is None or value == "":
                    continue

                marker = json.dumps(
                    value,
                    ensure_ascii=False,
                    sort_keys=True,
                    default=str,
                )

                if marker not in seen:

                    seen.add(marker)
                    result.append(value)

        return result

    @staticmethod
    def _normalised_content_marker(value):

        if isinstance(value, dict):

            value = json.dumps(
                value,
                ensure_ascii=False,
                sort_keys=True,
                default=str,
            )

        text = str(value).casefold()

        return "".join(
            character
            for character in text
            if character.isalnum()
        )

    def _merge_ai_content(
        self,
        source_data,
        normalized_data,
    ):
        """
        AI content takes priority where it provides information.

        Original supplier information is retained wherever the
        AI response is empty or does not contain that information.
        """

        if not isinstance(normalized_data, dict):
            return {}

        if not isinstance(source_data, dict):
            source_data = {}

        result = {}

        # Descriptions
        ai_short = normalized_data.get("short_description")
        source_short = source_data.get("short_description")

        result["short_description"] = (
            ai_short.strip()
            if isinstance(ai_short, str) and ai_short.strip()
            else source_short or ""
        )

        ai_description = (
            normalized_data.get("detailed_description")
            or normalized_data.get("description")
        )

        source_description = (
            source_data.get("detailed_description")
            or source_data.get("description")
        )

        result["detailed_description"] = (
            ai_description.strip()
            if isinstance(ai_description, str) and ai_description.strip()
            else source_description or ""
        )

        # Lists
        for field in (
            "features",
            "benefits",
            "sections",
            "whats_in_the_box",
            "compatibility",
            "faq",
            "buying_guide",
        ):

            result[field] = self._unique_values(
                normalized_data.get(field),
                source_data.get(field),
            )

        # Specifications
        source_specs = source_data.get("specifications") or {}
        ai_specs = normalized_data.get("specifications") or {}

        if isinstance(source_specs, list):

            source_specs = {
                "supplier_specifications": source_specs
            }

        if isinstance(ai_specs, list):

            ai_specs = {
                "specifications": ai_specs
            }

        if not isinstance(source_specs, dict):
            source_specs = {}

        if not isinstance(ai_specs, dict):
            ai_specs = {}

        merged_specs = dict(ai_specs)

        ai_keys = {
            self._normalised_content_marker(key)
            for key in ai_specs
        }

        for key, value in source_specs.items():

            marker = self._normalised_content_marker(key)

            if marker not in ai_keys and key not in merged_specs:
                merged_specs[key] = value

        result["specifications"] = merged_specs

        # Warranty
        ai_warranty = normalized_data.get("warranty")
        source_warranty = source_data.get("warranty")

        result["warranty"] = (
            ai_warranty
            if self._has_value(ai_warranty)
            else source_warranty or ""
        )

        # Additional details
        ai_additional = normalized_data.get("additional_details")
        source_additional = source_data.get("additional_details")

        if not isinstance(ai_additional, dict):
            ai_additional = {}

        if not isinstance(source_additional, dict):
            source_additional = {}

        merged_additional = dict(source_additional)
        merged_additional.update(ai_additional)

        result["additional_details"] = merged_additional

        return self._json_safe(result)

    # =========================================================
    # BUILD EXTRACTED DATA
    # =========================================================

    def _build_extracted_data(self, product, sources):

        descriptions = self._get_descriptions(sources)
        specifications = self._get_specifications(sources)
        features = self._get_product_features(sources)
        details = self._get_product_details(sources)
        images = self._get_images(sources)

        title = self._clean_text(
            self._first_value(sources, self.TITLE_FIELDS),
            255,
        )

        brand = self._clean_text(
            self._first_value(sources, self.BRAND_FIELDS),
            255,
        )

        category = self._clean_text(
            self._first_value(sources, self.CATEGORY_FIELDS),
            255,
        )

        raw_price = self._get_price(sources)
        currency = self._get_currency(sources)
        stock = self._get_stock(sources)
        availability = self._get_availability(sources)

        external_id = self._first_value(
            sources,
            self.EXTERNAL_ID_FIELDS,
        )

        sku = self._first_value(
            sources,
            self.SKU_FIELDS,
        )

        source_platform = self._first_value(
            sources,
            self.PLATFORM_FIELDS,
        )

        benefits = self._get_content_field(
            sources,
            self.BENEFIT_FIELDS,
            [],
        )

        faq = self._get_content_field(
            sources,
            self.FAQ_FIELDS,
            [],
        )

        buying_guide = self._get_content_field(
            sources,
            self.BUYING_GUIDE_FIELDS,
            [],
        )

        return {
            "title": title,
            "brand": brand,
            "category": category,

            "external_id": self._clean_text(
                external_id,
                255,
            ),

            "sku": self._clean_text(
                sku,
                255,
            ),

            "source_platform": self._clean_text(
                source_platform or "unknown",
                100,
            ),

            "original_price": (
                str(raw_price)
                if raw_price is not None
                else None
            ),

            "original_currency": currency,

            "short_description": descriptions["short_description"],
            "detailed_description": descriptions["detailed_description"],

            "specifications": specifications,
            "features": features,
            "benefits": benefits,

            "sections": (
                details.get("sections")
                or details.get("product_sections")
                or []
            ),

            "warranty": (
                details.get("warranty")
                or details.get("warranty_information")
                or ""
            ),

            "whats_in_the_box": (
                details.get("whats_in_the_box")
                or details.get("what_is_in_the_box")
                or details.get("included_items")
                or details.get("included_accessories")
                or []
            ),

            "compatibility": details.get("compatibility") or [],
            "faq": faq,
            "buying_guide": buying_guide,
            "additional_details": details,

            "product_details": details,
            "images": images,
            "stock": stock,
            "availability": availability,

            "raw_data": self._get_raw_data(product),
        }

    # =========================================================
    # SAVE EXTRACTED ITEM
    # =========================================================

    def _save_extracted_item(
        self,
        item,
        extracted_data,
        cleaned_data,
    ):

        item.title = extracted_data["title"]
        item.brand_name = extracted_data["brand"] or ""
        item.source_category = extracted_data["category"] or ""

        original_price = (
            Decimal(extracted_data["original_price"])
            if extracted_data["original_price"] is not None
            else None
        )

        original_currency = (
            extracted_data["original_currency"] or ""
        )

        # CRITICAL:
        # The validator reads item.price and item.currency.
        # Populate these canonical fields as well as any aliases
        # that exist in this installation.
        self._set_all_existing_model_fields(
            item,
            ("price", "original_price"),
            original_price,
        )

        self._set_all_existing_model_fields(
            item,
            ("currency", "original_currency"),
            original_currency,
        )

        self._set_existing_model_field(
            item,
            ("external_id",),
            extracted_data.get("external_id") or "",
        )

        item.short_description = (
            cleaned_data.get("short_description")
            or extracted_data["short_description"]
            or ""
        )

        item.detailed_description = (
            cleaned_data.get("detailed_description")
            or extracted_data["detailed_description"]
            or ""
        )

        item.specifications = self._json_safe(
            cleaned_data.get("specifications")
            or extracted_data["specifications"]
        )

        product_details = {
            "features": (
                cleaned_data.get("features")
                or extracted_data.get("features", [])
            ),

            "benefits": (
                cleaned_data.get("benefits")
                or extracted_data.get("benefits", [])
            ),

            "sections": (
                cleaned_data.get("sections")
                or extracted_data.get("sections", [])
            ),

            "warranty": (
                cleaned_data.get("warranty")
                or extracted_data.get("warranty", "")
            ),

            "whats_in_the_box": (
                cleaned_data.get("whats_in_the_box")
                or extracted_data.get("whats_in_the_box", [])
            ),

            "compatibility": (
                cleaned_data.get("compatibility")
                or extracted_data.get("compatibility", [])
            ),

            "faq": (
                cleaned_data.get("faq")
                or extracted_data.get("faq", [])
            ),

            "buying_guide": (
                cleaned_data.get("buying_guide")
                or extracted_data.get("buying_guide", [])
            ),

            "additional_details": (
                cleaned_data.get("additional_details")
                or extracted_data.get("additional_details", {})
            ),

            "product_details": extracted_data.get(
                "product_details",
                {},
            ),

            "sku": extracted_data.get("sku", ""),

            "source_platform": extracted_data.get(
                "source_platform",
                "unknown",
            ),
        }

        supplier_details = (
            extracted_data.get("product_details") or {}
        )

        if isinstance(supplier_details, dict):

            for key, value in supplier_details.items():

                if key not in product_details:
                    product_details[key] = value

        item.product_details = self._json_safe(product_details)

        item.image_urls = extracted_data["images"]

        # Original source snapshot is not overwritten by AI.
        item.extracted_data = self._json_safe(extracted_data)

        item.cleaned_data = self._json_safe(cleaned_data)

        item.status = ImportItem.Status.EXTRACTED
        item.error_message = ""

        item.save()

    # =========================================================
    # EXTRACTION ERROR RECORDING
    # =========================================================

    def _record_extraction_error(self, item, message):

        errors = item.validation_errors or []

        if not isinstance(errors, list):
            errors = []

        # Avoid accumulating identical retry errors.
        errors = [
            error
            for error in errors
            if not (
                isinstance(error, dict)
                and error.get("stage") == "extraction"
                and error.get("message") == str(message)
            )
        ]

        errors.append({
            "stage": "extraction",
            "message": str(message),
        })

        item.status = ImportItem.Status.FAILED
        item.error_message = str(message)
        item.validation_errors = errors

        item.save(update_fields=[
            "status",
            "error_message",
            "validation_errors",
            "updated_at",
        ])

    # =========================================================
    # PROCESS ONE ITEM
    # =========================================================

    def process_item(self, item):

        if not isinstance(item, ImportItem):

            raise TypeError(
                "Expected an ImportItem instance."
            )

        if not item.pk:

            raise ValueError(
                "The import item must be saved before processing."
            )

        try:

            item.status = ImportItem.Status.EXTRACTING
            item.error_message = ""

            item.save(update_fields=[
                "status",
                "error_message",
                "updated_at",
            ])

            # ---------------------------------------------
            # FETCH AND EXTRACT SUPPLIER PRODUCT
            # ---------------------------------------------

            product = self._extract_product(item.product_url)

            extraction_error = self._get_extraction_error(
                product
            )

            if extraction_error:
                raise ValueError(str(extraction_error))

            sources = self._get_sources(product)

            if not sources:

                raise ValueError(
                    "No product information was extracted."
                )

            extracted_data = self._build_extracted_data(
                product,
                sources,
            )

            if not extracted_data["title"]:

                raise ValueError(
                    "The supplier page did not provide a product title."
                )

            # Independent supplier extraction snapshot.
            extracted_snapshot = self._json_safe(
                extracted_data
            )

            # ---------------------------------------------
            # INITIAL CLEANED CONTENT
            # ---------------------------------------------

            cleaned_data = {
                "short_description": extracted_data["short_description"],
                "detailed_description": extracted_data["detailed_description"],
                "specifications": extracted_data["specifications"],
                "features": extracted_data["features"],
                "benefits": extracted_data["benefits"],
                "sections": extracted_data["sections"],
                "warranty": extracted_data["warranty"],
                "whats_in_the_box": extracted_data["whats_in_the_box"],
                "compatibility": extracted_data["compatibility"],
                "faq": extracted_data["faq"],
                "buying_guide": extracted_data["buying_guide"],
                "additional_details": extracted_data["additional_details"],
            }

            ai_error = None
            ai_used = False

            # ---------------------------------------------
            # AI NORMALIZATION
            # ---------------------------------------------

            if item.job.use_ai:

                try:

                    normalized = self.ai_normalizer.normalize(
                        extracted_snapshot
                    )

                    if isinstance(normalized, dict) and normalized:

                        merged = self._merge_ai_content(
                            cleaned_data,
                            normalized,
                        )

                        if merged:

                            cleaned_data.update(merged)

                            # Mark AI as used only if it supplied
                            # meaningful normalized content.
                            ai_used = any(
                                self._has_value(value)
                                for value in normalized.values()
                            )

                    else:

                        ai_error = (
                            getattr(
                                self.ai_normalizer,
                                "last_error",
                                None,
                            )
                            or "AI returned no usable normalized content."
                        )

                except Exception as exc:

                    ai_error = str(exc)

                    logger.exception(
                        "AI product normalization failed for ImportItem %s",
                        item.pk,
                    )

            # ---------------------------------------------
            # RESTORE ORIGINAL SUPPLIER INFORMATION
            # ---------------------------------------------

            # These values are always taken from the original
            # extraction, never from AI-generated output.

            cleaned_data.update({

                "original_price": extracted_data["original_price"],

                "original_currency": extracted_data["original_currency"],

                "stock": extracted_data["stock"],

                "availability": extracted_data["availability"],

                "images": extracted_data["images"],

                "external_id": extracted_data["external_id"],

                "sku": extracted_data["sku"],

                "source_platform": extracted_data["source_platform"],

                "ai_normalization_used": ai_used,

                "ai_error": ai_error,

            })

            # ---------------------------------------------
            # SAVE ATOMICALLY
            # ---------------------------------------------

            with transaction.atomic():

                locked_item = (
                    ImportItem.objects
                    .select_for_update()
                    .get(pk=item.pk)
                )

                self._save_extracted_item(
                    locked_item,
                    extracted_data,
                    cleaned_data,
                )

            item.refresh_from_db()

            return {
                "success": True,
                "item_id": item.pk,
                "title": item.title,
                "images_found": len(item.image_urls or []),
                "ai_normalization_used": ai_used,
                "ai_error": ai_error,
                "status": item.status,
            }

        except Exception as exc:

            logger.exception(
                "Product extraction failed for ImportItem %s",
                item.pk,
            )

            try:

                item.refresh_from_db()

                self._record_extraction_error(
                    item,
                    str(exc),
                )

            except Exception:

                logger.exception(
                    "Could not save extraction error for item %s",
                    item.pk,
                )

            return {
                "success": False,
                "item_id": item.pk,
                "error": str(exc),
                "status": ImportItem.Status.FAILED,
            }

    # =========================================================
    # ENSURE SINGLE ITEM
    # =========================================================

    def _ensure_single_item(self, job):

        if job.scope not in (
            ImportJob.ImportScope.SINGLE,
            ImportJob.ImportScope.BULK,
        ):
            return None

        if not job.source_url:

            raise ValueError(
                "The import job does not contain a source URL."
            )

        item = job.items.filter(
            product_url=job.source_url
        ).first()

        if item:
            return item

        return ImportItem.objects.create(
            job=job,
            product_url=job.source_url,
            status=ImportItem.Status.DISCOVERED,
        )

    # =========================================================
    # PROCESS JOB
    # =========================================================

    def process_job(self, job):

        if not isinstance(job, ImportJob):

            raise TypeError(
                "Expected an ImportJob instance."
            )

        result = {
            "success": False,
            "job_id": job.pk,
            "successful": 0,
            "failed": 0,
            "total": 0,
            "status": job.status,
        }

        try:

            if job.status in (
                ImportJob.Status.COMPLETED,
                ImportJob.Status.CANCELLED,
            ):

                result["message"] = (
                    "This import job has already finished."
                )

                return result

            # ---------------------------------------------
            # ENSURE ITEM EXISTS
            # ---------------------------------------------

            self._ensure_single_item(job)

            # ---------------------------------------------
            # SELECT PROCESSABLE ITEMS
            # ---------------------------------------------

            items = job.items.filter(
                status__in=[
                    ImportItem.Status.DISCOVERED,
                    ImportItem.Status.FAILED,
                ]
            ).order_by("created_at")

            total = items.count()

            result["total"] = total

            if total == 0:

                remaining = job.items.exclude(
                    status__in=[
                        ImportItem.Status.EXTRACTED,
                        ImportItem.Status.NEEDS_REVIEW,
                        ImportItem.Status.APPROVED,
                        ImportItem.Status.IMPORTED,
                        ImportItem.Status.DUPLICATE,
                        ImportItem.Status.REJECTED,
                    ]
                ).exists()

                if not remaining:

                    job.status = ImportJob.Status.REVIEW
                    job.finished_at = timezone.now()

                    self._save_job_fields(
                        job,
                        [
                            "status",
                            "finished_at",
                        ],
                    )

                    result["success"] = True
                    result["status"] = job.status

                    return result

                result["message"] = (
                    "There are items in this job that cannot "
                    "currently be processed. Check their statuses."
                )

                result["status"] = job.status

                return result

            # ---------------------------------------------
            # START JOB
            # ---------------------------------------------

            job.status = ImportJob.Status.RUNNING

            if not job.started_at:
                job.started_at = timezone.now()

            self._set_job_error(job, "")

            self._save_job_fields(
                job,
                [
                    "status",
                    "started_at",
                ],
            )

            # ---------------------------------------------
            # PROCESS ITEMS
            # ---------------------------------------------

            for item in items.iterator():

                outcome = self.process_item(item)

                if outcome.get("success"):
                    result["successful"] += 1
                else:
                    result["failed"] += 1

            # ---------------------------------------------
            # UPDATE JOB COUNTERS
            # ---------------------------------------------

            job.refresh_from_db()

            job.total_processed = (
                job.total_processed
                + result["successful"]
                + result["failed"]
            )

            job.total_failed = (
                job.total_failed
                + result["failed"]
            )

            # ---------------------------------------------
            # JOB STATUS
            # ---------------------------------------------

            if result["failed"] and result["successful"]:

                job.status = ImportJob.Status.PARTIAL

            elif result["failed"]:

                job.status = ImportJob.Status.FAILED

            else:

                job.status = ImportJob.Status.REVIEW

            job.finished_at = timezone.now()

            self._save_job_fields(
                job,
                [
                    "total_processed",
                    "total_failed",
                    "status",
                    "finished_at",
                ],
            )

            result["success"] = result["failed"] == 0
            result["status"] = job.status

            return result

        except Exception as exc:

            logger.exception(
                "Import job %s processing failed",
                job.pk,
            )

            job.status = ImportJob.Status.FAILED

            self._set_job_error(
                job,
                str(exc),
            )

            job.finished_at = timezone.now()

            self._save_job_fields(
                job,
                [
                    "status",
                    "finished_at",
                ],
            )

            result["success"] = False
            result["status"] = job.status
            result["error"] = str(exc)

            return result

    # =========================================================
    # CLEANUP
    # =========================================================

    def close(self):

        for service in (
            self.page_importer,
            self.ai_normalizer,
        ):

            if service is None:
                continue

            close_method = getattr(
                service,
                "close",
                None,
            )

            if callable(close_method):

                try:
                    close_method()

                except Exception:

                    logger.exception(
                        "Error closing importer service."
                    )
