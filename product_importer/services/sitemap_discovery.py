
import re
import xml.etree.ElementTree as ET

from urllib.parse import urlsplit, urlunsplit

from .fetcher import WebsiteFetcher, FetchError


class SitemapDiscovery:
    """
    Discovers product-page candidates through a website's
    robots.txt and XML sitemaps.

    It does not crawl arbitrary links or bypass access controls.
    """

    MAX_SITEMAPS = 20
    MAX_DEPTH = 3
    MAX_URLS = 500

    PRODUCT_PATH_HINTS = (
        "/product/",
        "/products/",
        "/product-detail/",
        "/product-details/",
        "/catalog/product/",
        "/shop/",
        "/p/",
    )

    EXCLUDED_PATH_HINTS = (
        "/category/",
        "/categories/",
        "/tag/",
        "/tags/",
        "/blog/",
        "/blogs/",
        "/news/",
        "/account/",
        "/cart/",
        "/checkout/",
        "/search/",
        "/wp-admin/",
    )

    def __init__(self, fetcher=None):
        self.fetcher = fetcher or WebsiteFetcher()

    @staticmethod
    def _normalise_url(url):
        parsed = urlsplit(url.strip())

        if parsed.scheme not in ("http", "https"):
            return None

        if not parsed.hostname:
            return None

        # Remove fragments; retain query parameters.
        return urlunsplit((
            parsed.scheme,
            parsed.netloc,
            parsed.path or "/",
            parsed.query,
            "",
        ))

    @staticmethod
    def _same_host(url, original_host):
        parsed = urlsplit(url)

        return (
            parsed.hostname or ""
        ).lower().rstrip(".") == original_host.lower().rstrip(".")

    @staticmethod
    def _looks_like_product(url):
        path = urlsplit(url).path.lower()

        if any(hint in path for hint in SitemapDiscovery.EXCLUDED_PATH_HINTS):
            return False

        return any(
            hint in path
            for hint in SitemapDiscovery.PRODUCT_PATH_HINTS
        )

    @staticmethod
    def _parse_xml(body):
        # Reject DTD/entity declarations before parsing.
        if re.search(r"<!\s*(DOCTYPE|ENTITY)\b", body, re.IGNORECASE):
            raise ValueError("XML DTD and entity declarations are not allowed.")

        return ET.fromstring(body)

    @staticmethod
    def _local_name(tag):
        return tag.rsplit("}", 1)[-1].lower()

    def _get_locations(self, root):
        locations = []

        for element in root.iter():
            if self._local_name(element.tag) == "loc" and element.text:
                locations.append(element.text.strip())

        return locations

    def discover(self, website_url, max_urls=None):
        website_url = self._normalise_url(website_url)

        if not website_url:
            raise ValueError("Enter a valid HTTP or HTTPS website URL.")

        parsed = urlsplit(website_url)
        original_host = parsed.hostname

        max_urls = min(
            max(1, int(max_urls or self.MAX_URLS)),
            self.MAX_URLS,
        )

        root_url = f"{parsed.scheme}://{parsed.netloc}/"

        sitemap_queue = []
        visited_sitemaps = set()
        discovered_urls = set()

        # First inspect robots.txt for sitemap declarations.
        robots_url = root_url + "robots.txt"

        try:
            robots_result = self.fetcher.fetch(robots_url)

            for line in robots_result.body.splitlines():
                if line.strip().lower().startswith("sitemap:"):
                    sitemap_url = line.split(":", 1)[1].strip()
                    sitemap_url = self._normalise_url(sitemap_url)

                    if sitemap_url and self._same_host(
                        sitemap_url, original_host
                    ):
                        sitemap_queue.append((sitemap_url, 0))

        except FetchError:
            pass

        # Standard sitemap locations used by common platforms.
        standard_sitemaps = [
            "sitemap.xml",
            "sitemap_index.xml",
            "wp-sitemap.xml",
            "sitemap-index.xml",
        ]

        for path in standard_sitemaps:
            sitemap_queue.append((root_url + path, 0))

        sitemap_count = 0

        while sitemap_queue and sitemap_count < self.MAX_SITEMAPS:
            sitemap_url, depth = sitemap_queue.pop(0)

            if sitemap_url in visited_sitemaps:
                continue

            if depth > self.MAX_DEPTH:
                continue

            if not self._same_host(sitemap_url, original_host):
                continue

            visited_sitemaps.add(sitemap_url)
            sitemap_count += 1

            try:
                result = self.fetcher.fetch(sitemap_url)

                if result.is_challenge:
                    continue

                root = self._parse_xml(result.body)

            except (FetchError, ET.ParseError, ValueError):
                continue

            root_type = self._local_name(root.tag)
            locations = self._get_locations(root)

            if root_type == "sitemapindex":
                for location in locations:
                    child_url = self._normalise_url(location)

                    if (
                        child_url
                        and self._same_host(child_url, original_host)
                        and child_url not in visited_sitemaps
                    ):
                        sitemap_queue.append((child_url, depth + 1))

            elif root_type == "urlset":
                for location in locations:
                    page_url = self._normalise_url(location)

                    if not page_url:
                        continue

                    if not self._same_host(page_url, original_host):
                        continue

                    if self._looks_like_product(page_url):
                        discovered_urls.add(page_url)

                    if len(discovered_urls) >= max_urls:
                        break

            if len(discovered_urls) >= max_urls:
                break

        return {
            "website": website_url,
            "sitemaps_checked": sitemap_count,
            "product_urls_found": len(discovered_urls),
            "product_urls": sorted(discovered_urls),
            "limit_reached": len(discovered_urls) >= max_urls,
        }

    def close(self):
        self.fetcher.close()
