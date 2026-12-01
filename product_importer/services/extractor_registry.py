
from .source_detector import detect_platform
from .extractors.jsonld import JSONLDExtractor
from .extractors.html_extractor import HTMLExtractor
from .extractors.shopify import ShopifyExtractor
from .extractors.woocommerce import WooCommerceExtractor
from .extractors.magento import MagentoExtractor


class ExtractorRegistry:

    def __init__(self):
        self.extractors = {
            "shopify": ShopifyExtractor(),
            "woocommerce": WooCommerceExtractor(),
            "magento": MagentoExtractor(),
            "jsonld": JSONLDExtractor(),
            "html": HTMLExtractor(),
        }

    def get_extractor(self, platform):
        return self.extractors.get(platform)

    def extract(self, content, page_url, platform=None):

        if platform is None:
            html = content if isinstance(content, str) else ""
            platform = detect_platform(page_url, html)

        # Try the platform-specific extractor first.
        extractor = self.get_extractor(platform)

        if extractor:
            try:
                products = extractor.extract(content, page_url)

                if products:
                    return products

            except Exception as exc:
                print(f"{platform} extractor failed: {exc}")

        # Try JSON-LD for HTML pages.
        if isinstance(content, str):
            try:
                products = self.extractors["jsonld"].extract(
                    content, page_url
                )

                if products:
                    return products

            except Exception as exc:
                print(f"JSON-LD extractor failed: {exc}")

        # Final fallback to generic HTML.
        if isinstance(content, str):
            try:
                return self.extractors["html"].extract(
                    content, page_url
                )

            except Exception as exc:
                print(f"HTML extractor failed: {exc}")

        return []
