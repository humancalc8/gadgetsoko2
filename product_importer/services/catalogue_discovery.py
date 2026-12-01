import json
from urllib.parse import urlsplit, urlunsplit, urlencode

from .fetcher import WebsiteFetcher, FetchError
from .source_detector import detect_platform


class CatalogueDiscoveryError(Exception):
    pass


class CatalogueDiscovery:

    def __init__(self, fetcher=None, max_pages=20, max_products=500):
        self.fetcher = fetcher or WebsiteFetcher()
        self.max_pages = max_pages
        self.max_products = max_products

    def _get_base_url(self, website_url):
        parsed = urlsplit(website_url.strip())

        if parsed.scheme not in ("http", "https"):
            raise CatalogueDiscoveryError(
                "Only HTTP and HTTPS websites are supported."
            )

        if not parsed.hostname or parsed.username or parsed.password:
            raise CatalogueDiscoveryError("Invalid website URL.")

        return urlunsplit((
            parsed.scheme,
            parsed.netloc,
            "",
            "",
            "",
        ))

    def _fetch_json(self, url):
        result = self.fetcher.fetch(url)

        if result.is_challenge:
            raise CatalogueDiscoveryError(
                "The website presented an access challenge. "
                "Authorised access is required."
            )

        try:
            return json.loads(result.body)
        except (TypeError, ValueError):
            raise CatalogueDiscoveryError(
                "The catalogue endpoint did not return valid JSON."
            )

    def _discover_shopify(self, base_url):
        products = []
        seen_urls = set()

        for page in range(1, self.max_pages + 1):
            params = urlencode({
                "limit": 250,
                "page": page,
            })

            endpoint = f"{base_url}/products.json?{params}"

            try:
                data = self._fetch_json(endpoint)
            except (FetchError, CatalogueDiscoveryError) as exc:
                if page == 1:
                    raise
                break

            items = data.get("products", [])

            if not isinstance(items, list) or not items:
                break

            for item in items:
                handle = item.get("handle")

                if not handle:
                    continue

                product_url = f"{base_url}/products/{handle}"

                if product_url in seen_urls:
                    continue

                variants = item.get("variants") or []
                first_variant = variants[0] if variants else {}

                products.append({
                    "product_url": product_url,
                    "external_id": str(item.get("id", "")),
                    "title": item.get("title", ""),
                    "sku": first_variant.get("sku", ""),
                    "platform": "shopify",
                })

                seen_urls.add(product_url)

                if len(products) >= self.max_products:
                    return products

            if len(items) < 250:
                break

        return products

    def _discover_woocommerce(self, base_url):
        products = []
        seen_urls = set()

        for page in range(1, self.max_pages + 1):
            params = urlencode({
                "per_page": 100,
                "page": page,
            })

            endpoint = (
                f"{base_url}/wp-json/wc/store/products?{params}"
            )

            try:
                data = self._fetch_json(endpoint)
            except (FetchError, CatalogueDiscoveryError):
                if page == 1:
                    raise
                break

            if not isinstance(data, list) or not data:
                break

            for item in data:
                product_url = item.get("permalink")

                if not product_url or product_url in seen_urls:
                    continue

                products.append({
                    "product_url": product_url,
                    "external_id": str(item.get("id", "")),
                    "title": item.get("name", ""),
                    "sku": item.get("sku", ""),
                    "platform": "woocommerce",
                })

                seen_urls.add(product_url)

                if len(products) >= self.max_products:
                    return products

            if len(data) < 100:
                break

        return products

    def discover(self, website_url, platform=None):
        base_url = self._get_base_url(website_url)

        platform = (
            platform or detect_platform(base_url, "")
        ).lower()

        if platform == "shopify":
            products = self._discover_shopify(base_url)

        elif platform == "woocommerce":
            products = self._discover_woocommerce(base_url)

        else:
            raise CatalogueDiscoveryError(
                f"Catalogue discovery is not yet supported for "
                f"the detected platform: {platform}. "
                "Specify shopify or woocommerce if appropriate."
            )

        return {
            "website": base_url,
            "platform": platform,
            "products_found": len(products),
            "products": products,
            "limit_reached": len(products) >= self.max_products,
        }

    def close(self):
        self.fetcher.close()