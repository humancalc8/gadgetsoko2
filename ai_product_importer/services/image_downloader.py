import hashlib
from io import BytesIO
from urllib.parse import urljoin, urlsplit

import requests
from PIL import Image, UnidentifiedImageError
from django.core.files.base import ContentFile

from ai_product_importer.models import AIProductImportImage
from .page_reader import _validate_public_url, USER_AGENT


MAX_IMAGE_BYTES = 8 * 1024 * 1024
MAX_IMAGE_PIXELS = 30_000_000
ALLOWED_FORMATS = {"JPEG", "PNG", "WEBP", "GIF"}


def download_product_image(product_import, image_url, position=0):
    image_record = AIProductImportImage.objects.create(
        product_import=product_import,
        source_url=image_url,
        position=position,
        status="downloading",
    )

    response = None

    try:
        current_url = image_url

        with requests.Session() as session:
            session.trust_env = False

            for redirect_number in range(6):
                _validate_public_url(current_url)

                response = session.get(
                    current_url,
                    headers={
                        "User-Agent": USER_AGENT,
                        "Accept": "image/avif,image/webp,image/png,image/jpeg,*/*;q=0.5",
                    },
                    timeout=(8, 25),
                    allow_redirects=False,
                    stream=True,
                )

                if response.is_redirect or response.is_permanent_redirect:
                    location = response.headers.get("Location")
                    response.close()
                    response = None

                    if not location or redirect_number == 5:
                        raise ValueError("Invalid or excessive image redirects.")

                    current_url = urljoin(current_url, location)
                    continue

                break
            else:
                raise ValueError("Could not reach the image URL.")

            if response.status_code != 200:
                raise ValueError(f"Image server returned HTTP {response.status_code}.")

            content_type = response.headers.get("Content-Type", "").lower()
            if not content_type.startswith("image/"):
                raise ValueError("The supplier URL did not return an image.")

            chunks = []
            total = 0

            for chunk in response.iter_content(65536):
                if not chunk:
                    continue

                total += len(chunk)
                if total > MAX_IMAGE_BYTES:
                    raise ValueError("Image exceeds the 8 MB download limit.")

                chunks.append(chunk)

        image_bytes = b"".join(chunks)

        if not image_bytes:
            raise ValueError("The supplier returned an empty image.")

        try:
            with Image.open(BytesIO(image_bytes)) as image:
                image_format = image.format
                width, height = image.size

                if image_format not in ALLOWED_FORMATS:
                    raise ValueError("Unsupported image format.")

                if width <= 0 or height <= 0 or width * height > MAX_IMAGE_PIXELS:
                    raise ValueError("Image dimensions exceed the allowed limit.")

                image.verify()

        except (UnidentifiedImageError, OSError) as exc:
            raise ValueError("The downloaded file is not a valid image.") from exc

        extension = {
            "JPEG": "jpg",
            "PNG": "png",
            "WEBP": "webp",
            "GIF": "gif",
        }[image_format]

        digest = hashlib.sha256(image_bytes).hexdigest()[:16]
        filename = f"ai-import-{product_import.pk}-{position}-{digest}.{extension}"

        image_record.image.save(
            filename,
            ContentFile(image_bytes),
            save=False,
        )
        image_record.status = "downloaded"
        image_record.save(update_fields=["image", "status"])

        return image_record

    except Exception as exc:
        image_record.status = "failed"
        image_record.error_message = str(exc)
        image_record.save(update_fields=["status", "error_message"])
        return image_record

    finally:
        if response is not None:
            response.close()