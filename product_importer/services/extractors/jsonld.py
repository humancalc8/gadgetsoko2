
import json
import logging
import re

from decimal import Decimal, InvalidOperation
from urllib.parse import urljoin, urlsplit, urlunsplit

from bs4 import BeautifulSoup

from .base import BaseExtractor, ExtractedProduct


logger = logging.getLogger(__name__)


class JSONLDExtractor(BaseExtractor):
    """
    Extract products from JSON-LD structured data.

    Supports:
    - Product
    - ProductGroup and hasVariant
    - @graph structures
    - Multiple offers
    - AggregateOffer
    - ImageObject
    - Product specifications
    - Explicit numeric stock quantities

    Does not invent stock quantities from availability labels.
    """

    name = "jsonld"

    IMAGE_EXTENSIONS = (
        ".jpg",
        ".jpeg",
        ".png",
        ".webp",
        ".avif",
    )

    MAX_IMAGES = 30
    MAX_SPECIFICATIONS = 100

    def extract(self, html, page_url):
        if not isinstance(html, str) or not html.strip():
            return []

        soup = BeautifulSoup(html, "html.parser")

        products = []
        seen = set()

        scripts = soup.find_all(
            "script",
            attrs={"type": re.compile(
                r"application/ld\+json",
                re.IGNORECASE,
            )},
        )

        for script in scripts:
            raw_json = script.string or script.get_text()

            if not raw_json or not raw_json.strip():
                continue

            try:
                data = json.loads(raw_json)

            except (json.JSONDecodeError, TypeError, ValueError):
                logger.debug(
                    "Skipping invalid JSON-LD on %s",
                    page_url,
                )
                continue

            for item in self._find_products(data):
                try:
                    product = self._parse_product(
                        item,
                        page_url,
                    )

                    if not product or not product.title:
                        continue

                    if not product.image_urls:
                        product.image_urls = (
                            self._extract_page_images(
                                soup,
                                page_url,
                            )
                        )

                    identity = self._get_identity(product)

                    if identity in seen:
                        continue

                    seen.add(identity)
                    products.append(product)

                except Exception:
                    logger.exception(
                        "Could not parse JSON-LD product from %s",
                        page_url,
                    )

        return products

    # ---------------------------------------------------------
    # JSON-LD DISCOVERY
    # ---------------------------------------------------------

    def _normalise_type(self, value):
        if isinstance(value, list):
            return [
                self._normalise_type(item)
                for item in value
            ]

        if not isinstance(value, str):
            return ""

        return value.rsplit("/", 1)[-1].rsplit("#", 1)[-1].lower()

    def _is_product_type(self, value):
        types = value if isinstance(value, list) else [value]

        accepted = {
            "product",
            "productmodel",
            "productgroup",
        }

        return any(
            self._normalise_type(item) in accepted
            for item in types
        )

    def _find_products(self, data):
        """
        Recursively discover products in JSON-LD objects,
        including @graph and nested structures.
        """

        found = []
        visited = set()

        def walk(value):
            if isinstance(value, list):
                for item in value:
                    walk(item)

                return

            if not isinstance(value, dict):
                return

            object_id = id(value)

            if object_id in visited:
                return

            visited.add(object_id)

            if self._is_product_type(value.get("@type")):
                found.append(value)

            for key, child in value.items():
                if key == "@type":
                    continue

                walk(child)

        walk(data)

        return found

    # ---------------------------------------------------------
    # PRODUCT PARSING
    # ---------------------------------------------------------

    def _parse_product(self, data, page_url):
        title = self.clean_text(
            data.get("name")
        )

        if not title:
            return None

        offers = self._normalise_offers(
            data.get("offers")
        )

        price, currency = self._extract_price(
            offers
        )

        brand = self._extract_brand(
            data.get("brand")
        )

        images = self._extract_images(
            data.get("image"),
            page_url,
        )

        description = self._clean_description(
            data.get("description", "")
        )

        short_description = self._clean_description(
            data.get("disambiguatingDescription", "")
        )

        specifications = self._extract_properties(
            data
        )

        sku = self.clean_text(
            data.get("sku")
        )

        mpn = self.clean_text(
            data.get("mpn")
        )

        gtin = (
            data.get("gtin")
            or data.get("gtin13")
            or data.get("gtin12")
            or data.get("gtin14")
            or data.get("gtin8")
        )

        gtin = self.clean_text(gtin)

        external_id = sku or mpn or gtin

        product_url = self._resolve_url(
            data.get("url"),
            page_url,
        )

        category = self._extract_category(
            data.get("category")
        )

        availability = self._extract_availability(
            offers
        )

        stock = self._extract_stock(
            data,
            offers,
        )

        return ExtractedProduct(
            title=title,
            product_url=product_url,
            external_id=external_id,
            sku=sku,
            brand=brand,
            category=category,
            price=price,
            currency=currency,
            short_description=short_description,
            description=description,
            specifications=specifications,
            image_urls=images,
            stock=stock,
            availability=availability,
            source_platform=self._detect_source_platform(
                page_url
            ),
            raw_data=data,
        )

    # ---------------------------------------------------------
    # OFFERS AND PRICING
    # ---------------------------------------------------------

    def _normalise_offers(self, offers):
        if isinstance(offers, dict):
            return [offers]

        if isinstance(offers, list):
            return [
                item
                for item in offers
                if isinstance(item, dict)
            ]

        return []

    def _extract_price(self, offers):
        """
        Read a usable price from Product offers.

        Supports Offer, multiple Offer objects and AggregateOffer.
        """

        for offer in offers:
            price = offer.get("price")

            currency = (
                offer.get("priceCurrency")
                or ""
            )

            if price is None:
                price_specification = offer.get(
                    "priceSpecification"
                )

                if isinstance(price_specification, list):
                    price_specification = (
                        price_specification[0]
                        if price_specification
                        else {}
                    )

                if isinstance(price_specification, dict):
                    price = price_specification.get(
                        "price"
                    )

                    currency = (
                        price_specification.get(
                            "priceCurrency"
                        )
                        or currency
                    )

            if price is None:
                price = offer.get("lowPrice")

            if price is None:
                price = offer.get("highPrice")

            parsed_price = self._parse_decimal(price)

            if parsed_price is not None and parsed_price > 0:
                return (
                    parsed_price,
                    self.clean_text(currency).upper(),
                )

        return None, ""

    def _parse_decimal(self, value):
        if value is None or isinstance(value, bool):
            return None

        try:
            cleaned = str(value).replace(",", "").strip()

            if not cleaned:
                return None

            result = Decimal(cleaned)

            if not result.is_finite():
                return None

            return result

        except (InvalidOperation, ValueError, TypeError):
            return None

    # ---------------------------------------------------------
    # STOCK AND AVAILABILITY
    # ---------------------------------------------------------

    def _extract_stock(self, product_data, offers):
        """
        Extract only explicitly provided numeric quantities.

        Examples:
        - inventoryLevel: 15
        - inventoryLevel: {"value": 15}
        - inventoryQuantity: 15
        - stock: 15

        InStock, OutOfStock and similar availability labels
        are never converted into numeric quantities.
        """

        candidates = [
            product_data.get("inventoryLevel"),
            product_data.get("inventoryQuantity"),
            product_data.get("stock"),
            product_data.get("stockQuantity"),
        ]

        for offer in offers:
            candidates.extend([
                offer.get("inventoryLevel"),
                offer.get("inventoryQuantity"),
                offer.get("stock"),
                offer.get("stockQuantity"),
            ])

        for candidate in candidates:
            if isinstance(candidate, dict):
                candidate = (
                    candidate.get("value")
                    or candidate.get("amount")
                )

            stock = self._parse_stock(candidate)

            if stock is not None:
                return stock

        return None

    def _parse_stock(self, value):
        if value is None or isinstance(value, bool):
            return None

        try:
            cleaned = str(value).strip()

            if not re.fullmatch(r"\d+", cleaned):
                return None

            stock = int(cleaned)

            if stock < 0 or stock > 2147483647:
                return None

            return stock

        except (ValueError, TypeError):
            return None

    def _extract_availability(self, offers):
        for offer in offers:
            availability = offer.get("availability")

            if isinstance(availability, dict):
                availability = (
                    availability.get("name")
                    or availability.get("@id")
                )

            if availability:
                value = str(availability).strip()

                if "/" in value:
                    value = value.rsplit("/", 1)[-1]

                return value

        return ""

    # ---------------------------------------------------------
    # BRAND AND CATEGORY
    # ---------------------------------------------------------

    def _extract_brand(self, value):
        if isinstance(value, dict):
            return self.clean_text(
                value.get("name")
                or value.get("legalName")
            )

        return self.clean_text(value)

    def _extract_category(self, value):
        if isinstance(value, list):
            values = [
                self._extract_category(item)
                for item in value
            ]

            return next(
                (item for item in values if item),
                "",
            )

        if isinstance(value, dict):
            return self.clean_text(
                value.get("name")
                or value.get("title")
            )

        return self.clean_text(value)

    # ---------------------------------------------------------
    # IMAGES
    # ---------------------------------------------------------

    def _extract_images(self, value, page_url):
        images = []
        seen = set()

        def add_image(item):
            if len(images) >= self.MAX_IMAGES:
                return

            if isinstance(item, dict):
                item = (
                    item.get("contentUrl")
                    or item.get("url")
                    or item.get("@id")
                    or item.get("thumbnailUrl")
                )

            if isinstance(item, list):
                for child in item:
                    add_image(child)

                return

            if not isinstance(item, str):
                return

            item = item.strip()

            if not item:
                return

            resolved = self._resolve_image_url(
                item,
                page_url,
            )

            if not resolved or resolved in seen:
                return

            seen.add(resolved)
            images.append(resolved)

        add_image(value)

        return images

    def _resolve_image_url(self, value, page_url):
        try:
            absolute = urljoin(
                page_url,
                value,
            )

            parsed = urlsplit(absolute)

            if parsed.scheme.lower() not in ("http", "https"):
                return None

            if not parsed.hostname:
                return None

            if parsed.username or parsed.password:
                return None

            path = parsed.path.lower()

            # Reject obvious non-image resources.
            if path.endswith((
                ".svg",
                ".gif",
                ".pdf",
                ".html",
                ".htm",
            )):
                return None

            # Accept extensionless CDN image URLs.
            # Some suppliers use image transformation URLs.
            return urlunsplit((
                parsed.scheme,
                parsed.netloc,
                parsed.path,
                parsed.query,
                "",
            ))

        except (ValueError, TypeError):
            return None

    def _extract_page_images(self, soup, page_url):
        images = []
        seen = set()

        metadata_selectors = [
            ("property", "og:image"),
            ("property", "og:image:secure_url"),
            ("name", "twitter:image"),
            ("name", "twitter:image:src"),
        ]

        for attribute, value in metadata_selectors:
            tag = soup.find(
                "meta",
                attrs={attribute: value},
            )

            if tag:
                self._add_page_image(
                    images,
                    seen,
                    tag.get("content"),
                    page_url,
                )

        for tag in soup.find_all("img"):
            candidates = [
                tag.get("data-src"),
                tag.get("data-lazy-src"),
                tag.get("data-original"),
                tag.get("data-srcset"),
                tag.get("src"),
            ]

            for candidate in candidates:
                if not candidate:
                    continue

                if " " in candidate and "," in candidate:
                    candidate = candidate.split(",")[0].strip().split(" ")[0]

                self._add_page_image(
                    images,
                    seen,
                    candidate,
                    page_url,
                )

                if len(images) >= self.MAX_IMAGES:
                    return images

        return images

    def _add_page_image(
        self,
        images,
        seen,
        value,
        page_url,
    ):
        if len(images) >= self.MAX_IMAGES:
            return

        if not value:
            return

        lowered = value.lower()

        excluded_terms = (
            "placeholder",
            "blank.gif",
            "pixel",
            "tracking",
            "spacer",
            "loading",
            "no-image",
        )

        if any(term in lowered for term in excluded_terms):
            return

        resolved = self._resolve_image_url(
            value,
            page_url,
        )

        if not resolved or resolved in seen:
            return

        seen.add(resolved)
        images.append(resolved)

    # ---------------------------------------------------------
    # SPECIFICATIONS
    # ---------------------------------------------------------

    def _extract_properties(self, data):
        specifications = {}

        additional = data.get("additionalProperty")

        if isinstance(additional, dict):
            additional = [additional]

        if isinstance(additional, list):
            for item in additional:
                if not isinstance(item, dict):
                    continue

                name = self.clean_text(
                    item.get("name")
                )

                value = (
                    item.get("value")
                    or item.get("valueReference")
                )

                if isinstance(value, dict):
                    value = (
                        value.get("name")
                        or value.get("value")
                    )

                value = self.clean_text(value)

                if name and value:
                    specifications[name] = value

                if len(specifications) >= self.MAX_SPECIFICATIONS:
                    return specifications

        known_fields = [
            "model",
            "color",
            "material",
            "weight",
            "width",
            "height",
            "depth",
            "size",
            "manufacturer",
            "countryOfOrigin",
            "releaseDate",
        ]

        for field_name in known_fields:
            value = data.get(field_name)

            if isinstance(value, dict):
                value = (
                    value.get("name")
                    or value.get("value")
                )

            value = self.clean_text(value)

            if value and field_name not in specifications:
                specifications[field_name] = value

            if len(specifications) >= self.MAX_SPECIFICATIONS:
                break

        return specifications

    # ---------------------------------------------------------
    # DESCRIPTION
    # ---------------------------------------------------------

    def _clean_description(self, value):
        if not value:
            return ""

        if isinstance(value, dict):
            value = (
                value.get("text")
                or value.get("value")
                or value.get("description")
                or ""
            )

        soup = BeautifulSoup(
            str(value),
            "html.parser",
        )

        for element in soup([
            "script",
            "style",
            "noscript",
        ]):
            element.decompose()

        text = soup.get_text(" ", strip=True)

        text = re.sub(
            r"\s+",
            " ",
            text,
        )

        text = re.sub(
            r"\?{2,}",
            "?",
            text,
        )

        return text.strip()

    # ---------------------------------------------------------
    # URLS AND SOURCE DETECTION
    # ---------------------------------------------------------

    def _resolve_url(self, value, page_url):
        if not value or isinstance(value, dict):
            return page_url

        try:
            absolute = urljoin(
                page_url,
                str(value).strip(),
            )

            parsed = urlsplit(absolute)

            if (
                parsed.scheme.lower() in ("http", "https")
                and parsed.hostname
                and not parsed.username
                and not parsed.password
            ):
                return absolute

        except (ValueError, TypeError):
            pass

        return page_url

    def _detect_source_platform(self, page_url):
        try:
            hostname = (
                urlsplit(page_url).hostname or ""
            ).lower()

            hostname = hostname.removeprefix("www.")

            if hostname == "jumia.com" or hostname.endswith(".jumia.com"):
                return "jumia"

            if hostname.endswith(".jumia.co.ke") or hostname == "jumia.co.ke":
                return "jumia"

            if "shopify" in hostname:
                return "shopify"

        except (ValueError, TypeError):
            pass

        return "unknown"

    # ---------------------------------------------------------
    # DEDUPLICATION
    # ---------------------------------------------------------

    def _get_identity(self, product):
        """
        Prefer supplier identifiers over product titles.

        JSON-LD @id is intentionally not used here because
        it frequently identifies the webpage rather than
        the actual product.
        """

        if product.sku:
            return ("sku", product.sku.lower())

        if product.external_id:
            return ("external_id", product.external_id.lower())

        if product.product_url:
            return ("url", product.product_url.lower())

        return ("title", product.title.lower())
