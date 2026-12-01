
from product_importer.services.extractors.html_extractor import HTMLExtractor


sample_html = """
<html>
<head>
    <meta property="og:title" content="HP LaserJet Pro Printer">
    <meta property="og:description" content="Professional laser printer.">
</head>
<body>

    <h1 class="product_title">HP LaserJet Pro M404dn</h1>

    <div class="product-brand">HP</div>

    <span class="sku">HP-M404DN</span>

    <p class="price">
        KSh 45,500
    </p>

    <div class="woocommerce-product-details__short-description">
        Fast professional monochrome laser printer.
    </div>

    <div id="tab-description">
        <p>Designed for reliable office printing.</p>
    </div>

    <div class="woocommerce-product-gallery">
        <img
            src="/media/hp-printer-front.jpg"
            alt="HP printer front"
        >
        <img
            src="/media/hp-printer-side.jpg"
            alt="HP printer side"
        >
    </div>

    <table class="woocommerce-product-attributes">
        <tr>
            <th>Print Technology</th>
            <td>Laser</td>
        </tr>
        <tr>
            <th>Connectivity</th>
            <td>USB, Ethernet</td>
        </tr>
    </table>

    <p class="stock">In stock</p>

</body>
</html>
"""


extractor = HTMLExtractor()

products = extractor.extract(
    sample_html,
    "https://example.com/products/hp-printer"
)

for product in products:
    print("Name:", product.title)
    print("SKU:", product.sku)
    print("Brand:", product.brand)
    print("Price:", product.price)
    print("Currency:", product.currency)
    print("Short description:", product.short_description)
    print("Description:", product.description)
    print("Images:", product.image_urls)
    print("Specifications:", product.specifications)
    print("Availability:", product.availability)
