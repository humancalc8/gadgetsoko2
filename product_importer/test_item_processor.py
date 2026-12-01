
from types import SimpleNamespace

from django.test import TestCase

from product_importer.models import ImportSource, ImportJob, ImportItem
from product_importer.services.item_processor import ProductItemProcessor


class FakePageImporter:

    def extract_url(self, url, platform=None):
        product = SimpleNamespace(
            title="Samsung 55 Inch Smart TV",
            external_id="SAMSUNG-101",
            sku="SAM-TV55",
            brand="Samsung",
            category="Televisions",
            price="85000.00",
            currency="KES",
            short_description="55-inch 4K Smart TV.",
            description="Samsung 55-inch television with 4K resolution and Smart TV features.",
            specifications={
                "screen_size": "55 inches",
                "resolution": "4K UHD",
                "connectivity": "Wi-Fi",
            },
            image_urls=[
                "https://example.com/images/samsung-tv-front.jpg",
                "https://example.com/images/samsung-tv-back.jpg",
            ],
            availability="In stock",
            source_platform="shopify",
            raw_data={"test": True},
        )

        return {
            "url": url,
            "products_found": 1,
            "products": [product],
        }

    def close(self):
        pass


class ProductItemProcessorTest(TestCase):

    def test_process_catalogue_item(self):

        source = ImportSource.objects.create(
            name="Test Shopify Store",
            base_url="https://shopify.example.com",
            platform="shopify",
        )

        job = ImportJob.objects.create(
            source=source,
            source_url=source.base_url,
            scope=ImportJob.ImportScope.CATALOGUE,
            publishing_mode=ImportJob.PublishingMode.DRAFT,
            source_platform="shopify",
            status=ImportJob.Status.QUEUED,
            max_products=10,
            total_discovered=1,
        )

        item = ImportItem.objects.create(
            job=job,
            product_url=(
                "https://shopify.example.com/products/samsung-55-inch-tv"
            ),
            title="Samsung TV",
            status=ImportItem.Status.DISCOVERED,
            extracted_data={
                "discovery": {
                    "external_id": "101",
                    "sku": "SAM-TV55",
                }
            },
        )

        processor = ProductItemProcessor(
            page_importer=FakePageImporter()
        )

        result = processor.process_job(job)

        job.refresh_from_db()
        item.refresh_from_db()

        print("\n--- PRODUCT ITEM PROCESSOR TEST ---")
        print("Job ID:", job.pk)
        print("Processed:", result["processed"])
        print("Successful:", result["successful"])
        print("Failed:", result["failed"])
        print("Job status:", job.status)
        print("Item status:", item.status)
        print("Product:", item.title)
        print("Brand:", item.brand_name)
        print("Price:", item.price, item.currency)
        print("Short description:", item.short_description)
        print("Specifications:", item.specifications)
        print("Images:", len(item.image_urls))

        self.assertEqual(result["successful"], 1)
        self.assertEqual(result["failed"], 0)

        self.assertEqual(
            item.status,
            ImportItem.Status.EXTRACTED,
        )

        self.assertEqual(item.title, "Samsung 55 Inch Smart TV")
        self.assertEqual(item.brand_name, "Samsung")
        self.assertEqual(str(item.price), "85000.00")
        self.assertEqual(item.currency, "KES")
        self.assertEqual(len(item.image_urls), 2)

        self.assertEqual(
            job.status,
            ImportJob.Status.REVIEW,
        )

        self.assertIsNone(item.product_id)

        print("\nProduct item processor test passed.")
