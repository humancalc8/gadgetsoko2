
import hashlib
import warnings

from io import BytesIO

from django.core.files.base import ContentFile
from django.db import transaction

from PIL import Image

from app.models import Product, ProductImage

from .fetcher import WebsiteFetcher, FetchError


class ImageDownloadError(Exception):
    """Raised when a product image cannot be safely processed."""


class ProductImageDownloader:
    MAX_IMAGES = 10
    MAX_IMAGE_PIXELS = 40_000_000
    MAX_FILE_SIZE = 5 * 1024 * 1024

    SUPPORTED_FORMATS = {
        "JPEG": ".jpg",
        "PNG": ".png",
        "WEBP": ".webp",
        "GIF": ".gif",
    }

    def __init__(self, fetcher=None):
        self.fetcher = fetcher or WebsiteFetcher()

    def validate_image(self, image_data):
        """Verify that downloaded bytes contain a readable image."""

        if not image_data:
            raise ImageDownloadError("Image is empty.")

        if len(image_data) > self.MAX_FILE_SIZE:
            raise ImageDownloadError("Image exceeds the 5 MB limit.")

        try:
            with warnings.catch_warnings():
                warnings.simplefilter(
                    "error",
                    Image.DecompressionBombWarning
                )

                with Image.open(BytesIO(image_data)) as image:

                    image_format = image.format

                    if image_format not in self.SUPPORTED_FORMATS:
                        raise ImageDownloadError(
                            "Unsupported image format."
                        )

                    width, height = image.size

                    if width < 1 or height < 1:
                        raise ImageDownloadError(
                            "Invalid image dimensions."
                        )

                    if width * height > self.MAX_IMAGE_PIXELS:
                        raise ImageDownloadError(
                            "Image dimensions are too large."
                        )

                    image.verify()

            return self.SUPPORTED_FORMATS[image_format]

        except ImageDownloadError:
            raise

        except (
            Image.DecompressionBombError,
            Image.DecompressionBombWarning,
        ):
            raise ImageDownloadError(
                "Image rejected because its dimensions are unsafe."
            )

        except Exception as exc:
            raise ImageDownloadError(
                f"Invalid or corrupted image: {exc}"
            )

    def download_one(self, product, image_url, is_main=False):
        """Download, validate and save one product image."""

        result = self.fetcher.fetch_image(image_url)

        extension = self.validate_image(result.body)

        # Confirm that the file signature, Pillow format and fetcher
        # format agree before saving.
        if extension != result.extension:
            raise ImageDownloadError(
                "Image format verification failed."
            )

        image_hash = hashlib.sha256(result.body).hexdigest()

        filename = (
            f"product_{product.pk}_{image_hash[:20]}{extension}"
        )

        image_file = ContentFile(result.body, name=filename)

        if is_main and not product.image:
            product.image.save(
                filename,
                image_file,
                save=False
            )
            product.save(update_fields=["image"])

            return {
                "url": result.url,
                "status": "main_image_saved",
                "filename": product.image.name,
            }

        additional_image = ProductImage(
            product=product
        )

        additional_image.image.save(
            filename,
            image_file,
            save=True
        )

        return {
            "url": result.url,
            "status": "additional_image_saved",
            "filename": additional_image.image.name,
        }

    def download_images(self, product, image_urls, max_images=None):
        """
        Import a product's images.

        First successfully downloaded image becomes the main image
        if Product.image is empty. Remaining images become ProductImage
        records.
        """

        if not isinstance(product, Product):
            raise TypeError("A valid Product instance is required.")

        if not product.pk:
            raise ImageDownloadError(
                "Save the product before importing its images."
            )

        if not isinstance(image_urls, (list, tuple)):
            raise ImageDownloadError(
                "Image URLs must be provided as a list or tuple."
            )

        limit = min(
            max_images or self.MAX_IMAGES,
            self.MAX_IMAGES
        )

        results = []
        errors = []
        seen_urls = set()
        seen_hashes = set()

        successful_count = 0

        for image_url in image_urls:

            if successful_count >= limit:
                break

            if not isinstance(image_url, str):
                continue

            image_url = image_url.strip()

            if not image_url or image_url in seen_urls:
                continue

            seen_urls.add(image_url)

            try:
                fetched = self.fetcher.fetch_image(image_url)

                image_hash = hashlib.sha256(
                    fetched.body
                ).hexdigest()

                if image_hash in seen_hashes:
                    continue

                extension = self.validate_image(fetched.body)

                if extension != fetched.extension:
                    raise ImageDownloadError(
                        "Image format verification failed."
                    )

                seen_hashes.add(image_hash)

                with transaction.atomic():

                    is_main = (
                        successful_count == 0
                        and not product.image
                    )

                    filename = (
                        f"product_{product.pk}_"
                        f"{image_hash[:20]}{extension}"
                    )

                    image_file = ContentFile(
                        fetched.body,
                        name=filename
                    )

                    if is_main:
                        product.image.save(
                            filename,
                            image_file,
                            save=False
                        )

                        product.save(update_fields=["image"])

                        status = "main_image_saved"
                        saved_filename = product.image.name

                    else:
                        additional_image = ProductImage(
                            product=product
                        )

                        additional_image.image.save(
                            filename,
                            image_file,
                            save=True
                        )

                        status = "additional_image_saved"
                        saved_filename = additional_image.image.name

                results.append({
                    "url": fetched.url,
                    "status": status,
                    "filename": saved_filename,
                })

                successful_count += 1

            except (FetchError, ImageDownloadError) as exc:
                errors.append({
                    "url": image_url,
                    "error": str(exc),
                })

            except Exception as exc:
                errors.append({
                    "url": image_url,
                    "error": f"Unexpected error: {exc}",
                })

        return {
            "product_id": product.pk,
            "images_saved": successful_count,
            "main_image": bool(product.image),
            "additional_images": product.images.count(),
            "results": results,
            "errors": errors,
        }

    def close(self):
        self.fetcher.close()

