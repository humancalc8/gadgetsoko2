
from .fetcher import WebsiteFetcher, FetchError
from .extractor_registry import ExtractorRegistry


class ProductPageImportService:
    """
    Fetches a product page and extracts its product information.

    This service does not save or publish products.
    """

    def __init__(self, fetcher=None, registry=None):
        self.fetcher = fetcher or WebsiteFetcher()
        self.registry = registry or ExtractorRegistry()

    def extract_url(self, url, platform=None):
        result = self.fetcher.fetch(url)

        if result.is_challenge:
            raise FetchError(
                "The website presented an access challenge. "
                "Manual or authorised access is required."
            )

        products = self.registry.extract(
            content=result.body,
            page_url=result.url,
            platform=platform,
        )

        return {
            "url": result.url,
            "status_code": result.status_code,
            "content_type": result.content_type,
            "platform": platform or "auto-detected",
            "products_found": len(products),
            "products": products,
        }

    def close(self):
        self.fetcher.close()
