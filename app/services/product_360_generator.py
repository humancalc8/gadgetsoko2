
import base64
import io
import json
import os
import re
import time

from concurrent.futures import ThreadPoolExecutor, as_completed
from html import unescape

import requests

from dotenv import load_dotenv
from PIL import Image, ImageOps

from django.core.files.base import ContentFile
from django.db import transaction
from django.db.models import Max
from django.utils.html import strip_tags
from django.utils.text import slugify

from app.models import Product360Image


# =========================================================
# CONFIGURATION
# =========================================================

MODEL_NAME = "@cf/black-forest-labs/flux-2-klein-4b"

OUTPUT_WIDTH = 1024
OUTPUT_HEIGHT = 1024

REFERENCE_SIZE = 480

GUIDANCE = 4.0

REQUEST_TIMEOUT = 240
MAX_RETRIES = 3
RETRY_DELAY_SECONDS = 3

MAX_WORKERS = 3

GENERATED_VIEWS = (
    (90, "right"),
    (180, "rear"),
    (270, "left"),
)

MAX_SPECS_LENGTH = 3500
MAX_SHORT_DESCRIPTION_LENGTH = 1200
MAX_DESCRIPTION_LENGTH = 2200

OUTPUT_EXTENSION = ".png"


class Product360GenerationError(Exception):
    pass


# =========================================================
# CLOUDFLARE CONFIGURATION
# =========================================================

def _get_cloudflare_config():

    load_dotenv()

    account_id = os.getenv("CLOUDFLARE_ACCOUNT_ID")
    api_token = os.getenv("CLOUDFLARE_API_TOKEN")

    if not account_id:
        raise Product360GenerationError(
            "CLOUDFLARE_ACCOUNT_ID is missing from .env."
        )

    if not api_token:
        raise Product360GenerationError(
            "CLOUDFLARE_API_TOKEN is missing from .env."
        )

    endpoint = (
        "https://api.cloudflare.com/client/v4/accounts/"
        f"{account_id}/ai/run/{MODEL_NAME}"
    )

    headers = {
        "Authorization": f"Bearer {api_token}",
    }

    return endpoint, headers


def _get_worker_count():

    load_dotenv()

    try:
        workers = int(
            os.getenv(
                "CLOUDFLARE_IMAGE_WORKERS",
                MAX_WORKERS,
            )
        )

    except (TypeError, ValueError):
        workers = MAX_WORKERS

    return max(1, min(workers, MAX_WORKERS))


# =========================================================
# PRODUCT INFORMATION
# =========================================================

def _clean_product_field(value, limit):

    if value is None:
        return ""

    try:

        if isinstance(value, (dict, list, tuple)):

            raw = json.dumps(
                value,
                ensure_ascii=False,
                default=str,
            )

        else:
            raw = str(value)

        raw = unescape(strip_tags(raw))

        raw = re.sub(
            r"\s+",
            " ",
            raw,
        ).strip()

        return raw[:limit]

    except Exception:
        return ""


def _get_product_context(product):

    name = _clean_product_field(
        getattr(product, "name", ""),
        300,
    )

    specifications = _clean_product_field(
        getattr(product, "specifications", ""),
        MAX_SPECS_LENGTH,
    )

    short_description = _clean_product_field(
        getattr(product, "short_description", ""),
        MAX_SHORT_DESCRIPTION_LENGTH,
    )

    detailed_description = _clean_product_field(
        getattr(product, "detailed_description", ""),
        MAX_DESCRIPTION_LENGTH,
    )

    sections = [
        f"PRODUCT NAME:\n{name}",
    ]

    if specifications:
        sections.append(
            "TECHNICAL SPECIFICATIONS:\n"
            + specifications
        )

    if short_description:
        sections.append(
            "SHORT DESCRIPTION:\n"
            + short_description
        )

    if detailed_description:
        sections.append(
            "DETAILED DESCRIPTION:\n"
            + detailed_description
        )

    return "\n\n".join(sections)


# =========================================================
# IMAGE UTILITIES
# =========================================================

def _read_image(file_field):

    try:

        file_field.open("rb")

        try:
            image_bytes = file_field.read()
        finally:
            file_field.close()

        if not image_bytes:
            raise Product360GenerationError(
                "The selected image is empty."
            )

        return image_bytes

    except Product360GenerationError:
        raise

    except Exception as exc:
        raise Product360GenerationError(
            f"Could not read image: {exc}"
        ) from exc


def _normalise_label(value):

    return re.sub(
        r"[^a-z0-9]+",
        " ",
        (value or "").lower()
    ).strip()


def _prepare_reference_image(image_bytes):
    """
    Resize reference images to 480 x 480 without cropping.

    FLUX.2 Klein 4B requires reference images smaller
    than 512 x 512 pixels.
    """

    try:

        with Image.open(
            io.BytesIO(image_bytes)
        ) as source:

            image = ImageOps.exif_transpose(
                source
            ).convert("RGBA")

            image.thumbnail(
                (REFERENCE_SIZE, REFERENCE_SIZE),
                Image.Resampling.LANCZOS,
            )

            background = Image.new(
                "RGBA",
                (REFERENCE_SIZE, REFERENCE_SIZE),
                (255, 255, 255, 255),
            )

            x = (
                REFERENCE_SIZE - image.width
            ) // 2

            y = (
                REFERENCE_SIZE - image.height
            ) // 2

            background.alpha_composite(
                image,
                (x, y),
            )

            output = io.BytesIO()

            background.convert("RGB").save(
                output,
                format="PNG",
                optimize=True,
            )

            return output.getvalue()

    except Exception as exc:

        raise Product360GenerationError(
            f"Could not prepare reference photograph: {exc}"
        ) from exc


def _normalise_output_png(image_bytes):
    """Validate the generated image and store it as PNG."""

    try:

        with Image.open(
            io.BytesIO(image_bytes)
        ) as source:

            image = ImageOps.exif_transpose(
                source
            ).convert("RGB")

            output = io.BytesIO()

            image.save(
                output,
                format="PNG",
                optimize=True,
            )

            return output.getvalue()

    except Exception as exc:

        raise Product360GenerationError(
            f"Cloudflare returned invalid image data: {exc}"
        ) from exc


# =========================================================
# OPTIONAL ANGLE-SPECIFIC REFERENCES
# =========================================================

def _get_optional_reference_photos(product):

    references = {
        "rear": None,
        "left": None,
        "right": None,
    }

    label_options = {

        "rear": (
            "rear",
            "rear view",
            "back",
            "back view",
        ),

        "left": (
            "left",
            "left side",
            "left view",
            "left profile",
        ),

        "right": (
            "right",
            "right side",
            "right view",
            "right profile",
        ),
    }

    try:

        additional_images = list(
            product.images.all().order_by("id")
        )

    except Exception:
        additional_images = []

    for view, labels in label_options.items():

        for item in additional_images:

            if not item.image:
                continue

            alt_text = _normalise_label(
                getattr(item, "alt_text", "")
            )

            if any(
                alt_text == label
                or alt_text.startswith(label + " ")
                for label in labels
            ):

                references[view] = item
                break

    return references


# =========================================================
# REALISTIC PRODUCT PHOTOGRAPHY PROMPT
# =========================================================

def _realism_instructions():

    return """
PHOTOGRAPHIC REALISM - VERY IMPORTANT:

The result must look like a genuine photograph taken
in a professional commercial product photography studio.

It must NOT look like:
- A 3D illustration.
- A computer-generated concept render.
- An artistic interpretation.
- A futuristic redesign.
- A plastic-looking AI illustration.
- A heavily retouched advertising image.

REAL CAMERA APPEARANCE:

- Natural-looking product photography.
- Realistic camera perspective.
- Physically believable depth.
- Realistic lens perspective without distortion.
- Natural surface reflections.
- Realistic material texture.
- Accurate edge definition.
- Believable contact shadows.
- Subtle, realistic studio reflections.
- Balanced white lighting.
- Neutral, accurate colour reproduction.

LIGHTING:

Use large, soft professional studio lights.

Light the product evenly from multiple directions.

Preserve details in dark and bright surfaces.

Avoid exaggerated rim lighting, dramatic coloured
lighting, unrealistic glow and excessive reflections.

MATERIAL REALISM:

Metal must look like the actual metal shown
in the reference.

Plastic must retain its real plastic appearance.

Glass must have physically believable reflections.

Rubber must retain its actual texture.

Painted surfaces must retain their original finish.

Do not make matte materials glossy.

Do not make glossy materials artificially matte.

Do not change the material of any component.

IMAGE CLARITY:

- 1024 x 1024 resolution.
- Crisp product edges.
- Clear surface details.
- Clean, sharp focus.
- No blur.
- No artificial haze.
- No pixelation.
- No excessive sharpening.
- No heavy noise reduction.
- No exaggerated HDR effects.

BACKGROUND:

A seamless, clean white studio background.

Keep the background uniform and free of clutter.

Use natural, subtle product shadows.

No people, hands, furniture or unrelated objects.

No captions, labels, watermarks or graphics.
"""


def _preservation_instructions():

    return """
EXACT PRODUCT PRESERVATION:

The supplied product photograph is the visual authority.

Preserve the actual physical product. Do not improve,
stylise, modernise or redesign it.

DIMENSIONS AND PROPORTIONS:

- Preserve the original thickness.
- Preserve the original thinness.
- Preserve the original length.
- Preserve the original width.
- Preserve the original height.
- Preserve its depth.
- Preserve its natural aspect ratio.
- Never stretch or compress the product.

SHAPE:

- Keep straight surfaces straight.
- Keep curved surfaces curved.
- Preserve the original curvature.
- Preserve the silhouette.
- Preserve corners, edges and radii.
- Do not bend, warp, flatten or exaggerate its shape.

COLOUR AND MATERIAL:

- Preserve the original colours.
- Preserve the colour relationships between components.
- Preserve the original surface finish.
- Preserve the actual material appearance.
- Do not introduce new colour combinations.

CONSTRUCTION:

- Preserve the screen and bezel dimensions.
- Preserve the housing.
- Preserve the stand and base.
- Preserve hinges and structural components.
- Preserve the position and proportions of visible controls.
- Do not add accessories.
- Do not remove original components.

PORTS AND CONNECTORS:

- Follow the supplied specifications.
- Preserve the actual type of every documented port.
- Preserve the actual connector proportions.
- Do not duplicate connectors.
- Do not invent unlisted technical features.
- Prefer genuine angle-specific reference photographs.

PRODUCT IDENTITY:

Every view must depict the same physical product.

Do not substitute a similar-looking model.

Physical accuracy takes priority over artistic creativity.
"""


# =========================================================
# VIEW-SPECIFIC PROMPTS
# =========================================================

def _build_view_prompt(
    product_context,
    view,
    has_specific_reference,
):

    instructions = {

        "right": """
REQUESTED VIEW: RIGHT SIDE.

Show the exact same product from its right side.

Preserve its real thickness, length, height, curves,
straight edges, side profile and physical construction.

Show genuine visible controls or side-mounted
connections only.

Do not exaggerate the side depth or make the product
look thinner or thicker.
""",

        "rear": """
REQUESTED VIEW: REAR.

Show the exact same physical product from the rear.

Preserve the original rear housing, dimensions,
thickness, shape, material and construction.

Give a clear photographic view of the actual rear panel.

Use the technical specifications to constrain the
types and quantities of connections.

Do not add connectors that are not documented.

If a genuine rear reference is supplied, follow its
physical connector arrangement.

If the rear geometry is not visible in the reference,
do not invent detailed construction and present it
as verified product information.
""",

        "left": """
REQUESTED VIEW: LEFT SIDE.

Show the exact same product from its left side.

Preserve its real thickness, length, height, curves,
straight edges, side profile and physical construction.

Show genuine visible controls or side-mounted
connections only.

Do not exaggerate the side depth or make the product
look thinner or thicker.
""",
    }

    if view not in instructions:

        raise Product360GenerationError(
            f"Unsupported product view: {view}"
        )

    if has_specific_reference:

        reference_rules = """
REFERENCE PHOTOGRAPHS:

Image 0 is the original product photograph.

Image 1 is a genuine photograph of the requested angle.

Use image 0 to preserve the product identity,
colour and overall design.

Use image 1 to preserve the actual physical geometry
and details of the requested angle.

Do not redesign or change the product to improve
its appearance.
"""

    else:

        reference_rules = """
REFERENCE PHOTOGRAPH:

Only the original product photograph is available.

Use it to preserve product identity, visible dimensions,
proportions, materials, colours and design.

Use the written specifications to guide the view.

Do not invent unseen port arrangements.

Do not exaggerate hidden surfaces or structural details.
"""

    return f"""
Create one realistic commercial product photograph.

PRODUCT INFORMATION:

{product_context}

{reference_rules}

{instructions[view]}

{_preservation_instructions()}

{_realism_instructions()}
"""


# =========================================================
# CLOUDFLARE REQUEST
# =========================================================

def _generate_cloudflare_image(
    endpoint,
    headers,
    prompt,
    reference_images,
    seed,
):

    data = {
        "prompt": prompt,
        "width": str(OUTPUT_WIDTH),
        "height": str(OUTPUT_HEIGHT),
        "guidance": str(GUIDANCE),
        "seed": str(seed),
    }

    files = {}

    for index, image_bytes in enumerate(
        reference_images
    ):

        files[f"input_image_{index}"] = (
            f"reference_{index}.png",
            image_bytes,
            "image/png",
        )

    last_error = None

    for attempt in range(MAX_RETRIES):

        try:

            response = requests.post(
                endpoint,
                headers=headers,
                data=data,
                files=files,
                timeout=REQUEST_TIMEOUT,
            )

            if response.status_code == 429:

                raise Product360GenerationError(
                    "Cloudflare rate limit reached: "
                    f"{response.text[:1500]}"
                )

            if not response.ok:

                error_message = (
                    f"Cloudflare HTTP {response.status_code}: "
                    f"{response.text[:2000]}"
                )

                if response.status_code not in (
                    408,
                    500,
                    502,
                    503,
                    504,
                ):

                    raise Product360GenerationError(
                        error_message
                    )

                last_error = error_message

                if attempt < MAX_RETRIES - 1:

                    retry_after = response.headers.get(
                        "Retry-After"
                    )

                    try:
                        wait = float(retry_after)
                    except (TypeError, ValueError):
                        wait = (
                            RETRY_DELAY_SECONDS
                            * (2 ** attempt)
                        )

                    time.sleep(
                        min(max(wait, 1), 30)
                    )

                    continue

                break

            content_type = response.headers.get(
                "Content-Type",
                "",
            ).lower()

            if "application/json" in content_type:

                payload = response.json()

                if payload.get("success") is False:

                    raise Product360GenerationError(
                        "Cloudflare rejected the request: "
                        f"{payload.get('errors', payload)}"
                    )

                result = payload.get("result") or {}

                encoded_image = (
                    result.get("image")
                    if isinstance(result, dict)
                    else None
                )

                if not encoded_image:
                    encoded_image = payload.get("image")

                if not encoded_image:

                    raise Product360GenerationError(
                        "Cloudflare returned no generated image."
                    )

                if encoded_image.startswith("data:image/"):

                    encoded_image = encoded_image.split(
                        ",",
                        1,
                    )[1]

                image_bytes = base64.b64decode(
                    encoded_image
                )

            else:

                image_bytes = response.content

            return _normalise_output_png(
                image_bytes
            )

        except Product360GenerationError:
            raise

        except requests.RequestException as exc:

            last_error = str(exc)

            if attempt < MAX_RETRIES - 1:

                wait = (
                    RETRY_DELAY_SECONDS
                    * (2 ** attempt)
                )

                time.sleep(wait)

        except Exception as exc:

            last_error = str(exc)
            break

    raise Product360GenerationError(
        f"Cloudflare generation failed: {last_error}"
    )


# =========================================================
# GENERATE ONE VIEW
# =========================================================

def _generate_product_view(
    endpoint,
    headers,
    product,
    view,
    product_context,
    prepared_front,
    prepared_angle_reference,
    seed,
):

    reference_images = [
        prepared_front
    ]

    has_specific_reference = False

    if prepared_angle_reference:

        reference_images.append(
            prepared_angle_reference
        )

        has_specific_reference = True

    prompt = _build_view_prompt(
        product_context=product_context,
        view=view,
        has_specific_reference=has_specific_reference,
    )

    return _generate_cloudflare_image(
        endpoint=endpoint,
        headers=headers,
        prompt=prompt,
        reference_images=reference_images,
        seed=seed,
    )


# =========================================================
# EXISTING IMAGES
# =========================================================

def _get_existing_frames(product):

    frames = Product360Image.objects.filter(
        product=product,
        elevation=0,
        angle__in=(0, 90, 180, 270),
    ).exclude(
        image=""
    ).order_by("id")

    existing = {}

    for frame in frames:

        if frame.angle not in existing:
            existing[frame.angle] = frame

    return existing


# =========================================================
# SAVE FRAME
# =========================================================

def _save_frame(
    product,
    angle,
    image_data,
    ai_generated,
    filename,
):

    frame = Product360Image.objects.filter(
        product=product,
        angle=angle,
        elevation=0,
    ).order_by("id").first()

    if frame is None:

        current_max = (
            Product360Image.objects.filter(
                product=product
            ).aggregate(
                max_position=Max("position")
            )["max_position"]
            or 0
        )

        frame = Product360Image(
            product=product,
            angle=angle,
            elevation=0,
            position=current_max + 1,
        )

    old_name = (
        frame.image.name
        if frame.pk and frame.image
        else None
    )

    new_name = None

    try:

        frame.image.save(
            filename,
            ContentFile(image_data),
            save=False,
        )

        new_name = frame.image.name

        frame.angle = angle
        frame.elevation = 0
        frame.ai_generated = ai_generated

        with transaction.atomic():
            frame.save()

        if old_name and old_name != new_name:
            frame.image.storage.delete(old_name)

        return frame

    except Exception:

        if new_name and new_name != old_name:
            frame.image.storage.delete(new_name)

        raise


# =========================================================
# REORDER FOUR VIEWS
# =========================================================

def _reorder_four_views(product):

    frames = list(
        Product360Image.objects.filter(
            product=product
        ).order_by("id")
    )

    target_frames = [
        frame
        for angle in (0, 90, 180, 270)
        for frame in frames
        if (
            frame.angle == angle
            and frame.elevation == 0
            and frame.image
        )
    ]

    other_frames = [
        frame
        for frame in frames
        if frame not in target_frames
    ]

    ordered_frames = target_frames + other_frames

    current_max = max(
        (frame.position for frame in frames),
        default=0,
    )

    for frame in frames:

        frame.position = (
            current_max + 1000 + frame.pk
        )

        frame.save(
            update_fields=["position"]
        )

    for position, frame in enumerate(
        ordered_frames,
        start=1,
    ):

        frame.position = position

        frame.save(
            update_fields=["position"]
        )


# =========================================================
# MAIN FOUR-VIEW GENERATOR
# =========================================================

def generate_product_360_images(
    product,
    force_regenerate=False,
):
    """
    Four-view product photography.

    0 degrees   = Original front image
    90 degrees  = Right
    180 degrees = Rear
    270 degrees = Left

    The three generated views run concurrently.

    Successful views are saved immediately.
    Existing successful views are skipped.
    """

    endpoint, headers = _get_cloudflare_config()

    if not product.image:

        raise Product360GenerationError(
            "This product has no main product photograph."
        )

    print(
        f"[FOUR VIEWS] Preparing product: {product.name}"
    )

    original_image = _read_image(
        product.image
    )

    product_context = _get_product_context(
        product
    )

    if not product_context:

        raise Product360GenerationError(
            "Product name, specifications and descriptions "
            "could not be read."
        )

    prepared_front = _prepare_reference_image(
        original_image
    )

    optional_references = _get_optional_reference_photos(
        product
    )

    prepared_references = {}

    for view in ("right", "rear", "left"):

        reference_record = optional_references.get(
            view
        )

        if reference_record:

            try:

                prepared_references[view] = (
                    _prepare_reference_image(
                        _read_image(reference_record.image)
                    )
                )

                print(
                    f"[FOUR VIEWS] {view.title()} reference loaded."
                )

            except Exception as exc:

                prepared_references[view] = None

                print(
                    f"[FOUR VIEWS] Using original photograph "
                    f"for {view}: {exc}"
                )

        else:

            prepared_references[view] = None

            print(
                f"[FOUR VIEWS] No additional {view} "
                "reference. An AI estimate will be generated."
            )

    existing_frames = _get_existing_frames(
        product
    )

    generated_count = 0
    skipped_count = 0
    failures = []

    # -----------------------------------------------------
    # FRONT VIEW
    # -----------------------------------------------------

    existing_front = existing_frames.get(0)

    if (
        existing_front
        and not existing_front.ai_generated
        and not force_regenerate
    ):

        skipped_count += 1

    else:

        try:

            extension = (
                os.path.splitext(
                    product.image.name
                )[1].lower()
                or ".jpg"
            )

            _save_frame(
                product=product,
                angle=0,
                image_data=original_image,
                ai_generated=False,
                filename=(
                    f"{slugify(product.name) or 'product'}"
                    f"-front{extension}"
                ),
            )

            generated_count += 1

        except Exception as exc:

            failures.append(
                f"Front view: {exc}"
            )

    # -----------------------------------------------------
    # DETERMINE WHICH VIEWS NEED GENERATION
    # -----------------------------------------------------

    pending_views = []

    for angle, view in GENERATED_VIEWS:

        existing = existing_frames.get(angle)

        if (
            existing
            and existing.image
            and not force_regenerate
        ):

            skipped_count += 1
            continue

        pending_views.append(
            (angle, view)
        )

    # -----------------------------------------------------
    # GENERATE THREE VIEWS CONCURRENTLY
    # -----------------------------------------------------

    if pending_views:

        workers = min(
            _get_worker_count(),
            len(pending_views),
        )

        print(
            f"[FOUR VIEWS] Generating {len(pending_views)} "
            f"views concurrently using {workers} workers."
        )

        with ThreadPoolExecutor(
            max_workers=workers
        ) as executor:

            future_map = {}

            for angle, view in pending_views:

                # Different deterministic seed per angle.
                seed = (
                    (int(product.pk or 1) * 1000)
                    + angle
                )

                future = executor.submit(
                    _generate_product_view,
                    endpoint,
                    headers,
                    product,
                    view,
                    product_context,
                    prepared_front,
                    prepared_references.get(view),
                    seed,
                )

                future_map[future] = (
                    angle,
                    view,
                )

            for future in as_completed(future_map):

                angle, view = future_map[future]

                try:

                    image_data = future.result()

                    _save_frame(
                        product=product,
                        angle=angle,
                        image_data=image_data,
                        ai_generated=True,
                        filename=(
                            f"{slugify(product.name) or 'product'}"
                            f"-{view}{OUTPUT_EXTENSION}"
                        ),
                    )

                    generated_count += 1

                    print(
                        f"[FOUR VIEWS] Saved realistic "
                        f"{view} photograph."
                    )

                except Exception as exc:

                    failures.append(
                        f"{view.title()} ({angle} degrees): {exc}"
                    )

                    print(
                        f"[FOUR VIEWS] {view} failed: {exc}"
                    )

    # -----------------------------------------------------
    # FINAL ORDERING AND REPORT
    # -----------------------------------------------------

    _reorder_four_views(product)

    final_views = list(
        Product360Image.objects.filter(
            product=product,
            angle__in=(0, 90, 180, 270),
            elevation=0,
        )
        .exclude(image="")
        .order_by("position")
    )

    print(
        f"[FOUR VIEWS] {product.name}: "
        f"{len(final_views)}/4 available. "
        f"New: {generated_count}. "
        f"Skipped: {skipped_count}."
    )

    if failures:

        raise Product360GenerationError(
            "Some views failed. Successfully generated "
            "images have been saved. Run again to retry "
            "the missing views.\n"
            + "\n".join(failures)
        )

    if len(final_views) != 4:

        raise Product360GenerationError(
            f"Expected four views but found "
            f"{len(final_views)}."
        )

    return final_views
