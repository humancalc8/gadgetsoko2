
from product_importer.services.sitemap_discovery import SitemapDiscovery
from product_importer.services.fetcher import FetchResult, FetchError


BASE = "https://example.com"

SITEMAP = """<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
    <url>
        <loc>https://example.com/product/samsung-tv/</loc>
    </url>
    <url>
        <loc>https://example.com/product/hp-printer/</loc>
    </url>
    <url>
        <loc>https://example.com/category/electronics/</loc>
    </url>
    <url>
        <loc>https://example.com/blog/buying-guide/</loc>
    </url>
</urlset>
"""


class FakeFetcher:

    def fetch(self, url):
        if url.endswith("robots.txt"):
            return FetchResult(
                url=url,
                status_code=200,
                content_type="text/plain",
                body="User-agent: *\nSitemap: https://example.com/sitemap.xml",
            )

        if url.endswith("sitemap.xml"):
            return FetchResult(
                url=url,
                status_code=200,
                content_type="application/xml",
                body=SITEMAP,
            )

        raise FetchError("Simulated sitemap not found: " + url)

    def close(self):
        pass

discovery = SitemapDiscovery(fetcher=FakeFetcher())

result = discovery.discover(BASE)

print("--- SITEMAP DISCOVERY TEST ---")
print("Website:", result["website"])
print("Sitemaps checked:", result["sitemaps_checked"])
print("Products found:", result["product_urls_found"])

for url in result["product_urls"]:
    print("Product:", url)

assert result["product_urls_found"] == 2
assert any("samsung-tv" in url for url in result["product_urls"])
assert any("hp-printer" in url for url in result["product_urls"])

print("\nSitemap discovery test passed.")
