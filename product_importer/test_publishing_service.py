
from decimal import Decimal

from django.test import TestCase

from app.models import Category, Product
from product_importer.models import (
    ImportSource,
    ImportJob,
    ImportItem,
)
from product_importer.services.publishing_service import (
    ProductPublishingService,
    ProductPublishingError,
)


class FakeValidator:

    def __init__(self, category):
        self.category = category

    def validate(self, item):
        return {
            "is_valid": True,
            "errors": [],
            "warnings": [],
            "matched_category": self.category,
            "matched_brand": None,
            "valid_image_urls": [
                "https://example.com/test-image.jpg"
            ],
        }


class FakeImageDownloader:

    def __init__(self, images_saved=1):
        self.images_saved = images_saved

    def download_images(self, product, image_urls):
        return {
            "images_saved": self.images_saved,
            "errors": [],
        }

    def close(self):
        pass


class ProductPublishingServiceTests(TestCase):

    def setUp(self):
        self.category = Category.objects.create(
            name="TEST Import Category"
        )

        self.source = ImportSource.objects.create(
            name="Publishing Test Source",
            base_url="https://example.com",
            platform="custom",
        )

        self.job = ImportJob.objects.create(
            source=self.source,
            source_url="https://example.com/products",
            scope=ImportJob.ImportScope.SINGLE,
            publishing_mode=ImportJob.PublishingMode.DRAFT,
            source_platform="custom",
        )

        self.item = ImportItem.objects.create(
            job=self.job,
            product_url="https://example.com/test-product",
            external_id="TEST-001",
            title="TEST Publishing Product",
            brand_name="",
            source_category="TEST Import Category",
            price=Decimal("1000.00"),
            currency="KES",
            short_description="Test product description.",
            detailed_description="This is an isolated publishing test.",
            specifications={"test": True},
            image_urls=[
                "https://example.com/test-image.jpg"
            ],
            status=ImportItem.Status.APPROVED,
        )

    def make_service(self, images_saved=1):
        return ProductPublishingService(
            validator=FakeValidator(self.category),
            image_downloader=FakeImageDownloader(images_saved),
        )

    def enable_automatic_publishing(self):
        self.job.publishing_mode = (
            ImportJob.PublishingMode.AUTOMATIC
        )
        self.job.save(update_fields=["publishing_mode"])

        self.item.job = self.job

    def test_successful_publish(self):
        self.enable_automatic_publishing()

        service = self.make_service()
        result = service.publish_item(self.item)

        self.assertTrue(result["success"])
        self.assertFalse(result["duplicate"])
        self.assertEqual(Product.objects.count(), 1)

        self.item.refresh_from_db()

        self.assertEqual(
            self.item.status,
            ImportItem.Status.IMPORTED,
        )
        self.assertIsNotNone(self.item.product_id)
        self.assertEqual(self.item.product.stock, 0)

    def test_draft_job_cannot_publish(self):
        service = self.make_service()

        with self.assertRaises(ProductPublishingError):
            service.publish_item(self.item)

        self.assertEqual(Product.objects.count(), 0)

        self.item.refresh_from_db()

        self.assertEqual(
            self.item.status,
            ImportItem.Status.APPROVED,
        )
        self.assertIsNone(self.item.product_id)

    def test_unapproved_item_is_rejected(self):
        self.enable_automatic_publishing()

        self.item.status = ImportItem.Status.DISCOVERED
        self.item.save(update_fields=["status"])

        service = self.make_service()

        with self.assertRaises(ProductPublishingError):
            service.publish_item(self.item)

        self.assertEqual(Product.objects.count(), 0)

    def test_duplicate_product_is_detected(self):
        self.enable_automatic_publishing()

        existing = Product.objects.create(
            name="TEST Publishing Product",
            slug="test-publishing-product",
            price=Decimal("1000.00"),
            category=self.category,
            stock=20,
        )

        service = self.make_service()
        result = service.publish_item(self.item)

        self.assertFalse(result["success"])
        self.assertTrue(result["duplicate"])
        self.assertEqual(result["product_id"], existing.pk)
        self.assertEqual(Product.objects.count(), 1)

        self.item.refresh_from_db()

        self.assertEqual(
            self.item.status,
            ImportItem.Status.DUPLICATE,
        )

    def test_failed_image_download_removes_product(self):
        self.enable_automatic_publishing()

        service = self.make_service(images_saved=0)

        with self.assertRaises(ProductPublishingError):
            service.publish_item(self.item)

        self.assertEqual(Product.objects.count(), 0)

        self.item.refresh_from_db()

        self.assertEqual(
            self.item.status,
            ImportItem.Status.APPROVED,
        )
        self.assertIn(
            "No product images could be downloaded",
            self.item.error_message,
        )
