
import ipaddress
import socket
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

import requests

from .source_detector import detect_access_challenge


@dataclass
class FetchResult:
    url: str
    status_code: int
    content_type: str
    body: str
    is_challenge: bool = False


@dataclass
class ImageFetchResult:
    url: str
    content_type: str
    extension: str
    body: bytes


class FetchError(Exception):
    """Raised when a website cannot be fetched safely."""


class WebsiteFetcher:
    USER_AGENT = (
        "GadgetSokoProductImporter/1.0 "
        "(product catalogue indexing; contact: admin@gadgetsoko.co.ke)"
    )

    TIMEOUT = (8, 20)
    MAX_BYTES = 5 * 1024 * 1024
    MAX_IMAGE_BYTES = 5 * 1024 * 1024
    MAX_REDIRECTS = 5

    ALLOWED_CONTENT_TYPES = (
        "text/html",
        "application/xhtml+xml",
        "application/json",
        "application/ld+json",
        "text/plain",
        "application/xml",
        "text/xml",
    )

    IMAGE_TYPES = {
        "image/jpeg": (".jpg", "jpeg"),
        "image/png": (".png", "png"),
        "image/webp": (".webp", "webp"),
        "image/gif": (".gif", "gif"),
    }

    def __init__(self):
        self.session = requests.Session()
        self.session.trust_env = False

        self.session.headers.update({
            "User-Agent": self.USER_AGENT,
            "Accept": (
                "text/html,application/xhtml+xml,"
                "application/json,application/ld+json;q=0.9,*/*;q=0.5"
            ),
        })

    @staticmethod
    def _validate_url(url):
        """Reject unsafe and non-public destinations."""

        try:
            parsed = urlsplit(url)

            if parsed.scheme.lower() not in ("http", "https"):
                raise FetchError("Only HTTP and HTTPS URLs are allowed.")

            if not parsed.hostname:
                raise FetchError("The URL has no hostname.")

            if parsed.username or parsed.password:
                raise FetchError("URLs containing credentials are not allowed.")

            if parsed.port not in (None, 80, 443):
                raise FetchError("This destination port is not allowed.")

            hostname = parsed.hostname.rstrip(".").lower()

            if hostname in ("localhost", "localhost.localdomain"):
                raise FetchError("Localhost destinations are blocked.")

            try:
                addresses = socket.getaddrinfo(
                    hostname,
                    parsed.port or (
                        443 if parsed.scheme == "https" else 80
                    ),
                    type=socket.SOCK_STREAM,
                )
            except socket.gaierror:
                raise FetchError("The website hostname could not be resolved.")

            if not addresses:
                raise FetchError("No destination IP address was found.")

            for address in addresses:
                ip = ipaddress.ip_address(address[4][0])

                if not ip.is_global:
                    raise FetchError(
                        "The website resolves to a non-public IP address."
                    )

            return url

        except ValueError as exc:
            raise FetchError(f"Invalid URL: {exc}")

    @staticmethod
    def _check_content_length(response, maximum):
        content_length = response.headers.get("Content-Length")

        if content_length:
            try:
                if int(content_length) > maximum:
                    raise FetchError(
                        "The download exceeds the maximum allowed size."
                    )
            except ValueError:
                raise FetchError("Invalid Content-Length header.")

    def fetch(self, url):
        """Fetch an HTML, XML or JSON page."""

        current_url = url

        for redirect_number in range(self.MAX_REDIRECTS + 1):
            self._validate_url(current_url)

            try:
                response = self.session.get(
                    current_url,
                    timeout=self.TIMEOUT,
                    allow_redirects=False,
                    stream=True,
                    verify=True,
                )
            except requests.RequestException as exc:
                raise FetchError(f"Website request failed: {exc}")

            try:
                if response.is_redirect or response.is_permanent_redirect:
                    location = response.headers.get("Location")

                    if not location:
                        raise FetchError(
                            "Redirect returned without a destination."
                        )

                    if redirect_number >= self.MAX_REDIRECTS:
                        raise FetchError("Too many redirects.")

                    current_url = urljoin(current_url, location)
                    continue

                if response.status_code in (403, 429, 503):
                    raise FetchError(
                        f"Website denied or limited the request "
                        f"(HTTP {response.status_code}). "
                        "Access challenges and rate limits are not bypassed."
                    )

                if response.status_code >= 400:
                    raise FetchError(
                        f"Website returned HTTP {response.status_code}."
                    )

                content_type = (
                    response.headers.get("Content-Type", "")
                    .split(";")[0]
                    .strip()
                    .lower()
                )

                if not any(
                    content_type.startswith(allowed)
                    for allowed in self.ALLOWED_CONTENT_TYPES
                ):
                    raise FetchError(
                        f"Unsupported response content type: "
                        f"{content_type or 'unknown'}"
                    )

                self._check_content_length(response, self.MAX_BYTES)

                chunks = []
                total_size = 0

                for chunk in response.iter_content(chunk_size=65536):
                    if not chunk:
                        continue

                    total_size += len(chunk)

                    if total_size > self.MAX_BYTES:
                        raise FetchError(
                            "The page exceeded the maximum download size."
                        )

                    chunks.append(chunk)

                raw_body = b"".join(chunks)
                encoding = response.encoding or "utf-8"

                body = raw_body.decode(encoding, errors="replace")
                challenge = detect_access_challenge(body)

                return FetchResult(
                    url=current_url,
                    status_code=response.status_code,
                    content_type=content_type,
                    body=body,
                    is_challenge=challenge,
                )

            finally:
                response.close()

        raise FetchError("The redirect limit was exceeded.")

    @staticmethod
    def _detect_image_format(data):
        """Identify supported image formats from their file signatures."""

        if data.startswith(b"\xff\xd8\xff"):
            return "image/jpeg", ".jpg", "jpeg"

        if data.startswith(b"\x89PNG\r\n\x1a\n"):
            return "image/png", ".png", "png"

        if data.startswith((b"GIF87a", b"GIF89a")):
            return "image/gif", ".gif", "gif"

        if (
            len(data) >= 12
            and data.startswith(b"RIFF")
            and data[8:12] == b"WEBP"
        ):
            return "image/webp", ".webp", "webp"

        raise FetchError(
            "The downloaded file is not a supported image format."
        )

    def fetch_image(self, url):
        """
        Download one permitted product image.

        Supports JPEG, PNG, WEBP and GIF.
        SVG and other unsupported formats are rejected.
        """

        current_url = url

        for redirect_number in range(self.MAX_REDIRECTS + 1):
            self._validate_url(current_url)

            try:
                response = self.session.get(
                    current_url,
                    timeout=self.TIMEOUT,
                    allow_redirects=False,
                    stream=True,
                    verify=True,
                )
            except requests.RequestException as exc:
                raise FetchError(f"Image request failed: {exc}")

            try:
                if response.is_redirect or response.is_permanent_redirect:
                    location = response.headers.get("Location")

                    if not location:
                        raise FetchError(
                            "Image redirect returned without a destination."
                        )

                    if redirect_number >= self.MAX_REDIRECTS:
                        raise FetchError("Too many image redirects.")

                    current_url = urljoin(current_url, location)
                    continue

                if response.status_code in (403, 429, 503):
                    raise FetchError(
                        f"Image request denied or limited "
                        f"(HTTP {response.status_code})."
                    )

                if response.status_code >= 400:
                    raise FetchError(
                        f"Image server returned HTTP {response.status_code}."
                    )

                declared_type = (
                    response.headers.get("Content-Type", "")
                    .split(";")[0]
                    .strip()
                    .lower()
                )

                if declared_type not in self.IMAGE_TYPES:
                    raise FetchError(
                        f"Unsupported image content type: "
                        f"{declared_type or 'unknown'}"
                    )

                self._check_content_length(
                    response,
                    self.MAX_IMAGE_BYTES
                )

                chunks = []
                total_size = 0

                for chunk in response.iter_content(chunk_size=65536):
                    if not chunk:
                        continue

                    total_size += len(chunk)

                    if total_size > self.MAX_IMAGE_BYTES:
                        raise FetchError(
                            "The image exceeds the maximum download size."
                        )

                    chunks.append(chunk)

                image_data = b"".join(chunks)

                if not image_data:
                    raise FetchError("The downloaded image is empty.")

                actual_type, extension, image_format = (
                    self._detect_image_format(image_data)
                )

                if actual_type != declared_type:
                    raise FetchError(
                        "The image file signature does not match "
                        "its declared content type."
                    )

                return ImageFetchResult(
                    url=current_url,
                    content_type=actual_type,
                    extension=extension,
                    body=image_data,
                )

            finally:
                response.close()

        raise FetchError("The image redirect limit was exceeded.")

    def close(self):
        self.session.close()
