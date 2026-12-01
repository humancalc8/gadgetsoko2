from product_importer.services.catalogue_discovery import CatalogueDiscovery
from product_importer.services.fetcher import FetchResult


class FakeFetcher:

    def __init__(self):
        self.calls = []

    def fetch(self, url):
        self.calls.append(url)

        # Shopify catalogue
        if "products.json" in url:
            if "page=1" in url:
                body = {
                    "products": [
                        {
                            "id": 101,
                            "title": "Samsung 55 Inch Smart TV",
                            "handle": "samsung-55-inch-tv",
                            "variants": [{"sku": "SAM-TV55"}],
                        },
                        {
                            "id": 102,
                            "title": "HP LaserJet Printer",
                            "handle": "hp-laserjet-printer",
                            "variants": [{"sku": "HP-M404DN"}],
                        },
                    ]
                }
            else:
                body = {"products": []}

            import json

            return FetchResult(
                url=url,
                status_code=200,
                content_type="application/json",
                body=json.dumps(body),
                is_challenge=False,
            )

        # WooCommerce catalogue
        if "/wc/store/products" in url:
            if "page=1" in url:
                body = [
                    {
                        "id": 201,
                        "name": "Dell Latitude 5440",
                        "sku": "DELL-LAT-5440",
                        "permalink": "https://woo.example.com/product/dell-latitude-5440/",
                    },
                    {
                        "id": 202,
                        "name": "Lenovo ThinkPad",
                        "sku": "LEN-THINKPAD",
                        "permalink": "https://woo.example.com/product/lenovo-thinkpad/",
                    },
                ]
            else:
                body = []

            import json

            return FetchResult(
                url=url,
                status_code=200,
                content_type="application/json",
                body=json.dumps(body),
                is_challenge=False,
            )

        raise Exception("Unexpected URL: " + url)

    def close(self):
        pass


def run_tests():

    print("--- SHOPIFY CATALOGUE TEST ---")

    fetcher = FakeFetcher()
    discovery = CatalogueDiscovery(fetcher=fetcher)

    result = discovery.discover(
        "https://shopify.example.com",
        platform="shopify",
    )

    print("Platform:", result["platform"])
    print("Products found:", result["products_found"])

    for product in result["products"]:
        print("Product:", product["title"])
        print("SKU:", product["sku"])
        print("URL:", product["product_url"])

    assert result["products_found"] == 2
    assert result["products"][0]["sku"] == "SAM-TV55"

    print("\n--- WOOCOMMERCE CATALOGUE TEST ---")

    fetcher = FakeFetcher()
    discovery = CatalogueDiscovery(fetcher=fetcher)

    result = discovery.discover(
        "https://woo.example.com",
        platform="woocommerce",
    )

    print("Platform:", result["platform"])
    print("Products found:", result["products_found"])

    for product in result["products"]:
        print("Product:", product["title"])
        print("SKU:", product["sku"])
        print("URL:", product["product_url"])

    assert result["products_found"] == 2
    assert result["products"][0]["sku"] == "DELL-LAT-5440"

    print("\nAll catalogue discovery tests passed.")


if __name__ == "__main__":
    run_tests()