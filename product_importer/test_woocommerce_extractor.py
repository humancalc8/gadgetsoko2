
from product_importer.services.extractors.woocommerce import (
    WooCommerceExtractor,
)

sample = {
    "id": 1024,
    "name": "HP LaserJet Pro M404dn",
    "slug": "hp-laserjet-pro-m404dn",
    "permalink": "https://example.com/product/hp-laserjet-pro-m404dn/",
    "sku": "HP-M404DN",
    "price": "45500",
    "regular_price": "48000",
    "description": "<p>Designed for reliable office printing.</p>",
    "short_description": "<p>Fast professional monochrome laser printer.</p>",
    "categories": [
        {"id": 12, "name": "Printers"}
    ],
    "brands": [
        {"id": 5, "name": "HP"}
    ],
    "images": [
        {"src": "https://example.com/media/hp-printer-front.jpg"},
        {"src": "https://example.com/media/hp-printer-side.jpg"},
    ],
    "attributes": [
        {"name": "Print Technology", "options": ["Laser"]},
        {"name": "Connectivity", "options": ["USB", "Ethernet"]},
    ],
    "stock_status": "instock",
}

extractor = WooCommerceExtractor()
products = extractor.extract(
    sample,
    "https://example.com/product/hp-laserjet-pro-m404dn/"
)

for product in products:
    print("Name:", product.title)
    print("SKU:", product.sku)
    print("Brand:", product.brand)
    print("Category:", product.category)
    print("Price:", product.price)
    print("Description:", product.description)
    print("Images:", product.image_urls)
    print("Specifications:", product.specifications)
    print("Availability:", product.availability)
    print("Platform:", product.source_platform)
