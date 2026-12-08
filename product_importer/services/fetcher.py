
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
    CHUNK_SIZE = 65536

    ALLOWED_CONTENT_TYPES = {
        "text/html",
        "application/xhtml+xml",
        "application/json",
        "application/ld+json",
        "text/plain",
        "application/xml",
        "text/xml",
    }

    IMAGE_TYPES = {
        "image/jpeg": (".jpg", "jpeg"),
        "image/png": (".png", "png"),
        "image/webp": (".webp", "webp"),
        "image/gif": (".gif", "gif"),
    }

    REDIRECT_CODES = {301, 302, 303, 307, 308}

    def __init__(self):
        self.session = requests.Session()

        # Do not inherit system proxy configuration.
        self.session.trust_env = False

        self.session.headers.update({
            "User-Agent": self.USER_AGENT,
            "Accept": (
                "text/html,application/xhtml+xml,"
                "application/json,application/ld+json;q=0.9,"
                "*/*;q=0.5"
            ),
        })

    # =====================================================
    # URL VALIDATION
    # =====================================================

    @staticmethod
    def _validate_url(url):
        """
        Validate a destination and reject non-public IP addresses.

        Every redirect destination is validated independently.
        """

        if not isinstance(url, str) or not url.strip():
            raise FetchError("A valid URL is required.")

        try:
            parsed = urlsplit(url.strip())

            scheme = parsed.scheme.lower()

            if scheme not in ("http", "https"):
                raise FetchError(
                    "Only HTTP and HTTPS URLs are allowed."
                )

            if not parsed.hostname:
                raise FetchError("The URL has no hostname.")

            if parsed.username or parsed.password:
                raise FetchError(
                    "URLs containing credentials are not allowed."
                )

            hostname = parsed.hostname.rstrip(".").lower()

            port = parsed.port

            if port is None:
                port = 443 if scheme == "https" else 80

            if port not in (80, 443):
                raise FetchError(
                    "This destination port is not allowed."
                )

            if (
                hostname in {
                    "localhost",
                    "localhost.localdomain",
                }
                or hostname.endswith(".localhost")
                or hostname.endswith(".local")
            ):
                raise FetchError(
                    "Local network destinations are blocked."
                )

            try:
                # IP literals do not need DNS resolution.
                try:
                    direct_ip = ipaddress.ip_address(hostname)
                    resolved_ips = [direct_ip]

                except ValueError:
                    addresses = socket.getaddrinfo(
                        hostname,
                        port,
                        type=socket.SOCK_STREAM,
                    )

                    resolved_ips = [
                        ipaddress.ip_address(entry[4][0])
                        for entry in addresses
                    ]

            except (socket.gaierror, ValueError):
                raise FetchError(
                    "The website hostname could not be resolved safely."
                )

            if not resolved_ips:
                raise FetchError(
                    "No destination IP address was found."
                )

            for ip in resolved_ips:
                if not ip.is_global:
                    raise FetchError(
                        "The website resolves to a non-public IP address."
                    )

            return url.strip()

        except FetchError:
            raise

        except ValueError as exc:
            raise FetchError(f"Invalid URL: {exc}")

    # =====================================================
    # RESPONSE VALIDATION
    # =====================================================

    @staticmethod
    def _get_content_type(response):
        return (
            response.headers.get("Content-Type", "")
            .split(";")[0]
            .strip()
            .lower()
        )

    @staticmethod
    def _check_content_length(response, maximum):
        content_length = response.headers.get("Content-Length")

        if content_length is None:
            return

        try:
            size = int(content_length)

        except (ValueError, TypeError):
            raise FetchError(
                "The server returned an invalid Content-Length header."
            )

        if size < 0:
            raise FetchError(
                "The server returned an invalid Content-Length header."
            )

        if size > maximum:
            raise FetchError(
                "The download exceeds the maximum allowed size."
            )

    
    @staticmethod
    def _check_status(response):
        status = response.status_code

        cloudflare_challenge = (
            response.headers.get("cf-mitigated", "").lower()
            == "challenge"
        )

        server = response.headers.get("server", "").lower()
        ray_id = response.headers.get("cf-ray", "")

        if cloudflare_challenge:
            details = (
                f"HTTP {status}; "
                f"server={server or 'unknown'}"
            )

            if ray_id:
                details += f"; Cloudflare-Ray-ID={ray_id}"

            raise FetchError(
                "Cloudflare access challenge detected. "
                "The supplier requires an authorised access method. "
                f"{details}"
            )

        if status == 403:
            raise FetchError(
                "The supplier denied the import request (HTTP 403). "
                "The website may require authorised access or "
                "supplier approval."
            )

        if status == 429:
            raise FetchError(
                "The supplier rate-limited the import request (HTTP 429). "
                "Retry only according to the supplier's permitted "
                "request limits."
            )

        if status == 503:
            raise FetchError(
                "The supplier is temporarily unavailable (HTTP 503)."
            )

        if not 200 <= status < 300:
            raise FetchError(
                f"Website returned HTTP {status}."
            )

    def _read_limited_body(self, response, maximum):
        """
        Read a response incrementally.

        The size limit applies to the actual streamed body,
        not only the Content-Length header.
        """

        chunks = []
        total_size = 0

        try:
            for chunk in response.iter_content(
                chunk_size=self.CHUNK_SIZE
            ):
                if not chunk:
                    continue

                total_size += len(chunk)

                if total_size > maximum:
                    raise FetchError(
                        "The download exceeded the maximum allowed size."
                    )

                chunks.append(chunk)

        except requests.RequestException as exc:
            raise FetchError(
                f"The download was interrupted: {exc}"
            )

        return b"".join(chunks)

    # =====================================================
    # HTTP REQUEST
    # =====================================================

    def _request(self, url):
        try:
            return self.session.get(
                url,
                timeout=self.TIMEOUT,
                allow_redirects=False,
                stream=True,
                verify=True,
            )

        except requests.RequestException as exc:
            raise FetchError(
                f"Website request failed: {exc}"
            )

    # =====================================================
    # PAGE FETCHING
    # =====================================================

    def fetch(self, url):
        """Fetch an HTML, XML or JSON page."""

        current_url = url

        for redirect_number in range(self.MAX_REDIRECTS + 1):

            self._validate_url(current_url)

            response = self._request(current_url)

            try:
                if response.status_code in self.REDIRECT_CODES:
                    location = response.headers.get("Location")

                    if not location:
                        raise FetchError(
                            "Redirect returned without a destination."
                        )

                    if redirect_number >= self.MAX_REDIRECTS:
                        raise FetchError(
                            "Too many redirects."
                        )

                    current_url = urljoin(
                        current_url,
                        location,
                    )

                    continue

                self._check_status(response)

                content_type = self._get_content_type(response)

                if content_type not in self.ALLOWED_CONTENT_TYPES:
                    raise FetchError(
                        "Unsupported response content type: "
                        f"{content_type or 'unknown'}"
                    )

                self._check_content_length(
                    response,
                    self.MAX_BYTES,
                )

                raw_body = self._read_limited_body(
                    response,
                    self.MAX_BYTES,
                )

                if not raw_body:
                    raise FetchError(
                        "The website returned an empty response."
                    )

                encoding = response.encoding or "utf-8"

                try:
                    body = raw_body.decode(
                        encoding,
                        errors="replace",
                    )

                except LookupError:
                    body = raw_body.decode(
                        "utf-8",
                        errors="replace",
                    )

                if not body.strip():
                    raise FetchError(
                        "The website returned an empty page."
                    )

                challenge = detect_access_challenge(body)

                return FetchResult(
                    url=response.url or current_url,
                    status_code=response.status_code,
                    content_type=content_type,
                    body=body,
                    is_challenge=challenge,
                )

            finally:
                response.close()

        raise FetchError(
            "The redirect limit was exceeded."
        )

    # =====================================================
    # IMAGE SIGNATURE VALIDATION
    # =====================================================

    @staticmethod
    def _detect_image_format(data):
        """Identify image formats using their binary signatures."""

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

    # =====================================================
    # IMAGE FETCHING
    # =====================================================

    def fetch_image(self, url):
        """
        Download one permitted product image.

        Supported formats:
        JPEG, PNG, WEBP and GIF.

        SVG and other unsupported formats are rejected.
        """

        current_url = url

        for redirect_number in range(self.MAX_REDIRECTS + 1):

            self._validate_url(current_url)

            response = self._request(current_url)

            try:
                if response.status_code in self.REDIRECT_CODES:
                    location = response.headers.get("Location")

                    if not location:
                        raise FetchError(
                            "Image redirect returned without a destination."
                        )

                    if redirect_number >= self.MAX_REDIRECTS:
                        raise FetchError(
                            "Too many image redirects."
                        )

                    current_url = urljoin(
                        current_url,
                        location,
                    )

                    continue

                self._check_status(response)

                declared_type = self._get_content_type(response)

                if declared_type not in self.IMAGE_TYPES:
                    raise FetchError(
                        "Unsupported image content type: "
                        f"{declared_type or 'unknown'}"
                    )

                self._check_content_length(
                    response,
                    self.MAX_IMAGE_BYTES,
                )

                image_data = self._read_limited_body(
                    response,
                    self.MAX_IMAGE_BYTES,
                )

                if not image_data:
                    raise FetchError(
                        "The downloaded image is empty."
                    )

                actual_type, extension, image_format = (
                    self._detect_image_format(image_data)
                )

                if actual_type != declared_type:
                    raise FetchError(
                        "The image file signature does not match "
                        "its declared content type."
                    )

                return ImageFetchResult(
                    url=response.url or current_url,
                    content_type=actual_type,
                    extension=extension,
                    body=image_data,
                )

            finally:
                response.close()

        raise FetchError(
            "The image redirect limit was exceeded."
        )

    # =====================================================
    # CLEANUP
    # =====================================================

    def close(self):
        self.session.close()
