
from product_importer.services.extractors.shopify import ShopifyExtractor


sample_product = {
    "id": 987654321,
    "title": "Samsung 55 Inch Smart TV",
    "handle": "samsung-55-inch-smart-tv",
    "vendor": "Samsung",
    "product_type": "Televisions",
    "tags": ["Samsung", "4K", "Smart TV"],
    "body_html": "<p>55-inch 4K UHD Smart Television.</p>",
    "images": [
        "https://example.com/tv-front.jpg",
        "https://example.com/tv-side.jpg"
    ],
    "featured_image": "https://example.com/tv-front.jpg",
    "variants": [
        {
            "id": 123456,
            "sku": "SAM-TV55",
            "price": "85000.00",
            "available": True,
            "option1": "55 inch"
        }
    ],
    "options": [
        {
            "name": "Screen Size",
            "values": ["55 inch"]
        }
    ]
}


extractor = ShopifyExtractor()

products = extractor.extract(
    sample_product,
    "https://example.com"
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
