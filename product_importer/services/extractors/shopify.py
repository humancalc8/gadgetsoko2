
import json
from decimal import Decimal, InvalidOperation
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from .base import BaseExtractor, ExtractedProduct


class ShopifyExtractor(BaseExtractor):
    """
    Extract products from Shopify product JSON responses.

    The caller must obtain the JSON through an authorised,
    publicly accessible storefront endpoint or API.

    This extractor does not perform network requests.
    """

    name = "shopify"

    def extract(self, html, page_url):
        """
        Accepts a Shopify product JSON response as a string.

        Also accepts an HTML document containing Shopify product
        JSON in a script element with id='ProductJson'.
        """

        data = self._parse_input(html)

        if not data:
            return []

        # Some responses wrap the product in a product key.
        if isinstance(data, dict) and isinstance(data.get("product"), dict):
            data = data["product"]

        if not isinstance(data, dict) or not data.get("title"):
            return []

        product = self._parse_product(data, page_url)

        return [product] if product else []

    def _parse_input(self, content):
        if not content:
            return None

        if isinstance(content, dict):
            return content

        try:
            return json.loads(content)
        except (json.JSONDecodeError, TypeError):
            pass

        soup = BeautifulSoup(content, "html.parser")

        script = soup.find(
            "script",
            attrs={"id": "ProductJson"}
        )

        if script:
            try:
                return json.loads(script.string or script.get_text())
            except (json.JSONDecodeError, TypeError):
                return None

        return None

    def _parse_product(self, data, page_url):
        title = self.clean_text(data.get("title"))

        if not title:
            return None

        variants = data.get("variants") or []
        variant = variants[0] if variants else {}

        if not isinstance(variant, dict):
            variant = {}

        price = self._decimal(
            variant.get("price")
            or data.get("price")
        )

        currency = (
            data.get("currency")
            or variant.get("currency")
            or ""
        )

        images = self._extract_images(data, page_url)

        description = self._clean_html(
            data.get("body_html", "")
        )

        options = self._extract_options(data)

        specifications = {
            "Product type": self.clean_text(
                data.get("product_type", "")
            ),
            "Vendor": self.clean_text(
                data.get("vendor", "")
            ),
            "Tags": ", ".join(
                str(tag) for tag in data.get("tags", [])
            ) if isinstance(data.get("tags"), list)
            else self.clean_text(data.get("tags", "")),
            "Variants": len(variants),
        }

        specifications.update(options)

        specifications = {
            key: value
            for key, value in specifications.items()
            if value not in ("", None, 0)
        }

        product_url = data.get("url")

        if product_url:
            product_url = urljoin(page_url, str(product_url))
        else:
            handle = data.get("handle")

            product_url = (
                urljoin(page_url, f"/products/{handle}")
                if handle
                else page_url
            )

        return ExtractedProduct(
            title=title,
            product_url=product_url,
            external_id=str(data.get("id", "")),
            sku=self.clean_text(variant.get("sku")),
            brand=self.clean_text(data.get("vendor")),
            category=self.clean_text(data.get("product_type")),
            price=price,
            currency=self.clean_text(currency),
            short_description=description[:300],
            description=description,
            specifications=specifications,
            image_urls=images,
            availability=(
                "In stock"
                if variant.get("available")
                else "Out of stock"
            ),
            source_platform="shopify",
            raw_data=data,
        )

    def _decimal(self, value):
        if value is None:
            return None

        try:
            return Decimal(str(value).replace(",", "").strip())
        except (InvalidOperation, ValueError):
            return None

    def _clean_html(self, value):
        if not value:
            return ""

        soup = BeautifulSoup(str(value), "html.parser")

        for element in soup.select("script, style"):
            element.decompose()

        return self.clean_text(
            soup.get_text(" ", strip=True)
        )

    def _extract_images(self, data, page_url):
        images = []
        seen = set()

        candidates = data.get("images", [])

        if not isinstance(candidates, list):
            candidates = []

        for image in candidates:
            if isinstance(image, dict):
                image = image.get("src") or image.get("url")

            if not isinstance(image, str):
                continue

            image_url = urljoin(page_url, image)

            if image_url not in seen:
                seen.add(image_url)
                images.append(image_url)

        featured = data.get("featured_image")

        if isinstance(featured, str):
            featured_url = urljoin(page_url, featured)

            if featured_url not in seen:
                images.insert(0, featured_url)

        return images[:30]

    def _extract_options(self, data):
        result = {}

        options = data.get("options", [])

        if not isinstance(options, list):
            return result

        for option in options:
            if not isinstance(option, dict):
                continue

            name = self.clean_text(option.get("name"))
            values = option.get("values", [])

            if name and isinstance(values, list):
                result[name] = ", ".join(
                    str(value) for value in values
                )

        return result
