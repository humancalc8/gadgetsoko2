
import tempfile

from django.test import TestCase, override_settings

from app.models import Category, Product, ProductImage
from product_importer.services.page_importer import ProductPageImportService
from product_importer.services.image_downloader import ProductImageDownloader


JUMIA_URL = (
    "https://www.jumia.co.ke/"
    "electronics-12-inch-led-ring-light-with-tripod-stand-phone-holder-327804997.html"
)


class JumiaLiveImageDownloadTests(TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)

        settings_override = override_settings(
            MEDIA_ROOT=self.temp_dir.name
        )
        settings_override.enable()
        self.addCleanup(settings_override.disable)

        self.category = Category.objects.create(
            name="Jumia Live Test Category"
        )

    def test_download_real_jumia_product_images(self):
        page_service = ProductPageImportService()

        try:
            result = page_service.extract_url(
                JUMIA_URL,
                platform="jsonld",
            )

            products = result.get("products", [])

            self.assertTrue(
                products,
                "No product was extracted from the Jumia page.",
            )

            extracted = products[0]

            self.assertTrue(extracted.title)
            self.assertTrue(extracted.image_urls)

            product = Product.objects.create(
                name="TEMP TEST - " + extracted.title[:230],
                price=extracted.price,
                category=self.category,
                stock=20,
            )

            downloader = ProductImageDownloader()

            try:
                image_result = downloader.download_images(
                    product,
                    extracted.image_urls[:3],
                )
            finally:
                downloader.close()

            product.refresh_from_db()

            print("\nJUMIA LIVE IMAGE TEST")
            print("Product:", product.name)
            print("Images extracted:", len(extracted.image_urls))
            print("Images saved:", image_result["images_saved"])
            print("Main image:", bool(product.image))
            print("Additional images:", product.images.count())
            print("Errors:", image_result["errors"])

            self.assertGreaterEqual(
                image_result["images_saved"],
                1,
                "No Jumia images could be downloaded.",
            )

            self.assertTrue(product.image)

            for image in product.images.all():
                self.assertTrue(image.image)

        finally:
            page_service.close()
