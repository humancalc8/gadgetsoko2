
import re
from urllib.parse import urlparse


SUPPORTED_PLATFORMS = {
    "jumia": "Jumia",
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
    Detect an e-commerce platform using hostname and HTML.

    Returns a normalised platform identifier.

    Detection order prioritises known marketplaces before
    general e-commerce platform signatures.
    """

    try:
        parsed = urlparse(url)
        hostname = (parsed.hostname or "").lower()
    except (ValueError, TypeError):
        hostname = ""

    content = (html or "").lower()

    # -----------------------------------------------------
    # JUMIA MARKETPLACE
    # -----------------------------------------------------

    jumia_domains = (
        "jumia.co.ke",
        "jumia.com",
        "jumia.ug",
        "jumia.ng",
        "jumia.gh",
        "jumia.ci",
        "jumia.ma",
        "jumia.sn",
        "jumia.dz",
        "jumia.eg",
    )

    if any(
        hostname == domain or hostname.endswith("." + domain)
        for domain in jumia_domains
    ):
        return "jumia"

    if (
        "jumia" in hostname
        or "jumia" in content
        and (
            "product" in content
            or "sku" in content
            or "price" in content
        )
    ):
        return "jumia"

    # -----------------------------------------------------
    # SHOPIFY
    # -----------------------------------------------------

    if (
        "myshopify.com" in hostname
        or "cdn.shopify.com" in content
        or "shopify.theme" in content
        or (
            "shopify" in content
            and "shopify-section" in content
        )
    ):
        return "shopify"

    # -----------------------------------------------------
    # WOOCOMMERCE
    # -----------------------------------------------------

    if (
        "woocommerce" in content
        or "wc-ajax" in content
        or "wp-content/plugins/woocommerce" in content
    ):
        return "woocommerce"

    # -----------------------------------------------------
    # MAGENTO
    # -----------------------------------------------------

    if (
        "mage/" in content
        or "magento" in content
        or "catalog/product" in content
    ):
        return "magento"

    # -----------------------------------------------------
    # BIGCOMMERCE
    # -----------------------------------------------------

    if (
        "bigcommerce" in content
        or "cdn11.bigcommerce.com" in content
    ):
        return "bigcommerce"

    # -----------------------------------------------------
    # PRESTASHOP
    # -----------------------------------------------------

    if (
        "prestashop" in content
        or "prestashop" in hostname
    ):
        return "prestashop"

    # -----------------------------------------------------
    # OPENCART
    # -----------------------------------------------------

    if (
        "opencart" in content
        or "catalog/view/theme" in content
    ):
        return "opencart"

    # -----------------------------------------------------
    # WIX
    # -----------------------------------------------------

    if (
        "wix.com" in content
        or "wixstatic.com" in content
    ):
        return "wix"

    # -----------------------------------------------------
    # SQUARESPACE
    # -----------------------------------------------------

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
        "enable javascript and cookies to continue",
        "unusual traffic detected",
    ]

    return any(
        indicator in content
        for indicator in indicators
    )


def get_platform_display_name(platform):

    platform = (platform or "").strip().lower()

    return SUPPORTED_PLATFORMS.get(
        platform,
        "Custom website",
    )
