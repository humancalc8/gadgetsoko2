# UPCitemdb integration

The Product Finder now checks UPCitemdb first for numeric UPC/EAN/GTIN/ISBN-like barcodes.

- Free Explorer endpoint: `https://api.upcitemdb.com/prod/trial/lookup`
- No API key is required for the free Explorer tier.
- Official documentation currently states 100 combined requests/day, with additional burst limits.
- The app checks UPCitemdb before the Open Facts datasets.
- If UPCitemdb returns a product, the app skips the other barcode databases for that scan.
- A 404 / `NOT_FOUND` is treated as "no record found", not as a source outage.
- HTTP 429 is reported as a rate limit, not as "product not found".

The API is a lookup source, not a guarantee that every product is indexed. External results remain candidates and should be checked before publishing.
