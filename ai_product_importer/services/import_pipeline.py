import re
import ipaddress
import json
import logging
import socket
from decimal import Decimal, InvalidOperation
from io import BytesIO
from urllib.parse import urljoin, urlsplit

import requests
from PIL import Image, UnidentifiedImageError

from django.core.files.base import ContentFile
from django.db import transaction
from django.utils import timezone

from ai_product_importer.models import AIProductImport, AIProductImportImage
from .page_reader import read_product_page, ProductPageAccessError
from .groq_extractor import extract_product_data


logger = logging.getLogger(__name__)

MAX_IMAGES = 12
MAX_IMAGE_SIZE = 8 * 1024 * 1024
MAX_IMAGE_REDIRECTS = 4

USER_AGENT = (
    "Mozilla/5.0 (compatible; GadgetSokoProductImporter/1.0; "
    "+https://gadgetsoko.co.ke)"
)

IMAGE_HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept": "image/avif,image/webp,image/apng,image/svg+xml,image/*,*/*;q=0.8",
}


class ProductImageDownloadError(Exception):
    """Raised when a product image cannot safely be downloaded."""


def _normalise_url(url, base_url=None):
    if not url:
        return ""

    url = str(url).strip()

    if base_url:
        url = urljoin(base_url, url)

    return url


def _validate_public_url(url):
    """
    Validate an image URL before requesting it.

    Only public HTTP/HTTPS addresses on standard web ports are accepted.
    Redirect destinations are checked independently.
    """
    try:
        parsed = urlsplit(url)

        if parsed.scheme not in ("http", "https"):
            raise ProductImageDownloadError("Unsupported image URL scheme.")

        if not parsed.hostname:
            raise ProductImageDownloadError("Image URL has no hostname.")

        if parsed.username or parsed.password:
            raise ProductImageDownloadError("Credentials in image URLs are not allowed.")

        port = parsed.port
        if port is not None and port not in (80, 443):
            raise ProductImageDownloadError("Image URL uses a restricted port.")

        hostname = parsed.hostname.lower()

        if hostname == "localhost" or hostname.endswith(".localhost"):
            raise ProductImageDownloadError("Local image addresses are not allowed.")

        addresses = socket.getaddrinfo(
            hostname,
            port or (443 if parsed.scheme == "https" else 80),
            type=socket.SOCK_STREAM,
        )

        if not addresses:
            raise ProductImageDownloadError("Could not resolve image hostname.")

        for address in addresses:
            ip = ipaddress.ip_address(address[4][0])

            if (
                ip.is_private
                or ip.is_loopback
                or ip.is_link_local
                or ip.is_multicast
                or ip.is_reserved
                or ip.is_unspecified
            ):
                raise ProductImageDownloadError(
                    "Image URL resolves to a non-public address."
                )

        return url

    except ProductImageDownloadError:
        raise
    except Exception as exc:
        raise ProductImageDownloadError(
            f"Invalid image URL: {exc}"
        ) from exc


def _download_image_bytes(url):
    """
    Download an image with size limits and validated redirects.
    """
    current_url = url

    for redirect_count in range(MAX_IMAGE_REDIRECTS + 1):
        _validate_public_url(current_url)

        try:
            response = requests.get(
                current_url,
                headers=IMAGE_HEADERS,
                timeout=(8, 25),
                stream=True,
                allow_redirects=False,
            )
        except requests.RequestException as exc:
            raise ProductImageDownloadError(
                f"Could not connect to image server: {exc}"
            ) from exc

        if response.status_code in (301, 302, 303, 307, 308):
            location = response.headers.get("Location")
            response.close()

            if not location:
                raise ProductImageDownloadError(
                    "Image server returned a redirect without a destination."
                )

            if redirect_count >= MAX_IMAGE_REDIRECTS:
                raise ProductImageDownloadError(
                    "Image server redirected too many times."
                )

            current_url = urljoin(current_url, location)
            continue

        if response.status_code != 200:
            status = response.status_code
            response.close()
            raise ProductImageDownloadError(
                f"Image server returned HTTP {status}."
            )

        content_type = (
            response.headers.get("Content-Type", "")
            .split(";")[0]
            .strip()
            .lower()
        )

        if not content_type.startswith("image/"):
            response.close()
            raise ProductImageDownloadError(
                f"URL did not return an image ({content_type or 'unknown content type'})."
            )

        content_length = response.headers.get("Content-Length")

        if content_length:
            try:
                if int(content_length) > MAX_IMAGE_SIZE:
                    response.close()
                    raise ProductImageDownloadError(
                        "Image exceeds the 8 MB download limit."
                    )
            except ValueError:
                pass

        image_data = bytearray()

        try:
            for chunk in response.iter_content(chunk_size=64 * 1024):
                if not chunk:
                    continue

                image_data.extend(chunk)

                if len(image_data) > MAX_IMAGE_SIZE:
                    raise ProductImageDownloadError(
                        "Image exceeds the 8 MB download limit."
                    )
        finally:
            response.close()

        if not image_data:
            raise ProductImageDownloadError("Downloaded image is empty.")

        return bytes(image_data), content_type, current_url

    raise ProductImageDownloadError("Unable to download image.")


def _validate_image_file(image_data):
    """
    Verify that the downloaded bytes represent a valid image.
    """
    try:
        with Image.open(BytesIO(image_data)) as image:
            image.verify()

        with Image.open(BytesIO(image_data)) as image:
            image_format = (image.format or "").upper()

            allowed_formats = {
                "JPEG": "jpg",
                "PNG": "png",
                "WEBP": "webp",
                "GIF": "gif",
                "BMP": "bmp",
                "TIFF": "tiff",
            }

            extension = allowed_formats.get(image_format)

            if not extension:
                raise ProductImageDownloadError(
                    f"Unsupported image format: {image_format or 'unknown'}."
                )

            if image.width < 40 or image.height < 40:
                raise ProductImageDownloadError(
                    "Image dimensions are too small."
                )

            if image.width * image.height > 40_000_000:
                raise ProductImageDownloadError(
                    "Image dimensions exceed the permitted limit."
                )

            return extension

    except ProductImageDownloadError:
        raise
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise ProductImageDownloadError(
            "The downloaded file is not a valid image."
        ) from exc


def _clean_text(value, maximum=20000):
    if value is None:
        return ""

    if isinstance(value, (dict, list)):
        value = json.dumps(value, ensure_ascii=False)

    return str(value).strip()[:maximum]


def _clean_mapping(value):
    if isinstance(value, dict):
        return value

    if isinstance(value, str):
        try:
            decoded = json.loads(value)
            if isinstance(decoded, dict):
                return decoded
        except (TypeError, ValueError):
            pass

    return {}


def _clean_decimal(value):
    if value in (None, ""):
        return None

    try:
        result = Decimal(str(value).replace(",", "").strip())

        if not result.is_finite() or result < 0:
            return None

        return result

    except (InvalidOperation, TypeError, ValueError):
        return None


def _get_product_data(extraction):
    """
    Support either a flat extraction dictionary or one containing
    a nested 'product' dictionary.
    """
    if not isinstance(extraction, dict):
        raise ValueError("The AI extractor returned an invalid response.")

    nested = extraction.get("product")

    if isinstance(nested, dict):
        merged = dict(extraction)
        merged.update(nested)
        return merged

    return extraction


def _get_image_urls(extraction, page):
    """
    Select ranked product-gallery images, not arbitrary page assets.

    The page reader prioritises og:image / Product JSON-LD and, when
    available, the supplier's dedicated product-image directory. The AI
    may select from that allow-list but cannot introduce new URLs.
    """
    discovered = (
        page.get("product_image_urls")
        or page.get("image_urls")
        or []
    )

    base_url = page.get("final_url")
    candidates = []
    seen_urls = set()

    for value in discovered:
        url = _normalise_url(value, base_url)
        if not url:
            continue
        key = url.split("#", 1)[0]
        if key in seen_urls:
            continue
        seen_urls.add(key)
        candidates.append(url)

    # Prefer a high-resolution variant when it represents the same gallery
    # image. The page reader normally handles this; keep a defensive pass.
    def variant_key(url):
        parsed = urlsplit(url)
        path = re.sub(
            r"-(?:hi|md|sm|thumb|thumbnail|small|large)(?=\.[a-z0-9]+$)",
            "",
            parsed.path,
            flags=re.IGNORECASE,
        )
        return (parsed.netloc.lower(), path, parsed.query)

    high_res_first = [
        url for url in candidates
        if re.search(r"-hi(?=\.[a-z0-9]+$)", urlsplit(url).path, re.I)
    ]
    ordered = high_res_first + [
        url for url in candidates if url not in high_res_first
    ]

    unique_gallery = []
    seen_variants = set()
    for url in ordered:
        key = variant_key(url)
        if key in seen_variants:
            continue
        seen_variants.add(key)
        unique_gallery.append(url)

    # Keep the AI's choices only as a secondary ordering hint. Every URL must
    # still exist in the page reader's product-image allow-list.
    ai_urls = extraction.get("image_urls") or extraction.get("images") or []
    if isinstance(ai_urls, str):
        ai_urls = [ai_urls]
    if not isinstance(ai_urls, list):
        ai_urls = []

    allowed = {url.split("#", 1)[0]: url for url in unique_gallery}
    ai_order = []
    for item in ai_urls:
        if isinstance(item, dict):
            item = item.get("url") or item.get("src")
        url = _normalise_url(item, base_url)
        key = url.split("#", 1)[0] if url else ""
        if key in allowed and allowed[key] not in ai_order:
            ai_order.append(allowed[key])

    # Retain source gallery order; add any AI-selected valid URL not already
    # present (normally none) without allowing arbitrary external URLs.
    result = list(unique_gallery)
    for url in ai_order:
        if url not in result:
            result.append(url)

    return result[:MAX_IMAGES]


def _download_product_images(record, image_urls):
    """
    Download product images and save them to AIProductImportImage.

    Failed individual images are recorded without discarding successful
    product extraction.
    """
    downloaded = 0

    for position, source_url in enumerate(image_urls):
        image_record = AIProductImportImage.objects.create(
            product_import=record,
            source_url=source_url[:2000],
            position=position,
            is_main=False,
            status="downloading",
        )

        try:
            image_data, content_type, final_url = _download_image_bytes(
                source_url
            )

            extension = _validate_image_file(image_data)

            filename = f"ai-import-{record.pk}-{position + 1}.{extension}"

            image_record.image.save(
                filename,
                ContentFile(image_data),
                save=False,
            )

            image_record.status = "downloaded"
            image_record.alt_text = record.title[:500]
            image_record.error_message = ""
            image_record.save()

            downloaded += 1

        except Exception as exc:
            logger.warning(
                "Image download failed for import %s, URL %s: %s",
                record.pk,
                source_url,
                exc,
            )

            image_record.status = "failed"
            image_record.error_message = str(exc)[:2000]
            image_record.save(update_fields=[
                "status",
                "error_message",
            ])

    # Select the first successfully downloaded image as the main image.
    if downloaded:
        first_image = record.images.filter(
            status="downloaded"
        ).order_by("position", "id").first()

        if first_image:
            record.images.update(is_main=False)
            first_image.is_main = True
            first_image.save(update_fields=["is_main"])

    return downloaded


def process_ai_product_import(import_id):
    """
    Complete AI product import process:

    1. Read the supplier product page.
    2. Extract product information using Groq.
    3. Save extracted fields for admin review.
    4. Download product images.
    5. Mark the record ready for admin review.

    Publishing is deliberately separate and requires admin approval.
    """
    record = AIProductImport.objects.get(pk=import_id)

    if record.status == "published" or record.product_id:
        raise ValueError("This product has already been published.")

    try:
        record.status = "reading"
        record.error_message = ""
        record.completed_at = None
        record.save(update_fields=[
            "status",
            "error_message",
            "completed_at",
            "updated_at",
        ])

        # ---------------------------------------------------------
        # STEP 1: Read the supplier product page
        # ---------------------------------------------------------
        page = read_product_page(record.source_url)

        if not isinstance(page, dict):
            raise ValueError("The page reader returned invalid page data.")

        final_url = page.get("final_url") or record.source_url

        parsed_source = urlsplit(final_url)

        record.source_domain = (parsed_source.hostname or "")[:255]
        record.extracted_text = _clean_text(
            page.get("text"),
            maximum=100000,
        )

        record.status = "extracting"
        record.save(update_fields=[
            "source_domain",
            "extracted_text",
            "status",
            "updated_at",
        ])

        # ---------------------------------------------------------
        # STEP 2: Ask Groq to extract product information
        # ---------------------------------------------------------
        extraction = extract_product_data(page)
        data = _get_product_data(extraction)

        title = _clean_text(
            data.get("title")
            or data.get("name")
            or page.get("title"),
            maximum=255,
        )

        if not title:
            raise ValueError(
                "The AI could not identify a product title from this page."
            )

        supplier_price = _clean_decimal(
            data.get("supplier_price")
            if data.get("supplier_price") not in (None, "")
            else data.get("price")
        )

        supplier_currency = _clean_text(
            data.get("supplier_currency")
            or data.get("currency"),
            maximum=10,
        ).upper()

        specifications = _clean_mapping(
            data.get("specifications")
        )

        product_details = _clean_mapping(
            data.get("product_details")
        )

        identifier_sources = _clean_mapping(
            data.get("identifier_sources")
        )

        confidence_scores = _clean_mapping(
            data.get("confidence_scores")
        )

        extracted_data = dict(data)

        # ---------------------------------------------------------
        # STEP 3: Save extracted product information
        # ---------------------------------------------------------
        with transaction.atomic():
            record = AIProductImport.objects.select_for_update().get(
                pk=import_id
            )

            if record.product_id or record.status == "published":
                raise ValueError("This product has already been published.")

            record.title = title
            record.brand_name = _clean_text(
                data.get("brand_name") or data.get("brand"),
                maximum=255,
            )
            record.model_number = _clean_text(
                data.get("model_number") or data.get("model"),
                maximum=255,
            )
            record.barcode = _clean_text(
                data.get("barcode") or data.get("ean") or data.get("upc"),
                maximum=100,
            )
            record.barcode_type = _clean_text(
                data.get("barcode_type"),
                maximum=50,
            )
            record.mpn = _clean_text(
                data.get("mpn"),
                maximum=255,
            )
            record.sku = _clean_text(
                data.get("sku"),
                maximum=255,
            )

            record.supplier_price = supplier_price
            record.supplier_currency = supplier_currency

            record.short_description = _clean_text(
                data.get("short_description"),
                maximum=3000,
            )
            record.detailed_description = _clean_text(
                data.get("detailed_description")
                or data.get("description"),
                maximum=30000,
            )

            record.specifications = specifications
            record.product_details = product_details

            record.extracted_data = extracted_data
            record.identifier_sources = identifier_sources
            record.confidence_scores = confidence_scores

            record.ai_model = _clean_text(
                extraction.get("model")
                or extraction.get("ai_model")
                or "",
                maximum=255,
            )

            record.status = "downloading"
            record.save()

        # ---------------------------------------------------------
        # STEP 4: Download the discovered product images
        # ---------------------------------------------------------
        image_urls = _get_image_urls(data, page)

        downloaded_count = _download_product_images(
            record,
            image_urls,
        )

        # ---------------------------------------------------------
        # STEP 5: Mark the product ready for admin review
        # ---------------------------------------------------------
        record.refresh_from_db()

        record.status = "review"
        record.completed_at = timezone.now()

        if image_urls and downloaded_count == 0:
            record.error_message = (
                "Product details were extracted, but none of the "
                "discovered images could be downloaded. You can review "
                "the product details and retry or add images separately."
            )
        elif not image_urls:
            record.error_message = (
                "Product details were extracted, but no product images "
                "were discovered on the source page."
            )
        else:
            record.error_message = ""

        record.save(update_fields=[
            "status",
            "completed_at",
            "error_message",
            "updated_at",
        ])

        logger.info(
            "AI product import %s completed. Images downloaded: %s",
            record.pk,
            downloaded_count,
        )

        return record

    except Exception as exc:
        logger.exception(
            "AI product import %s failed.",
            import_id,
        )

        try:
            record.refresh_from_db()
            record.mark_failed(str(exc)[:4000])
        except Exception:
            logger.exception(
                "Could not save failure status for AI import %s.",
                import_id,
            )

        raise
