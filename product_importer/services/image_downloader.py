
import hashlib
import warnings

from io import BytesIO
from decimal import Decimal, InvalidOperation

from django.core.files.base import ContentFile
from django.db import transaction

from PIL import Image, ImageOps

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

    # =====================================================
    # IMAGE VALIDATION
    # =====================================================

    def validate_image(self, image_data):
        """
        Validate image format, dimensions and decodability.

        Animated images are rejected to avoid excessive frame
        processing. Returns the verified file extension.
        """

        if not image_data:
            raise ImageDownloadError("Image is empty.")

        if len(image_data) > self.MAX_FILE_SIZE:
            raise ImageDownloadError(
                "Image exceeds the 5 MB limit."
            )

        try:
            with warnings.catch_warnings():
                warnings.simplefilter(
                    "error",
                    Image.DecompressionBombWarning,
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

                    # Product images should be static.
                    if getattr(image, "is_animated", False):
                        raise ImageDownloadError(
                            "Animated product images are not supported."
                        )

                    image.verify()

                # Reopen and fully decode after verify().
                with Image.open(BytesIO(image_data)) as image:

                    image.load()

                    if image.format != image_format:
                        raise ImageDownloadError(
                            "Image format changed during validation."
                        )

                    if image.size[0] * image.size[1] > self.MAX_IMAGE_PIXELS:
                        raise ImageDownloadError(
                            "Image dimensions are too large."
                        )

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

    # =====================================================
    # FILE CLEANUP
    # =====================================================

    @staticmethod
    def _delete_storage_file(storage, filename):
        if not storage or not filename:
            return

        try:
            if storage.exists(filename):
                storage.delete(filename)

        except Exception:
            pass

    # =====================================================
    # IMAGE SAVING
    # =====================================================

    def _save_image(
        self,
        product,
        image_data,
        extension,
        image_hash,
        is_main=False,
    ):
        """
        Save an image and clean up storage if its database
        operation fails.
        """

        filename = (
            f"product_{product.pk}_{image_hash[:20]}{extension}"
        )

        image_file = ContentFile(
            image_data,
            name=filename,
        )

        saved_storage = None
        saved_filename = None

        try:
            with transaction.atomic():

                if is_main and not product.image:

                    product.image.save(
                        filename,
                        image_file,
                        save=False,
                    )

                    saved_storage = product.image.storage
                    saved_filename = product.image.name

                    product.save(update_fields=["image"])

                    status = "main_image_saved"

                else:

                    additional_image = ProductImage(
                        product=product,
                    )

                    additional_image.image.save(
                        filename,
                        image_file,
                        save=True,
                    )

                    saved_storage = additional_image.image.storage
                    saved_filename = additional_image.image.name

                    status = "additional_image_saved"

            return {
                "status": status,
                "filename": saved_filename,
            }

        except Exception:
            self._delete_storage_file(
                saved_storage,
                saved_filename,
            )
            raise

        finally:
            image_file.close()

    # =====================================================
    # DOWNLOAD ONE IMAGE
    # =====================================================

    def download_one(self, product, image_url, is_main=False):

        if not isinstance(product, Product) or not product.pk:
            raise ImageDownloadError(
                "A saved Product instance is required."
            )

        try:
            result = self.fetcher.fetch_image(image_url)

            extension = self.validate_image(result.body)

            if extension != result.extension:
                raise ImageDownloadError(
                    "Image format verification failed."
                )

            image_hash = hashlib.sha256(
                result.body
            ).hexdigest()

            saved = self._save_image(
                product=product,
                image_data=result.body,
                extension=extension,
                image_hash=image_hash,
                is_main=is_main,
            )

            return {
                "url": result.url,
                "status": saved["status"],
                "filename": saved["filename"],
            }

        except (FetchError, ImageDownloadError):
            raise

        except Exception as exc:
            raise ImageDownloadError(
                f"Image could not be saved: {exc}"
            ) from exc

    # =====================================================
    # IMAGE LIMIT VALIDATION
    # =====================================================

    def _get_image_limit(self, max_images):

        if max_images is None:
            return self.MAX_IMAGES

        if isinstance(max_images, bool):
            raise ImageDownloadError(
                "Maximum image count must be a whole number."
            )

        try:
            decimal_value = Decimal(str(max_images))

        except (InvalidOperation, TypeError, ValueError):
            raise ImageDownloadError(
                "Maximum image count must be a whole number."
            )

        if (
            not decimal_value.is_finite()
            or decimal_value != decimal_value.to_integral_value()
        ):
            raise ImageDownloadError(
                "Maximum image count must be a whole number."
            )

        limit = int(decimal_value)

        if limit < 1:
            raise ImageDownloadError(
                "Maximum image count must be at least one."
            )

        return min(limit, self.MAX_IMAGES)

    # =====================================================
    # DOWNLOAD MULTIPLE IMAGES
    # =====================================================

    def download_images(self, product, image_urls, max_images=None):
        """
        Import product images.

        First successfully downloaded image becomes the main
        image if Product.image is empty.

        Remaining images become ProductImage records.
        """

        if not isinstance(product, Product):
            raise TypeError(
                "A valid Product instance is required."
            )

        if not product.pk:
            raise ImageDownloadError(
                "Save the product before importing its images."
            )

        if not isinstance(image_urls, (list, tuple)):
            raise ImageDownloadError(
                "Image URLs must be provided as a list or tuple."
            )

        limit = self._get_image_limit(max_images)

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

                extension = self.validate_image(
                    fetched.body
                )

                if extension != fetched.extension:
                    raise ImageDownloadError(
                        "Image format verification failed."
                    )

                saved = self._save_image(
                    product=product,
                    image_data=fetched.body,
                    extension=extension,
                    image_hash=image_hash,
                    is_main=(
                        successful_count == 0
                        and not product.image
                    ),
                )

                seen_hashes.add(image_hash)

                results.append({
                    "url": fetched.url,
                    "status": saved["status"],
                    "filename": saved["filename"],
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

        product.refresh_from_db()

        return {
            "product_id": product.pk,
            "images_saved": successful_count,
            "main_image": bool(product.image),
            "additional_images": product.images.count(),
            "results": results,
            "errors": errors,
        }

    # =====================================================
    # CLEANUP
    # =====================================================

    def close(self):
        self.fetcher.close()
