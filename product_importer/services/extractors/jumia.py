
import json
import logging
import re

from decimal import Decimal, InvalidOperation
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

from .base import BaseExtractor, ExtractedProduct


logger = logging.getLogger(__name__)


class JumiaExtractor(BaseExtractor):
    """
    Extract detailed product information from Jumia.

    Extraction priority:
    1. JSON-LD structured data
    2. Embedded product JSON
    3. HTML product content
    4. Open Graph metadata

    Preserves supplier prices and currencies.
    Never invents stock quantities.
    """

    name = "jumia"

    MAX_IMAGES = 30
    MAX_SCRIPT_SIZE = 5_000_000
    MAX_DETAIL_TEXT = 100_000
    MAX_JSON_DEPTH = 80

    TITLE_SELECTORS = [
        "h1.-fs20",
        "h1.-fs24",
        "h1[data-name]",
        "[itemprop='name']",
        "h1",
    ]

    PRICE_SELECTORS = [
        "[data-price]",
        "[itemprop='price']",
        ".-b.-ubpt",
        ".prc",
        ".product-price",
    ]

    IMAGE_SELECTORS = [
        ".-fh img",
        ".sldr img",
        ".itm img",
        ".product-gallery img",
        "[data-gallery] img",
        "img[data-src]",
        "img[data-lazy-src]",
        "img[data-zoom-image]",
        "img[data-original]",
    ]

    DESCRIPTION_SELECTORS = [
        "[itemprop='description']",
        ".-description",
        ".product-description",
        "#description",
        ".markup",
    ]

    SPECIFICATION_SELECTORS = [
        "table",
        ".-pvs",
        ".product-details",
        ".specifications",
        ".product-specifications",
        "#specifications",
        "[data-testid='specifications']",
    ]

    # ---------------------------------------------------------
    # MAIN EXTRACTION
    # ---------------------------------------------------------

    def extract(self, html, page_url):

        if not isinstance(html, str) or not html.strip():
            return []

        if not self._is_jumia_url(page_url):
            return []

        try:
            soup = BeautifulSoup(html, "html.parser")

            # 1. JSON-LD
            product = self._extract_jsonld(soup, page_url)

            if product and product.title:
                self._enrich_from_html(product, soup, page_url)
                return [product]

            # 2. Embedded JSON
            product = self._extract_embedded_json(
                soup,
                page_url,
            )

            if product and product.title:
                self._enrich_from_html(product, soup, page_url)
                return [product]

            # 3. HTML fallback
            product = self._extract_html(soup, page_url)

            if product and product.title:
                return [product]

        except Exception:
            logger.exception(
                "Jumia extraction failed for %s",
                page_url,
            )

        return []

    # ---------------------------------------------------------
    # URL VALIDATION
    # ---------------------------------------------------------

    def _is_jumia_url(self, url):

        try:
            hostname = (
                urlsplit(url).hostname or ""
            ).lower().removeprefix("www.")

            return (
                hostname == "jumia.co.ke"
                or hostname.endswith(".jumia.co.ke")
                or hostname == "jumia.com"
                or hostname.endswith(".jumia.com")
            )

        except (ValueError, TypeError):
            return False

    # ---------------------------------------------------------
    # JSON-LD EXTRACTION
    # ---------------------------------------------------------

    def _extract_jsonld(self, soup, page_url):

        scripts = soup.find_all(
            "script",
            attrs={
                "type": re.compile(
                    r"application/ld\+json",
                    re.IGNORECASE,
                )
            },
        )

        for script in scripts:

            raw = script.string or script.get_text()

            if not raw or len(raw) > self.MAX_SCRIPT_SIZE:
                continue

            try:
                data = json.loads(raw)

            except (ValueError, TypeError):
                continue

            for item in self._find_products(data):

                product = self._parse_jsonld_product(
                    item,
                    page_url,
                )

                if product:
                    return product

        return None

    def _find_products(self, data):

        found = []
        visited = set()

        def walk(value, depth=0):

            if depth > self.MAX_JSON_DEPTH:
                return

            if isinstance(value, list):

                for item in value:
                    walk(item, depth + 1)

                return

            if not isinstance(value, dict):
                return

            if id(value) in visited:
                return

            visited.add(id(value))

            types = value.get("@type", [])

            if not isinstance(types, list):
                types = [types]

            if any(
                str(item).lower().endswith(
                    ("product", "productgroup")
                )
                for item in types
            ):
                found.append(value)

            for key, child in value.items():

                if key != "@context":
                    walk(child, depth + 1)

        walk(data)

        return found

    def _parse_jsonld_product(self, data, page_url):

        title = self._clean(data.get("name"))

        if not title:
            return None

        offers = data.get("offers")

        if isinstance(offers, dict):
            offers = [offers]

        if not isinstance(offers, list):
            offers = []

        price = None
        currency = ""
        availability = ""

        for offer in offers:

            if not isinstance(offer, dict):
                continue

            candidate = self._decimal(
                offer.get("price")
                or offer.get("lowPrice")
            )

            if candidate is not None and candidate > 0:

                price = candidate

                currency = self._clean(
                    offer.get("priceCurrency")
                ).upper()

            if offer.get("availability"):
                availability = self._clean(
                    offer["availability"]
                ).rsplit("/", 1)[-1]

            if price is not None:
                break

        brand = data.get("brand")

        if isinstance(brand, dict):
            brand = brand.get("name")

        sku = self._clean(
            data.get("sku")
            or data.get("mpn")
            or data.get("productID")
        )

        description = self._clean(
            data.get("description")
        )

        images = self._images(
            data.get("image"),
            page_url,
        )

        details = self._extract_structured_details(data)

        raw_data = {
            "jsonld": self._json_safe(data),
            **details,
        }

        return ExtractedProduct(
            title=title,
            product_url=self._resolve_url(
                data.get("url"),
                page_url,
            ),
            external_id=sku,
            sku=sku,
            brand=self._clean(brand),
            category=self._clean(data.get("category")),
            price=price,
            currency=currency,
            description=description,
            short_description=description[:300],
            specifications=details.get(
                "specifications",
                {},
            ),
            image_urls=images,
            availability=availability,
            stock=self._explicit_stock(data, offers),
            source_platform="jumia",
            raw_data=raw_data,
        )

    # ---------------------------------------------------------
    # EMBEDDED JSON
    # ---------------------------------------------------------

    def _extract_embedded_json(self, soup, page_url):

        for script in soup.find_all("script"):

            raw = script.string or script.get_text()

            if not raw or len(raw) > self.MAX_SCRIPT_SIZE:
                continue

            candidates = []

            # Entire JSON script
            try:
                candidates.append(json.loads(raw))

            except (ValueError, TypeError):
                pass

            # Common application state variables
            patterns = [
                r"(?:window\.)?__INITIAL_STATE__\s*=\s*",
                r"(?:window\.)?__NEXT_DATA__\s*=\s*",
                r"__PRELOADED_STATE__\s*=\s*",
                r"window\.__APOLLO_STATE__\s*=\s*",
            ]

            for pattern in patterns:

                for match in re.finditer(pattern, raw):

                    candidate = self._parse_json_assignment(
                        raw[match.end():]
                    )

                    if candidate is not None:
                        candidates.append(candidate)

            for candidate in candidates:

                for item in self._find_embedded_products(candidate):

                    product = self._parse_embedded_product(
                        item,
                        page_url,
                    )

                    if product:
                        return product

        return None

    def _parse_json_assignment(self, text):

        if not text:
            return None

        start = text.find("{")

        if start < 0:
            start = text.find("[")

        if start < 0:
            return None

        opening = text[start]
        closing = "}" if opening == "{" else "]"

        depth = 0
        in_string = False
        escaped = False

        for index in range(start, len(text)):

            char = text[index]

            if in_string:

                if escaped:
                    escaped = False

                elif char == "\\":
                    escaped = True

                elif char == '"':
                    in_string = False

                continue

            if char == '"':
                in_string = True

            elif char == opening:
                depth += 1

            elif char == closing:
                depth -= 1

                if depth == 0:

                    try:
                        return json.loads(
                            text[start:index + 1]
                        )

                    except (ValueError, TypeError):
                        return None

        return None

    def _find_embedded_products(self, data):

        found = []
        visited = set()

        def walk(value, depth=0):

            if depth > self.MAX_JSON_DEPTH:
                return

            if isinstance(value, list):

                for item in value:
                    walk(item, depth + 1)

                return

            if not isinstance(value, dict):
                return

            if id(value) in visited:
                return

            visited.add(id(value))

            title = (
                value.get("name")
                or value.get("productName")
                or value.get("title")
            )

            price = (
                value.get("price")
                or value.get("productPrice")
                or value.get("specialPrice")
                or value.get("salePrice")
            )

            if title and (
                price is not None
                or value.get("sku")
                or value.get("productId")
                or value.get("images")
            ):
                found.append(value)

            for child in value.values():
                walk(child, depth + 1)

        walk(data)

        return found

    def _parse_embedded_product(self, data, page_url):

        title = self._clean(
            data.get("name")
            or data.get("productName")
            or data.get("title")
        )

        if not title:
            return None

        price = self._decimal(
            data.get("price")
            or data.get("productPrice")
            or data.get("specialPrice")
            or data.get("salePrice")
        )

        sku = self._clean(
            data.get("sku")
            or data.get("productId")
            or data.get("id")
        )

        brand = data.get("brand")

        if isinstance(brand, dict):
            brand = brand.get("name")

        description = self._clean(
            data.get("description")
            or data.get("productDescription")
            or data.get("longDescription")
        )

        details = self._extract_structured_details(data)

        images = self._images(
            data.get("image")
            or data.get("images")
            or data.get("gallery")
            or data.get("media"),
            page_url,
        )

        currency = self._clean(
            data.get("currency")
            or data.get("priceCurrency")
            or self._currency_from_url(page_url)
        ).upper()

        return ExtractedProduct(
            title=title,
            product_url=self._resolve_url(
                data.get("url"),
                page_url,
            ),
            external_id=sku,
            sku=sku,
            brand=self._clean(brand),
            category=self._clean(
                data.get("category")
                or data.get("categoryName")
            ),
            price=price,
            currency=currency,
            description=description,
            short_description=description[:300],
            specifications=details.get(
                "specifications",
                {},
            ),
            image_urls=images,
            stock=self._explicit_stock(data),
            availability=self._clean(
                data.get("availability")
                or data.get("stockStatus")
                or data.get("availabilityStatus")
            ),
            source_platform="jumia",
            raw_data={
                "embedded_product": self._json_safe(data),
                **details,
            },
        )

    # ---------------------------------------------------------
    # STRUCTURED PRODUCT DETAILS
    # ---------------------------------------------------------

    def _extract_structured_details(self, data):

        if not isinstance(data, dict):
            return {}

        specifications = {}

        detail_fields = (
            "features",
            "keyFeatures",
            "highlights",
            "productHighlights",
            "productDetails",
            "details",
            "attributes",
            "productAttributes",
            "technicalSpecifications",
            "specifications",
            "warranty",
            "warrantyInformation",
            "compatibility",
            "dimensions",
            "weight",
            "materials",
            "color",
            "colour",
            "size",
            "model",
            "modelNumber",
            "connectivity",
            "includedItems",
            "whatsInTheBox",
            "accessories",
            "variants",
            "options",
            "ports",
            "certifications",
            "manufacturer",
            "manufacturerPartNumber",
            "releaseDate",
            "batteryCapacity",
            "screenSize",
            "operatingSystem",
            "processor",
            "memory",
            "storage",
        )

        for key in detail_fields:

            value = data.get(key)

            if value not in (None, "", [], {}):

                specifications[key] = self._json_safe(
                    value
                )

        # Schema.org additionalProperty
        nested = data.get("additionalProperty")

        if isinstance(nested, dict):
            nested = [nested]

        if isinstance(nested, list):

            for item in nested:

                if not isinstance(item, dict):
                    continue

                name = self._clean(
                    item.get("name")
                    or item.get("propertyID")
                )

                value = item.get("value")

                if name and value is not None:

                    specifications[name] = (
                        self._json_safe(value)
                    )

        return {
            "specifications": specifications,
            "product_details": specifications.copy(),
        }

    # ---------------------------------------------------------
    # HTML FALLBACK
    # ---------------------------------------------------------

    def _extract_html(self, soup, page_url):

        title = self._first_text(
            soup,
            self.TITLE_SELECTORS,
        )

        if not title:
            title = self._meta(soup, "og:title")

        if not title:
            return None

        price, currency = self._extract_html_price(
            soup,
            page_url,
        )

        sku = self._first_text(
            soup,
            [
                "[data-sku]",
                "[itemprop='sku']",
                ".sku",
                ".product-sku",
            ],
        )

        brand = self._first_text(
            soup,
            [
                "[itemprop='brand']",
                ".brand",
                ".product-brand",
            ],
        )

        description = self._extract_html_description(soup)

        specifications = self._extract_html_specifications(
            soup
        )

        product_details = self._extract_html_details(soup)

        images = self._extract_html_images(
            soup,
            page_url,
        )

        return ExtractedProduct(
            title=title,
            product_url=page_url,
            external_id=sku,
            sku=sku,
            brand=brand,
            price=price,
            currency=currency,
            description=description,
            short_description=description[:300],
            specifications=specifications,
            image_urls=images,
            availability=self._extract_availability(soup),
            stock=self._extract_html_stock(soup),
            source_platform="jumia",
            raw_data={
                "extractor": self.name,
                "page_url": page_url,
                "product_details": product_details,
                "specifications": specifications,
            },
        )

    def _enrich_from_html(self, product, soup, page_url):

        if not product.title:
            product.title = self._first_text(
                soup,
                self.TITLE_SELECTORS,
            )

        if product.price is None:

            product.price, product.currency = (
                self._extract_html_price(
                    soup,
                    page_url,
                )
            )

        if not product.brand:
            product.brand = self._first_text(
                soup,
                [
                    "[itemprop='brand']",
                    ".brand",
                    ".product-brand",
                ],
            )

        if not product.sku:

            product.sku = self._first_text(
                soup,
                [
                    "[data-sku]",
                    "[itemprop='sku']",
                    ".sku",
                ],
            )

            product.external_id = product.sku

        if not product.description:

            product.description = (
                self._extract_html_description(soup)
            )

        if not product.short_description:

            product.short_description = (
                product.description[:300]
            )

        if not product.image_urls:

            product.image_urls = (
                self._extract_html_images(
                    soup,
                    page_url,
                )
            )

        html_specs = self._extract_html_specifications(soup)

        existing_specs = product.specifications

        if not isinstance(existing_specs, dict):
            existing_specs = {}

        product.specifications = {
            **html_specs,
            **existing_specs,
        }

        html_details = self._extract_html_details(soup)

        if not isinstance(product.raw_data, dict):
            product.raw_data = {}

        existing_details = product.raw_data.get(
            "product_details",
            {},
        )

        if not isinstance(existing_details, dict):
            existing_details = {}

        product.raw_data["product_details"] = {
            **html_details,
            **existing_details,
        }

        product.raw_data["specifications"] = (
            product.specifications
        )

        if product.stock is None:

            product.stock = self._extract_html_stock(
                soup
            )

        if not product.availability:

            product.availability = (
                self._extract_availability(soup)
            )

        product.source_platform = "jumia"

    # ---------------------------------------------------------
    # HTML DESCRIPTIONS
    # ---------------------------------------------------------

    def _extract_html_description(self, soup):

        parts = []
        seen = set()

        for selector in self.DESCRIPTION_SELECTORS:

            for element in soup.select(selector):

                text = self._clean(
                    element.get_text(" ", strip=True)
                )

                if not text or text in seen:
                    continue

                seen.add(text)
                parts.append(text)

                if sum(map(len, parts)) >= self.MAX_DETAIL_TEXT:
                    break

        if parts:

            return "\n\n".join(
                parts
            )[:self.MAX_DETAIL_TEXT]

        return self._meta(
            soup,
            "og:description",
        )

    # ---------------------------------------------------------
    # HTML SPECIFICATIONS
    # ---------------------------------------------------------

    def _extract_html_specifications(self, soup):

        specifications = {}

        # Table-based specifications
        for table in soup.select("table"):

            for row in table.select("tr"):

                cells = row.find_all(
                    ["th", "td"],
                    recursive=False,
                )

                if len(cells) < 2:
                    cells = row.find_all(
                        ["th", "td"]
                    )

                if len(cells) < 2:
                    continue

                key = self._clean(
                    cells[0].get_text(" ", strip=True)
                )

                value = self._clean(
                    " ".join(
                        cell.get_text(" ", strip=True)
                        for cell in cells[1:]
                    )
                )

                if key and value and len(key) <= 200:
                    specifications[key] = value

        # List and definition-list specifications
        for selector in [
            ".-pvs",
            ".specifications",
            ".product-specifications",
            ".product-details",
            "[data-testid='specifications']",
        ]:

            for container in soup.select(selector):

                rows = container.select(
                    "li, .row, .specification, dl > div"
                )

                for row in rows:

                    key_element = row.select_one(
                        "dt, th, .label, .name, strong"
                    )

                    value_element = row.select_one(
                        "dd, td, .value"
                    )

                    if key_element and value_element:

                        key = self._clean(
                            key_element.get_text(
                                " ",
                                strip=True,
                            )
                        )

                        value = self._clean(
                            value_element.get_text(
                                " ",
                                strip=True,
                            )
                        )

                        if key and value:
                            specifications[key] = value

        return specifications

    # ---------------------------------------------------------
    # HTML PRODUCT DETAILS
    # ---------------------------------------------------------

    def _extract_html_details(self, soup):

        details = {}

        section_names = {
            "features": (
                "features",
                "key features",
                "product features",
                "highlights",
            ),
            "warranty": (
                "warranty",
                "warranty information",
                "guarantee",
            ),
            "whats_in_the_box": (
                "what's in the box",
                "what is in the box",
                "box contents",
                "package contents",
            ),
            "compatibility": (
                "compatibility",
                "compatible devices",
            ),
            "product_information": (
                "product information",
                "product details",
                "more information",
            ),
        }

        for heading in soup.find_all(
            ["h2", "h3", "h4", "strong"]
        ):

            heading_text = self._clean(
                heading.get_text(" ", strip=True)
            ).lower().rstrip(":")

            target_key = None

            for key, names in section_names.items():

                if heading_text in names:
                    target_key = key
                    break

            if not target_key:
                continue

            # First inspect sibling content.
            collected = []
            sibling = heading.find_next_sibling()

            while sibling:

                if sibling.name in ("h2", "h3", "h4"):
                    break

                text = self._clean(
                    sibling.get_text(" ", strip=True)
                )

                if text and text not in collected:
                    collected.append(text)

                sibling = sibling.find_next_sibling()

                if sum(map(len, collected)) >= self.MAX_DETAIL_TEXT:
                    break

            # If content is nested inside the heading's container,
            # inspect that container as a fallback.
            if not collected and heading.parent:

                parent = heading.parent

                for element in parent.find_all(
                    ["p", "li", "div", "span"],
                    recursive=True,
                ):

                    if element.find(
                        ["h2", "h3", "h4"]
                    ):
                        continue

                    text = self._clean(
                        element.get_text(" ", strip=True)
                    )

                    if text and text not in collected:
                        collected.append(text)

                    if sum(map(len, collected)) >= self.MAX_DETAIL_TEXT:
                        break

            if collected:

                details[target_key] = "\n".join(
                    collected
                )[:self.MAX_DETAIL_TEXT]

        return details

    # ---------------------------------------------------------
    # PRICE AND CURRENCY
    # ---------------------------------------------------------

    def _currency_from_url(self, page_url):

        try:

            hostname = (
                urlsplit(page_url).hostname or ""
            ).lower()

            if hostname == "jumia.co.ke" or hostname.endswith(
                ".jumia.co.ke"
            ):
                return "KES"

        except (ValueError, TypeError):
            pass

        return ""

    def _extract_html_price(self, soup, page_url):

        for selector in self.PRICE_SELECTORS:

            element = soup.select_one(selector)

            if not element:
                continue

            raw = (
                element.get("data-price")
                or element.get("content")
                or element.get_text(
                    " ",
                    strip=True,
                )
            )

            price = self._decimal(raw)

            if price is None or price <= 0:
                continue

            currency = self._clean(
                element.get("data-currency")
                or element.get("data-currency-code")
                or ""
            ).upper()

            if not currency:
                currency = self._currency_from_url(
                    page_url
                )

            return price, currency

        return None, ""

    # ---------------------------------------------------------
    # HTML IMAGES
    # ---------------------------------------------------------

    def _extract_html_images(self, soup, page_url):

        images = []
        seen = set()

        for selector in self.IMAGE_SELECTORS:

            for element in soup.select(selector):

                candidates = [
                    element.get("data-zoom-image"),
                    element.get("data-src"),
                    element.get("data-lazy-src"),
                    element.get("data-original"),
                    element.get("src"),
                ]

                # srcset must be parsed separately.
                srcset = element.get("srcset")

                if srcset:

                    srcset_candidates = []

                    for entry in srcset.split(","):

                        parts = entry.strip().split()

                        if parts:
                            srcset_candidates.append(
                                parts[0]
                            )

                    candidates.extend(
                        srcset_candidates
                    )

                for candidate in candidates:

                    image_url = self._valid_image_url(
                        candidate,
                        page_url,
                    )

                    if not image_url or image_url in seen:
                        continue

                    seen.add(image_url)
                    images.append(image_url)
                    break

                if len(images) >= self.MAX_IMAGES:
                    return images

        # Open Graph fallback
        if not images:

            og_image = self._meta(
                soup,
                "og:image",
            )

            image_url = self._valid_image_url(
                og_image,
                page_url,
            )

            if image_url:
                images.append(image_url)

        return images

    # ---------------------------------------------------------
    # STOCK
    # ---------------------------------------------------------

    def _explicit_stock(self, data, offers=None):

        if not isinstance(data, dict):
            return None

        candidates = [
            data.get("inventoryLevel"),
            data.get("inventoryQuantity"),
            data.get("stockQuantity"),
            data.get("quantity"),
        ]

        for offer in offers or []:

            if not isinstance(offer, dict):
                continue

            candidates.extend([
                offer.get("inventoryLevel"),
                offer.get("inventoryQuantity"),
                offer.get("stockQuantity"),
                offer.get("quantity"),
            ])

        for candidate in candidates:

            if isinstance(candidate, dict):

                candidate = (
                    candidate.get("value")
                    if candidate.get("value") is not None
                    else candidate.get("amount")
                )

            stock = self._parse_stock(candidate)

            if stock is not None:
                return stock

        return None

    def _extract_html_stock(self, soup):

        selectors = [
            "[data-stock-quantity]",
            "[data-inventory-quantity]",
            "[data-stock]",
            "[itemprop='inventoryLevel']",
        ]

        for selector in selectors:

            for element in soup.select(selector):

                candidates = [
                    element.get("content"),
                    element.get("data-stock-quantity"),
                    element.get("data-inventory-quantity"),
                    element.get("data-stock"),
                    element.get_text(" ", strip=True),
                ]

                for candidate in candidates:

                    stock = self._parse_stock(candidate)

                    if stock is not None:
                        return stock

        return None

    def _parse_stock(self, value):

        if value is None or isinstance(value, bool):
            return None

        value = str(value).strip()

        if not re.fullmatch(r"\d+", value):
            return None

        try:

            quantity = int(value)

            if 0 <= quantity <= 2147483647:
                return quantity

        except (ValueError, TypeError):
            pass

        return None

    def _extract_availability(self, soup):

        for selector in [
            "[itemprop='availability']",
            ".-df.-i-ctr",
            ".stock",
            ".availability",
        ]:

            element = soup.select_one(selector)

            if not element:
                continue

            value = (
                element.get("href")
                or element.get("content")
                or element.get_text(
                    " ",
                    strip=True,
                )
            )

            value = self._clean(value)

            if value:
                return value

        return ""

    # ---------------------------------------------------------
    # IMAGE AND URL VALIDATION
    # ---------------------------------------------------------

    def _images(self, value, page_url):

        if not isinstance(value, list):
            value = [value]

        images = []
        seen = set()

        for item in value:

            if isinstance(item, dict):

                item = (
                    item.get("contentUrl")
                    or item.get("url")
                    or item.get("@id")
                )

            if not isinstance(item, str):
                continue

            image_url = self._valid_image_url(
                item,
                page_url,
            )

            if not image_url or image_url in seen:
                continue

            seen.add(image_url)
            images.append(image_url)

            if len(images) >= self.MAX_IMAGES:
                break

        return images

    def _valid_image_url(self, value, page_url):

        if not value:
            return None

        try:

            url = urljoin(
                page_url,
                str(value).strip(),
            )

            parsed = urlsplit(url)

            if (
                parsed.scheme.lower() not in ("http", "https")
                or not parsed.hostname
                or parsed.username
                or parsed.password
            ):
                return None

            if parsed.path.lower().endswith(
                (".svg", ".gif", ".pdf")
            ):
                return None

            return url

        except (ValueError, TypeError):
            return None

    def _resolve_url(self, value, page_url):

        if not value:
            return page_url

        try:

            url = urljoin(
                page_url,
                str(value),
            )

            parsed = urlsplit(url)

            if (
                parsed.scheme.lower() in ("http", "https")
                and parsed.hostname
                and not parsed.username
                and not parsed.password
            ):
                return url

        except (ValueError, TypeError):
            pass

        return page_url

    # ---------------------------------------------------------
    # GENERAL HELPERS
    # ---------------------------------------------------------

    def _decimal(self, value):

        if value is None or isinstance(value, bool):
            return None

        if isinstance(value, dict):

            value = (
                value.get("value")
                or value.get("amount")
                or value.get("price")
            )

        try:

            cleaned = re.sub(
                r"[^\d.]",
                "",
                str(value).replace(",", ""),
            )

            if not cleaned:
                return None

            result = Decimal(cleaned)

            if not result.is_finite():
                return None

            return result

        except (
            InvalidOperation,
            ValueError,
            TypeError,
        ):
            return None

    def _json_safe(self, value):

        try:

            return json.loads(
                json.dumps(
                    value,
                    default=str,
                    ensure_ascii=False,
                )
            )

        except (
            TypeError,
            ValueError,
            OverflowError,
        ):
            return str(value)

    def _clean(self, value):

        if value is None:
            return ""

        if isinstance(value, dict):

            value = (
                value.get("name")
                or value.get("value")
                or value.get("text")
                or ""
            )

        if isinstance(value, list):

            value = " ".join(
                str(item) for item in value
            )

        return " ".join(
            str(value).split()
        )
