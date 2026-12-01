
import tempfile
from io import BytesIO

from django.test import TestCase, override_settings

from PIL import Image

from app.models import Category, Product, ProductImage

from product_importer.services.fetcher import ImageFetchResult

from product_importer.services.image_downloader import (
    ProductImageDownloader,
)


class FakeFetcher:
    def __init__(self, images):
        self.images = images

    def fetch_image(self, url):
        return self.images[url]

    def close(self):
        pass


class ProductImageSavingTests(TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)

        settings_override = override_settings(
            MEDIA_ROOT=self.temp_dir.name
        )
        settings_override.enable()
        self.addCleanup(settings_override.disable)

        category = Category.objects.create(
            name="Importer Test Category"
        )

        self.product = Product.objects.create(
            name="Importer Test Product",
            price="1000.00",
            category=category,
        )

    def create_png(self, color):
        buffer = BytesIO()

        Image.new(
            "RGB",
            (100, 100),
            color=color
        ).save(buffer, format="PNG")

        return buffer.getvalue()

    def create_fetcher(self, images):
        results = {}

        for url, image_data in images.items():
            results[url] = ImageFetchResult(
                url=url,
                content_type="image/png",
                extension=".png",
                body=image_data,
            )

        return FakeFetcher(results)

    def test_saves_main_and_additional_images(self):
        first_image = self.create_png("blue")
        second_image = self.create_png("red")

        fetcher = self.create_fetcher({
            "https://example.com/main.png": first_image,
            "https://example.com/second.png": second_image,
        })

        downloader = ProductImageDownloader(fetcher=fetcher)

        result = downloader.download_images(
            self.product,
            [
                "https://example.com/main.png",
                "https://example.com/second.png",
            ],
        )

        self.product.refresh_from_db()

        self.assertEqual(result["images_saved"], 2)
        self.assertTrue(self.product.image)

        self.assertEqual(
            ProductImage.objects.filter(
                product=self.product
            ).count(),
            1,
        )

        self.assertTrue(
            self.product.images.first().image
        )

        print("Main image saved:", self.product.image.name)
        print(
            "Additional images:",
            self.product.images.count()
        )

    def test_skips_duplicate_image_content(self):
        same_image = self.create_png("green")

        fetcher = self.create_fetcher({
            "https://example.com/one.png": same_image,
            "https://example.com/two.png": same_image,
        })

        downloader = ProductImageDownloader(fetcher=fetcher)

        result = downloader.download_images(
            self.product,
            [
                "https://example.com/one.png",
                "https://example.com/two.png",
            ],
        )

        self.product.refresh_from_db()

        self.assertEqual(result["images_saved"], 1)
        self.assertTrue(self.product.image)
        self.assertEqual(
            ProductImage.objects.filter(
                product=self.product
            ).count(),
            0,
        )

        print("Duplicate image correctly skipped.")


