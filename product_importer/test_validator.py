
from decimal import Decimal

from django.test import TestCase

from app.models import Brand, Category
from product_importer.models import ImportSource, ImportJob, ImportItem
from product_importer.services.validator import ProductValidator

class ProductValidatorTest(TestCase):

    def setUp(self):
        self.brand = Brand.objects.create(name="Samsung")
        self.category = Category.objects.create(name="Televisions")

        self.source = ImportSource.objects.create(
            name="Test Shopify Store",
            base_url="https://shopify.example.com",
            platform="shopify",
        )

        self.job = ImportJob.objects.create(
            source=self.source,
            source_url="https://shopify.example.com",
            scope=ImportJob.ImportScope.CATALOGUE,
            publishing_mode=ImportJob.PublishingMode.DRAFT,
            status=ImportJob.Status.REVIEW,
        )

        self.item = ImportItem.objects.create(
            job=self.job,
            product_url="https://shopify.example.com/products/samsung-tv",
            external_id="SAMSUNG-101",
            title="Samsung 55 Inch Smart TV",
            brand_name="Samsung",
            source_category="Televisions",
            price=Decimal("85000.00"),
            currency="KES",
            short_description="55-inch 4K Smart TV.",
            detailed_description="Samsung 55-inch 4K UHD Smart Television.",
            specifications={
                "screen_size": "55 inches",
                "resolution": "4K UHD",
            },
            image_urls=[
                "https://example.com/images/samsung-tv-1.jpg",
                "https://example.com/images/samsung-tv-2.jpg",
            ],
        )

    def test_valid_product(self):
        result = ProductValidator().validate(self.item)

        print("\n--- PRODUCT VALIDATION TEST ---")
        print("Valid:", result["is_valid"])
        print("Errors:", result["errors"])
        print("Warnings:", result["warnings"])
        print("Matched brand:", result["matched_brand"])
        print("Matched category:", result["matched_category"])
        print("Valid images:", len(result["valid_image_urls"]))

        self.assertTrue(result["is_valid"])
        self.assertEqual(result["matched_brand"], self.brand)
        self.assertEqual(result["matched_category"], self.category)
        self.assertEqual(len(result["valid_image_urls"]), 2)

        print("Valid product test passed.")

    def test_missing_title_and_invalid_price(self):
        self.item.title = ""
        self.item.price = Decimal("0.00")
        self.item.save()

        result = ProductValidator().validate(self.item)

        self.assertFalse(result["is_valid"])
        self.assertTrue(result["errors"])

        print("Invalid product test passed.")