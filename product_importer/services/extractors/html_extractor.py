
import re
from decimal import Decimal, InvalidOperation
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

from .base import BaseExtractor, ExtractedProduct


class HTMLExtractor(BaseExtractor):
    """
    Fallback extractor for ordinary HTML product pages.

    Uses common e-commerce selectors and semantic HTML attributes.
    """

    name = "html"

    TITLE_SELECTORS = [
        "h1.product_title",
        "h1.product-title",
        ".product_title",
        ".product-title",
        "[itemprop='name']",
        "h1",
    ]

    PRICE_SELECTORS = [
        "[itemprop='price']",
        ".woocommerce-Price-amount",
        ".price",
        ".product-price",
        ".price-box .price",
        ".current-price",
        "[data-product-price]",
    ]

    DESCRIPTION_SELECTORS = [
        "#tab-description",
        ".woocommerce-Tabs-panel--description",
        "#description",
        ".product-description",
        ".product__description",
        ".product-description-content",
        "[itemprop='description']",
    ]

    SHORT_DESCRIPTION_SELECTORS = [
        ".woocommerce-product-details__short-description",
        ".short-description",
        ".product-short-description",
        ".product__short-description",
        ".product-summary",
    ]

    IMAGE_SELECTORS = [
        ".woocommerce-product-gallery img",
        ".product-gallery img",
        ".product-images img",
        ".product-image img",
        ".product__media img",
        ".product-media img",
        "[itemprop='image']",
        "img[data-large_image]",
        "img[data-zoom-image]",
    ]

    SKU_SELECTORS = [
        ".sku",
        "[itemprop='sku']",
        "[data-product-sku]",
        ".product-sku",
    ]

    BRAND_SELECTORS = [
        "[itemprop='brand']",
        ".product-brand",
        ".brand-name",
        ".product__brand",
        ".brand",
    ]

    CATEGORY_SELECTORS = [
        ".posted_in a",
        ".product-category a",
        ".product-categories a",
        ".breadcrumb a",
    ]

    def extract(self, html, page_url):
        soup = BeautifulSoup(html, "html.parser")

        # Remove elements that commonly contain unrelated content.
        for element in soup.select(
            "script, style, noscript, iframe, svg, nav, footer, header"
        ):
            element.decompose()

        title = self._first_text(soup, self.TITLE_SELECTORS)

        if not title:
            title = self._meta_content(
                soup,
                [
                    ("property", "og:title"),
                    ("name", "twitter:title"),
                ]
            )

        if not title:
            return []

        short_description = self._first_text(
            soup,
            self.SHORT_DESCRIPTION_SELECTORS
        )

        description = self._first_text(
            soup,
            self.DESCRIPTION_SELECTORS
        )

        if not description:
            description = self._meta_content(
                soup,
                [
                    ("property", "og:description"),
                    ("name", "description"),
                ]
            )

        if not short_description and description:
            short_description = description[:300]

        price, currency = self._extract_price(soup)

        sku = self._first_text(soup, self.SKU_SELECTORS)

        brand = self._first_text(soup, self.BRAND_SELECTORS)

        category = self._first_text(
            soup,
            self.CATEGORY_SELECTORS
        )

        images = self._extract_images(soup, page_url)

        specifications = self._extract_specifications(soup)

        availability = self._extract_availability(soup)

        product = ExtractedProduct(
            title=title,
            product_url=page_url,
            sku=sku,
            brand=brand,
            category=category,
            price=price,
            currency=currency,
            short_description=short_description,
            description=description,
            specifications=specifications,
            image_urls=images,
            availability=availability,
            source_platform="unknown",
            raw_data={
                "extractor": self.name,
                "page_url": page_url,
            },
        )

        return [product]

    def _first_text(self, soup, selectors):
        for selector in selectors:
            element = soup.select_one(selector)

            if not element:
                continue

            value = (
                element.get("content")
                or element.get("data-price")
                or element.get_text(" ", strip=True)
            )

            value = self.clean_text(value)

            if value:
                return value

        return ""

    def _meta_content(self, soup, selectors):
        for attribute, value in selectors:
            element = soup.find("meta", attrs={attribute: value})

            if element and element.get("content"):
                return self.clean_text(element["content"])

        return ""

    def _extract_price(self, soup):
        for selector in self.PRICE_SELECTORS:
            element = soup.select_one(selector)

            if not element:
                continue

            raw_price = (
                element.get("content")
                or element.get("data-product-price")
                or element.get("data-price")
                or element.get_text(" ", strip=True)
            )

            price = self._parse_decimal(raw_price)

            if price is None:
                continue

            currency = (
                element.get("data-currency")
                or element.get("data-currency-code")
                or ""
            )

            if not currency:
                currency = self._detect_currency(raw_price)

            return price, currency

        # Last resort: use structured price metadata.
        meta_price = soup.find(
            "meta",
            attrs={"property": "product:price:amount"}
        )

        if meta_price:
            price = self._parse_decimal(
                meta_price.get("content", "")
            )

            currency_meta = soup.find(
                "meta",
                attrs={"property": "product:price:currency"}
            )

            currency = (
                currency_meta.get("content", "")
                if currency_meta else ""
            )

            return price, currency

        return None, ""

    def _parse_decimal(self, value):
        if not value:
            return None

        value = str(value).replace(",", "").strip()

        match = re.search(r"\d+(?:\.\d{1,4})?", value)

        if not match:
            return None

        try:
            return Decimal(match.group())
        except InvalidOperation:
            return None

    def _detect_currency(self, value):
        value = str(value).upper()

        currency_patterns = [
            (r"\bKES\b|KSH|K\.SH", "KES"),
            (r"\bUSD\b|US\$", "USD"),
            (r"\bGBP\b|£", "GBP"),
            (r"\bEUR\b|€", "EUR"),
            (r"\bNGN\b|₦", "NGN"),
            (r"\bZAR\b", "ZAR"),
            (r"\bUGX\b", "UGX"),
            (r"\bTZS\b", "TZS"),
            (r"\bAED\b", "AED"),
            (r"\bINR\b|₹", "INR"),
        ]

        for pattern, currency in currency_patterns:
            if re.search(pattern, value):
                return currency

        return ""

    def _extract_images(self, soup, page_url):
        images = []
        seen = set()

        for selector in self.IMAGE_SELECTORS:
            for element in soup.select(selector):
                candidates = [
                    element.get("data-large_image"),
                    element.get("data-zoom-image"),
                    element.get("data-src"),
                    element.get("data-lazy-src"),
                    element.get("data-original"),
                    element.get("src"),
                ]

                srcset = element.get("data-srcset") or element.get("srcset")

                if srcset:
                    candidates.extend(
                        self._best_srcset_candidate(srcset)
                    )

                for candidate in candidates:
                    if not candidate:
                        continue

                    image_url = urljoin(
                        page_url,
                        candidate.strip()
                    )

                    parsed = urlparse(image_url)

                    if parsed.scheme not in ("http", "https"):
                        continue

                    if image_url in seen:
                        continue

                    if self._is_unwanted_image(image_url, element):
                        continue

                    seen.add(image_url)
                    images.append(image_url)

                    break

        return images[:20]

    def _best_srcset_candidate(self, srcset):
        candidates = []

        for item in srcset.split(","):
            parts = item.strip().split()

            if parts:
                candidates.append(parts[0])

        return candidates[-1:] if candidates else []

    def _is_unwanted_image(self, image_url, element):
        url = image_url.lower()

        unwanted_terms = [
            "logo",
            "banner",
            "favicon",
            "icon",
            "avatar",
            "placeholder",
            "payment",
            "shipping",
            "social",
        ]

        alt = (element.get("alt") or "").lower()
        classes = " ".join(element.get("class", [])).lower()

        combined = f"{url} {alt} {classes}"

        if any(term in combined for term in unwanted_terms):
            return True

        if element.get("width") == "1" or element.get("height") == "1":
            return True

        return False

    def _extract_specifications(self, soup):
        specifications = {}

        # HTML tables.
        for table in soup.select(
            ".woocommerce-product-attributes, "
            ".product-attributes, "
            ".product-specifications, "
            ".specifications, "
            ".product-details table, "
            "table"
        ):
            for row in table.select("tr"):
                cells = row.find_all(["th", "td"], recursive=False)

                if len(cells) < 2:
                    continue

                key = self.clean_text(
                    cells[0].get_text(" ", strip=True)
                )

                value = self.clean_text(
                    cells[1].get_text(" ", strip=True)
                )

                if key and value and len(key) <= 120:
                    specifications[key] = value

        # Definition lists.
        for dl in soup.select(
            ".product-specifications dl, "
            ".specifications dl, "
            "dl"
        ):
            terms = dl.find_all("dt")
            values = dl.find_all("dd")

            for term, value in zip(terms, values):
                key = self.clean_text(
                    term.get_text(" ", strip=True)
                )

                val = self.clean_text(
                    value.get_text(" ", strip=True)
                )

                if key and val:
                    specifications[key] = val

        # Common key-value specification lists.
        for row in soup.select(
            ".woocommerce-product-attributes-item, "
            ".product-specification, "
            ".specification-item"
        ):
            key_element = row.select_one(
                ".woocommerce-product-attributes-item__label, "
                ".label, .name, strong"
            )

            value_element = row.select_one(
                ".woocommerce-product-attributes-item__value, "
                ".value"
            )

            if key_element and value_element:
                key = self.clean_text(
                    key_element.get_text(" ", strip=True)
                )

                value = self.clean_text(
                    value_element.get_text(" ", strip=True)
                )

                if key and value:
                    specifications[key] = value

        return specifications

    def _extract_availability(self, soup):
        element = soup.select_one(
            "[itemprop='availability'], "
            ".stock, "
            ".stock-status, "
            ".availability, "
            ".product-availability"
        )

        if not element:
            return ""

        return self.clean_text(
            element.get("href")
            or element.get("content")
            or element.get_text(" ", strip=True)
        )
