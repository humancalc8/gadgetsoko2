
import logging

from .source_detector import detect_platform

from .extractors.jsonld import JSONLDExtractor
from .extractors.html_extractor import HTMLExtractor
from .extractors.shopify import ShopifyExtractor
from .extractors.woocommerce import WooCommerceExtractor
from .extractors.magento import MagentoExtractor
from .extractors.jumia import JumiaExtractor

logger = logging.getLogger(__name__)


class ExtractorRegistry:
    """
    Selects and runs the most appropriate product extractor.

    Extraction priority:
    1. Platform-specific extractor.
    2. JSON-LD structured product data.
    3. Generic HTML extraction.

    Microless uses the existing HTMLExtractor.
    This class does not save products or modify the database.
    """

    def __init__(self):
        html_extractor = HTMLExtractor()

        self.extractors = {
            "jumia": JumiaExtractor(),
            "shopify": ShopifyExtractor(),
            "woocommerce": WooCommerceExtractor(),
            "magento": MagentoExtractor(),

            # Microless currently uses the generic HTML extractor.
            "microless": html_extractor,

            "jsonld": JSONLDExtractor(),
            "html": html_extractor,
        }

        self.platform_aliases = {
            "woo-commerce": "woocommerce",
            "woo_commerce": "woocommerce",
            "magento2": "magento",
            "magento-2": "magento",
            "microless.com": "microless",
        }

    def _normalise_platform(self, platform):
        if not platform:
            return None

        platform = str(platform).strip().lower()

        if platform in (
            "",
            "custom",
            "auto",
            "automatic",
            "unknown",
        ):
            return None

        return self.platform_aliases.get(platform, platform)

    def get_extractor(self, platform):
        platform = self._normalise_platform(platform)
        return self.extractors.get(platform)

    def _run_extractor(
        self,
        extractor_name,
        extractor,
        content,
        page_url,
    ):
        try:
            products = extractor.extract(content, page_url)

            if products is None:
                return []

            if not isinstance(products, (list, tuple)):
                logger.warning(
                    "%s returned an unexpected result type for %s",
                    extractor_name,
                    page_url,
                )
                return []

            return list(products)

        except Exception:
            logger.exception(
                "%s extractor failed for %s",
                extractor_name,
                page_url,
            )
            return []

    def extract(self, content, page_url, platform=None):
        if not content:
            return []

        if not isinstance(content, str):
            logger.warning(
                "Unsupported page content type for %s",
                page_url,
            )
            return []

        normalised_platform = self._normalise_platform(platform)

        if normalised_platform is None:
            normalised_platform = self._normalise_platform(
                detect_platform(page_url, content)
            )

        # Run the platform-specific extractor first.
        if normalised_platform:
            extractor = self.get_extractor(normalised_platform)

            if extractor:
                products = self._run_extractor(
                    normalised_platform,
                    extractor,
                    content,
                    page_url,
                )

                if products:
                    return products
            else:
                logger.info(
                    "No dedicated extractor registered for '%s'. "
                    "Trying general extractors.",
                    normalised_platform,
                )

        # JSON-LD fallback.
        if normalised_platform != "jsonld":
            products = self._run_extractor(
                "jsonld",
                self.extractors["jsonld"],
                content,
                page_url,
            )

            if products:
                return products

        # Generic HTML fallback.
        if normalised_platform != "html":
            products = self._run_extractor(
                "html",
                self.extractors["html"],
                content,
                page_url,
            )

            if products:
                return products

        return []
