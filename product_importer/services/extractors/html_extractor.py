
import json
import re
from decimal import Decimal, InvalidOperation
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

from .base import BaseExtractor, ExtractedProduct


class HTMLExtractor(BaseExtractor):
    """
    Fallback extractor for ordinary HTML product pages.

    Extracts product information, primary/gallery images,
    selectable colours and embedded product JSON.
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

    def extract(self, html, page_url):
        soup = BeautifulSoup(html, "html.parser")

        # Preserve embedded JSON before removing script elements.
        script_contents = [
            script.string or script.get_text(" ", strip=True)
            for script in soup.find_all("script")
            if script.get_text(strip=True)
        ]

        # Remove elements unrelated to visible product content.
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

        sku = self._first_text(soup, self.SKU_SELECTORS)
        brand = self._first_text(soup, self.BRAND_SELECTORS)

        category = self._first_text(
            soup,
            self.CATEGORY_SELECTORS,
        )

        images = self._extract_images(soup, page_url)

        specifications = self._extract_specifications(soup)

        colours = self._extract_colours(
            soup,
            script_contents,
        )

        if colours:
            specifications["Color"] = ", ".join(colours)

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
                "extracted_colours": colours,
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
            element = soup.find(
                "meta",
                attrs={attribute: value},
            )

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
        """
        Extract product images in priority order.

        The first returned image is intended to be the primary image.
        Product gallery images take priority over generic page images.
        """

        images = []
        seen = set()

        def add_image(candidate, element=None):
            if not candidate:
                return

            candidate = str(candidate).strip()

            if not candidate:
                return

            if candidate.startswith("data:"):
                return

            image_url = urljoin(page_url, candidate)
            parsed = urlparse(image_url)

            if parsed.scheme not in ("http", "https"):
                return

            if image_url in seen:
                return

            if element and self._is_unwanted_image(
                image_url,
                element,
            ):
                return

            seen.add(image_url)
            images.append(image_url)

        # Priority 1: actual product gallery.
        priority_selectors = [
            ".woocommerce-product-gallery__image img",
            ".woocommerce-product-gallery img",
            ".product-gallery .product-image img",
            ".product-gallery img",
            ".product__media img",
            ".product-media img",
        ]

        for selector in priority_selectors:
            for element in soup.select(selector):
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

                for candidate in candidates:
                    if candidate:
                        add_image(candidate, element)
                        break

        # Priority 2: Open Graph main product image.
        # Use as fallback if the page has no usable product gallery.
        if not images:
            meta_image = soup.find(
                "meta",
                attrs={"property": "og:image"},
            )

            if meta_image:
                add_image(meta_image.get("content"))

        # Priority 3: remaining product image selectors.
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

                srcset = (
                    element.get("data-srcset")
                    or element.get("srcset")
                )

                if srcset:
                    candidates.extend(
                        self._best_srcset_candidate(srcset)
                    )

                for candidate in candidates:
                    if candidate:
                        add_image(candidate, element)
                        break

        return images[:20]

    def _best_srcset_candidate(self, srcset):
        candidates = []

        for item in srcset.split(","):
            parts = item.strip().split()

            if parts:
                candidates.append(parts[0])

        # Normally the final candidate is the largest srcset image.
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

        if (
            element.get("width") == "1"
            or element.get("height") == "1"
        ):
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

    def _extract_colours(self, soup, script_contents=None):
        """
        Extract selectable colours from dropdowns, radio buttons,
        colour swatches and embedded JSON.
        """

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

            value = self.clean_text(str(value))

            if not value:
                return

            if value.lower() in ignored:
                return

            if len(value) > 60:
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

        # Common swatch controls.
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

        # Recursively inspect embedded JSON.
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

                    elif normalized_key in (
                        "option",
                        "options",
                    ):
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
