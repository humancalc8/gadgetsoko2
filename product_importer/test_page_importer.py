
import json

from product_importer.services.fetcher import FetchResult
from product_importer.services.page_importer import (
    ProductPageImportService,
)


SAMPLE_URL = "https://example.com/products/samsung-tv/"

sample_html = """
<html>
<head>
<script type="application/ld+json">
{
    "@context": "https://schema.org",
    "@type": "Product",
    "name": "Samsung 55 Inch Smart TV",
    "sku": "SAM-TV55",
    "brand": {
        "@type": "Brand",
        "name": "Samsung"
    },
    "description": "55-inch 4K UHD Smart Television.",
    "image": [
        "https://example.com/images/tv-front.jpg"
    ],
    "offers": {
        "@type": "Offer",
        "price": "85000",
        "priceCurrency": "KES",
        "availability": "https://schema.org/InStock"
    }
}
</script>
</head>
<body>
<h1>Samsung 55 Inch Smart TV</h1>
</body>
</html>
"""


class FakeFetcher:
    def fetch(self, url):
        assert url == SAMPLE_URL

        return FetchResult(
            url=url,
            status_code=200,
            content_type="text/html",
            body=sample_html,
            is_challenge=False,
        )

    def close(self):
        pass


service = ProductPageImportService(
    fetcher=FakeFetcher()
)

result = service.extract_url(
    SAMPLE_URL,
    platform="jsonld"
)

print("--- PAGE IMPORT TEST ---")
print("URL:", result["url"])
print("HTTP status:", result["status_code"])
print("Products found:", result["products_found"])

for product in result["products"]:
    print("Name:", product.title)
    print("SKU:", product.sku)
    print("Brand:", product.brand)
    print("Price:", product.price)
    print("Currency:", product.currency)
    print("Images:", product.image_urls)

assert result["products_found"] == 1
assert result["products"][0].title == "Samsung 55 Inch Smart TV"
assert result["products"][0].sku == "SAM-TV55"

print("\nPage importer test passed.")
