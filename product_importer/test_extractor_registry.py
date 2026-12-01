
from product_importer.services.extractor_registry import ExtractorRegistry

registry = ExtractorRegistry()

print("\n--- AVAILABLE EXTRACTORS ---")

for name in registry.extractors:
    print(name, "OK")

# Test WooCommerce selection.
woocommerce = registry.get_extractor("woocommerce")
assert woocommerce is not None

# Test Shopify selection.
shopify = registry.get_extractor("shopify")
assert shopify is not None

# Test Magento selection.
magento = registry.get_extractor("magento")
assert magento is not None

# Test JSON-LD selection.
jsonld = registry.get_extractor("jsonld")
assert jsonld is not None

# Test generic HTML selection.
html = registry.get_extractor("html")
assert html is not None

print("\nAll extractor registry checks passed.")

