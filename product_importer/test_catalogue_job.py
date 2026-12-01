import json

from django.test import TestCase

from product_importer.models import ImportSource, ImportJob, ImportItem
from product_importer.services.catalogue_job import CatalogueJobService
from product_importer.services.catalogue_discovery import CatalogueDiscovery
from product_importer.services.fetcher import FetchResult


class FakeFetcher:

    def fetch(self, url):
        if "products.json" in url:
            if "page=1" in url:
                data = {
                    "products": [
                        {
                            "id": 101,
                            "title": "Samsung 55 Inch Smart TV",
                            "handle": "samsung-55-inch-tv",
                            "variants": [{"sku": "SAM-TV55"}],
                        },
                        {
                            "id": 102,
                            "title": "HP LaserJet Printer",
                            "handle": "hp-laserjet-printer",
                            "variants": [{"sku": "HP-M404DN"}],
                        },
                    ]
                }
            else:
                data = {"products": []}

            return FetchResult(
                url=url,
                status_code=200,
                content_type="application/json",
                body=json.dumps(data),
                is_challenge=False,
            )

        raise Exception("Unexpected URL: " + url)

    def close(self):
        pass


class CatalogueJobIntegrationTest(TestCase):

    def test_shopify_catalogue_job(self):

        source = ImportSource.objects.create(
            name="Test Shopify Store",
            base_url="https://shopify.example.com",
            platform="shopify",
            is_active=True,
        )

        job = ImportJob.objects.create(
            source=source,
            source_url=source.base_url,
            scope=ImportJob.ImportScope.CATALOGUE,
            publishing_mode=ImportJob.PublishingMode.DRAFT,
            source_platform="shopify",
            max_products=10,
        )

        discovery = CatalogueDiscovery(
            fetcher=FakeFetcher(),
            max_products=10,
        )

        service = CatalogueJobService(discovery=discovery)

        result = service.run(job)

        job.refresh_from_db()

        print("\n--- CATALOGUE JOB INTEGRATION TEST ---")
        print("Job ID:", job.pk)
        print("Platform:", job.source_platform)
        print("Products discovered:", job.total_discovered)
        print("Items saved:", result["new_items_saved"])
        print("Job status:", job.status)

        for item in job.items.all():
            print("Product:", item.title)
            print("SKU:", item.extracted_data["discovery"]["sku"])
            print("URL:", item.product_url)

        self.assertEqual(job.total_discovered, 2)
        self.assertEqual(job.items.count(), 2)
        self.assertEqual(job.status, ImportJob.Status.QUEUED)

        self.assertEqual(
            job.items.filter(
                status=ImportItem.Status.DISCOVERED
            ).count(),
            2,
        )

        self.assertEqual(job.total_imported, 0)

        print("\nCatalogue job integration test passed.")


if __name__ == "__main__":
    import unittest

    unittest.main()