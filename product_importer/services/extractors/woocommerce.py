
import json
import re
from decimal import Decimal, InvalidOperation
from typing import Any
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from .base import BaseExtractor, ExtractedProduct


class WooCommerceExtractor(BaseExtractor):
    name = "woocommerce"

    @staticmethod
    def _to_decimal(value):
        if value in (None, ""):
            return None

        try:
            cleaned = re.sub(r"[^\d.]", "", str(value))
            return Decimal(cleaned) if cleaned else None
        except (InvalidOperation, ValueError):
            return None

    @staticmethod
    def _plain_text(value):
        if not value:
            return ""

        soup = BeautifulSoup(str(value), "html.parser")
        return " ".join(soup.stripped_strings)

    @staticmethod
    def _get_image_urls(images, page_url):
        results = []

        if not isinstance(images, list):
            return results

        for image in images:
            if isinstance(image, str):
                image_url = image
            elif isinstance(image, dict):
                image_url = image.get("src") or image.get("url") or ""
            else:
                continue

            if not image_url:
                continue

            image_url = urljoin(page_url, image_url)

            if image_url not in results:
                results.append(image_url)

        return results

    @staticmethod
    def _get_categories(categories):
        if not isinstance(categories, list):
            return ""

        names = [
            item.get("name", "")
            for item in categories
            if isinstance(item, dict) and item.get("name")
        ]

        return ", ".join(names)

    @staticmethod
    def _get_specifications(attributes):
        specifications = {}

        if not isinstance(attributes, list):
            return specifications

        for attribute in attributes:
            if not isinstance(attribute, dict):
                continue

            name = attribute.get("name", "")
            options = attribute.get("options", [])

            if name and options:
                if isinstance(options, list):
                    specifications[name] = ", ".join(
                        str(option) for option in options
                    )
                else:
                    specifications[name] = str(options)

        return specifications

    def extract(self, html: str, page_url: str) -> list[ExtractedProduct]:
        """
        Accepts a WooCommerce REST API product dictionary,
        JSON string, or HTML page.

        REST API data must be obtained through permitted,
        authorised access.
        """

        if isinstance(html, dict):
            data = html

        else:
            try:
                data = json.loads(html)
            except (json.JSONDecodeError, TypeError):
                return self._extract_html(str(html), page_url)

        if isinstance(data, list):
            return [
                product
                for item in data
                if isinstance(item, dict)
                for product in self._extract_json(item, page_url)
            ]

        if not isinstance(data, dict):
            return []

        return self._extract_json(data, page_url)

    def _extract_json(self, data: dict[str, Any], page_url: str):
        name = self.clean_text(data.get("name"))

        if not name:
            return []

        product_url = data.get("permalink") or page_url

        description = self._plain_text(data.get("description"))
        short_description = self._plain_text(
            data.get("short_description")
        )

        sku = self.clean_text(data.get("sku"))

        brand = ""
        brands = data.get("brands", [])

        if isinstance(brands, list) and brands:
            first_brand = brands[0]

            if isinstance(first_brand, dict):
                brand = first_brand.get("name", "")

        if not brand:
            brand = self.clean_text(data.get("brand"))

        price = self._to_decimal(data.get("price"))

        if price is None:
            price = self._to_decimal(data.get("regular_price"))

        currency = (
            data.get("currency")
            or data.get("currency_code")
            or ""
        )

        images = self._get_image_urls(
            data.get("images", []),
            page_url
        )

        specifications = self._get_specifications(
            data.get("attributes", [])
        )

        availability = data.get("stock_status", "")

        if not availability:
            availability = "In stock" if data.get("in_stock") is True else (
                "Out of stock" if data.get("in_stock") is False else "Unknown"
            )

        specifications["SKU"] = sku if sku else ""

        return [
            ExtractedProduct(
                title=name,
                product_url=product_url,
                external_id=str(data.get("id", "")),
                sku=sku,
                brand=brand,
                category=self._get_categories(data.get("categories", [])),
                price=price,
                currency=currency,
                short_description=short_description[:300],
                description=description,
                specifications=specifications,
                image_urls=images,
                availability=str(availability),
                source_platform="woocommerce",
                raw_data=data,
            )
        ]

    def _extract_html(self, html: str, page_url: str):
        """
        Fallback for ordinary WooCommerce product HTML.
        Uses the generic HTML extractor.
        """

        from .html_extractor import HTMLExtractor

        products = HTMLExtractor().extract(html, page_url)

        for product in products:
            product.source_platform = "woocommerce"

        return products
