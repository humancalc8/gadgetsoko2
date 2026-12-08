
import ipaddress
import json
import re
import socket

from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit, urldefrag

import requests


USER_AGENT = (
    "GadgetSokoAIProductImporter/2.0 "
    "(product catalogue indexing; contact: support@gadgetsoko.co.ke)"
)

MAX_HTML_BYTES = 5 * 1024 * 1024
MAX_TEXT_LENGTH = 200_000
MAX_IMAGE_URLS = 100
MAX_JSONLD_BLOCKS = 30
MAX_EMBEDDED_JSON_BLOCKS = 20
MAX_REDIRECTS = 5
MAX_CHALLENGE_CHECK_BYTES = 30_000

REQUEST_TIMEOUT = (8, 25)

ALLOWED_SCHEMES = {"http", "https"}
ALLOWED_PORTS = {None, 80, 443}

SKIP_TAGS = {
    "style",
    "noscript",
    "svg",
    "iframe",
    "template",
}

IMAGE_ATTRIBUTES = (
    "src",
    "data-src",
    "data-original",
    "data-lazy-src",
    "data-image",
    "data-zoom-image",
    "data-large-image",
    "data-full-image",
    "data-original-src",
    "data-image-src",
    "data-gallery-image",
    "data-thumb",
    "data-zoom",
    "poster",
)

SRCSET_ATTRIBUTES = (
    "srcset",
    "data-srcset",
    "data-lazy-srcset",
)

PRODUCT_ATTRIBUTE_NAMES = {
    "brand",
    "model",
    "model number",
    "sku",
    "mpn",
    "gtin",
    "gtin8",
    "gtin12",
    "gtin13",
    "gtin14",
    "barcode",
    "manufacturer",
    "part number",
    "product code",
    "warranty",
    "weight",
    "dimensions",
    "colour",
    "color",
    "material",
    "capacity",
    "processor",
    "cpu",
    "gpu",
    "memory",
    "ram",
    "storage",
    "display",
    "screen",
    "resolution",
    "operating system",
    "connectivity",
    "ports",
    "battery",
    "power",
    "graphics",
}


class ProductPageAccessError(Exception):
    """Raised when a supplier product page cannot safely be accessed."""


class ProductHTMLParser(HTMLParser):
    """
    Extract product information from accessible HTML.

    Captures:
    - Document title and headings
    - Visible product text
    - Product descriptions
    - Tables and technical specifications
    - Definition lists and product attributes
    - Meta and OpenGraph information
    - JSON-LD structured data
    - Selected embedded JSON data
    - Standard, lazy-loaded and responsive images
    - Images referenced in inline CSS
    - Canonical URL
    """

    def __init__(self):
        super().__init__(convert_charrefs=True)

        self.text_parts = []
        self.image_urls = []
        self.metadata = {}

        self.title_parts = []
        self.heading_parts = []
        self.jsonld_parts = []
        self.embedded_json_parts = []

        self.in_title = False
        self.current_heading = None
        self.current_heading_parts = []

        self.in_jsonld = False
        self.in_embedded_json = False
        self.current_script = []

        # Correctly tracks ignored sections and ordinary scripts.
        self.skip_depth = 0

        # HTML table extraction.
        self.in_table = False
        self.in_row = False
        self.in_cell = False
        self.current_row = []
        self.current_cell_parts = []
        self.table_rows = []

        # Definition list extraction.
        self.in_dt = False
        self.in_dd = False
        self.current_dt_parts = []
        self.current_dd_parts = []

        self.specifications = []

    def _add_image(self, value):
        if value:
            self.image_urls.append(str(value).strip())

    def _extract_srcset(self, value):
        if not value:
            return

        for candidate in value.split(","):
            candidate = candidate.strip()

            if not candidate:
                continue

            image_url = candidate.split()[0].strip()

            if image_url:
                self._add_image(image_url)

    def _extract_css_images(self, value):
        if not value:
            return

        matches = re.findall(
            r"""url\(\s*['"]?(.*?)['"]?\s*\)""",
            value,
            flags=re.IGNORECASE,
        )

        for image_url in matches:
            self._add_image(image_url)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        tag = tag.lower()

        # Handle ignored HTML sections.
        if tag in SKIP_TAGS:
            self.skip_depth += 1
            return

        # Ignore everything inside an ignored section.
        if self.skip_depth:
            return

        # Handle scripts separately so closing script tags always
        # correctly restore parsing.
        if tag == "script":
            script_type = attrs.get("type", "").lower()
            script_id = attrs.get("id", "").lower()

            self.current_script = []

            if "ld+json" in script_type:
                self.in_jsonld = True

            elif (
                "application/json" in script_type
                or "application/ld+json" in script_type
            ):
                self.in_embedded_json = True

            elif (
                script_id
                and any(
                    word in script_id
                    for word in ("product", "state", "initial-data")
                )
            ):
                self.in_embedded_json = True

            else:
                self.skip_depth += 1

            return

        # Document title.
        if tag == "title":
            self.in_title = True

        # Product headings.
        if tag in {"h1", "h2", "h3", "h4", "h5", "h6"}:
            self.current_heading = tag
            self.current_heading_parts = []

        # Metadata.
        if tag == "meta":
            key = (
                attrs.get("property")
                or attrs.get("name")
                or attrs.get("itemprop")
                or ""
            ).strip().lower()

            value = attrs.get("content", "").strip()

            if key and value:
                self.metadata[key] = value

                if key in {
                    "og:image",
                    "og:image:url",
                    "twitter:image",
                    "twitter:image:src",
                    "image",
                }:
                    self._add_image(value)

            return

        # Canonical URL and image_src.
        if tag == "link":
            rel = attrs.get("rel", "").lower()
            href = attrs.get("href")

            if href and "canonical" in rel:
                self.metadata["canonical_url"] = href.strip()

            if href and "image_src" in rel:
                self._add_image(href)

        # Image sources, including lazy-loaded gallery images.
        for attribute in IMAGE_ATTRIBUTES:
            self._add_image(attrs.get(attribute))

        for attribute in SRCSET_ATTRIBUTES:
            self._extract_srcset(attrs.get(attribute))

        # CSS background images.
        self._extract_css_images(attrs.get("style", ""))

        # Schema.org image attributes.
        itemprop = attrs.get("itemprop", "").lower()

        if itemprop in {"image", "thumbnailurl"}:
            for attribute in ("content", "href", "src"):
                if attrs.get(attribute):
                    self._add_image(attrs[attribute])

        # Schema.org product attributes.
        if itemprop:
            value = (
                attrs.get("content")
                or attrs.get("value")
                or attrs.get("data-value")
            )

            if value:
                self.metadata[f"itemprop:{itemprop}"] = value.strip()

        # Useful image URLs from data attributes.
        for key, value in attrs.items():
            if not key.startswith("data-") or not value:
                continue

            lowered = key.lower()

            if any(
                word in lowered
                for word in ("image", "thumbnail", "gallery", "picture")
            ):
                if value.strip().startswith(
                    ("http://", "https://", "/", "./", "../")
                ):
                    self._add_image(value)

        # HTML tables: useful for technical specifications.
        if tag == "table":
            self.in_table = True

        elif tag == "tr" and self.in_table:
            self.in_row = True
            self.current_row = []

        elif tag in {"td", "th"} and self.in_table:
            self.in_cell = True
            self.current_cell_parts = []

        # Definition lists: useful for specifications.
        elif tag == "dt":
            self.in_dt = True
            self.current_dt_parts = []

        elif tag == "dd":
            self.in_dd = True
            self.current_dd_parts = []

        # Capture text from product page content.
        if tag in {
            "h1", "h2", "h3", "h4", "h5", "h6",
            "p", "li", "td", "th", "div", "span",
            "section", "article", "main", "tr",
            "ul", "ol", "dl", "dt", "dd",
            "br", "strong", "b", "label",
        }:
            self.text_parts.append(" ")

    def handle_endtag(self, tag):
        tag = tag.lower()

        # Close JSON-LD or embedded JSON scripts first.
        if tag == "script":
            content = "".join(self.current_script).strip()

            if self.in_jsonld and content:
                self.jsonld_parts.append(content)

            elif self.in_embedded_json and content:
                self.embedded_json_parts.append(content)

            self.current_script = []
            self.in_jsonld = False
            self.in_embedded_json = False

            if self.skip_depth:
                self.skip_depth -= 1

            return

        # Correctly close ignored sections.
        if tag in SKIP_TAGS:
            if self.skip_depth:
                self.skip_depth -= 1
            return

        if self.skip_depth:
            return

        if tag == "title":
            self.in_title = False

        if tag in {"h1", "h2", "h3", "h4", "h5", "h6"}:
            heading = " ".join(self.current_heading_parts).strip()

            if heading:
                self.heading_parts.append(heading)

            self.current_heading = None
            self.current_heading_parts = []

        # Finish table cells.
        if tag in {"td", "th"} and self.in_cell:
            value = " ".join(self.current_cell_parts).strip()

            if value:
                self.current_row.append(value)

            self.in_cell = False
            self.current_cell_parts = []

        # Finish table rows.
        elif tag == "tr" and self.in_row:
            if len(self.current_row) >= 2:
                label = self.current_row[0]
                value = " | ".join(self.current_row[1:])

                self.specifications.append(
                    f"{label}: {value}"
                )

            elif self.current_row:
                self.table_rows.append(
                    " | ".join(self.current_row)
                )

            self.in_row = False
            self.current_row = []

        elif tag == "table":
            self.in_table = False

        # Finish definition lists.
        if tag == "dt":
            self.in_dt = False

        elif tag == "dd":
            label = " ".join(self.current_dt_parts).strip()
            value = " ".join(self.current_dd_parts).strip()

            if label and value:
                self.specifications.append(
                    f"{label}: {value}"
                )

            self.in_dd = False
            self.current_dd_parts = []

    def handle_data(self, data):
        if self.skip_depth:
            return

        if self.in_jsonld or self.in_embedded_json:
            self.current_script.append(data)
            return

        value = data.strip()

        if not value:
            return

        if self.in_title:
            self.title_parts.append(value)

        if self.current_heading is not None:
            self.current_heading_parts.append(value)

        if self.in_cell:
            self.current_cell_parts.append(value)

        if self.in_dt:
            self.current_dt_parts.append(value)

        if self.in_dd:
            self.current_dd_parts.append(value)

        self.text_parts.append(value)

    def handle_entityref(self, name):
        return


def _validate_public_url(url):
    """
    Validate HTTP/HTTPS destinations and reject restricted networks.
    """

    try:
        parsed = urlsplit(url)
        scheme = parsed.scheme.lower()

        if scheme not in ALLOWED_SCHEMES:
            raise ProductPageAccessError(
                "Only HTTP and HTTPS product URLs are supported."
            )

        if not parsed.hostname:
            raise ProductPageAccessError(
                "The supplied URL has no valid hostname."
            )

        if parsed.username or parsed.password:
            raise ProductPageAccessError(
                "URLs containing login credentials are not accepted."
            )

        try:
            port = parsed.port
        except ValueError as exc:
            raise ProductPageAccessError(
                "The supplied URL contains an invalid port."
            ) from exc

        if port not in ALLOWED_PORTS:
            raise ProductPageAccessError(
                "This destination port is not permitted."
            )

        hostname = parsed.hostname.rstrip(".").lower()

        if (
            hostname == "localhost"
            or hostname.endswith(".localhost")
            or hostname.endswith(".local")
        ):
            raise ProductPageAccessError(
                "Local network hostnames are not permitted."
            )

        try:
            literal_ip = ipaddress.ip_address(hostname)

            if not literal_ip.is_global:
                raise ProductPageAccessError(
                    "Private or restricted IP addresses are not permitted."
                )

            return url

        except ValueError:
            pass

        addresses = socket.getaddrinfo(
            hostname,
            port or (443 if scheme == "https" else 80),
            type=socket.SOCK_STREAM,
        )

        if not addresses:
            raise ProductPageAccessError(
                "The supplier hostname could not be resolved."
            )

        for address in addresses:
            resolved_ip = ipaddress.ip_address(address[4][0])

            if not resolved_ip.is_global:
                raise ProductPageAccessError(
                    "The supplier URL resolves to a restricted network address."
                )

        return url

    except ProductPageAccessError:
        raise

    except socket.gaierror as exc:
        raise ProductPageAccessError(
            "The supplier hostname could not be resolved."
        ) from exc

    except Exception as exc:
        raise ProductPageAccessError(
            f"Invalid supplier URL: {exc}"
        ) from exc


def _is_access_challenge(response, body=""):
    cf_mitigated = response.headers.get(
        "cf-mitigated", ""
    ).lower()

    if cf_mitigated == "challenge":
        return True

    server = response.headers.get(
        "Server", ""
    ).lower()

    if (
        "cloudflare" in server
        and response.status_code in {403, 429, 503}
    ):
        return True

    body_lower = body[:MAX_CHALLENGE_CHECK_BYTES].lower()

    markers = (
        "cf-challenge",
        "challenge-platform",
        "just a moment...",
        "checking your browser",
        "verify you are human",
        "attention required! | cloudflare",
        "enable javascript and cookies to continue",
    )

    return any(marker in body_lower for marker in markers)


def _normalise_image_url(raw_url, base_url):
    if not raw_url:
        return None

    raw_url = str(raw_url).strip()

    if not raw_url:
        return None

    if raw_url.startswith(
        ("data:", "blob:", "javascript:", "mailto:")
    ):
        return None

    try:
        absolute_url = urljoin(base_url, raw_url)
        absolute_url, _ = urldefrag(absolute_url)

        parsed = urlsplit(absolute_url)

        if parsed.scheme.lower() not in ALLOWED_SCHEMES:
            return None

        if not parsed.hostname:
            return None

        if parsed.username or parsed.password:
            return None

        try:
            port = parsed.port
        except ValueError:
            return None

        if port not in ALLOWED_PORTS:
            return None

        return absolute_url

    except (ValueError, TypeError):
        return None


def _walk_json_images(value, discovered):
    if isinstance(value, dict):
        for key, child in value.items():
            if key.lower() in {
                "image",
                "images",
                "thumbnailurl",
                "contenturl",
            }:
                _walk_json_images(child, discovered)
            elif isinstance(child, (dict, list)):
                _walk_json_images(child, discovered)

    elif isinstance(value, list):
        for item in value:
            _walk_json_images(item, discovered)

    elif isinstance(value, str):
        discovered.append(value)


def _extract_jsonld_images(json_blocks):
    discovered = []

    for block in json_blocks:
        try:
            data = json.loads(block)
        except (ValueError, TypeError):
            continue

        _walk_json_images(data, discovered)

    return discovered


def _read_response_body(response):
    content_length = response.headers.get("Content-Length")

    if content_length:
        try:
            declared_length = int(content_length)

            if declared_length < 0:
                raise ProductPageAccessError(
                    "The supplier returned an invalid content length."
                )

            if declared_length > MAX_HTML_BYTES:
                raise ProductPageAccessError(
                    "The supplier page exceeds the 5 MB import limit."
                )

        except ValueError:
            pass

    chunks = []
    total_bytes = 0

    for chunk in response.iter_content(chunk_size=65536):
        if not chunk:
            continue

        total_bytes += len(chunk)

        if total_bytes > MAX_HTML_BYTES:
            raise ProductPageAccessError(
                "The supplier page is larger than the 5 MB import limit."
            )

        chunks.append(chunk)

    return b"".join(chunks), total_bytes


def _normalise_text(parts):
    return " ".join(
        " ".join(str(part) for part in parts).split()
    )


def _extract_product_metadata(parser):
    """
    Create a richer metadata dictionary without discarding original keys.
    """

    metadata = dict(parser.metadata)

    if parser.heading_parts:
        metadata["page_headings"] = parser.heading_parts

    if parser.specifications:
        metadata["html_table_specifications"] = parser.specifications

    if parser.table_rows:
        metadata["html_table_rows"] = parser.table_rows

    if parser.embedded_json_parts:
        metadata["embedded_json"] = parser.embedded_json_parts[
            :MAX_EMBEDDED_JSON_BLOCKS
        ]

    return metadata


def read_product_page(source_url):
    """
    Fetch and analyse an accessible supplier product page.

    Returns a dictionary containing:
        source_url
        final_url
        title
        headings
        text
        specifications
        metadata
        jsonld
        embedded_json
        image_urls
        html_length

    The function does not execute JavaScript or bypass access controls.
    """

    source_url = (source_url or "").strip()

    if not source_url:
        raise ProductPageAccessError(
            "A supplier product URL is required."
        )

    _validate_public_url(source_url)

    current_url = source_url
    final_url = source_url

    headers = {
        "User-Agent": USER_AGENT,
        "Accept": (
            "text/html,application/xhtml+xml,"
            "application/xml;q=0.9,*/*;q=0.8"
        ),
        "Accept-Language": "en-US,en;q=0.9",
        "Cache-Control": "no-cache",
    }

    html_bytes = b""
    total_bytes = 0

    try:
        with requests.Session() as session:
            session.trust_env = False

            response = None

            try:
                for redirect_number in range(MAX_REDIRECTS + 1):
                    _validate_public_url(current_url)

                    response = session.get(
                        current_url,
                        headers=headers,
                        timeout=REQUEST_TIMEOUT,
                        allow_redirects=False,
                        stream=True,
                    )

                    status = response.status_code

                    if 300 <= status < 400:
                        location = response.headers.get("Location")

                        response.close()
                        response = None

                        if not location:
                            raise ProductPageAccessError(
                                "The supplier returned an invalid redirect."
                            )

                        if redirect_number >= MAX_REDIRECTS:
                            raise ProductPageAccessError(
                                "The supplier page redirected too many times."
                            )

                        current_url = urljoin(current_url, location)
                        continue

                    break

                if response is None:
                    raise ProductPageAccessError(
                        "Unable to retrieve the supplier page."
                    )

                status = response.status_code

                content_type = response.headers.get(
                    "Content-Type", ""
                ).lower()

                if (
                    "text/html" not in content_type
                    and "application/xhtml+xml" not in content_type
                ):
                    raise ProductPageAccessError(
                        "The supplied URL did not return an HTML product page. "
                        f"Received content type: {content_type or 'unknown'}."
                    )

                html_bytes, total_bytes = _read_response_body(response)

                encoding = response.encoding or "utf-8"

                html = html_bytes.decode(
                    encoding,
                    errors="replace",
                )

                if _is_access_challenge(response, html):
                    raise ProductPageAccessError(
                        f"The supplier blocked automated access (HTTP {status}). "
                        "Use an authorised supplier API/feed or provide the "
                        "product page content manually."
                    )

                if status in {401, 403, 429, 503}:
                    raise ProductPageAccessError(
                        f"The supplier denied access (HTTP {status}). "
                        "Use an authorised supplier API/feed or provide "
                        "the product page content manually."
                    )

                if status >= 400:
                    raise ProductPageAccessError(
                        f"The supplier returned HTTP {status}."
                    )

                final_url = response.url or current_url

            finally:
                if response is not None:
                    response.close()

    except ProductPageAccessError:
        raise

    except requests.Timeout as exc:
        raise ProductPageAccessError(
            "The supplier page took too long to respond."
        ) from exc

    except requests.RequestException as exc:
        raise ProductPageAccessError(
            f"Could not retrieve the supplier page: {exc}"
        ) from exc

    except UnicodeError as exc:
        raise ProductPageAccessError(
            "The supplier page could not be decoded."
        ) from exc

    parser = ProductHTMLParser()

    try:
        parser.feed(html)
        parser.close()

    except Exception as exc:
        raise ProductPageAccessError(
            f"Could not parse the supplier's HTML page: {exc}"
        ) from exc

    title = _normalise_text(parser.title_parts)

    text = _normalise_text(parser.text_parts)
    text = text[:MAX_TEXT_LENGTH]

    headings = [
        heading.strip()
        for heading in parser.heading_parts
        if heading.strip()
    ]

    specifications = [
        item.strip()
        for item in parser.specifications
        if item.strip()
    ]

    # Include table specifications in the main extracted text so
    # the AI can interpret them even if it does not inspect metadata.
    if specifications:
        specification_text = " TECHNICAL SPECIFICATIONS: "
        specification_text += " ; ".join(specifications)
        text = (text + specification_text)[:MAX_TEXT_LENGTH]

    # Include headings in the text supplied to the AI.
    if headings:
        heading_text = " PAGE HEADINGS: " + " ; ".join(headings)
        text = (heading_text + " " + text)[:MAX_TEXT_LENGTH]

    raw_image_urls = list(parser.image_urls)

    raw_image_urls.extend(
        _extract_jsonld_images(
            parser.jsonld_parts[:MAX_JSONLD_BLOCKS]
        )
    )

    # Inspect selected embedded JSON blocks for product image URLs.
    raw_image_urls.extend(
        _extract_jsonld_images(
            parser.embedded_json_parts[:MAX_EMBEDDED_JSON_BLOCKS]
        )
    )

    image_urls = []
    seen = set()

    for raw_url in raw_image_urls:
        absolute_url = _normalise_image_url(
            raw_url,
            final_url,
        )

        if not absolute_url or absolute_url in seen:
            continue

        seen.add(absolute_url)
        image_urls.append(absolute_url)

        if len(image_urls) >= MAX_IMAGE_URLS:
            break

    metadata = _extract_product_metadata(parser)

    return {
        "source_url": source_url,
        "final_url": final_url,
        "title": title,
        "headings": headings,
        "text": text,
        "specifications": specifications,
        "metadata": metadata,
        "jsonld": parser.jsonld_parts[:MAX_JSONLD_BLOCKS],
        "embedded_json": parser.embedded_json_parts[
            :MAX_EMBEDDED_JSON_BLOCKS
        ],
        "image_urls": image_urls,
        "html_length": total_bytes,
    }


# ---------------------------------------------------------------------------
# Product-focused enrichment
# ---------------------------------------------------------------------------
# Keep the general image discovery above for supplier compatibility, but expose
# a separate ranked list so logos, banners and cart icons are not imported.
_original_read_product_page = read_product_page


def _walk_product_nodes(value):
    """Yield Schema.org Product objects from JSON-LD structures."""
    if isinstance(value, dict):
        node_type = value.get("@type", "")
        types = node_type if isinstance(node_type, list) else [node_type]
        if any(str(item).lower() == "product" for item in types):
            yield value
        for child in value.values():
            if isinstance(child, (dict, list)):
                yield from _walk_product_nodes(child)
    elif isinstance(value, list):
        for child in value:
            yield from _walk_product_nodes(child)


def _get_product_jsonld(json_blocks):
    products = []
    for block in json_blocks or []:
        try:
            parsed = json.loads(block)
        except (TypeError, ValueError):
            continue
        products.extend(_walk_product_nodes(parsed))
    return products


def _image_variant_key(url):
    """Treat -hi and -md files with the same basename as one gallery image."""
    parsed = urlsplit(url)
    path = re.sub(
        r"-(?:hi|md|sm|thumb|thumbnail|small|large)(?=\.[a-z0-9]+$)",
        "",
        parsed.path,
        flags=re.IGNORECASE,
    )
    return (parsed.netloc.lower(), path, parsed.query)


def _rank_product_images(page):
    metadata = page.get("metadata") or {}
    all_urls = page.get("image_urls") or []
    product_nodes = _get_product_jsonld(page.get("jsonld") or [])

    structured_images = []
    for product in product_nodes:
        image_value = product.get("image") or product.get("images") or []
        if isinstance(image_value, str):
            structured_images.append(image_value)
        elif isinstance(image_value, dict):
            candidate = image_value.get("url") or image_value.get("contentUrl")
            if candidate:
                structured_images.append(candidate)
        elif isinstance(image_value, list):
            for item in image_value:
                if isinstance(item, str):
                    structured_images.append(item)
                elif isinstance(item, dict):
                    candidate = item.get("url") or item.get("contentUrl")
                    if candidate:
                        structured_images.append(candidate)

    preferred = []
    for value in (
        metadata.get("og:image"),
        metadata.get("og:image:url"),
        metadata.get("twitter:image"),
        *structured_images,
    ):
        normalized = _normalise_image_url(value, page.get("final_url", ""))
        if normalized and normalized not in preferred:
            preferred.append(normalized)

    normalized_all = []
    for value in all_urls:
        normalized = _normalise_image_url(value, page.get("final_url", ""))
        if normalized and normalized not in normalized_all:
            normalized_all.append(normalized)

    # Microless and several other catalogues use a dedicated product-image
    # directory. If present, it is a much stronger signal than generic <img>.
    product_path_images = [
        url for url in normalized_all
        if "/products/" in urlsplit(url).path.lower()
    ]

    if product_path_images:
        candidates = preferred + product_path_images
    else:
        # Generic supplier fallback: prioritise structured images and remove
        # common UI assets. Keep the full list only if filtering finds nothing.
        excluded = (
            "logo", "icon", "banner", "sprite", "avatar", "flag",
            "payment", "cart", "menu", "placeholder", "loading",
            "facebook", "instagram", "twitter", "youtube",
        )
        filtered = [
            url for url in normalized_all
            if not any(token in urlsplit(url).path.lower() for token in excluded)
        ]
        candidates = preferred + (filtered or normalized_all)

    # De-duplicate URL variants. Prefer high-resolution -hi over -md.
    deduplicated = []
    seen_keys = set()
    ordered = []
    for url in candidates:
        if re.search(r"-hi(?=\.[a-z0-9]+$)", urlsplit(url).path, re.I):
            ordered.insert(0, url)
        else:
            ordered.append(url)

    for url in ordered:
        key = _image_variant_key(url)
        if key in seen_keys:
            continue
        seen_keys.add(key)
        deduplicated.append(url)

    return deduplicated[:MAX_IMAGE_URLS]


def _extract_specification_section(text):
    """Isolate the supplier's labelled specification block from page chrome."""
    if not text:
        return ""

    match = re.search(
        r"\bSpecifications\s+for\b",
        text,
        flags=re.IGNORECASE,
    )
    if not match:
        return ""

    start = match.start()
    tail = text[start:]
    stop = re.search(
        r"\b(?:Accessories|Often Bought Together|Reviews for|Customer Reviews)\b",
        tail[match.end() - start:],
        flags=re.IGNORECASE,
    )
    if stop:
        end = match.end() + stop.start()
        return text[start:end].strip()[:20000]

    return tail[:20000].strip()


def read_product_page(source_url):
    """
    Read an accessible supplier page and add product-focused gallery and
    specification fields while preserving the original return contract.
    """
    page = _original_read_product_page(source_url)
    page["product_image_urls"] = _rank_product_images(page)
    page["specification_section"] = _extract_specification_section(
        page.get("text", "")
    )
    return page
