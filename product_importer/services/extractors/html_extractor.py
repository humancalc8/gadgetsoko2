
import json
import logging
import re

from decimal import Decimal, InvalidOperation
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

from .base import BaseExtractor, ExtractedProduct


logger = logging.getLogger(__name__)


class HTMLExtractor(BaseExtractor):
    """
    Fallback extractor for ordinary HTML product pages.

    Extracts:
    - Product name, price and currency
    - SKU, brand and category
    - Product descriptions
    - Primary and gallery images
    - Product specifications
    - Colour variations
    - Explicit numeric stock quantities
    - Product availability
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
        ".product-price",
        ".price-box .price",
        ".current-price",
        "[data-product-price]",
        ".price",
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
        ".woocommerce-product-gallery__image img",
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

    STOCK_SELECTORS = [
        "[itemprop='inventoryLevel']",
        "[itemprop='inventoryQuantity']",
        "[data-stock-quantity]",
        "[data-inventory-quantity]",
        "[data-stock]",
        ".stock-quantity",
        ".inventory-quantity",
    ]

    AVAILABILITY_SELECTORS = [
        "[itemprop='availability']",
        ".stock",
        ".stock-status",
        ".availability",
        ".product-availability",
    ]

    MAX_IMAGES = 20
    MAX_SPECIFICATIONS = 100

    # ---------------------------------------------------------
    # MAIN EXTRACTION
    # ---------------------------------------------------------

    def extract(self, html, page_url):
        if not isinstance(html, str) or not html.strip():
            return []

        soup = BeautifulSoup(html, "html.parser")

        script_contents = [
            script.string or script.get_text(" ", strip=True)
            for script in soup.find_all("script")
            if script.get_text(strip=True)
        ]

        title = self._first_text(
            soup,
            self.TITLE_SELECTORS,
        )

        if not title:
            title = self._meta_content(
                soup,
                [
                    ("property", "og:title"),
                    ("name", "twitter:title"),
                ],
            )

        if not title:
            return []

        short_description = self._first_text(
            soup,
            self.SHORT_DESCRIPTION_SELECTORS,
        )

        description = self._first_text(
            soup,
            self.DESCRIPTION_SELECTORS,
        )

        if not description:
            description = self._meta_content(
                soup,
                [
                    ("property", "og:description"),
                    ("name", "description"),
                ],
            )

        if not short_description and description:
            short_description = description[:300]

        price, currency = self._extract_price(soup)

        sku = self._first_text(
            soup,
            self.SKU_SELECTORS,
        )

        brand = self._first_text(
            soup,
            self.BRAND_SELECTORS,
        )

        category = self._extract_category(soup)

        images = self._extract_images(
            soup,
            page_url,
        )

        specifications = self._extract_specifications(
            soup
        )

        colours = self._extract_colours(
            soup,
            script_contents,
        )

        if colours:
            specifications["Color"] = ", ".join(colours)

        stock = self._extract_stock(soup)

        availability = self._extract_availability(soup)

        product = ExtractedProduct(
            title=title,
            product_url=page_url,
            external_id=sku,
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
            raw_data={
                "extractor": self.name,
                "page_url": page_url,
                "extracted_colours": colours,
                "stock_extracted": stock is not None,
            },
        )

        return [product]

    # ---------------------------------------------------------
    # TEXT HELPERS
    # ---------------------------------------------------------

    def _first_text(self, soup, selectors):
        for selector in selectors:
            element = soup.select_one(selector)

            if not element:
                continue

            value = (
                element.get("content")
                or element.get("data-price")
                or element.get("data-value")
                or element.get_text(" ", strip=True)
            )

            value = self.clean_text(value)

            if value:
                return value

        return ""

    def _meta_content(self, soup, selectors):
        for attribute, value in selectors:
            element = soup.find(
                "meta",
                attrs={attribute: value},
            )

            if element and element.get("content"):
                return self.clean_text(
                    element["content"]
                )

        return ""

    # ---------------------------------------------------------
    # PRICE AND CURRENCY
    # ---------------------------------------------------------

    def _extract_price(self, soup):
        for selector in self.PRICE_SELECTORS:
            elements = soup.select(selector)

            for element in elements:
                raw_price = (
                    element.get("content")
                    or element.get("data-product-price")
                    or element.get("data-price")
                    or element.get_text(" ", strip=True)
                )

                price = self._parse_decimal(raw_price)

                if price is None or price <= 0:
                    continue

                currency = (
                    element.get("data-currency")
                    or element.get("data-currency-code")
                    or ""
                )

                if not currency:
                    currency = self._detect_currency(
                        raw_price
                    )

                return price, currency

        # Open Graph price metadata.
        meta_price = soup.find(
            "meta",
            attrs={"property": "product:price:amount"},
        )

        if meta_price:
            price = self._parse_decimal(
                meta_price.get("content", "")
            )

            currency_meta = soup.find(
                "meta",
                attrs={"property": "product:price:currency"},
            )

            currency = (
                currency_meta.get("content", "")
                if currency_meta
                else ""
            )

            if price is not None and price > 0:
                return price, currency.upper()

        return None, ""

    def _parse_decimal(self, value):
        if value is None or isinstance(value, bool):
            return None

        value = str(value).strip()

        if not value:
            return None

        # Remove common currency symbols and separators.
        cleaned = re.sub(
            r"[^\d.,]",
            "",
            value,
        )

        if not cleaned:
            return None

        # Do not interpret multiple decimal separators blindly.
        if cleaned.count(".") > 1:
            return None

        if "," in cleaned:
            # Treat comma as thousands separator where appropriate.
            if re.fullmatch(r"\d{1,3}(,\d{3})+(\.\d+)?", cleaned):
                cleaned = cleaned.replace(",", "")
            elif "." not in cleaned and re.fullmatch(
                r"\d+,\d{1,2}",
                cleaned,
            ):
                cleaned = cleaned.replace(",", ".")
            else:
                return None

        try:
            result = Decimal(cleaned)

            if not result.is_finite():
                return None

            return result

        except (InvalidOperation, ValueError, TypeError):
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

    # ---------------------------------------------------------
    # PRODUCT IMAGES
    # ---------------------------------------------------------

    def _extract_images(self, soup, page_url):
        images = []
        seen = set()

        def add_image(candidate, element=None):
            if not candidate:
                return False

            candidate = str(candidate).strip()

            if not candidate or candidate.startswith("data:"):
                return False

            try:
                image_url = urljoin(
                    page_url,
                    candidate,
                )

                parsed = urlsplit(image_url)

                if (
                    parsed.scheme.lower() not in ("http", "https")
                    or not parsed.hostname
                    or parsed.username
                    or parsed.password
                ):
                    return False

            except (ValueError, TypeError):
                return False

            if image_url in seen:
                return False

            if element and self._is_unwanted_image(
                image_url,
                element,
            ):
                return False

            seen.add(image_url)
            images.append(image_url)

            return True

        priority_selectors = [
            ".woocommerce-product-gallery__image img",
            ".woocommerce-product-gallery img",
            ".product-gallery .product-image img",
            ".product-gallery img",
            ".product__media img",
            ".product-media img",
        ]

        # First: actual product gallery.
        for selector in priority_selectors:
            for element in soup.select(selector):
                for candidate in self._image_candidates(element):
                    if add_image(candidate, element):
                        break

                    if len(images) >= self.MAX_IMAGES:
                        return images

        # Second: Open Graph image if no gallery was found.
        if not images:
            meta_image = soup.find(
                "meta",
                attrs={"property": "og:image"},
            )

            if meta_image:
                add_image(meta_image.get("content"))

        # Third: remaining product image selectors.
        for selector in self.IMAGE_SELECTORS:
            for element in soup.select(selector):
                for candidate in self._image_candidates(element):
                    if add_image(candidate, element):
                        break

                    if len(images) >= self.MAX_IMAGES:
                        return images

        return images[:self.MAX_IMAGES]

    def _image_candidates(self, element):
        candidates = [
            element.get("data-large_image"),
            element.get("data-zoom-image"),
            element.get("data-src"),
            element.get("data-lazy-src"),
            element.get("data-original"),
            element.get("src"),
        ]

        srcset = (
            element.get("data-srcset")
            or element.get("srcset")
        )

        if srcset:
            candidates.extend(
                self._best_srcset_candidate(srcset)
            )

        return [
            candidate
            for candidate in candidates
            if candidate
        ]

    def _best_srcset_candidate(self, srcset):
        candidates = []

        for item in srcset.split(","):
            parts = item.strip().split()

            if not parts:
                continue

            url = parts[0]
            width = 0

            if len(parts) > 1:
                match = re.search(
                    r"(\d+)w",
                    parts[1],
                )

                if match:
                    width = int(match.group(1))

            candidates.append((width, url))

        if not candidates:
            return []

        candidates.sort(
            key=lambda item: item[0]
        )

        return [candidates[-1][1]]

    def _is_unwanted_image(self, image_url, element):
        url = image_url.lower()

        unwanted_terms = [
            "favicon",
            "avatar",
            "placeholder",
            "payment",
            "shipping",
            "social",
            "tracking",
            "spacer",
        ]

        alt = (element.get("alt") or "").lower()

        classes = " ".join(
            element.get("class", [])
        ).lower()

        combined = f"{url} {alt} {classes}"

        if any(
            term in combined
            for term in unwanted_terms
        ):
            return True

        if (
            element.get("width") == "1"
            or element.get("height") == "1"
        ):
            return True

        return False

    # ---------------------------------------------------------
    # SPECIFICATIONS
    # ---------------------------------------------------------

    def _extract_specifications(self, soup):
        specifications = {}

        selectors = [
            ".woocommerce-product-attributes",
            ".product-attributes",
            ".product-specifications",
            ".specifications",
            ".product-details table",
            ".product-specification-table",
        ]

        for selector in selectors:
            for table in soup.select(selector):
                for row in table.select("tr"):
                    cells = row.find_all(
                        ["th", "td"],
                        recursive=False,
                    )

                    if len(cells) < 2:
                        continue

                    key = self.clean_text(
                        cells[0].get_text(" ", strip=True)
                    )

                    value = self.clean_text(
                        cells[1].get_text(" ", strip=True)
                    )

                    self._add_specification(
                        specifications,
                        key,
                        value,
                    )

        # Definition lists inside product specification sections.
        for selector in [
            ".product-specifications dl",
            ".specifications dl",
            ".product-details dl",
        ]:
            for dl in soup.select(selector):
                terms = dl.find_all("dt")
                values = dl.find_all("dd")

                for term, value in zip(terms, values):
                    self._add_specification(
                        specifications,
                        term.get_text(" ", strip=True),
                        value.get_text(" ", strip=True),
                    )

        # Common key/value specification rows.
        for selector in [
            ".woocommerce-product-attributes-item",
            ".product-specification",
            ".specification-item",
        ]:
            for row in soup.select(selector):
                key_element = row.select_one(
                    ".woocommerce-product-attributes-item__label, "
                    ".label, .name, strong"
                )

                value_element = row.select_one(
                    ".woocommerce-product-attributes-item__value, "
                    ".value"
                )

                if key_element and value_element:
                    self._add_specification(
                        specifications,
                        key_element.get_text(" ", strip=True),
                        value_element.get_text(" ", strip=True),
                    )

        return specifications

    def _add_specification(self, specifications, key, value):
        key = self.clean_text(key)
        value = self.clean_text(value)

        if not key or not value:
            return

        if len(key) > 120 or len(value) > 2000:
            return

        if len(specifications) >= self.MAX_SPECIFICATIONS:
            return

        specifications[key] = value

    # ---------------------------------------------------------
    # STOCK QUANTITY
    # ---------------------------------------------------------

    def _extract_stock(self, soup):
        """
        Only return a numeric stock quantity when the page
        explicitly provides one.

        Availability text such as 'In Stock' is not a quantity.
        """

        for selector in self.STOCK_SELECTORS:
            for element in soup.select(selector):
                candidates = [
                    element.get("content"),
                    element.get("value"),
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
            stock = int(value)

            if stock < 0 or stock > 2147483647:
                return None

            return stock

        except (ValueError, TypeError):
            return None

    # ---------------------------------------------------------
    # AVAILABILITY
    # ---------------------------------------------------------

    def _extract_availability(self, soup):
        for selector in self.AVAILABILITY_SELECTORS:
            element = soup.select_one(selector)

            if not element:
                continue

            value = (
                element.get("href")
                or element.get("content")
                or element.get_text(" ", strip=True)
            )

            value = self.clean_text(value)

            if value:
                return value

        return ""

    # ---------------------------------------------------------
    # COLOUR VARIATIONS
    # ---------------------------------------------------------

    def _extract_colours(self, soup, script_contents=None):
        colours = []
        seen = set()

        ignored = {
            "color",
            "colour",
            "select color",
            "select colour",
            "choose color",
            "choose colour",
            "default",
            "none",
            "n/a",
        }

        def add_colour(value):
            if not value:
                return

            if isinstance(value, (list, tuple, set)):
                for item in value:
                    add_colour(item)

                return

            if isinstance(value, dict):
                for key in (
                    "label",
                    "name",
                    "value",
                    "title",
                ):
                    if value.get(key):
                        add_colour(value[key])
                        return

                return

            value = self.clean_text(value)

            if not value:
                return

            if value.lower() in ignored or len(value) > 60:
                return

            if value.lower() not in seen:
                seen.add(value.lower())
                colours.append(value)

        # Select dropdowns.
        for element in soup.select("select"):
            identifier = " ".join([
                element.get("name", ""),
                element.get("id", ""),
                " ".join(element.get("class", [])),
            ]).lower()

            if not re.search(r"colou?r", identifier):
                continue

            for option in element.select("option"):
                if option.get("disabled"):
                    continue

                add_colour(
                    option.get("data-value")
                    or option.get("value")
                    or option.get_text(" ", strip=True)
                )

        # Radio buttons and checkboxes.
        for element in soup.select(
            "input[type='radio'], input[type='checkbox']"
        ):
            identifier = " ".join([
                element.get("name", ""),
                element.get("id", ""),
                element.get("value", ""),
                " ".join(element.get("class", [])),
            ]).lower()

            if not re.search(r"colou?r", identifier):
                continue

            value = (
                element.get("value")
                or element.get("data-value")
                or element.get("aria-label")
            )

            if not value and element.get("id"):
                label = soup.find(
                    "label",
                    attrs={"for": element.get("id")},
                )

                if label:
                    value = label.get_text(" ", strip=True)

            add_colour(value)

        # Colour swatches.
        for element in soup.select(
            "[data-color], [data-colour], "
            ".swatch, .color-swatch, .colour-swatch, "
            ".variable-item"
        ):
            identifier = " ".join([
                element.get("name", ""),
                element.get("id", ""),
                " ".join(element.get("class", [])),
                element.get("data-attribute_name", ""),
                element.get("data-attribute", ""),
                element.get("aria-label", ""),
            ]).lower()

            data_colour = (
                element.get("data-color")
                or element.get("data-colour")
            )

            if data_colour:
                add_colour(data_colour)
                continue

            if re.search(r"colou?r", identifier):
                add_colour(
                    element.get("data-value")
                    or element.get("aria-label")
                    or element.get("title")
                    or element.get_text(" ", strip=True)
                )

        # Embedded product JSON.
        def inspect_json(data):
            if isinstance(data, dict):
                for key, value in data.items():
                    normalized_key = re.sub(
                        r"[^a-z]",
                        "",
                        str(key).lower(),
                    )

                    if normalized_key in ("color", "colour"):
                        add_colour(value)

                    elif normalized_key in ("option", "options"):
                        options = (
                            value
                            if isinstance(value, list)
                            else [value]
                        )

                        for option in options:
                            if not isinstance(option, dict):
                                continue

                            option_name = str(
                                option.get("name", "")
                            ).lower()

                            if re.search(r"colou?r", option_name):
                                add_colour(
                                    option.get("values")
                                    or option.get("value")
                                    or option.get("options")
                                )

                    inspect_json(value)

            elif isinstance(data, list):
                for item in data:
                    inspect_json(item)

        for script in script_contents or []:
            try:
                parsed = json.loads(script)
                inspect_json(parsed)

            except (ValueError, TypeError):
                continue

        return colours[:30]

    # ---------------------------------------------------------
    # CATEGORY AND SOURCE
    # ---------------------------------------------------------

    def _extract_category(self, soup):
        elements = soup.select(
            ".posted_in a, "
            ".product-category a, "
            ".product-categories a"
        )

        if elements:
            return self.clean_text(
                elements[-1].get_text(" ", strip=True)
            )

        # Breadcrumbs can include Home, category and product.
        breadcrumbs = soup.select(
            ".breadcrumb a, "
            ".breadcrumbs a, "
            "[aria-label='breadcrumb'] a"
        )

        if breadcrumbs:
            values = [
                self.clean_text(
                    item.get_text(" ", strip=True)
                )
                for item in breadcrumbs
            ]

            values = [
                item for item in values
                if item and item.lower() not in ("home", "shop")
            ]

            if values:
                return values[-1]

        return ""

    def _detect_source_platform(self, page_url):
        try:
            hostname = (
                urlsplit(page_url).hostname or ""
            ).lower()

            hostname = hostname.removeprefix("www.")

            if hostname == "jumia.co.ke" or hostname.endswith(".jumia.co.ke"):
                return "jumia"

            if hostname == "jumia.com" or hostname.endswith(".jumia.com"):
                return "jumia"

            if "myshopify.com" in hostname:
                return "shopify"

        except (ValueError, TypeError):
            pass

        return "unknown"
