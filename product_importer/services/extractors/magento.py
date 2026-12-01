
import json
from decimal import Decimal, InvalidOperation
from typing import Any
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from .base import BaseExtractor, ExtractedProduct


class MagentoExtractor(BaseExtractor):
    name = "magento"

    @staticmethod
    def _decimal(value):
        if value in (None, ""):
            return None

        try:
            return Decimal(str(value).replace(",", "").strip())
        except (InvalidOperation, ValueError):
            return None

    @staticmethod
    def _text(value):
        if value is None:
            return ""

        if isinstance(value, list):
            value = " ".join(str(item) for item in value)

        return " ".join(BeautifulSoup(
            str(value), "html.parser"
        ).stripped_strings)

    @staticmethod
    def _attribute_map(attributes):
        result = {}

        if not isinstance(attributes, list):
            return result

        for attribute in attributes:
            if not isinstance(attribute, dict):
                continue

            name = attribute.get("attribute_code") or attribute.get("name")
            value = attribute.get("value")

            if value is None:
                value = attribute.get("frontend_value")

            if name and value not in (None, ""):
                if isinstance(value, list):
                    value = ", ".join(map(str, value))

                result[str(name).replace("_", " ").title()] = str(value)

        return result

    @staticmethod
    def _images(data, page_url):
        images = []
        media_gallery = data.get("media_gallery_entries", [])

        if isinstance(media_gallery, list):
            for item in media_gallery:
                if not isinstance(item, dict):
                    continue

                file_path = item.get("file")

                if file_path:
                    images.append(
                        urljoin(page_url, file_path)
                    )

        custom_attributes = data.get("custom_attributes", [])

        if isinstance(custom_attributes, list):
            for item in custom_attributes:
                if not isinstance(item, dict):
                    continue

                if item.get("attribute_code") in (
                    "image", "small_image", "thumbnail"
                ):
                    value = item.get("value")

                    if value and str(value) not in ("no_selection", ""):
                        images.append(urljoin(page_url, str(value)))

        unique = []

        for image in images:
            if image not in unique:
                unique.append(image)

        return unique

    def extract(self, html: str, page_url: str) -> list[ExtractedProduct]:
        if isinstance(html, dict):
            data = html
        else:
            try:
                data = json.loads(html)
            except (json.JSONDecodeError, TypeError):
                return self._extract_html(str(html), page_url)

        if isinstance(data, list):
            products = []

            for item in data:
                if isinstance(item, dict):
                    products.extend(self._extract_json(item, page_url))

            return products

        if not isinstance(data, dict):
            return []

        # Magento REST product search responses can wrap products
        # inside an items array.
        if isinstance(data.get("items"), list):
            return self.extract(data["items"], page_url)

        return self._extract_json(data, page_url)

    def _extract_json(self, data: dict[str, Any], page_url: str):
        name = self._text(data.get("name"))

        if not name:
            return []

        sku = self._text(data.get("sku"))

        custom_attributes = self._attribute_map(
            data.get("custom_attributes", [])
        )

        specifications = dict(custom_attributes)

        specifications.update(
            self._attribute_map(data.get("extension_attributes", {}).get(
                "configurable_product_options", []
            ))
        )

        price = self._decimal(data.get("price"))

        description = self._text(
            custom_attributes.get("Description")
            or data.get("description")
        )

        short_description = self._text(
            custom_attributes.get("Short Description")
            or data.get("short_description")
        )

        brand = (
            custom_attributes.get("Manufacturer")
            or custom_attributes.get("Brand")
            or ""
        )

        category = custom_attributes.get("Category", "")

        stock = data.get("extension_attributes", {}).get(
            "stock_item", {}
        )

        if not isinstance(stock, dict):
            stock = {}

        if stock.get("is_in_stock") is True:
            availability = "In stock"
        elif stock.get("is_in_stock") is False:
            availability = "Out of stock"
        else:
            availability = "Unknown"

        specifications["SKU"] = sku

        return [
            ExtractedProduct(
                title=name,
                product_url=data.get("product_url") or page_url,
                external_id=sku,
                sku=sku,
                brand=brand,
                category=category,
                price=price,
                currency=data.get("currency", ""),
                short_description=short_description[:300],
                description=description,
                specifications=specifications,
                image_urls=self._images(data, page_url),
                availability=availability,
                source_platform="magento",
                raw_data=data,
            )
        ]

    def _extract_html(self, html: str, page_url: str):
        from .html_extractor import HTMLExtractor

        products = HTMLExtractor().extract(html, page_url)

        for product in products:
            product.source_platform = "magento"

        return products
