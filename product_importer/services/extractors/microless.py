
import json
import re
from decimal import Decimal, InvalidOperation
from html import unescape
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

from .base import BaseExtractor, ExtractedProduct


class MicrolessHTMLParser(HTMLParser):
    """Collect metadata, headings, images and JSON-LD scripts."""

    def __init__(self):
        super().__init__(convert_charrefs=True)

        self.meta = {}
        self.images = []
        self.jsonld_scripts = []

        self.title_parts = []
        self.h1_parts = []

        self.in_title = False
        self.in_h1 = False
        self.in_jsonld = False

        self.current_script = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)

        if tag == "meta":
            key = (
                attrs.get("property")
                or attrs.get("name")
                or attrs.get("itemprop")
            )

            value = attrs.get("content")

            if key and value:
                self.meta[key.lower()] = value.strip()

        elif tag == "img":
            src = (
                attrs.get("data-src")
                or attrs.get("data-original")
                or attrs.get("src")
            )

            if src:
                self.images.append(src.strip())

        elif tag == "title":
            self.in_title = True

        elif tag == "h1":
            self.in_h1 = True

        elif tag == "script":
            script_type = attrs.get("type", "").lower()

            if script_type == "application/ld+json":
                self.in_jsonld = True
                self.current_script = []

    def handle_endtag(self, tag):
        if tag == "title":
            self.in_title = False

        elif tag == "h1":
            self.in_h1 = False

        elif tag == "script" and self.in_jsonld:
            content = "".join(self.current_script).strip()

            if content:
                self.jsonld_scripts.append(content)

            self.current_script = []
            self.in_jsonld = False

    def handle_data(self, data):
        if self.in_title:
            self.title_parts.append(data)

        if self.in_h1:
            self.h1_parts.append(data)

        if self.in_jsonld:
            self.current_script.append(data)


class MicrolessExtractor(BaseExtractor):
    """
    Extract product information from accessible Microless product HTML.

    This extractor does not bypass website access restrictions.
    """

    name = "microless"

    def extract(self, html: str, page_url: str) -> list[ExtractedProduct]:
        if not html:
            return []

        hostname = (urlsplit(page_url).hostname or "").lower()

        if not (
            hostname == "microless.com"
            or hostname.endswith(".microless.com")
        ):
            return []

        parser = MicrolessHTMLParser()

        try:
            parser.feed(html)
        except Exception:
            return []

        structured_products = []

        for script in parser.jsonld_scripts:
            try:
                data = json.loads(script)
                structured_products.extend(
                    self._find_products(data)
                )
            except (ValueError, TypeError):
                continue

        product_data = (
            structured_products[0]
            if structured_products
            else {}
        )

        product = self._build_product(
            product_data=product_data,
            parser=parser,
            page_url=page_url,
        )

        if not product.title:
            return []

        return [product]

    def _find_products(self, data):
        """Find Product objects in JSON-LD, including @graph structures."""

        found = []

        if isinstance(data, list):
            for item in data:
                found.extend(self._find_products(item))

        elif isinstance(data, dict):
            item_type = data.get("@type", "")

            if isinstance(item_type, list):
                is_product = "Product" in item_type
            else:
                is_product = item_type == "Product"

            if is_product:
                found.append(data)

            if "@graph" in data:
                found.extend(self._find_products(data["@graph"]))

            for key in ("mainEntity", "mainEntityOfPage"):
                if key in data and isinstance(data[key], (dict, list)):
                    found.extend(self._find_products(data[key]))

        return found

    def _build_product(self, product_data, parser, page_url):
        meta = parser.meta

        title = (
            self._value(product_data.get("name"))
            or meta.get("og:title", "")
            or " ".join(parser.h1_parts)
            or " ".join(parser.title_parts)
        )

        description = (
            self._value(product_data.get("description"))
            or meta.get("og:description", "")
            or meta.get("description", "")
        )

        brand = self._extract_brand(product_data.get("brand"))

        sku = (
            self._value(product_data.get("sku"))
            or self._value(product_data.get("mpn"))
            or self._value(product_data.get("productID"))
        )

        price, currency, availability = self._extract_offer(
            product_data.get("offers")
        )

        image_urls = self._extract_images(
            product_data.get("image"),
            parser.images,
            meta.get("og:image"),
            page_url,
        )

        specifications = self._extract_specifications(product_data)

        category = self._value(product_data.get("category"))

        external_id = (
            self._value(product_data.get("productID"))
            or sku
        )

        return ExtractedProduct(
            title=self.clean_text(title),
            product_url=page_url,
            external_id=external_id,
            sku=sku,
            brand=self.clean_text(brand),
            category=self.clean_text(category),
            price=price,
            currency=currency,
            short_description=self.clean_text(description),
            description=self.clean_text(description),
            specifications=specifications,
            image_urls=image_urls,
            availability=availability,
            source_platform="microless",
            raw_data={
                "structured_product": product_data,
                "metadata": meta,
                "source": "microless",
            },
        )

    @staticmethod
    def _value(value):
        if isinstance(value, dict):
            return (
                value.get("name")
                or value.get("value")
                or value.get("@id")
                or ""
            )

        if isinstance(value, list):
            return ", ".join(
                str(MicrolessExtractor._value(item))
                for item in value
                if item
            )

        if value is None:
            return ""

        return str(value)

    def _extract_brand(self, value):
        return self._value(value)

    def _extract_offer(self, offers):
        if isinstance(offers, list):
            offers = offers[0] if offers else {}

        if not isinstance(offers, dict):
            return None, "", ""

        price_value = (
            offers.get("price")
            or offers.get("lowPrice")
        )

        currency = (
            offers.get("priceCurrency")
            or ""
        )

        availability = self._value(
            offers.get("availability")
        )

        price = None

        if price_value is not None:
            try:
                cleaned = re.sub(
                    r"[^0-9.]",
                    "",
                    str(price_value),
                )

                if cleaned:
                    price = Decimal(cleaned)
            except (InvalidOperation, ValueError):
                price = None

        return price, currency.upper(), availability

    def _extract_images(
        self,
        structured_images,
        html_images,
        og_image,
        page_url,
    ):
        candidates = []

        if structured_images:
            if isinstance(structured_images, str):
                candidates.append(structured_images)

            elif isinstance(structured_images, list):
                candidates.extend(structured_images)

        if og_image:
            candidates.append(og_image)

        candidates.extend(html_images)

        results = []
        seen = set()

        for candidate in candidates:
            if isinstance(candidate, dict):
                candidate = (
                    candidate.get("url")
                    or candidate.get("contentUrl")
                )

            if not candidate:
                continue

            candidate = urljoin(page_url, str(candidate).strip())

            parsed = urlsplit(candidate)

            if parsed.scheme not in ("http", "https"):
                continue

            if candidate in seen:
                continue

            seen.add(candidate)
            results.append(candidate)

            if len(results) >= 10:
                break

        return results

    def _extract_specifications(self, product_data):
        specifications = {}

        additional_properties = product_data.get(
            "additionalProperty",
            [],
        )

        if isinstance(additional_properties, dict):
            additional_properties = [additional_properties]

        if isinstance(additional_properties, list):
            for item in additional_properties:
                if not isinstance(item, dict):
                    continue

                name = self.clean_text(item.get("name"))
                value = self.clean_text(
                    self._value(item.get("value"))
                )

                if name and value:
                    specifications[name] = value

        return specifications
