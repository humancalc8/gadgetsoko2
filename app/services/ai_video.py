import logging
import os
import re
import shutil
import tempfile
from pathlib import Path

from dotenv import load_dotenv
from gradio_client import Client, handle_file

load_dotenv()

logger = logging.getLogger(__name__)


# ============================================================
# CONFIGURATION
# ============================================================

VIDEO_SPACE = os.getenv(
    "HF_VIDEO_SPACE",
    "multimodalart/stable-video-diffusion"
)

VIDEO_API_NAME = "video"


# ============================================================
# HELPERS
# ============================================================

def _clean_prompt(prompt):
    if prompt is None:
        return ""

    return str(prompt).strip()


def _safe_filename(value):
    value = str(
        value or "product"
    ).strip().lower()

    value = re.sub(
        r"[^a-z0-9]+",
        "-",
        value
    )

    value = value.strip("-")

    if not value:
        value = "product"

    return value[:100]

def _find_video_file(result):
    """
    Extract a generated video filepath from Gradio responses.

    The current Stable Video Diffusion Space returns:

        (
            {
                "video": "C:\\...\\000056.mp4",
                "subtitles": None
            },
            some_metadata
        )
    """

    if result is None:
        return None

    # --------------------------------------------------------
    # Direct string / Path
    # --------------------------------------------------------

    if isinstance(result, (str, Path)):
        path = Path(str(result))

        if path.exists() and path.is_file():
            return path

        return None

    # --------------------------------------------------------
    # Dictionary
    # --------------------------------------------------------

    if isinstance(result, dict):

        # Video is the expected key
        video_value = result.get("video")

        if video_value:
            path = Path(str(video_value))

            if path.exists() and path.is_file():
                return path

        # Other possible keys
        for key in (
            "path",
            "url",
            "name"
        ):
            value = result.get(key)

            if value:
                path = Path(str(value))

                if path.exists() and path.is_file():
                    return path

        return None

    # --------------------------------------------------------
    # Tuple / list
    # --------------------------------------------------------

    if isinstance(result, (tuple, list)):

        for item in result:

            path = _find_video_file(item)

            if path is not None:
                return path

        return None

    # --------------------------------------------------------
    # Gradio FileData-style object
    # --------------------------------------------------------

    if hasattr(result, "path"):

        path = Path(
            str(result.path)
        )

        if path.exists() and path.is_file():
            return path

    return None


# ============================================================
# IMAGE → VIDEO
# ============================================================

def generate_product_video(
    image_path,
    prompt=None,
    product_name="product",
    model=None
):
    """
    Generate a product video from an existing product image.

    Uses a public Hugging Face Gradio Space instead of the
    paid Hugging Face Inference Provider text-to-video API.

    Parameters
    ----------
    image_path:
        Path to the product image.

    prompt:
        Optional description. Stable Video Diffusion itself
        is image-to-video and does not use the prompt.

    product_name:
        Product name used for the generated filename.

    model:
        Optional Hugging Face Space override.

    Returns
    -------
    dict
        {
            "filename": "...",
            "content": bytes,
            "content_type": "video/mp4"
        }
    """

    if not image_path:
        raise ValueError(
            "An image is required for image-to-video generation."
        )

    image_path = Path(image_path)

    if not image_path.exists():
        raise ValueError(
            f"Product image was not found: {image_path}"
        )

    if not image_path.is_file():
        raise ValueError(
            f"Product image path is not a file: {image_path}"
        )

    space = (
        model
        or VIDEO_SPACE
    ).strip()

    try:

        logger.info(
            "Generating AI video for product: %s",
            product_name
        )

        logger.info(
            "Image-to-video Space: %s",
            space
        )

        logger.info(
            "Input image: %s",
            image_path
        )

        # ----------------------------------------------------
        # Connect to Hugging Face Space
        # ----------------------------------------------------

        hf_token = os.getenv("HF_TOKEN")

        if hf_token:
            client = Client(
            space,
            token=hf_token
    )
        else:
            client = Client(space)

        logger.info(
            "Connected to Hugging Face Space."
        )

        # ----------------------------------------------------
        # Submit image-to-video request
        # ----------------------------------------------------

        logger.info(
            "Submitting image-to-video request..."
        )

        result = client.predict(
            handle_file(str(image_path)),
            api_name=f"/{VIDEO_API_NAME}"
        )

        logger.info(
            "Video generation request completed."
        )

        # ----------------------------------------------------
        # Locate generated video
        # ----------------------------------------------------

        video_path = _find_video_file(result)

        if video_path is None:

            raise ValueError(
                "The video Space returned a response, "
                "but no generated video file could be found. "
                f"Response: {result!r}"
            )

        logger.info(
            "Generated video found: %s",
            video_path
        )

        # ----------------------------------------------------
        # Read video
        # ----------------------------------------------------

        with open(
            video_path,
            "rb"
        ) as video_file:

            video_bytes = video_file.read()

        if not video_bytes:

            raise ValueError(
                "The generated video file is empty."
            )

        # ----------------------------------------------------
        # Filename
        # ----------------------------------------------------

        filename = (
            f"{_safe_filename(product_name)}"
            f"-ai.mp4"
        )

        logger.info(
            "AI video generated successfully: %s",
            filename
        )

        return {
            "filename": filename,
            "content": video_bytes,
            "content_type": "video/mp4"
        }

    except Exception as exc:

        logger.exception(
            "AI image-to-video generation failed."
        )

        error_text = str(exc)

        if (
            "401" in error_text
            or "unauthorized" in error_text.lower()
            or "invalid token" in error_text.lower()
        ):
            raise ValueError(
                "Hugging Face authentication failed. "
                "Check HF_TOKEN or try the public Space without a token."
            ) from exc

        if (
            "429" in error_text
            or "queue" in error_text.lower()
            or "busy" in error_text.lower()
        ):
            raise ValueError(
                "The free Hugging Face video Space is currently busy. "
                "Please try again in a few minutes."
            ) from exc

        raise ValueError(
            "Free AI image-to-video generation failed. "
            f"Space: {space}. Error: {error_text}"
        ) from exc