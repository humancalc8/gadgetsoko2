
import json
import re
from decimal import Decimal, InvalidOperation
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

from .base import BaseExtractor, ExtractedProduct


class JSONLDExtractor(BaseExtractor):
    """
    Extract Schema.org Product information from JSON-LD scripts.
    Uses page metadata and product image markup as image fallbacks.
    """

    name = "jsonld"

    def extract(self, html, page_url):
        soup = BeautifulSoup(html, "html.parser")

        products = []
        seen = set()

        scripts = soup.find_all(
            "script",
            attrs={"type": re.compile(r"application/ld\+json", re.I)}
        )

        for script in scripts:
            raw_json = script.string or script.get_text()

            if not raw_json or not raw_json.strip():
                continue

            try:
                data = json.loads(raw_json)
            except (json.JSONDecodeError, TypeError):
                continue

            for item in self._find_products(data):
                product = self._parse_product(item, page_url)

                if not product or not product.title:
                    continue

                # Supplement JSON-LD images with actual page images.
                if not product.image_urls:
                    product.image_urls = self._extract_page_images(
                        soup,
                        page_url
                    )

                identity = (
                    product.external_id
                    or product.sku
                    or product.product_url
                    or product.title
                )

                if identity in seen:
                    continue

                seen.add(identity)
                products.append(product)

        return products

    def _find_products(self, data):
        """
        Recursively locate Product objects in JSON-LD,
        including objects inside @graph and arrays.
        """

        found = []

        if isinstance(data, list):
            for item in data:
                found.extend(self._find_products(item))

        elif isinstance(data, dict):
            types = data.get("@type", [])

            if isinstance(types, str):
                types = [types]

            if any(
                str(item).lower().endswith("product")
                for item in types
            ):
                found.append(data)

            for key, value in data.items():
                if key != "@type":
                    found.extend(self._find_products(value))

        return found

    def _parse_product(self, data, page_url):
        title = self.clean_text(data.get("name"))

        if not title:
            return None

        offers = data.get("offers", {})

        if isinstance(offers, list):
            offers = offers[0] if offers else {}

        if not isinstance(offers, dict):
            offers = {}

        price, currency = self._extract_price(offers)

        brand = data.get("brand", "")

        if isinstance(brand, dict):
            brand = brand.get("name", "")

        brand = self.clean_text(brand)

        images = self._extract_images(
            data.get("image", []),
            page_url
        )

        description = self._clean_description(
            data.get("description", "")
        )

        specifications = self._extract_properties(data)

        product_url = data.get("url") or page_url
        product_url = urljoin(page_url, str(product_url))

        if urlparse(product_url).scheme not in ("http", "https"):
            product_url = page_url

        category = data.get("category", "")

        if isinstance(category, list):
            category = " / ".join(
                self.clean_text(item) for item in category
            )

        elif isinstance(category, dict):
            category = self.clean_text(category.get("name", ""))

        availability = offers.get("availability", "")

        if "/" in str(availability):
            availability = str(availability).rsplit("/", 1)[-1]

        return ExtractedProduct(
            title=title,
            product_url=product_url,
            external_id=str(data.get("@id", "")),
            sku=self.clean_text(data.get("sku")),
            brand=brand,
            category=self.clean_text(category),
            price=price,
            currency=currency,
            description=description,
            specifications=specifications,
            image_urls=images,
            availability=self.clean_text(availability),
            source_platform="unknown",
            raw_data=data,
        )

    def _extract_price(self, offers):
        price = offers.get("price")
        currency = offers.get("priceCurrency", "")

        if price is None:
            specification = offers.get("priceSpecification", {})

            if isinstance(specification, list):
                specification = specification[0] if specification else {}

            if isinstance(specification, dict):
                price = specification.get("price")
                currency = (
                    currency
                    or specification.get("priceCurrency", "")
                )

        if price is None:
            return None, self.clean_text(currency)

        try:
            clean_price = str(price).replace(",", "").strip()
            return Decimal(clean_price), self.clean_text(currency)

        except (InvalidOperation, ValueError):
            return None, self.clean_text(currency)

    
    def _extract_images(self, value, page_url):
        """
        Extract images from JSON-LD strings, lists and ImageObjects.
        Supports contentUrl and thumbnailUrl arrays.
        """

        if isinstance(value, (str, dict)):
            value = [value]

        images = []

        for item in value or []:
            if isinstance(item, dict):
                nested_images = (
                    item.get("contentUrl")
                    or item.get("url")
                    or item.get("@id")
                    or item.get("thumbnailUrl")
                )

                if isinstance(nested_images, str):
                    nested_images = [nested_images]

                if isinstance(nested_images, list):
                    for nested_image in nested_images:
                        images.extend(
                            self._extract_images(nested_image, page_url)
                        )

                continue

            if not isinstance(item, str):
                continue

            image_url = urljoin(page_url, item.strip())
            parsed = urlparse(image_url)

            if parsed.scheme not in ("http", "https"):
                continue

            if parsed.path.lower().endswith(
                (".jpg", ".jpeg", ".png", ".webp")
            ):
                if image_url not in images:
                    images.append(image_url)

        return images


    def _extract_page_images(self, soup, page_url):
        """
        Find product images in page metadata and image elements.
        Excludes SVGs, tracking pixels and unrelated promotional assets.
        """

        candidates = []

        # Open Graph and Twitter product image metadata.
        for meta in soup.find_all("meta"):
            key = (
                meta.get("property")
                or meta.get("name")
                or ""
            ).lower()

            if key in (
                "og:image",
                "og:image:url",
                "twitter:image",
                "twitter:image:src",
            ):
                value = meta.get("content")

                if value:
                    candidates.append(value)

        # Product gallery images and lazy-loaded images.
        for img in soup.find_all("img"):
            for attribute in (
                "data-src",
                "data-lazy-src",
                "data-original",
                "src",
            ):
                value = img.get(attribute)

                if value:
                    candidates.append(value)

            # Some sites store multiple image URLs in srcset.
            for attribute in ("srcset", "data-srcset"):
                srcset = img.get(attribute, "")

                for entry in srcset.split(","):
                    parts = entry.strip().split()

                    if parts:
                        candidates.append(parts[0])

        images = []
        seen_paths = set()

        for candidate in candidates:
            if not isinstance(candidate, str):
                continue

            candidate = candidate.strip()

            if not candidate or candidate.startswith("data:"):
                continue

            image_url = urljoin(page_url, candidate)
            parsed = urlparse(image_url)

            if parsed.scheme not in ("http", "https"):
                continue

            path = parsed.path.lower()

            if not path.endswith((".jpg", ".jpeg", ".png", ".webp")):
                continue

            # Jumia product gallery images use /product/ in their path.
            # This excludes its unrelated campaign banners and icons.
            if "jumia." in parsed.netloc.lower():
                if "/product/" not in path:
                    continue

            # Exclude tiny tracking and placeholder images.
            if any(
                marker in path
                for marker in ("placeholder", "blank", "pixel", "tracking")
            ):
                continue

            # Keep one URL per underlying image, preferring the largest
            # available image encountered first.
            identity = path

            if identity in seen_paths:
                continue

            seen_paths.add(identity)
            images.append(image_url)

            if len(images) >= 20:
                break

        return images

    def _extract_properties(self, data):
        """
        Extract additionalProperty values and useful product
        attributes without copying the entire JSON-LD document.
        """

        specifications = {}

        properties = data.get("additionalProperty", [])

        if isinstance(properties, dict):
            properties = [properties]

        for item in properties:
            if not isinstance(item, dict):
                continue

            name = self.clean_text(item.get("name"))
            value = item.get("value")

            if name and value is not None:
                specifications[name] = self.clean_text(value)

        for key in (
            "model",
            "color",
            "material",
            "weight",
            "width",
            "height",
            "depth",
            "size",
        ):
            value = data.get(key)

            if value is not None:
                specifications[key] = self.clean_text(value)

        return specifications

    def _clean_description(self, value):
        if not value:
            return ""

        soup = BeautifulSoup(str(value), "html.parser")
        text = soup.get_text(" ", strip=True)

        # Remove repeated question-mark placeholders sometimes
        # produced when source descriptions contain unsupported symbols.
        text = re.sub(r"\?{2,}", " ", text)

        return self.clean_text(text)
