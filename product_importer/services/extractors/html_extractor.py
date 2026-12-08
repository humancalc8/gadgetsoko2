
import json
import logging
import re

from decimal import Decimal, InvalidOperation
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup, Tag

from .base import BaseExtractor, ExtractedProduct


logger = logging.getLogger(__name__)


class HTMLExtractor(BaseExtractor):
    """
    General-purpose HTML product extractor.

    Supports:
    - WooCommerce
    - Magento
    - Shopify
    - Jumia and other custom storefronts
    - Schema.org JSON-LD
    - Ordinary product pages

    Extracts source information without inventing missing values.
    Supplier prices and currencies remain source values.
    """

    name = "html"

    MAX_IMAGES = 20
    MAX_PRODUCT_ROOTS = 12
    MAX_JSON_DEPTH = 12
    MAX_DESCRIPTION_LENGTH = 30000
    MAX_SECTION_LENGTH = 15000

    TITLE_SELECTORS = [
        ".single-product__title",
        ".single-product__heading",
        ".product-info-main .page-title",
        ".product-info-main h1",
        ".product_title",
        ".product-title",
        ".product-name",
        ".product__title",
        "[itemprop='name']",
        "h1",
    ]

    SHORT_DESCRIPTION_SELECTORS = [
        ".single-product__excerpt",
        ".single-product__summary",
        ".product.attribute.overview",
        ".product-info-main .overview",
        ".product-short-description",
        ".short-description",
        ".woocommerce-product-details__short-description",
        ".product-summary",
        ".product__summary",
        ".product-description-short",
    ]

    DESCRIPTION_SELECTORS = [
        ".single-product__description",
        ".single-product__content",
        ".single-product__description-content",
        ".product.attribute.description",
        ".product.info.detailed",
        "#tab-description",
        ".woocommerce-Tabs-panel--description",
        ".woocommerce-product-details__description",
        "#description",
        ".product-description",
        ".product__description",
        ".product-description-content",
        "[itemprop='description']",
    ]

    PRICE_SELECTORS = [
        ".single-product__price-row ins .woocommerce-Price-amount",
        ".single-product__price ins .woocommerce-Price-amount",
        ".single-product__price ins",
        ".single-product__price",
        ".product-info-main .special-price .price",
        ".product-info-main .price-box .price",
        ".product-info-price .price",
        ".special-price .price",
        "[itemprop='price']",
        ".woocommerce-Price-amount",
        ".product-price",
        ".current-price",
        ".product__price",
        "[data-price-type='finalPrice']",
        ".price",
    ]

    PRODUCT_ROOT_SELECTORS = [
        ".single-product__main",
        ".single-product__content",
        ".single-product__details",
        ".single-product",
        "[itemtype*='Product']",
        ".product-info-main",
        ".product-info",
        ".product-detail",
        ".product-details",
        ".product-page",
        ".product-single",
        ".product-main",
        ".product-container",
        ".product.type-product",
        ".product",
        "[data-product-id]",
        "[data-product]",
    ]

    GALLERY_SELECTORS = [
        ".single-product__gallery",
        ".single-product__images",
        ".single-product__media",
        ".single-product__gallery-wrapper",
        "[data-gallery-role='gallery']",
        "[data-gallery-role='gallery-placeholder']",
        ".fotorama",
        "[data-fotorama]",
        ".gallery-placeholder",
        ".product.media",
        ".product-gallery",
        ".woocommerce-product-gallery",
        ".product-images",
        ".product__media",
        ".product-media",
        ".productView-images",
        "[data-product-gallery]",
        "[data-gallery]",
        "[data-product-images]",
        "[data-media-gallery]",
        ".product-image-container",
        "[class*='product-gallery']",
        "[class*='productGallery']",
        "[class*='product-images']",
        "[class*='productImages']",
    ]

    IMAGE_SELECTORS = [
        ".single-product__gallery img",
        ".single-product__images img",
        ".single-product__media img",
        ".fotorama img",
        ".fotorama__stage img",
        ".fotorama__nav img",
        ".product-image-photo",
        ".gallery-placeholder img",
        ".product.media img",
        ".woocommerce-product-gallery img",
        ".woocommerce-product-gallery__image img",
        ".product-gallery img",
        ".product-images img",
        ".product__media img",
        ".product-media img",
        ".productView-images img",
        "[itemprop='image']",
        "img[data-large_image]",
        "img[data-zoom-image]",
        "img[data-full]",
        "img[data-image]",
        "img[data-original]",
    ]

    SKU_SELECTORS = [
        "[data-product-sku]",
        ".single-product__meta-item--sku",
        ".product.attribute.sku .value",
        ".product-info-sku",
        "[itemprop='sku']",
        ".product-sku",
        ".sku",
    ]

    BRAND_SELECTORS = [
        "[itemprop='brand']",
        ".product-brand",
        ".product-brand-name",
        ".brand-name",
        ".product.attribute.manufacturer .value",
        ".product.attribute.brand .value",
        "[data-brand]",
    ]

    CATEGORY_SELECTORS = [
        ".breadcrumbs",
        ".breadcrumb",
        ".woocommerce-breadcrumb",
        ".product-category",
        "[itemprop='category']",
    ]

    STOCK_SELECTORS = [
        "[data-stock]",
        "[data-quantity]",
        "[itemprop='inventoryLevel']",
        ".stock-qty",
        ".stock-quantity",
        ".product-stock",
        ".stock-available",
        ".availability .value",
        ".inventory",
        ".quantity-available",
    ]

    AVAILABILITY_SELECTORS = [
        "[itemprop='availability']",
        ".stock",
        ".availability",
        ".product-availability",
        ".availability-status",
        ".stock-status",
        ".product-stock-status",
        ".out-of-stock",
        ".in-stock",
    ]

    FEATURE_HEADINGS = {
        "features",
        "product features",
        "key features",
        "key product features",
        "highlights",
        "product highlights",
        "benefits",
        "key benefits",
        "selling points",
    }

    DETAIL_HEADINGS = {
        "product details",
        "details",
        "product information",
        "additional information",
        "technical details",
        "technical specifications",
        "specifications",
        "specification",
        "whats in the box",
        "what is in the box",
        "package contents",
        "box contents",
        "warranty",
        "compatibility",
        "dimensions",
        "materials",
    }

    SPECIFICATION_HEADINGS = {
        "specifications",
        "technical specifications",
        "technical details",
        "product specifications",
        "product details",
        "additional information",
        "specification",
        "short specifications",
    }

    UNWANTED_IMAGE_TERMS = (
        "logo",
        "banner",
        "advert",
        "advertisement",
        "payment",
        "social",
        "facebook",
        "instagram",
        "whatsapp",
        "youtube",
        "recommend",
        "related",
        "upsell",
        "crosssell",
        "recently-viewed",
        "recently_viewed",
        "review",
        "rating",
        "avatar",
        "profile",
        "icon",
        "sprite",
        "placeholder",
        "loading",
        "spinner",
        "flag",
        "badge",
        "newsletter",
        "footer",
        "header",
    )

    UNWANTED_PRODUCT_TEXT = (
        "qty order",
        "quantity",
        "order on whatsapp",
        "add to cart",
        "buy now",
        "select options",
        "compare",
        "wishlist",
    )

    IMAGE_KEYS = {
        "image",
        "images",
        "imageurl",
        "imageurls",
        "image_url",
        "image_urls",
        "gallery",
        "galleryimages",
        "gallery_images",
        "media",
        "media_gallery",
        "productimages",
        "product_images",
        "small_image",
        "thumbnail",
        "full",
        "large",
        "src",
        "url",
    }

    PRODUCT_CONTEXT_KEYS = {
        "product",
        "products",
        "productdata",
        "product_data",
        "productdetails",
        "product_details",
        "media_gallery",
        "gallery",
        "images",
        "image",
        "variants",
        "attributes",
        "offers",
    }

    COLOUR_TERMS = (
        "colour",
        "color",
        "colourway",
        "colorway",
        "finish",
    )

    def extract(self, html: str, page_url: str) -> list[ExtractedProduct]:
        if not html or not isinstance(html, str):
            return []

        self.page_url = page_url
        self.soup = BeautifulSoup(html, "html.parser")

        self.scripts = [
            script.string or script.get_text(" ", strip=True)
            for script in self.soup.find_all("script")
            if script.string or script.get_text(strip=True)
        ]

        self.json_data = self._extract_json_data()
        self.product_roots = self._get_product_roots()

        title = self._extract_title()

        if not title:
            return []

        short_description = self._extract_short_description()
        description = self._extract_description()

        if not short_description and description:
            short_description = description[:500]

        if not description and short_description:
            description = short_description

        price = self._extract_price()
        currency = self._detect_currency()

        specifications = self._extract_specifications()
        product_sections = self._extract_product_sections()

        features = self._extract_features(product_sections)

        if features:
            specifications.setdefault("Product Features", features)

        images = self._extract_images(title)

        sku = self._extract_sku()
        brand = self._extract_brand(specifications)
        category = self._extract_category()

        stock = self._extract_stock()
        availability = self._extract_availability()
        colours = self._extract_colours()

        product_details = {
            "features": features,
            "sections": product_sections,
            "specifications": specifications,
            "colours": colours,
        }

        raw_data = {
            "extractor": self.name,
            "page_url": page_url,
            "extracted_colours": colours,
            "product_details": product_details,
            "stock_extracted": stock is not None,
            "source_platform": self._detect_source_platform(),
        }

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
            source_platform=self._detect_source_platform(),
            raw_data=raw_data,
        )

        return [product]

    # ---------------------------------------------------------
    # GENERAL HELPERS
    # ---------------------------------------------------------

    @staticmethod
    def _normalise_heading(value):
        value = re.sub(r"[_\-]+", " ", str(value or ""))
        value = re.sub(r"\s+", " ", value)
        return value.strip(" :\t\r\n").lower()

    @staticmethod
    def _clean(value):
        if value is None:
            return ""

        if isinstance(value, list):
            value = " ".join(str(item) for item in value)

        return " ".join(str(value).split()).strip()

    def _first_text(self, root, selectors):
        if root is None:
            return ""

        for selector in selectors:
            try:
                elements = root.select(selector)
            except Exception:
                continue

            for element in elements:
                if not isinstance(element, Tag):
                    continue

                value = self._clean(element.get_text(" ", strip=True))

                if value:
                    return value

        return ""

    def _meta_content(self, *names):
        for name in names:
            element = self.soup.find("meta", attrs={"property": name})

            if not element:
                element = self.soup.find("meta", attrs={"name": name})

            if element:
                value = self._clean(element.get("content"))

                if value:
                    return value

        return ""

    def _safe_url(self, value):
        if not value:
            return ""

        value = str(value).strip()

        if value.startswith("//"):
            value = "https:" + value

        absolute = urljoin(self.page_url, value)

        try:
            parsed = urlsplit(absolute)

            if parsed.scheme not in {"http", "https"}:
                return ""

            if not parsed.hostname:
                return ""

            if parsed.username or parsed.password:
                return ""

            return absolute

        except Exception:
            return ""

    @staticmethod
    def _normalise_url_for_comparison(url):
        try:
            parsed = urlsplit(url)
            return (
                parsed.scheme.lower(),
                (parsed.hostname or "").lower(),
                parsed.path.rstrip("/").lower(),
            )
        except Exception:
            return str(url).lower()

    # ---------------------------------------------------------
    # PRODUCT ROOTS
    # ---------------------------------------------------------

    def _get_product_roots(self):
        roots = []
        seen = set()

        for selector in self.PRODUCT_ROOT_SELECTORS:
            try:
                matches = self.soup.select(selector)
            except Exception:
                continue

            for element in matches:
                if not isinstance(element, Tag):
                    continue

                identity = id(element)

                if identity in seen:
                    continue

                seen.add(identity)
                roots.append(element)

                if len(roots) >= self.MAX_PRODUCT_ROOTS:
                    return roots

        if not roots:
            main = self.soup.find("main")
            roots.append(main if main else self.soup)

        return roots

    def _get_primary_root(self):
        for selector in (
            ".single-product__main",
            ".single-product__content",
            ".single-product__details",
            ".single-product",
            ".product-info-main",
            ".product-info",
            "[itemtype*='Product']",
            ".product.type-product",
            ".product-detail",
            ".product-details",
            ".product-main",
            ".product",
        ):
            try:
                element = self.soup.select_one(selector)
            except Exception:
                element = None

            if element:
                return element

        main = self.soup.find("main")

        return main if main else self.soup

    # ---------------------------------------------------------
    # JSON AND STRUCTURED DATA
    # ---------------------------------------------------------

    def _extract_json_data(self):
        results = []

        for script in self.soup.find_all("script"):
            script_type = str(script.get("type", "")).lower()
            script_id = str(script.get("id", "")).lower()
            text = script.string or script.get_text()

            if not text:
                continue

            if (
                "ld+json" not in script_type
                and "mage/gallery/gallery" not in script_id
                and "application/json" not in script_type
                and "product" not in script_id
            ):
                continue

            try:
                results.append(json.loads(text))
            except (ValueError, TypeError):
                continue

        return results

    def _walk_json(self, value, depth=0):
        if depth > self.MAX_JSON_DEPTH:
            return

        if isinstance(value, dict):
            yield value

            for child in value.values():
                yield from self._walk_json(child, depth + 1)

        elif isinstance(value, list):
            for child in value:
                yield from self._walk_json(child, depth + 1)

    def _get_json_products(self):
        products = []
        seen = set()

        for data in self.json_data:
            for item in self._walk_json(data):
                item_type = item.get("@type", "")

                if isinstance(item_type, list):
                    item_type = " ".join(str(x) for x in item_type)

                is_product = "product" in str(item_type).lower()

                looks_like_product = (
                    any(
                        key in item
                        for key in ("sku", "offers", "brand", "image")
                    )
                    and any(
                        key in item
                        for key in ("name", "description")
                    )
                )

                if is_product or looks_like_product:
                    identity = id(item)

                    if identity not in seen:
                        seen.add(identity)
                        products.append(item)

        return products

    # ---------------------------------------------------------
    # TITLE
    # ---------------------------------------------------------

    def _extract_title(self):
        root = self._get_primary_root()

        title = self._first_text(root, self.TITLE_SELECTORS)

        if not title:
            title = self._first_text(self.soup, self.TITLE_SELECTORS)

        if not title:
            for product in self._get_json_products():
                title = self._clean(product.get("name"))

                if title:
                    break

        if not title:
            title = self._meta_content("og:title", "twitter:title")

        if not title and self.soup.title:
            title = self._clean(self.soup.title.get_text())

        return title

    # ---------------------------------------------------------
    # DESCRIPTIONS
    # ---------------------------------------------------------

    def _extract_short_description(self):
        root = self._get_primary_root()

        description = self._first_text(
            root,
            self.SHORT_DESCRIPTION_SELECTORS,
        )

        if not description:
            description = self._meta_content(
                "og:description",
                "description",
            )

        return description[:5000]

    def _extract_description(self):
        root = self._get_primary_root()

        for selector in self.DESCRIPTION_SELECTORS:
            try:
                elements = root.select(selector)
            except Exception:
                continue

            for element in elements:
                if not isinstance(element, Tag):
                    continue

                text = self._extract_element_text(element)

                if len(text) >= 40:
                    return text[:self.MAX_DESCRIPTION_LENGTH]

        for product in self._get_json_products():
            description = self._clean(product.get("description"))

            if len(description) >= 40:
                return description[:self.MAX_DESCRIPTION_LENGTH]

        return ""

    def _extract_element_text(self, element):
        clone = BeautifulSoup(str(element), "html.parser")

        for unwanted in clone.select(
            "script, style, noscript, iframe, "
            ".related, .upsell, .crosssell, "
            ".product-reviews, .reviews, .rating, "
            ".social-share, .share-buttons, "
            ".newsletter, .advertisement"
        ):
            unwanted.decompose()

        return self._clean(clone.get_text(" ", strip=True))

    # ---------------------------------------------------------
    # PRICE AND CURRENCY
    # ---------------------------------------------------------

    def _parse_decimal(self, value):
        if value is None:
            return None

        value = str(value).strip()
        value = value.replace(",", "")

        match = re.search(r"\d+(?:\.\d+)?", value)

        if not match:
            return None

        try:
            amount = Decimal(match.group())

            if amount <= 0:
                return None

            return amount

        except InvalidOperation:
            return None

    def _extract_price(self):
        """
        Prioritises the current product's sale price.

        On WooCommerce pages, <ins> represents the current sale price
        while <del> normally represents the previous regular price.
        Related products and sticky bars are lower priority.
        """

        root = self._get_primary_root()

        # First: explicit current/sale price in the main product.
        priority_selectors = [
            ".single-product__price-row ins .woocommerce-Price-amount",
            ".single-product__price ins .woocommerce-Price-amount",
            ".single-product__price ins",
            ".single-product__price .woocommerce-Price-amount",
            ".single-product__price",
            ".product-info-main .special-price .price",
            ".product-info-main [data-price-type='finalPrice']",
            ".product-info-main .price-box .price",
        ]

        for selector in priority_selectors:
            try:
                elements = root.select(selector)
            except Exception:
                continue

            for element in elements:
                if element.find_parent("del"):
                    continue

                value = (
                    element.get("content")
                    or element.get("data-price-amount")
                    or element.get_text(" ", strip=True)
                )

                price = self._parse_decimal(value)

                if price:
                    return price

        # Second: Schema.org product offers.
        for product in self._get_json_products():
            offers = product.get("offers", [])

            if isinstance(offers, dict):
                offers = [offers]

            if not isinstance(offers, list):
                continue

            for offer in offers:
                if not isinstance(offer, dict):
                    continue

                price = self._parse_decimal(
                    offer.get("price")
                    or offer.get("lowPrice")
                )

                if price:
                    return price

        # Third: generic selectors, restricted to the main product.
        for selector in self.PRICE_SELECTORS:
            try:
                elements = root.select(selector)
            except Exception:
                continue

            for element in elements:
                if element.find_parent("del"):
                    continue

                if self._is_inside_unwanted_section(element):
                    continue

                value = (
                    element.get("content")
                    or element.get("data-price-amount")
                    or element.get_text(" ", strip=True)
                )

                price = self._parse_decimal(value)

                if price:
                    return price

        return None

    def _detect_currency(self):
        currency = self._meta_content(
            "product:price:currency",
            "priceCurrency",
        )

        if currency:
            return currency.upper()

        for product in self._get_json_products():
            offers = product.get("offers", [])

            if isinstance(offers, dict):
                offers = [offers]

            if not isinstance(offers, list):
                continue

            for offer in offers:
                if isinstance(offer, dict):
                    currency = offer.get("priceCurrency")

                    if currency:
                        return str(currency).upper()

        # Prefer currency evidence around the actual product price.
        root = self._get_primary_root()

        price_text = self._clean(
            " ".join(
                element.get_text(" ", strip=True)
                for element in root.select(
                    ".single-product__price, "
                    ".single-product__price-row, "
                    ".summary .price, "
                    ".product-info-main .price"
                )
            )
        )

        text = price_text or root.get_text(" ", strip=True)

        patterns = [
            (r"\bKES\b|\bKSh\b|KShs", "KES"),
            (r"\bUSD\b|\$", "USD"),
            (r"\bEUR\b|€", "EUR"),
            (r"\bGBP\b|£", "GBP"),
            (r"\bUGX\b", "UGX"),
            (r"\bTZS\b", "TZS"),
            (r"\bNGN\b|₦", "NGN"),
            (r"\bZAR\b", "ZAR"),
        ]

        for pattern, code in patterns:
            if re.search(pattern, text, flags=re.IGNORECASE):
                return code

        # Last fallback: page-level text.
        page_text = self.soup.get_text(" ", strip=True)

        for pattern, code in patterns:
            if re.search(pattern, page_text, flags=re.IGNORECASE):
                return code

        return ""

    # ---------------------------------------------------------
    # SKU AND BRAND
    # ---------------------------------------------------------

    def _valid_sku(self, value):
        value = self._clean(value)

        if not value:
            return ""

        lowered = value.lower()

        if any(term in lowered for term in self.UNWANTED_PRODUCT_TEXT):
            return ""

        if len(value) > 100:
            return ""

        if lowered in {
            "sku",
            "n/a",
            "na",
            "none",
            "null",
            "undefined",
        }:
            return ""

        return value

    def _extract_sku(self):
        root = self._get_primary_root()

        # Explicit data attribute is the most reliable source.
        for element in self.soup.select("[data-product-sku]"):
            value = self._valid_sku(element.get("data-product-sku"))

            if value:
                return value

        # Samsung Store's actual SKU metadata element.
        for element in root.select(
            ".single-product__meta-item--sku"
        ):
            value_element = element.select_one(
                ".value, [itemprop='sku']"
            )

            value = (
                value_element.get_text(" ", strip=True)
                if value_element
                else element.get_text(" ", strip=True)
            )

            value = re.sub(
                r"^\s*SKU\s*",
                "",
                value,
                flags=re.IGNORECASE,
            )

            value = self._valid_sku(value)

            if value:
                return value

        for selector in self.SKU_SELECTORS:
            try:
                elements = root.select(selector)
            except Exception:
                continue

            for element in elements:
                value = (
                    element.get("content")
                    or element.get("data-product-sku")
                    or element.get_text(" ", strip=True)
                )

                value = self._valid_sku(value)

                if value:
                    return value

        for product in self._get_json_products():
            sku = self._valid_sku(
                product.get("sku") or product.get("mpn")
            )

            if sku:
                return sku

        return ""

    def _extract_brand(self, specifications=None):
        root = self._get_primary_root()

        for selector in self.BRAND_SELECTORS:
            try:
                elements = root.select(selector)
            except Exception:
                continue

            for element in elements:
                value = (
                    element.get("content")
                    or element.get("data-brand")
                    or element.get_text(" ", strip=True)
                )

                value = self._clean(value)

                if value:
                    return value

        for product in self._get_json_products():
            brand = product.get("brand")

            if isinstance(brand, dict):
                brand = brand.get("name")

            if brand:
                return self._clean(brand)

        if specifications:
            for key, value in specifications.items():
                if self._normalise_heading(key) in {
                    "brand",
                    "manufacturer",
                    "make",
                }:
                    return self._clean(value)

        return ""

    # ---------------------------------------------------------
    # CATEGORY
    # ---------------------------------------------------------

    def _extract_category(self):
        for selector in self.CATEGORY_SELECTORS:
            try:
                elements = self.soup.select(selector)
            except Exception:
                continue

            for element in elements:
                text = self._clean(element.get_text(" ", strip=True))

                if not text:
                    continue

                parts = [
                    part.strip()
                    for part in re.split(r"[>/|]", text)
                    if part.strip()
                ]

                if len(parts) >= 2:
                    return parts[-2]

                if parts:
                    return parts[-1]

        for product in self._get_json_products():
            category = product.get("category")

            if category:
                return self._clean(category)

        return ""

    # ---------------------------------------------------------
    # SPECIFICATIONS
    # ---------------------------------------------------------

    def _add_specification(self, specifications, key, value):
        key = self._clean(key).strip(":")
        value = self._clean(value)

        if not key or not value:
            return

        if len(key) > 120 or len(value) > 2000:
            return

        unwanted = {
            "price",
            "availability",
            "stock",
            "quantity",
            "sku",
            "rating",
            "reviews",
            "review",
            "qty",
        }

        if self._normalise_heading(key) in unwanted:
            return

        # Avoid storing generic interface labels as specifications.
        if any(
            term in value.lower()
            for term in self.UNWANTED_PRODUCT_TEXT
        ):
            return

        # Do not overwrite a previously extracted value.
        existing = specifications.get(key)

        if existing:
            return

        # Avoid duplicate labels with different capitalisation.
        existing_keys = {
            self._normalise_heading(existing_key)
            for existing_key in specifications
        }

        if self._normalise_heading(key) in existing_keys:
            return

        specifications[key] = value

    def _extract_specifications(self):
        specifications = {}
        root = self._get_primary_root()

        specification_containers = [
            ".single-product__excerpt",
            ".single-product__specifications",
            ".single-product__details",
            ".additional-attributes-wrapper",
            ".additional-attributes",
            ".product.attribute.specs",
            ".product-specifications",
            ".product-specification",
            ".product.attributes",
            ".product-details",
            ".product.info.detailed",
            ".woocommerce-product-attributes",
            ".woocommerce-Tabs-panel--additional_information",
            "#tab-additional_information",
            ".specifications",
            ".technical-specifications",
            "[id*='specification']",
            "[class*='specification']",
            "[class*='additional-attributes']",
        ]

        containers = []
        seen = set()

        for selector in specification_containers:
            try:
                matches = root.select(selector)
            except Exception:
                continue

            for container in matches:
                if id(container) not in seen:
                    seen.add(id(container))
                    containers.append(container)

        # If no dedicated specification block exists, inspect the main
        # product root only. Never inspect the entire page body.
        if not containers:
            containers = [root]

        for container in containers:
            self._extract_table_specifications(
                container,
                specifications,
            )

            self._extract_definition_specifications(
                container,
                specifications,
            )

            self._extract_attribute_rows(
                container,
                specifications,
            )

            self._extract_list_specifications(
                container,
                specifications,
            )

        # Structured data can contain additionalProperty attributes.
        for product in self._get_json_products():
            additional = product.get("additionalProperty", [])

            if isinstance(additional, dict):
                additional = [additional]

            if isinstance(additional, list):
                for attribute in additional:
                    if not isinstance(attribute, dict):
                        continue

                    self._add_specification(
                        specifications,
                        attribute.get("name"),
                        attribute.get("value"),
                    )

        return specifications

    def _extract_table_specifications(self, container, specifications):
        for table in container.find_all("table"):
            for row in table.find_all("tr"):
                cells = row.find_all(
                    ["th", "td"],
                    recursive=False,
                )

                if len(cells) < 2:
                    cells = row.find_all(["th", "td"])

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

                self._add_specification(
                    specifications,
                    key,
                    value,
                )

    def _extract_definition_specifications(
        self,
        container,
        specifications,
    ):
        for row in container.find_all("tr"):
            heading = row.find(["th", "dt"])
            value = row.find(["td", "dd"])

            if heading and value:
                self._add_specification(
                    specifications,
                    heading.get_text(" ", strip=True),
                    value.get_text(" ", strip=True),
                )

        for dl in container.find_all("dl"):
            terms = dl.find_all("dt")
            definitions = dl.find_all("dd")

            for term, definition in zip(terms, definitions):
                self._add_specification(
                    specifications,
                    term.get_text(" ", strip=True),
                    definition.get_text(" ", strip=True),
                )

    def _extract_attribute_rows(self, container, specifications):
        for row in container.select(
            ".attribute, .product.attribute, "
            ".additional-attributes tr, "
            "[class*='attribute-row']"
        ):
            label = row.select_one(
                ".label, .attribute-label, th, dt"
            )

            value = row.select_one(
                ".value, .attribute-value, td, dd"
            )

            if not label or not value:
                continue

            self._add_specification(
                specifications,
                label.get_text(" ", strip=True),
                value.get_text(" ", strip=True),
            )

    def _extract_list_specifications(
        self,
        container,
        specifications,
    ):
        """
        Handles product specification lists such as:

        <li>
            <strong>Display</strong> —
            6.7-inch Full HD+ AMOLED
        </li>

        Also supports:
        <li><strong>Display:</strong> 6.7-inch AMOLED</li>
        """

        for item in container.select("li"):
            strong = item.find(["strong", "b"])

            if not strong:
                continue

            label = self._clean(strong.get_text(" ", strip=True))

            if not label:
                continue

            # Remove the label element from a clone to get the value.
            clone = BeautifulSoup(str(item), "html.parser")
            clone_strong = clone.find(["strong", "b"])

            if clone_strong:
                clone_strong.decompose()

            value = self._clean(
                clone.get_text(" ", strip=True)
            )

            value = re.sub(
                r"^[\s:：\-–—|]+",
                "",
                value,
            )

            # Some layouts place the separator inside the strong tag.
            if not value:
                full_text = self._clean(
                    item.get_text(" ", strip=True)
                )

                value = re.sub(
                    r"^" + re.escape(label) + r"\s*[:：\-–—|]\s*",
                    "",
                    full_text,
                    flags=re.IGNORECASE,
                )

            self._add_specification(
                specifications,
                label,
                value,
            )

    # ---------------------------------------------------------
    # PRODUCT FEATURES AND SECTIONS
    # ---------------------------------------------------------

    def _extract_product_sections(self):
        sections = []
        containers = []

        selectors = [
            ".single-product__excerpt",
            ".single-product__description",
            ".single-product__details",
            ".single-product__content",
            ".product.info.detailed",
            ".product.attribute.description",
            ".product.attribute.overview",
            ".data.item.content",
            "[data-role='content']",
            ".woocommerce-tabs",
            ".woocommerce-Tabs-panel",
            ".product-details",
            ".product-description",
            ".product-specifications",
            ".product-features",
            ".product__description",
            ".product__details",
            ".product-accordion",
            ".product-tabs",
        ]

        for selector in selectors:
            try:
                containers.extend(self.soup.select(selector))
            except Exception:
                continue

        seen = set()

        for container in containers:
            if id(container) in seen:
                continue

            seen.add(id(container))

            heading = self._get_section_heading(container)
            content = self._extract_element_text(container)

            if not content or len(content) < 15:
                continue

            if not heading:
                heading = "Product Details"

            self._add_section(sections, heading, content)

        # Extract content associated with recognised headings.
        for heading_element in self.soup.select(
            "h2, h3, h4, h5, strong"
        ):
            heading = self._clean(
                heading_element.get_text(" ", strip=True)
            )

            normalised = self._normalise_heading(heading)

            recognised = (
                normalised in self.FEATURE_HEADINGS
                or normalised in self.DETAIL_HEADINGS
                or normalised in self.SPECIFICATION_HEADINGS
                or "warranty" in normalised
                or "compatibility" in normalised
            )

            if not recognised:
                continue

            content = self._get_section_content(heading_element)

            if content:
                self._add_section(
                    sections,
                    heading,
                    content,
                )

        return sections

    def _get_section_heading(self, container):
        for selector in [
            ".data.item.title",
            ".product-section-title",
            ".section-title",
            ".tab-title",
            ".single-product__excerpt-title",
            "h2",
            "h3",
            "h4",
            "h5",
        ]:
            heading = container.select_one(selector)

            if heading:
                text = self._clean(
                    heading.get_text(" ", strip=True)
                )

                if text:
                    return text

        return ""

    def _get_section_content(self, heading):
        pieces = []
        current = heading

        for _ in range(8):
            current = current.find_next_sibling()

            if current is None:
                break

            if current.name in {"h2", "h3", "h4", "h5"}:
                break

            text = self._extract_element_text(current)

            if text:
                pieces.append(text)

        if not pieces:
            parent = heading.parent

            if parent:
                text = self._extract_element_text(parent)

                heading_text = self._clean(
                    heading.get_text(" ", strip=True)
                )

                if text and text != heading_text:
                    pieces.append(text)

        return self._clean(" ".join(pieces))

    def _add_section(self, sections, heading, content):
        heading = self._clean(heading)
        content = self._clean(content)

        if not heading or not content or len(content) < 15:
            return

        normalised = self._normalise_heading(heading)

        for section in sections:
            existing_heading = (
                section.get("heading")
                or section.get("title")
                or ""
            )

            if self._normalise_heading(existing_heading) == normalised:
                # Retain the longer extraction if the same section was
                # found through more than one selector.
                if len(content) > len(section.get("content", "")):
                    section["content"] = content[:self.MAX_SECTION_LENGTH]

                return

        sections.append({
            "heading": heading,
            "content": content[:self.MAX_SECTION_LENGTH],
        })

    def _extract_features(self, sections):
        features = []
        seen = set()

        def add_feature(value):
            value = self._clean(value)

            if not value or len(value) < 5 or len(value) > 500:
                return

            normalised = value.lower()

            if normalised in seen:
                return

            seen.add(normalised)
            features.append(value)

        for section in sections:
            heading = self._normalise_heading(
                section.get("heading", "")
            )

            if (
                heading not in self.FEATURE_HEADINGS
                and "feature" not in heading
                and "highlight" not in heading
            ):
                continue

            content = section.get("content", "")

            # Locate list items within the actual matching section.
            matching_containers = []

            for container in self.soup.select(
                ".single-product__excerpt, "
                ".product-features, "
                ".product__features, "
                ".product-highlights"
            ):
                container_heading = self._get_section_heading(container)

                if (
                    self._normalise_heading(container_heading)
                    == heading
                ):
                    matching_containers.append(container)

            for container in matching_containers:
                for element in container.select("ul li, ol li"):
                    add_feature(
                        element.get_text(" ", strip=True)
                    )

            if not matching_containers and content:
                for part in re.split(r"[\n•;]+", content):
                    add_feature(part)

        return features[:50]

    # ---------------------------------------------------------
    # PRODUCT IMAGES
    # ---------------------------------------------------------

    def _get_gallery_roots(self):
        galleries = []
        seen = set()

        # Search dedicated galleries first.
        for selector in self.GALLERY_SELECTORS:
            try:
                matches = self.soup.select(selector)
            except Exception:
                continue

            for element in matches:
                if id(element) in seen:
                    continue

                if self._is_unwanted_image_container(element):
                    continue

                seen.add(id(element))
                galleries.append(element)

        return galleries

    def _is_unwanted_image_container(self, element):
        if not isinstance(element, Tag):
            return True

        identity = " ".join([
            str(element.get("id", "")),
            " ".join(element.get("class", [])),
        ]).lower()

        return any(
            term in identity
            for term in self.UNWANTED_IMAGE_TERMS
        )

    def _is_inside_unwanted_section(self, element):
        current = element

        for _ in range(7):
            if current is None or not isinstance(current, Tag):
                break

            if self._is_unwanted_image_container(current):
                return True

            current = current.parent

        return False

    def _looks_like_image_url(self, url):
        if not url:
            return False

        path = urlsplit(url).path.lower()

        extensions = (
            ".jpg",
            ".jpeg",
            ".png",
            ".webp",
            ".avif",
            ".gif",
            ".bmp",
        )

        return (
            any(path.endswith(ext) for ext in extensions)
            or "image" in path
            or "media" in path
            or "catalog/product" in path
        )

    def _is_unwanted_image(self, url):
        value = str(url).lower()

        return any(
            term in value
            for term in self.UNWANTED_IMAGE_TERMS
        )

    def _looks_like_product_image(self, url):
        if not url or self._is_unwanted_image(url):
            return False

        if not self._looks_like_image_url(url):
            return False

        path = urlsplit(url).path.lower()

        if any(
            term in path
            for term in (
                "logo",
                "banner",
                "placeholder",
                "sprite",
                "avatar",
                "icon",
            )
        ):
            return False

        return True

    def _image_candidates(self, element):
        candidates = []

        attributes = [
            "data-full",
            "data-large_image",
            "data-zoom-image",
            "data-large",
            "data-original",
            "data-image",
            "data-src",
            "data-lazy-src",
            "data-original-src",
            "src",
            "content",
        ]

        for attribute in attributes:
            value = element.get(attribute)

            if value:
                candidates.append(value)

        for attribute in ("data-srcset", "srcset"):
            value = element.get(attribute)

            if value:
                candidates.extend(
                    self._all_srcset_candidates(value)
                )

        if element.name == "a":
            href = element.get("href")

            if href:
                candidates.append(href)

        return candidates

    def _all_srcset_candidates(self, value):
        candidates = []

        for part in str(value).split(","):
            url = part.strip().split(" ")[0]

            if url:
                candidates.append(url)

        return candidates

    def _image_matches_product(self, element, title):
        """
        Use image alt text to distinguish the current product from
        related products when the source page exposes product names.
        """

        if not title:
            return True

        alt = self._clean(element.get("alt")).lower()

        if not alt:
            return True

        title_words = {
            word
            for word in re.findall(r"[a-z0-9]+", title.lower())
            if len(word) >= 3
        }

        if not title_words:
            return True

        alt_words = {
            word
            for word in re.findall(r"[a-z0-9]+", alt)
            if len(word) >= 3
        }

        # When an alt text is descriptive, require a reasonable overlap.
        overlap = title_words.intersection(alt_words)

        if not overlap:
            return False

        return True

    def _add_image(self, url, images, seen):
        absolute = self._safe_url(url)

        if not absolute:
            return

        if not self._looks_like_product_image(absolute):
            return

        comparison = self._normalise_url_for_comparison(absolute)

        if comparison in seen:
            return

        seen.add(comparison)
        images.append(absolute)

    def _extract_images(self, title=""):
        images = []
        seen = set()

        # 1. Dedicated product gallery containers.
        for gallery in self._get_gallery_roots():
            if self._is_unwanted_image_container(gallery):
                continue

            for element in gallery.select(
                "img, source, a, div[data-full], div[data-img]"
            ):
                if self._is_inside_unwanted_section(element):
                    continue

                if element.name == "img":
                    if not self._image_matches_product(element, title):
                        continue

                for candidate in self._image_candidates(element):
                    self._add_image(candidate, images, seen)

                    if len(images) >= self.MAX_IMAGES:
                        return images

                for attribute in (
                    "data-full",
                    "data-img",
                    "data-src",
                    "data-thumb",
                ):
                    value = element.get(attribute)

                    if value:
                        self._add_image(value, images, seen)

                        if len(images) >= self.MAX_IMAGES:
                            return images

        # 2. Product-specific image selectors.
        root = self._get_primary_root()

        for selector in self.IMAGE_SELECTORS:
            try:
                elements = root.select(selector)
            except Exception:
                continue

            for element in elements:
                if self._is_inside_unwanted_section(element):
                    continue

                if element.name == "img":
                    if not self._image_matches_product(element, title):
                        continue

                for candidate in self._image_candidates(element):
                    self._add_image(candidate, images, seen)

                    if len(images) >= self.MAX_IMAGES:
                        return images

        # 3. Structured data images.
        for product in self._get_json_products():
            product_name = self._clean(product.get("name"))

            if (
                title
                and product_name
                and product_name.lower() != title.lower()
            ):
                continue

            image_value = product.get("image", [])

            values = (
                image_value
                if isinstance(image_value, list)
                else [image_value]
            )

            for image in values:
                if isinstance(image, dict):
                    image = (
                        image.get("url")
                        or image.get("contentUrl")
                        or image.get("src")
                    )

                if isinstance(image, str):
                    self._add_image(image, images, seen)

                    if len(images) >= self.MAX_IMAGES:
                        return images

        # 4. Open Graph image as a final fallback.
        og_image = self._meta_content(
            "og:image",
            "twitter:image",
        )

        if og_image and not images:
            self._add_image(og_image, images, seen)

        return images[:self.MAX_IMAGES]

    # ---------------------------------------------------------
    # STOCK AND AVAILABILITY
    # ---------------------------------------------------------

    def _extract_stock(self):
        for selector in self.STOCK_SELECTORS:
            try:
                elements = self.soup.select(selector)
            except Exception:
                continue

            for element in elements:
                value = (
                    element.get("content")
                    or element.get("data-stock")
                    or element.get("data-quantity")
                    or element.get_text(" ", strip=True)
                )

                stock = self._parse_stock(value)

                if stock is not None:
                    return stock

        for product in self._get_json_products():
            inventory = product.get("inventoryLevel")

            if isinstance(inventory, dict):
                value = (
                    inventory.get("value")
                    or inventory.get("quantity")
                )

                stock = self._parse_stock(value)

                if stock is not None:
                    return stock

        return None

    def _parse_stock(self, value):
        if value is None:
            return None

        value = str(value).strip()

        if not value:
            return None

        if re.search(
            r"out\s+of\s+stock|in\s+stock|available|unavailable",
            value,
            flags=re.IGNORECASE,
        ):
            return None

        match = re.search(
            r"(?<![\w.])(\d+)(?![\w.])",
            value,
        )

        if not match:
            return None

        try:
            quantity = int(match.group(1))

            if quantity < 0:
                return None

            return quantity

        except (ValueError, TypeError):
            return None

    def _extract_availability(self):
        for selector in self.AVAILABILITY_SELECTORS:
            try:
                elements = self.soup.select(selector)
            except Exception:
                continue

            for element in elements:
                value = (
                    element.get("content")
                    or element.get_text(" ", strip=True)
                )

                value = self._clean(value)

                if value:
                    return value

        for product in self._get_json_products():
            offers = product.get("offers", [])

            if isinstance(offers, dict):
                offers = [offers]

            if not isinstance(offers, list):
                continue

            for offer in offers:
                if not isinstance(offer, dict):
                    continue

                availability = offer.get("availability")

                if availability:
                    return str(availability).split("/")[-1]

        return ""

    # ---------------------------------------------------------
    # COLOURS AND VARIANTS
    # ---------------------------------------------------------

    def _extract_colours(self):
        colours = []
        seen = set()

        def add_colour(value):
            value = self._clean(value)

            if not value:
                return

            value = value.strip()

            if len(value) > 60:
                return

            normalised = value.lower()

            if normalised in seen:
                return

            if normalised in {
                "select",
                "choose",
                "choose an option",
                "select an option",
            }:
                return

            seen.add(normalised)
            colours.append(value)

        for element in self.soup.select(
            "select[name*='color' i], "
            "select[name*='colour' i], "
            "select[id*='color' i], "
            "select[id*='colour' i]"
        ):
            for option in element.find_all("option"):
                value = (
                    option.get("value")
                    or option.get_text(" ", strip=True)
                )

                add_colour(value)

        for element in self.soup.select(
            "input[name*='color' i], "
            "input[name*='colour' i], "
            "input[id*='color' i], "
            "input[id*='colour' i]"
        ):
            value = (
                element.get("value")
                or element.get("data-value")
                or element.get("aria-label")
            )

            add_colour(value)

        for element in self.soup.select(
            "[data-option-label], "
            "[data-value], "
            "[data-color], "
            "[data-colour], "
            ".swatch-option, "
            ".color-swatch, "
            ".colour-swatch, "
            ".variant-option"
        ):
            identity = " ".join([
                str(element.get("id", "")),
                " ".join(element.get("class", [])),
                str(element.get("name", "")),
                str(element.get("aria-label", "")),
            ]).lower()

            if not any(term in identity for term in self.COLOUR_TERMS):
                continue

            value = (
                element.get("data-option-label")
                or element.get("data-value")
                or element.get("data-color")
                or element.get("data-colour")
                or element.get("aria-label")
                or element.get_text(" ", strip=True)
            )

            add_colour(value)

        for data in self.json_data:
            for item in self._walk_json(data):
                for key, value in item.items():
                    normalised = self._normalise_heading(key)

                    if not any(
                        term in normalised
                        for term in self.COLOUR_TERMS
                    ):
                        continue

                    values = (
                        value
                        if isinstance(value, list)
                        else [value]
                    )

                    for colour in values:
                        if isinstance(colour, dict):
                            colour = (
                                colour.get("name")
                                or colour.get("value")
                                or colour.get("label")
                            )

                        add_colour(colour)

        return colours

    # ---------------------------------------------------------
    # PLATFORM DETECTION
    # ---------------------------------------------------------

    
def _detect_source_platform(self):
    hostname = (urlsplit(self.page_url).hostname or "").lower()

    if (
        hostname == "microless.com"
        or hostname.endswith(".microless.com")
    ):
        return "microless"

    if hostname == "jumia.com" or hostname.endswith(".jumia.com"):
        return "jumia"

    if hostname == "kilimall.com" or hostname.endswith(".kilimall.com"):
        return "kilimall"

    page_html = str(self.soup).lower()

    if (
        "mage/gallery/gallery" in page_html
        or "mage/collapsible" in page_html
        or "magento" in page_html
        or "catalog/product" in page_html
        or "fotorama" in page_html
    ):
        return "magento"

    if (
        "woocommerce" in page_html
        or "wc-block" in page_html
        or "wp-content/plugins/woocommerce" in page_html
    ):
        return "woocommerce"

    if (
        "cdn.shopify.com" in page_html
        or "shopify-section" in page_html
        or "shopify.theme" in page_html
    ):
        return "shopify"

    return "unknown"
