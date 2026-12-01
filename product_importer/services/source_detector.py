
import re
from urllib.parse import urlparse


SUPPORTED_PLATFORMS = {
    "woocommerce": "WooCommerce",
    "shopify": "Shopify",
    "magento": "Magento",
    "bigcommerce": "BigCommerce",
    "prestashop": "PrestaShop",
    "opencart": "OpenCart",
    "wix": "Wix",
    "squarespace": "Squarespace",
}


def detect_platform(url, html=""):
    """
    Detect a likely e-commerce platform using the URL and HTML.

    Returns a normalised platform identifier.
    """

    parsed = urlparse(url)
    hostname = (parsed.hostname or "").lower()
    content = (html or "").lower()

    # Shopify
    if (
        "myshopify.com" in hostname
        or "cdn.shopify.com" in content
        or "shopify.theme" in content
        or "shopify" in content and "shopify-section" in content
    ):
        return "shopify"

    # WooCommerce
    if (
        "woocommerce" in content
        or "wc-ajax" in content
        or "wp-content/plugins/woocommerce" in content
    ):
        return "woocommerce"

    # Magento
    if (
        "mage/" in content
        or "magento" in content
        or "catalog/product" in content
    ):
        return "magento"

    # BigCommerce
    if (
        "bigcommerce" in content
        or "cdn11.bigcommerce.com" in content
    ):
        return "bigcommerce"

    # PrestaShop
    if (
        "prestashop" in content
        or "prestashop" in hostname
    ):
        return "prestashop"

    # OpenCart
    if (
        "opencart" in content
        or "catalog/view/theme" in content
    ):
        return "opencart"

    # Wix
    if (
        "wix.com" in content
        or "wixstatic.com" in content
    ):
        return "wix"

    # Squarespace
    if (
        "squarespace" in content
        or "static1.squarespace.com" in content
    ):
        return "squarespace"

    return "custom"


def detect_access_challenge(html=""):
    """
    Identify common access challenge pages.

    This does not attempt to bypass them.
    """

    content = (html or "").lower()

    indicators = [
        "just a moment...",
        "checking your browser",
        "cf-browser-verification",
        "challenge-platform",
        "attention required! | cloudflare",
        "verify you are human",
    ]

    return any(indicator in content for indicator in indicators)


def get_platform_display_name(platform):
    return SUPPORTED_PLATFORMS.get(
        platform,
        "Custom website"
    )
