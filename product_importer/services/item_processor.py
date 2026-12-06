import json
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.utils import timezone

from product_importer.models import ImportJob, ImportItem

from .page_importer import ProductPageImportService


class ProductItemProcessor:
    """
    Extracts supplier product information and saves it to ImportItem.

    Preserves supplier pricing, descriptions, specifications,
    product details, images, variants and original extraction data.

    Does not publish products or overwrite the administrator's
    final KSh selling price.
    """

    MAX_STOCK = 2147483647

    DETAIL_FIELDS = (
        "features",
        "key_features",
        "highlights",
        "product_highlights",
        "sections",
        "product_sections",
        "product_information",
        "additional_information",
        "whats_in_the_box",
        "what_is_in_the_box",
        "included_items",
        "included_accessories",
        "accessories",
        "warranty",
        "warranty_information",
        "compatibility",
        "compatible_devices",
        "dimensions",
        "weight",
        "materials",
        "colour",
        "color",
        "size",
        "model",
        "model_number",
        "sku",
        "mpn",
        "upc",
        "ean",
        "connectivity",
        "battery_information",
        "display_information",
        "camera_information",
        "audio_information",
        "ports",
        "certifications",
        "technical_details",
        "product_attributes",
        "attributes",
        "variants",
        "options",
        "documents",
        "downloads",
    )

    def __init__(self, page_importer=None):
        self.page_importer = (
            page_importer or ProductPageImportService()
        )

    # =========================================================
    # GENERAL HELPERS
    # =========================================================

    def _json_safe(self, value):
        try:
            return json.loads(
                json.dumps(
                    value,
                    default=str,
                    ensure_ascii=False,
                )
            )
        except (TypeError, ValueError, OverflowError):
            return str(value)

    def _to_mapping(self, product):
        if isinstance(product, dict):
            return product

        try:
            mapping = vars(product)
            return mapping if isinstance(mapping, dict) else {}
        except (TypeError, AttributeError):
            return {}

    def _get_value(self, product, *names, default=None):
        mapping = self._to_mapping(product)

        for name in names:
            value = mapping.get(name)

            if value is None or value == "":
                try:
                    value = getattr(product, name, None)
                except Exception:
                    value = None

            if value is not None and value != "":
                return value

        return default

    def _get_text(self, product, *names, default=""):
        value = self._get_value(
            product,
            *names,
            default=default,
        )

        if value is None:
            return default

        if isinstance(value, (dict, list)):
            return json.dumps(
                self._json_safe(value),
                ensure_ascii=False,
            )

        return str(value).strip()

    # =========================================================
    # PRICE
    # =========================================================

    def _get_price(self, value):
        if value in (None, "") or isinstance(value, bool):
            return None

        try:
            price = Decimal(
                str(value).replace(",", "").strip()
            )

            if (
                not price.is_finite()
                or price <= 0
                or price > Decimal("9999999999.99")
            ):
                return None

            return price

        except (
            InvalidOperation,
            ValueError,
            TypeError,
        ):
            return None

    # =========================================================
    # STOCK
    # =========================================================

    def _get_stock(self, product):
        """
        None means stock quantity was not verifiably supplied.
        Zero is valid when explicitly extracted.
        """

        raw_stock = self._get_value(
            product,
            "stock",
            "stock_quantity",
            "quantity",
            "available_quantity",
            default=None,
        )

        if raw_stock in (None, "") or isinstance(raw_stock, bool):
            return None

        try:
            stock = Decimal(str(raw_stock).strip())

            if (
                not stock.is_finite()
                or stock < 0
                or stock != stock.to_integral_value()
                or stock > self.MAX_STOCK
            ):
                return None

            return int(stock)

        except (
            InvalidOperation,
            ValueError,
            TypeError,
        ):
            return None

    # =========================================================
    # IMAGES
    # =========================================================

    def _get_images(self, product):
        image_urls = self._get_value(
            product,
            "image_urls",
            "images",
            "gallery",
            "gallery_images",
            "product_images",
            default=[],
        )

        if isinstance(image_urls, str):
            image_urls = [image_urls]

        if not isinstance(image_urls, (list, tuple)):
            return []

        result = []
        seen = set()

        for image in image_urls:
            if isinstance(image, str):
                url = image.strip()

            elif isinstance(image, dict):
                url = (
                    image.get("url")
                    or image.get("src")
                    or image.get("image")
                    or image.get("contentUrl")
                    or ""
                )

                if isinstance(url, dict):
                    url = (
                        url.get("url")
                        or url.get("src")
                        or ""
                    )

                url = str(url).strip()

            else:
                continue

            if not url.startswith(("https://", "http://")):
                continue

            if url not in seen:
                seen.add(url)
                result.append(url)

        return result

    # =========================================================
    # SPECIFICATIONS
    # =========================================================

    def _get_specifications(self, product):
        specifications = self._get_value(
            product,
            "specifications",
            "technical_specifications",
            "technical_details",
            "attributes",
            "product_attributes",
            default={},
        )

        if specifications is None:
            return {}

        if isinstance(specifications, (dict, list)):
            return self._json_safe(specifications)

        if isinstance(specifications, str):
            text = specifications.strip()

            if not text:
                return {}

            try:
                parsed = json.loads(text)

                if isinstance(parsed, (dict, list)):
                    return self._json_safe(parsed)

            except (ValueError, TypeError):
                pass

            return {"details": text}

        return {"details": str(specifications)}

    # =========================================================
    # PRODUCT DETAILS
    # =========================================================

    def _get_product_details(self, product):
        """
        Combines structured product details, supplier sections,
        specifications and additional extracted fields.
        """

        result = {}

        raw_data = self._get_value(
            product,
            "raw_data",
            "source_data",
            default={},
        )

        if isinstance(raw_data, dict):
            raw_details = raw_data.get(
                "product_details",
                {},
            )

            if isinstance(raw_details, dict):
                result.update(self._json_safe(raw_details))

            elif isinstance(raw_details, list):
                result["sections"] = self._json_safe(raw_details)

            raw_specs = raw_data.get("specifications")

            if isinstance(raw_specs, (dict, list)) and raw_specs:
                result.setdefault(
                    "specifications",
                    self._json_safe(raw_specs),
                )

        details = self._get_value(
            product,
            "product_details",
            "details",
            "additional_details",
            default={},
        )

        if isinstance(details, dict):
            result.update(self._json_safe(details))

        elif isinstance(details, list):
            result["sections"] = self._json_safe(details)

        elif isinstance(details, str) and details.strip():
            result["additional_information"] = details.strip()

        for field in self.DETAIL_FIELDS:
            value = self._get_value(
                product,
                field,
                default=None,
            )

            if value is None or value == "":
                continue

            result.setdefault(
                field,
                self._json_safe(value),
            )

        return result

    # =========================================================
    # DESCRIPTIONS
    # =========================================================

    def _get_short_description(self, product):
        return self._get_text(
            product,
            "short_description",
            "short_desc",
            "summary",
            "excerpt",
            "subtitle",
            default="",
        )

    def _get_detailed_description(self, product):
        return self._get_text(
            product,
            "description",
            "detailed_description",
            "long_description",
            "full_description",
            "product_description",
            "content",
            default="",
        )

    # =========================================================
    # ORIGINAL SOURCE DATA
    # =========================================================

    def _get_raw_data(self, product):
        raw_data = self._get_value(
            product,
            "raw_data",
            "source_data",
            "original_data",
            default={},
        )

        if isinstance(raw_data, (dict, list)):
            return self._json_safe(raw_data)

        if raw_data in (None, ""):
            return {}

        return {
            "raw_content": self._json_safe(raw_data)
        }

    # =========================================================
    # PROCESS ONE ITEM
    # =========================================================

    def process_item(self, item):
        if item.status not in (
            ImportItem.Status.DISCOVERED,
            ImportItem.Status.FAILED,
        ):
            raise ValueError(
                f"Cannot process item with status '{item.status}'."
            )

        item.status = ImportItem.Status.EXTRACTING
        item.error_message = ""

        item.save(
            update_fields=[
                "status",
                "error_message",
                "updated_at",
            ]
        )

        try:
            job = item.job

            platform = (
                job.source.platform
                if job.source
                else job.source_platform
            )

            result = self.page_importer.extract_url(
                item.product_url,
                platform=platform,
            )

            if not isinstance(result, dict):
                raise ValueError(
                    "The page importer returned an invalid result."
                )

            products = result.get("products", [])

            if not isinstance(products, list) or not products:
                raise ValueError(
                    "No product information was extracted from this URL."
                )

            product = products[0]

            if product is None:
                raise ValueError(
                    "The first extracted product is empty."
                )

            # -------------------------------------------------
            # CORE INFORMATION
            # -------------------------------------------------

            title = self._get_text(
                product,
                "title",
                "name",
                "product_name",
                default=item.title,
            )

            external_id = self._get_text(
                product,
                "external_id",
                "sku",
                "product_id",
                "mpn",
                default=item.external_id,
            )

            brand = self._get_text(
                product,
                "brand",
                "brand_name",
                "manufacturer",
                default="",
            )

            category = self._get_text(
                product,
                "category",
                "category_name",
                "product_category",
                default="",
            )

            price = self._get_price(
                self._get_value(
                    product,
                    "price",
                    "regular_price",
                    "sale_price",
                    default=None,
                )
            )

            currency = self._get_text(
                product,
                "currency",
                "price_currency",
                "currency_code",
                default="",
            ).upper()

            stock = self._get_stock(product)

            short_description = self._get_short_description(
                product
            )

            detailed_description = (
                self._get_detailed_description(product)
            )

            specifications = self._get_specifications(product)

            product_details = self._get_product_details(product)

            image_urls = self._get_images(product)

            availability = self._get_text(
                product,
                "availability",
                "stock_status",
                "availability_status",
                default="",
            )

            source_platform = self._get_text(
                product,
                "source_platform",
                "platform",
                default=platform or "unknown",
            )

            raw_data = self._get_raw_data(product)

            # -------------------------------------------------
            # ADDITIONAL EXTRACTED FIELDS
            # -------------------------------------------------

            product_mapping = self._to_mapping(product)

            excluded_fields = {
                "title",
                "name",
                "product_name",
                "price",
                "regular_price",
                "sale_price",
                "currency",
                "price_currency",
                "brand",
                "brand_name",
                "manufacturer",
                "category",
                "category_name",
                "description",
                "detailed_description",
                "short_description",
                "specifications",
                "image_urls",
                "images",
                "raw_data",
                "source_data",
            }

            additional_fields = {}

            for key, value in product_mapping.items():
                if key.startswith("_") or key in excluded_fields:
                    continue

                if value is not None:
                    additional_fields[key] = self._json_safe(value)

            safe_extracted = self._json_safe({
                "title": title,
                "external_id": external_id,
                "brand": brand,
                "category": category,
                "price": price,
                "currency": currency,
                "stock": stock,
                "availability": availability,
                "source_platform": source_platform,
                "short_description": short_description,
                "detailed_description": detailed_description,
                "specifications": specifications,
                "product_details": product_details,
                "image_urls": image_urls,
                "additional_fields": additional_fields,
                "raw_data": raw_data,
            })

            # -------------------------------------------------
            # SAVE TO IMPORT ITEM
            # -------------------------------------------------

            with transaction.atomic():
                item.title = title or item.title

                item.external_id = (
                    external_id or item.external_id
                )

                item.brand_name = brand
                item.source_category = category

                # Supplier price only.
                # Never overwrite selling_price_kes here.
                if price is not None:
                    item.price = price

                if currency:
                    item.currency = currency

                item.short_description = short_description
                item.detailed_description = detailed_description
                item.specifications = specifications
                item.product_details = product_details
                item.image_urls = image_urls

                existing_data = (
                    dict(item.extracted_data)
                    if isinstance(item.extracted_data, dict)
                    else {}
                )

                existing_data.update({
                    "page_extraction": safe_extracted,
                    "raw_page_result": self._json_safe(result),
                    "extracted_at": timezone.now().isoformat(),
                })

                item.extracted_data = existing_data

                cleaned_data = (
                    dict(item.cleaned_data)
                    if isinstance(item.cleaned_data, dict)
                    else {}
                )

                cleaned_data.update({
                    "title": item.title,
                    "brand": item.brand_name,
                    "category": item.source_category,
                    "price": str(price) if price is not None else "",
                    "currency": item.currency,
                    "availability": availability,
                    "source_platform": source_platform,
                    "short_description": item.short_description,
                    "description": item.detailed_description,
                    "specifications": specifications,
                    "product_details": product_details,
                    "image_urls": image_urls,
                    "additional_fields": additional_fields,
                })

                if stock is not None:
                    cleaned_data["stock"] = stock

                item.cleaned_data = self._json_safe(cleaned_data)

                item.status = ImportItem.Status.EXTRACTED
                item.error_message = ""

                item.save()

            return item

        except Exception as exc:
            item.status = ImportItem.Status.FAILED
            item.error_message = str(exc)

            errors = (
                item.validation_errors
                if isinstance(item.validation_errors, list)
                else []
            )

            errors.append({
                "stage": "extraction",
                "message": str(exc),
                "timestamp": timezone.now().isoformat(),
            })

            item.validation_errors = errors

            item.save(
                update_fields=[
                    "status",
                    "error_message",
                    "validation_errors",
                    "updated_at",
                ]
            )

            raise

    # =========================================================
    # PROCESS COMPLETE JOB
    # =========================================================

    def process_job(self, job):
        if not isinstance(job, ImportJob):
            raise TypeError(
                "Expected an ImportJob instance."
            )

        if job.status not in (
            ImportJob.Status.QUEUED,
            ImportJob.Status.PENDING,
        ):
            raise ValueError(
                f"Cannot run a job with status '{job.status}'."
            )

        if job.scope == ImportJob.ImportScope.SINGLE:
            item, _ = ImportItem.objects.get_or_create(
                job=job,
                product_url=job.source_url,
                defaults={
                    "status": ImportItem.Status.DISCOVERED,
                },
            )

            items = [item]

        elif job.scope in (
            ImportJob.ImportScope.CATALOGUE,
            ImportJob.ImportScope.BULK,
        ):
            items = list(
                job.items.filter(
                    status__in=[
                        ImportItem.Status.DISCOVERED,
                        ImportItem.Status.FAILED,
                    ]
                ).order_by("id")
            )

        else:
            raise ValueError(
                f"Unsupported import scope: {job.scope}"
            )

        job.mark_started()

        processed = 0
        failed = 0

        try:
            for item in items:
                try:
                    self.process_item(item)
                except Exception:
                    failed += 1

                processed += 1

            with transaction.atomic():
                job.refresh_from_db()

                job.total_processed += processed
                job.total_failed += failed
                job.total_discovered = job.items.count()

                successful = processed - failed

                if successful and failed:
                    job.status = ImportJob.Status.PARTIAL
                elif successful:
                    job.status = ImportJob.Status.REVIEW
                else:
                    job.status = ImportJob.Status.FAILED

                job.finished_at = timezone.now()

                job.save(
                    update_fields=[
                        "total_processed",
                        "total_failed",
                        "total_discovered",
                        "status",
                        "finished_at",
                        "updated_at",
                    ]
                )

            return {
                "job_id": job.pk,
                "processed": processed,
                "failed": failed,
                "successful": processed - failed,
                "status": job.status,
            }

        finally:
            close = getattr(
                self.page_importer,
                "close",
                None,
            )

            if callable(close):
                close()