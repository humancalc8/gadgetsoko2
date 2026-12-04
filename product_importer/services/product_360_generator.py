
import base64
import mimetypes
import os

from dotenv import load_dotenv
from django.core.files.base import ContentFile
from django.db import transaction
from django.utils.text import slugify
from google import genai

from app.models import Product360Image

MODEL_NAME = "gemini-nano-banana-2.1"

GENERATED_ANGLES = (45, 90, 135, 180, 225, 270, 315)

class Product360GenerationError(Exception):
    pass

def _generate_angle(client, image_bytes, mime_type, product_name, angle):
    prompt = f"""
    Use the supplied photograph as the visual reference for the product.

    Product: {product_name}

    Create a realistic ecommerce studio photograph showing the SAME
    product from an approximately {angle}-degree rotated camera angle.

    Preserve its identity, shape, proportions, colours, materials,
    branding, ports, buttons and visible design details.

    Do not redesign the product or invent unsupported details.
    Keep the complete product visible and centred.
    Use a clean white studio background.
    No text, watermarks, labels or decorative graphics.

    This is an AI-estimated view, not a verified photograph of hidden sides.
    """

    encoded_image = base64.b64encode(image_bytes).decode("utf-8")

    interaction = client.interactions.create(
    model=MODEL_NAME,
    input=[
        {
            "type": "text",
            "text": prompt,
        },
        {
            "type": "image",
            "data": base64.b64encode(image_bytes).decode("utf-8"),
            "mime_type": mime_type,
        },
    ],
    response_format=[
        {"type": "text"},
        {
            "type": "image",
            "mime_type": "image/png",
            "aspect_ratio": "1:1",
        },
    ],
)

    generated = interaction.output_image

    if not generated or not generated.data:
        raise Product360GenerationError(
            f"No image returned for angle {angle} degrees."
        )

    return base64.b64decode(generated.data)

def generate_product_360_images(product):
    load_dotenv()

    api_key = os.getenv("GEMINI_API_KEY")

    if not api_key:
        raise Product360GenerationError(
            "GEMINI_API_KEY is missing."
        )

    if not product.image:
        raise Product360GenerationError(
            "This product has no main image."
        )

    if product.product_360_images.exists():
        raise Product360GenerationError(
            "360-degree images already exist for this product."
        )

    try:
        product.image.open("rb")
        try:
            image_bytes = product.image.read()
        finally:
            product.image.close()
    except Exception as exc:
        raise Product360GenerationError(
            f"Could not read product image: {exc}"
        ) from exc

    if not image_bytes:
        raise Product360GenerationError("Product image is empty.")

    mime_type = (
        mimetypes.guess_type(product.image.name)[0]
        or "image/jpeg"
    )

    client = genai.Client(api_key=api_key)

    generated_frames = []

    for angle in GENERATED_ANGLES:
        try:
            image_data = _generate_angle(
                client,
                image_bytes,
                mime_type,
                product.name,
                angle,
            )
        except Exception as exc:
            raise Product360GenerationError(
                f"Failed generating {angle}-degree view: {exc}"
            ) from exc

        generated_frames.append((angle, image_data))

    saved_objects = []

    try:
        with transaction.atomic():
            for position, (angle, image_data) in enumerate(
                generated_frames,
                start=1,
            ):
                filename = (
                    f"{slugify(product.name) or 'product'}"
                    f"-{angle}-degrees.png"
                )

                frame = Product360Image(
                    product=product,
                    angle=angle,
                    position=position,
                    ai_generated=True,
                )

                frame.image.save(
                    filename,
                    ContentFile(image_data),
                    save=False,
                )

                frame.save()
                saved_objects.append(frame)

    except Exception as exc:
        for frame in saved_objects:
            if frame.image:
                frame.image.delete(save=False)

        raise Product360GenerationError(
            f"Could not save generated images: {exc}"
        ) from exc

    return saved_objects