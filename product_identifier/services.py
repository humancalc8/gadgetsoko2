import hashlib
import json
import logging
import os
import re
from urllib.parse import urlsplit

import requests
from django.conf import settings
from django.core.cache import cache
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage

from openai import OpenAI

from app.models import Product
from .models import ProductIdentifier, ProductSerialNumber, normalize_identifier

logger = logging.getLogger(__name__)

USER_AGENT = "GadgetSokoProductFinder/2.0 (https://gadgetsoko.co.ke; product lookup)"
HTTP_TIMEOUT = (5, 15)
MAX_IMAGE_BYTES = 8 * 1024 * 1024
MAX_IMAGES = 8


def local_product_search(raw_value):
    """Search saved identifiers and catalogue text before using external services."""
    value = (raw_value or "").strip()
    normalized = normalize_identifier(value)
    if not normalized:
        return []

    products = {}
    identifiers = ProductIdentifier.objects.select_related(
        "product", "product__brand", "product__category"
    ).filter(normalized_value=normalized)[:20]
    for identifier in identifiers:
        products[identifier.product_id] = identifier.product

    serials = ProductSerialNumber.objects.select_related(
        "product", "product__brand", "product__category"
    ).filter(normalized_serial=normalized)[:20]
    for serial in serials:
        products[serial.product_id] = serial.product

    # Search model/barcode text that may already be stored in descriptions/details.
    if len(value) >= 3:
        for field in ("name__icontains", "short_description__icontains",
                      "detailed_description__icontains", "specifications__icontains"):
            try:
                qs = Product.objects.select_related("brand", "category").filter(
                    **{field: value}
                )[:10]
                for product in qs:
                    products.setdefault(product.pk, product)
            except Exception:
                logger.debug("Local catalogue field %s is not searchable.", field)

    result = []
    for product in list(products.values())[:20]:
        exact = ProductIdentifier.objects.filter(
            product=product, normalized_value=normalized
        ).exists() or ProductSerialNumber.objects.filter(
            product=product, normalized_serial=normalized
        ).exists()
        result.append({
            "id": product.pk,
            "name": product.name,
            "brand": product.brand.name if product.brand else "",
            "category": product.category.name if product.category else "",
            "price": str(product.price),
            "stock": product.stock,
            "description": (product.short_description or "")[:500],
            "url": product.get_absolute_url(),
            "exact_match": exact,
            "image": product.image.url if product.image else "",
        })
    result.sort(key=lambda item: not item["exact_match"])
    return result


def _http_get_json(url, params=None):
    response = requests.get(
        url,
        params=params,
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
        timeout=HTTP_TIMEOUT,
    )
    # UPCitemdb uses HTTP 404 / NOT_FOUND for a valid lookup with no record.
    # Treat that as an ordinary no-match, not as a broken external service.
    if response.status_code == 404:
        try:
            return response.json()
        except ValueError:
            return {"code": "NOT_FOUND", "items": []}
    if response.status_code == 429:
        retry_after = response.headers.get("Retry-After", "")
        suffix = f" Retry after {retry_after} seconds." if retry_after else ""
        raise RuntimeError("API rate limit reached." + suffix)
    response.raise_for_status()
    try:
        return response.json()
    except ValueError as exc:
        raise RuntimeError("The product database returned invalid JSON.") from exc


def _normalise_external_record(name, brand="", category="", description="",
                               image="", source="", source_url="", identifiers=None,
                               specs=None, confidence="database record"):
    return {
        "name": str(name or "").strip()[:255],
        "brand": str(brand or "").strip()[:160],
        "category": str(category or "").strip()[:160],
        "description": str(description or "").strip()[:5000],
        "image": str(image or "").strip(),
        "images": [str(image).strip()] if image else [],
        "source": source,
        "source_url": source_url,
        "identifiers": identifiers or {},
        "specifications": specs or {},
        "confidence": confidence,
    }


def _lookup_upcitemdb(code):
    # Free Explorer tier: 100 combined requests/day, including a search cap.
    # This endpoint is used only for numeric GTIN/UPC/EAN-like identifiers.
    if not code.isdigit() or len(code) not in (8, 12, 13, 14):
        return []
    data = _http_get_json(
        "https://api.upcitemdb.com/prod/trial/lookup",
        params={"upc": code},
    )
    if data.get("code") not in (None, "OK"):
        if data.get("code") == "NOT_FOUND":
            return []
        raise RuntimeError(
            f"UPCitemdb returned {data.get('code')}: {data.get('message', 'lookup failed')}"
        )
    results = []
    for item in (data.get("items") or [])[:5]:
        offers = item.get("offers") or []
        offer_url = next((o.get("link") for o in offers if o.get("link")), "")
        results.append(_normalise_external_record(
            item.get("title"),
            brand=item.get("brand"),
            category=item.get("category"),
            description=item.get("description"),
            image=item.get("images", [""])[0] if item.get("images") else "",
            source="UPCitemdb",
            source_url=offer_url,
            identifiers={
                "barcode": item.get("upc") or item.get("ean") or item.get("gtin") or code,
                "model": item.get("model", ""),
                "mpn": item.get("mpn", ""),
            },
            specs={"offers": offers[:3]},
        ))
    return results



def _search_upcitemdb(query):
    """Free-tier keyword search for model numbers, MPNs and product names."""
    query = str(query or "").strip()
    if not query or len(query) < 3:
        return []
    data = _http_get_json(
        "https://api.upcitemdb.com/prod/trial/search",
        params={"s": query[:100], "match_mode": "0"},
    )
    if data.get("code") not in (None, "OK"):
        if data.get("code") == "NOT_FOUND":
            return []
        raise RuntimeError(
            f"UPCitemdb returned {data.get('code')}: {data.get('message', 'search failed')}"
        )
    results = []
    for item in (data.get("items") or [])[:5]:
        offers = item.get("offers") or []
        offer_url = next((o.get("link") for o in offers if o.get("link")), "")
        results.append(_normalise_external_record(
            item.get("title"),
            brand=item.get("brand"),
            category=item.get("category"),
            description=item.get("description"),
            image=item.get("images", [""])[0] if item.get("images") else "",
            source="UPCitemdb keyword search",
            source_url=offer_url,
            identifiers={
                "barcode": item.get("upc") or item.get("ean") or item.get("gtin") or "",
                "model": item.get("model", ""),
                "mpn": item.get("mpn", ""),
            },
            specs={"offers": offers[:3]},
            confidence="keyword database result — verify exact model",
        ))
    return results

def _lookup_open_facts(code, product_type):
    # Open Products Facts, Food Facts, Beauty Facts and Pet Food Facts are
    # separate community-maintained datasets. Barcode coverage varies.
    hosts = {
        "products": "world.openproductsfacts.org",
        "food": "world.openfoodfacts.org",
        "beauty": "world.openbeautyfacts.org",
        "pet": "world.openpetfoodfacts.org",
    }
    host = hosts[product_type]
    data = _http_get_json(
        f"https://{host}/api/v2/product/{code}.json",
        params={"fields": "product_name,brands,categories,quantity,description,image_front_url,image_url,selected_images,product_type,code"},
    )
    if data.get("status") != 1:
        return []
    p = data.get("product") or {}
    image = p.get("image_front_url") or p.get("image_url") or ""
    return [_normalise_external_record(
        p.get("product_name"),
        brand=p.get("brands"),
        category=p.get("categories"),
        description=p.get("generic_name") or p.get("quantity") or p.get("description"),
        image=image,
        source=host,
        source_url=f"https://{host}/product/{code}",
        identifiers={"barcode": code},
        specs={
            "quantity": p.get("quantity", ""),
            "product_type": p.get("product_type", product_type),
        },
        confidence="community product database",
    )] if p.get("product_name") else []


def _extract_urls(text):
    urls = re.findall(r"https?://[^\s<>\])\"']+", text or "")
    cleaned = []
    for url in urls:
        url = url.rstrip(".,;")
        if url not in cleaned:
            cleaned.append(url)
    return cleaned[:8]


def _page_images(page_url):
    """Use the existing safe product-page reader to extract gallery image URLs."""
    try:
        from ai_product_importer.services.page_reader import read_product_page
        page = read_product_page(page_url)
        urls = page.get("product_image_urls") or page.get("image_urls") or []
        return page, urls[:MAX_IMAGES]
    except Exception as exc:
        logger.info("Could not inspect product page %s: %s", page_url, exc)
        return {}, []


def _download_image(image_url):
    """Download a public image to MEDIA_ROOT and return its local media URL."""
    if not image_url or not image_url.startswith("https://"):
        return ""
    parsed = urlsplit(image_url)
    if not parsed.hostname or parsed.username or parsed.password:
        return ""
    try:
        response = requests.get(
            image_url,
            headers={"User-Agent": USER_AGENT},
            timeout=HTTP_TIMEOUT,
            stream=True,
            allow_redirects=False,
        )
        if response.status_code != 200:
            return ""
        content_type = response.headers.get("Content-Type", "").split(";")[0].lower()
        if not content_type.startswith("image/"):
            return ""
        chunks = []
        total = 0
        for chunk in response.iter_content(64 * 1024):
            if not chunk:
                continue
            total += len(chunk)
            if total > MAX_IMAGE_BYTES:
                return ""
            chunks.append(chunk)
        content = b"".join(chunks)
        if not content or not content.startswith((b"\xff\xd8", b"\x89PNG", b"GIF8", b"RIFF")):
            return ""
        ext = {"image/jpeg": ".jpg", "image/png": ".png",
               "image/webp": ".webp", "image/gif": ".gif"}.get(content_type, ".img")
        digest = hashlib.sha256(image_url.encode("utf-8")).hexdigest()[:24]
        path = f"product_finder/discovered/{digest}{ext}"
        if not default_storage.exists(path):
            default_storage.save(path, ContentFile(content))
        return default_storage.url(path)
    except Exception as exc:
        logger.debug("Image download failed for %s: %s", image_url, exc)
        return ""


def _enrich_images(record):
    urls = []
    if record.get("image"):
        urls.append(record["image"])
    if record.get("source_url", "").startswith("https://"):
        _, page_urls = _page_images(record["source_url"])
        urls.extend(page_urls)
    seen, downloaded = set(), []
    for url in urls:
        if not url or url in seen:
            continue
        seen.add(url)
        local = _download_image(url)
        if local:
            downloaded.append(local)
        if len(downloaded) >= MAX_IMAGES:
            break
    record["original_image_urls"] = list(seen)[:MAX_IMAGES]
    record["images"] = downloaded
    record["image"] = downloaded[0] if downloaded else (record.get("image") or "")
    return record


def external_product_search(query):
    """Category-independent lookup. Uses free databases before any AI call."""
    normalized = normalize_identifier(query)
    cache_key = "gadget_soko_universal_lookup:" + hashlib.sha256(
        normalized.encode("utf-8")
    ).hexdigest()
    cached = cache.get(cache_key)
    if cached is not None:
        return cached

    results, errors = [], []
    numeric = re.sub(r"\D", "", query or "")
    if numeric and len(numeric) in (8, 12, 13, 14):
        try:
            results.extend(_lookup_upcitemdb(numeric))
        except Exception as exc:
            errors.append(f"UPCitemdb: {str(exc)[:180]}")

        # UPCitemdb is the broad barcode source. Only fan out to category
        # datasets if it did not find a product, avoiding needless 404s.
        if not results:
            for kind in ("products", "food", "beauty", "pet"):
                try:
                    results.extend(_lookup_open_facts(numeric, kind))
                except Exception as exc:
                    errors.append(f"{kind.title()} Facts: {str(exc)[:150]}")
    else:
        try:
            results.extend(_search_upcitemdb(query))
        except Exception as exc:
            errors.append(f"UPCitemdb keyword search: {str(exc)[:180]}")

    # Enrich records with real downloaded images; don't call Groq for this.
    enriched = []
    for item in results[:8]:
        enriched.append(_enrich_images(item))
    payload = {"results": enriched, "errors": errors}
    cache.set(cache_key, payload, 60 * 60 * 12)
    return payload


def groq_web_identification(query):
    """Optional Groq fallback for model/MPN/serial research, subject to quota."""
    api_key = (
        getattr(settings, "GROQ_PRODUCT_IMPORT_API_KEY", "")
        or os.environ.get("GROQ_PRODUCT_IMPORT_API_KEY")
    )
    if not api_key:
        return {"text": "", "error": "GROQ_PRODUCT_IMPORT_API_KEY is not configured."}

    client = OpenAI(
        api_key=api_key,
        base_url="https://api.groq.com/openai/v1",
        timeout=60,
        max_retries=0,
    )
    try:
        completion = client.chat.completions.create(
            model="openai/gpt-oss-120b",
            messages=[
                {"role": "system", "content": (
                    "You are a product research assistant for a multi-category retailer. "
                    "Identify products from barcodes, model numbers, MPNs, SKUs or QR contents. "
                    "This may be ANY category: food, beverages, electronics, clothing, beauty, "
                    "home, automotive, industrial, books, toys, pet products or other goods. "
                    "Use browser search. Prefer manufacturer pages and reputable retailers. "
                    "Return likely product name, brand, category, identifiers, specifications, "
                    "image/product page URLs and evidence. Never invent facts. Distinguish a "
                    "unique serial number from a product model. State uncertainty clearly."
                )},
                {"role": "user", "content": f"Research this product identifier: {query[:300]}"},
            ],
            tools=[{"type": "browser_search"}],
            tool_choice="required",
            reasoning_effort="low",
            temperature=0.1,
            max_completion_tokens=1100,
        )
        text = completion.choices[0].message.content if completion.choices else ""
        return {"text": text or "", "error": ""}
    except Exception as exc:
        message = str(exc)
        if "429" in message or "rate_limit" in message.lower():
            return {
                "text": "",
                "error": "Groq is temporarily rate-limited. The free product databases and image extraction have still been checked. Try Groq research again after the quota resets.",
            }
        return {"text": "", "error": message[:500]}


def groq_research_candidate(query):
    research = groq_web_identification(query)
    if research.get("error") or not research.get("text"):
        return {"candidate": None, "research": research}
    text = research["text"]
    urls = _extract_urls(text)
    candidate = _normalise_external_record(
        "Research result for " + query[:120],
        description=text[:5000],
        source="Groq web research",
        source_url=urls[0] if urls else "",
        identifiers={"searched_identifier": query},
        confidence="AI research — verify before use",
    )
    for url in urls:
        page, images = _page_images(url)
        if page and (page.get("title") or images):
            candidate["name"] = page.get("title") or candidate["name"]
            candidate["description"] = (page.get("text") or text)[:5000]
            candidate["source_url"] = page.get("final_url") or url
            candidate["original_image_urls"] = images[:MAX_IMAGES]
            downloaded = []
            for image_url in images[:MAX_IMAGES]:
                local = _download_image(image_url)
                if local:
                    downloaded.append(local)
            candidate["images"] = downloaded
            candidate["image"] = downloaded[0] if downloaded else ""
            if downloaded:
                break
    return {"candidate": candidate, "research": research}
