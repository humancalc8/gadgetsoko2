
from product_importer.services.fetcher import (
    WebsiteFetcher,
    FetchError,
)

print("--- WEBSITE FETCHER SECURITY TESTS ---")

# Test 1: Reject localhost.
try:
    WebsiteFetcher._validate_url("http://localhost/test")
    raise AssertionError("Localhost should have been blocked.")
except FetchError:
    print("Localhost blocked: OK")

# Test 2: Reject private IP addresses.
try:
    WebsiteFetcher._validate_url("http://192.168.1.10/")
    raise AssertionError("Private IP should have been blocked.")
except FetchError:
    print("Private IP blocked: OK")

# Test 3: Reject unsupported protocols.
try:
    WebsiteFetcher._validate_url("file:///C:/Windows/win.ini")
    raise AssertionError("File protocol should have been blocked.")
except FetchError:
    print("Unsupported protocol blocked: OK")

# Test 4: Reject URLs with embedded credentials.
try:
    WebsiteFetcher._validate_url(
        "https://user:password@example.com/"
    )
    raise AssertionError("Credential URL should have been blocked.")
except FetchError:
    print("Embedded credentials blocked: OK")

print("\nAll fetcher security tests passed.")
