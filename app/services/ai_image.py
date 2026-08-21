import io
import logging
import os
import re

from dotenv import load_dotenv
from huggingface_hub import InferenceClient
from PIL import Image

load_dotenv()

logger = logging.getLogger(__name__)


# ============================================================
# CONFIGURATION
# ============================================================

DEFAULT_IMAGE_MODEL = "black-forest-labs/FLUX.1-schnell"


# ============================================================
# HELPERS
# ============================================================

def _clean_prompt(prompt):
    if prompt is None:
        return ""

    return str(prompt).strip()


def _safe_filename(value):
    """
    Convert product name into a safe filename.
    """

    value = str(value or "product").strip().lower()

    value = re.sub(
        r"[^a-z0-9]+",
        "-",
        value
    )

    value = value.strip("-")

    if not value:
        value = "product"

    return value[:100]


# ============================================================
# IMAGE GENERATION
# ============================================================

def generate_product_image(
    prompt,
    product_name="product",
    model=None
):
    """
    Generate a product image using Hugging Face
    Inference Providers.

    Returns:
        {
            "filename": "...",
            "content": bytes,
            "content_type": "image/png"
        }
    """

    prompt = _clean_prompt(prompt)

    if not prompt:
        raise ValueError(
            "An image prompt is required."
        )

    hf_token = os.getenv("HF_TOKEN")

    if not hf_token:
        raise ValueError(
            "HF_TOKEN is not configured."
        )

    model = (
        model
        or os.getenv(
            "HF_IMAGE_MODEL",
            DEFAULT_IMAGE_MODEL
        )
    ).strip()

    try:

        logger.info(
            "Generating AI image for product: %s",
            product_name
        )

        logger.info(
            "Image model: %s",
            model
        )

        client = InferenceClient(
            api_key=hf_token,
            provider="auto"
        )

        image = client.text_to_image(
            prompt=prompt,
            model=model
        )

        if image is None:
            raise ValueError(
                "The image provider returned no image."
            )

        if not isinstance(image, Image.Image):
            image = Image.open(
                io.BytesIO(image)
            )

        # ----------------------------------------------------
        # Normalize image
        # ----------------------------------------------------

        image = image.convert("RGB")

        # ----------------------------------------------------
        # Save to memory
        # ----------------------------------------------------

        output = io.BytesIO()

        image.save(
            output,
            format="JPEG",
            quality=95,
            optimize=True
        )

        output.seek(0)

        filename = (
            f"{_safe_filename(product_name)}"
            f"-ai.jpg"
        )

        logger.info(
            "AI image generated successfully: %s",
            filename
        )

        return {
            "filename": filename,
            "content": output.read(),
            "content_type": "image/jpeg"
        }

    except Exception as exc:

        logger.exception(
            "AI image generation failed."
        )

        error_text = str(exc)

        if (
            "401" in error_text
            or "unauthorized" in error_text.lower()
            or "invalid token" in error_text.lower()
        ):
            raise ValueError(
                "Hugging Face authentication failed. "
                "Check HF_TOKEN."
            ) from exc

        if (
            "402" in error_text
            or "credit" in error_text.lower()
            or "payment" in error_text.lower()
        ):
            raise ValueError(
                "The Hugging Face image-generation "
                "service has no remaining free credits."
            ) from exc

        if (
            "model" in error_text.lower()
            and (
                "not found" in error_text.lower()
                or "does not exist" in error_text.lower()
            )
        ):
            raise ValueError(
                f"The image model '{model}' "
                "is unavailable."
            ) from exc

        raise ValueError(
            "AI image generation failed. "
            "Please try again."
        ) from exc