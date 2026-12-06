
from urllib.parse import urlsplit

from .fetcher import WebsiteFetcher, FetchError
from .extractor_registry import ExtractorRegistry


class ProductPageImportService:
    """
    Fetches a product page and extracts product information.

    Responsibilities:
    - Validate product page URLs.
    - Fetch the requested page.
    - Reject access challenges.
    - Validate the response.
    - Pass page content to the correct extractor.

    This service does not save or publish products.
    """

    MAX_RESPONSE_SIZE = 15 * 1024 * 1024

    ALLOWED_SCHEMES = {"http", "https"}

    HTML_CONTENT_TYPES = {
        "text/html",
        "application/xhtml+xml",
    }

    def __init__(self, fetcher=None, registry=None):

        self.fetcher = fetcher or WebsiteFetcher()

        self.registry = registry or ExtractorRegistry()

    # =========================================================
    # URL VALIDATION
    # =========================================================

    def _validate_url(self, url):

        if not isinstance(url, str) or not url.strip():
            raise FetchError(
                "A valid product page URL is required."
            )

        url = url.strip()

        try:
            parsed = urlsplit(url)

        except ValueError:
            raise FetchError(
                "The supplied product URL is invalid."
            )

        if parsed.scheme.lower() not in self.ALLOWED_SCHEMES:
            raise FetchError(
                "Only HTTP and HTTPS product URLs are supported."
            )

        if not parsed.hostname:
            raise FetchError(
                "The product URL must contain a valid hostname."
            )

        if parsed.username or parsed.password:
            raise FetchError(
                "URLs containing embedded credentials are not allowed."
            )

        return url

    # =========================================================
    # RESPONSE VALIDATION
    # =========================================================

    def _validate_response(self, result):

        if result.is_challenge:
            raise FetchError(
                "The website presented an access challenge. "
                "Manual or authorised access is required."
            )

        if not result.body:
            raise FetchError(
                "The website returned an empty product page."
            )

        if len(result.body) > self.MAX_RESPONSE_SIZE:
            raise FetchError(
                "The product page exceeds the permitted "
                "15 MB response size."
            )

        content_type = (
            result.content_type or ""
        ).split(";")[0].strip().lower()

        if content_type not in self.HTML_CONTENT_TYPES:
            raise FetchError(
                f"Unsupported response content type: "
                f"{content_type or 'unknown'}. "
                "An HTML product page is required."
            )

        if not result.url:
            raise FetchError(
                "The fetcher did not return the final page URL."
            )

    # =========================================================
    # PRODUCT PAGE EXTRACTION
    # =========================================================

    def extract_url(self, url, platform=None):

        url = self._validate_url(url)

        result = self.fetcher.fetch(url)

        self._validate_response(result)

        products = self.registry.extract(
            content=result.body,
            page_url=result.url,
            platform=platform,
        )

        if products is None:
            products = []

        return {
            "url": result.url,
            "status_code": result.status_code,
            "content_type": result.content_type,
            "platform": platform or "auto-detected",
            "products_found": len(products),
            "products": products,
        }

    # =========================================================
    # CLEANUP
    # =========================================================

    def close(self):

        if self.fetcher:
            self.fetcher.close()
