
import json
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.utils import timezone

from product_importer.models import ImportJob, ImportItem
from .page_importer import ProductPageImportService


class ProductItemProcessor:

    def __init__(self, page_importer=None):
        self.page_importer = (
            page_importer or ProductPageImportService()
        )

    def _json_safe(self, value):
        return json.loads(json.dumps(value, default=str))

    def _get_price(self, value):
        if value in (None, ""):
            return None

        try:
            return Decimal(str(value).replace(",", "").strip())
        except (InvalidOperation, ValueError):
            return None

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
        item.save(update_fields=[
            "status",
            "error_message",
            "updated_at",
        ])

        try:
            platform = (
                item.job.source.platform
                if item.job.source else item.job.source_platform
            )

            result = self.page_importer.extract_url(
                item.product_url,
                platform=platform,
            )

            products = result.get("products", [])

            if not products:
                raise ValueError(
                    "No product information was extracted from this URL."
                )

            product = products[0]

            price = self._get_price(
                getattr(product, "price", None)
            )

            specifications = (
                getattr(product, "specifications", None) or {}
            )

            if not isinstance(specifications, (dict, list)):
                specifications = {"details": str(specifications)}

            image_urls = (
                getattr(product, "image_urls", None) or []
            )

            if not isinstance(image_urls, list):
                image_urls = []

            extracted = {
                "title": getattr(product, "title", ""),
                "external_id": getattr(product, "external_id", ""),
                "sku": getattr(product, "sku", ""),
                "brand": getattr(product, "brand", ""),
                "category": getattr(product, "category", ""),
                "price": price,
                "currency": getattr(product, "currency", ""),
                "short_description": getattr(
                    product, "short_description", ""
                ),
                "description": getattr(product, "description", ""),
                "specifications": specifications,
                "image_urls": image_urls,
                "availability": getattr(
                    product, "availability", ""
                ),
                "source_platform": getattr(
                    product, "source_platform", ""
                ),
                "raw_data": getattr(product, "raw_data", {}),
            }

            safe_extracted = self._json_safe(extracted)

            with transaction.atomic():
                item.title = extracted["title"] or item.title
                item.external_id = (
                    extracted["external_id"]
                    or extracted["sku"]
                    or item.external_id
                )
                item.brand_name = extracted["brand"]
                item.source_category = extracted["category"]
                item.price = price
                item.currency = extracted["currency"]
                item.short_description = extracted["short_description"]
                item.detailed_description = extracted["description"]
                item.specifications = self._json_safe(specifications)
                item.image_urls = self._json_safe(image_urls)

                item.extracted_data = {
                    "previous_data": item.extracted_data,
                    "page_extraction": safe_extracted,
                }

                item.cleaned_data = {
                    "title": item.title,
                    "brand": item.brand_name,
                    "category": item.source_category,
                    "price": str(price) if price is not None else None,
                    "currency": item.currency,
                    "short_description": item.short_description,
                    "description": item.detailed_description,
                    "specifications": item.specifications,
                    "image_urls": item.image_urls,
                }

                item.status = ImportItem.Status.EXTRACTED
                item.error_message = ""
                item.save()

            return item

        except Exception as exc:
            item.status = ImportItem.Status.FAILED
            item.error_message = str(exc)
            item.validation_errors = item.validation_errors or []

            item.validation_errors.append({
                "stage": "extraction",
                "message": str(exc),
            })

            item.save(update_fields=[
                "status",
                "error_message",
                "validation_errors",
                "updated_at",
            ])

            raise

    def process_job(self, job):
        if not isinstance(job, ImportJob):
            raise TypeError("Expected an ImportJob instance.")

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

        elif job.scope == ImportJob.ImportScope.CATALOGUE:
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

                job.save(update_fields=[
                    "total_processed",
                    "total_failed",
                    "total_discovered",
                    "status",
                    "finished_at",
                    "updated_at",
                ])

            return {
                "job_id": job.pk,
                "processed": processed,
                "failed": failed,
                "successful": processed - failed,
                "status": job.status,
            }

        finally:
            self.page_importer.close()
