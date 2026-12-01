from django.db import transaction
from django.utils import timezone

from product_importer.models import ImportJob, ImportItem
from .catalogue_discovery import (
    CatalogueDiscovery,
    CatalogueDiscoveryError,
)


class CatalogueJobService:

    def __init__(self, discovery=None):
        self.discovery = discovery

    def run(self, job):
        if not isinstance(job, ImportJob):
            raise TypeError("Expected an ImportJob instance.")

        if job.scope != ImportJob.ImportScope.CATALOGUE:
            raise ValueError("This service only handles catalogue jobs.")

        if job.status not in (
            ImportJob.Status.PENDING,
            ImportJob.Status.QUEUED,
        ):
            raise ValueError(
                f"Cannot run a job with status '{job.status}'."
            )

        if job.max_products < 1:
            raise ValueError("Maximum products must be at least 1.")

        discovery = self.discovery or CatalogueDiscovery(
            max_products=job.max_products
        )

        try:
            job.mark_started()

            platform = job.source_platform

            if (
                not platform or
                platform.lower() in ("unknown", "auto-detected")
            ):
                platform = (
                    job.source.platform if job.source else None
                )

            result = discovery.discover(
                website_url=job.source_url,
                platform=platform,
            )

            created_count = 0

            with transaction.atomic():
                for product_data in result["products"]:

                    _, created = ImportItem.objects.get_or_create(
                        job=job,
                        product_url=product_data["product_url"],
                        defaults={
                            "external_id": product_data.get(
                                "external_id", ""
                            ),
                            "title": product_data.get("title", ""),
                            "status": ImportItem.Status.DISCOVERED,
                            "extracted_data": {
                                "discovery": product_data,
                                "source_platform": result["platform"],
                            },
                        },
                    )

                    if created:
                        created_count += 1

                job.source_platform = result["platform"]
                job.total_discovered = job.items.count()

                # Discovery is complete; items await extraction.
                job.status = ImportJob.Status.QUEUED
                job.error_message = ""

                job.save(update_fields=[
                    "source_platform",
                    "total_discovered",
                    "status",
                    "error_message",
                    "updated_at",
                ])

            return {
                "success": True,
                "job_id": job.pk,
                "platform": result["platform"],
                "products_found": result["products_found"],
                "new_items_saved": created_count,
                "total_items_in_job": job.total_discovered,
                "status": job.status,
            }

        except Exception as exc:
            job.status = ImportJob.Status.FAILED
            job.error_message = str(exc)
            job.finished_at = timezone.now()

            job.save(update_fields=[
                "status",
                "error_message",
                "finished_at",
                "updated_at",
            ])

            raise

        finally:
            discovery.close()