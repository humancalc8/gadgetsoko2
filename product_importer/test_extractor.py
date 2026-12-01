
from product_importer.services.extractors.jsonld import JSONLDExtractor


sample_html = """
<html>
<head>
<script type="application/ld+json">
{
    "@context": "https://schema.org",
    "@type": "Product",
    "name": "Samsung 55 Inch Smart TV",
    "sku": "TV-55001",
    "brand": {
        "@type": "Brand",
        "name": "Samsung"
    },
    "description": "A 55-inch 4K Smart Television.",
    "image": [
        "https://example.com/images/tv-front.jpg",
        "https://example.com/images/tv-side.jpg"
    ],
    "offers": {
        "@type": "Offer",
        "price": "85000",
        "priceCurrency": "KES",
        "availability": "https://schema.org/InStock"
    },
    "additionalProperty": [
        {
            "@type": "PropertyValue",
            "name": "Resolution",
            "value": "4K UHD"
        },
        {
            "@type": "PropertyValue",
            "name": "Screen Size",
            "value": "55 inches"
        }
    ]
}
</script>
</head>
<body></body>
</html>
"""


extractor = JSONLDExtractor()

products = extractor.extract(
    sample_html,
    "https://example.com/products/samsung-tv"
)

for product in products:
    print("Name:", product.title)
    print("SKU:", product.sku)
    print("Brand:", product.brand)
    print("Price:", product.price)
    print("Currency:", product.currency)
    print("Description:", product.description)
    print("Images:", product.image_urls)
    print("Specifications:", product.specifications)
