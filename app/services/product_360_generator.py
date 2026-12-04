
import base64
import json
import os
import uuid
from io import BytesIO
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from dotenv import load_dotenv
from PIL import Image, ImageOps
from django.core.files.base import ContentFile
from django.db import transaction


MODEL_ID = "@cf/black-forest-labs/flux-2-klein-4b"

ANGLES = [
    (90, "right-side view"),
    (180, "rear view"),
    (270, "left-side view"),
    (315, "rear three-quarter view"),
]

OUTPUT_WIDTH = 1024
OUTPUT_HEIGHT = 1024
REFERENCE_SIZE = 480
REQUEST_TIMEOUT = 240


class Product360GenerationError(Exception):
    """Raised when 360-degree product image generation fails."""


def _prepare_reference_image(product):
    """Prepare the original product image for Cloudflare."""

    if not product.image:
        raise Product360GenerationError(
            "This product does not have a main image. "
            "Upload a product image before generating 360 views."
        )

    try:
        product.image.open("rb")
        original_bytes = product.image.read()
        product.image.close()

        image = Image.open(BytesIO(original_bytes))
        image = ImageOps.exif_transpose(image).convert("RGBA")

        image = ImageOps.contain(
            image,
            (REFERENCE_SIZE, REFERENCE_SIZE),
            method=Image.Resampling.LANCZOS,
        )

        background = Image.new(
            "RGBA",
            (REFERENCE_SIZE, REFERENCE_SIZE),
            (255, 255, 255, 255),
        )

        x = (REFERENCE_SIZE - image.width) // 2
        y = (REFERENCE_SIZE - image.height) // 2

        background.alpha_composite(image, (x, y))

        output = BytesIO()
        background.convert("RGB").save(
            output,
            format="JPEG",
            quality=92,
            optimize=True,
        )

        return output.getvalue()

    except Product360GenerationError:
        raise
    except Exception as exc:
        raise Product360GenerationError(
            f"Could not prepare the product image: {exc}"
        ) from exc


def _build_multipart(fields, image_bytes):
    """Build a multipart/form-data request."""

    boundary = f"----GadgetSoko{uuid.uuid4().hex}"

    body = bytearray()

    for field_name, field_value in fields.items():
        body.extend(f"--{boundary}\r\n".encode())
        body.extend(
            f'Content-Disposition: form-data; name="{field_name}"\r\n\r\n'.encode()
        )
        body.extend(str(field_value).encode())
        body.extend(b"\r\n")

    body.extend(f"--{boundary}\r\n".encode())
    body.extend(
        b'Content-Disposition: form-data; name="input_image_0"; '
        b'filename="product-reference.jpg"\r\n'
    )
    body.extend(b"Content-Type: image/jpeg\r\n\r\n")
    body.extend(image_bytes)
    body.extend(b"\r\n")
    body.extend(f"--{boundary}--\r\n".encode())

    return bytes(body), boundary


def _generate_image(account_id, api_token, reference_bytes, prompt):
    """Send one image-generation request to Cloudflare Workers AI."""

    endpoint = (
        "https://api.cloudflare.com/client/v4/accounts/"
        f"{account_id}/ai/run/{MODEL_ID}"
    )

    fields = {
        "prompt": prompt,
        "width": OUTPUT_WIDTH,
        "height": OUTPUT_HEIGHT,
        "guidance": "4.0",
    }

    body, boundary = _build_multipart(fields, reference_bytes)

    request = Request(
        endpoint,
        data=body,
        headers={
            "Authorization": f"Bearer {api_token}",
            "Content-Type": f"multipart/form-data; boundary={boundary}",
            "Accept": "application/json",
        },
        method="POST",
    )

    try:
        with urlopen(request, timeout=REQUEST_TIMEOUT) as response:
            response_bytes = response.read()
            content_type = response.headers.get("Content-Type", "")

    except HTTPError as exc:
        error_body = exc.read().decode("utf-8", errors="replace")
        raise Product360GenerationError(
            f"Cloudflare returned HTTP {exc.code}: {error_body[:1200]}"
        ) from exc

    except URLError as exc:
        raise Product360GenerationError(
            f"Could not connect to Cloudflare: {exc.reason}"
        ) from exc

    except Exception as exc:
        raise Product360GenerationError(
            f"Cloudflare request failed: {exc}"
        ) from exc

    # Cloudflare normally returns JSON containing a base64 image.
    if "json" in content_type.lower() or response_bytes.startswith(b"{"):
        try:
            payload = json.loads(response_bytes.decode("utf-8"))

            if not payload.get("success", True):
                errors = payload.get("errors", [])
                raise Product360GenerationError(
                    f"Cloudflare generation failed: {errors}"
                )

            image_base64 = payload.get("result", {}).get("image")

            if not image_base64:
                raise Product360GenerationError(
                    "Cloudflare returned no generated image."
                )

            if "," in image_base64 and image_base64.startswith("data:"):
                image_base64 = image_base64.split(",", 1)[1]

            generated_bytes = base64.b64decode(image_base64)

        except Product360GenerationError:
            raise
        except Exception as exc:
            raise Product360GenerationError(
                f"Could not decode Cloudflare image response: {exc}"
            ) from exc
    else:
        # Also support a direct binary image response.
        generated_bytes = response_bytes

    # Validate and standardize the generated image.
    try:
        image = Image.open(BytesIO(generated_bytes)).convert("RGB")

        output = BytesIO()
        image.save(output, format="JPEG", quality=94, optimize=True)

        return output.getvalue()

    except Exception as exc:
        raise Product360GenerationError(
            f"Cloudflare returned an invalid image: {exc}"
        ) from exc


def generate_product_360_images(product):
    """
    Generate four alternate product views and save them
    as Product360Image records.
    """

    load_dotenv(override=False)

    account_id = os.getenv("CLOUDFLARE_ACCOUNT_ID")
    api_token = os.getenv("CLOUDFLARE_API_TOKEN")

    if not account_id or not api_token:
        raise Product360GenerationError(
            "Cloudflare credentials are missing. "
            "Check CLOUDFLARE_ACCOUNT_ID and CLOUDFLARE_API_TOKEN in .env."
        )

    try:
        reference_bytes = _prepare_reference_image(product)

        product_name = (
            getattr(product, "name", None)
            or getattr(product, "title", None)
            or str(product)
        )

        generated_images = []

        for angle, angle_description in ANGLES:
            prompt = (
                f"Photorealistic studio photograph of the same wireless earbuds "
                f"shown in the reference image. "
                f"Camera angle: {angle_description}. "
                f"Keep the original product appearance, shape, colors and components. "
                f"Show the complete product clearly on a plain white background. "
                f"Professional online shopping product photography. "
                f"No text, no people, no extra objects."
)

            image_bytes = _generate_image(
                account_id,
                api_token,
                reference_bytes,
                prompt,
            )

            generated_images.append((angle, image_bytes))

        # Save only after all four generations succeed.
        from app.models import Product360Image

        with transaction.atomic():
            Product360Image.objects.filter(product=product).delete()

            for position, (angle, image_bytes) in enumerate(
                generated_images,
                start=1,
            ):
                filename = (
                    f"product-{product.pk}-360-{angle}.jpg"
                )

                Product360Image.objects.create(
                    product=product,
                    angle=angle,
                    position=position,
                    ai_generated=True,
                    image=ContentFile(image_bytes, name=filename),
                )

        return len(generated_images)

    except Product360GenerationError:
        raise

    except Exception as exc:
        raise Product360GenerationError(
            f"360-degree generation failed: {exc}"
        ) from exc
