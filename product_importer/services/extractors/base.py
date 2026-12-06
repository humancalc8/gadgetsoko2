
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any


@dataclass
class ExtractedProduct:
    """
    Standard product structure returned by every extractor.

    Stock is optional because many supplier websites disclose
    availability without disclosing an actual quantity.
    """

    title: str = ""
    product_url: str = ""

    external_id: str = ""
    sku: str = ""

    brand: str = ""
    category: str = ""

    price: Decimal | None = None
    currency: str = ""

    short_description: str = ""
    description: str = ""

    specifications: dict[str, Any] = field(default_factory=dict)
    image_urls: list[str] = field(default_factory=list)

    stock: int | None = None
    availability: str = ""

    source_platform: str = "unknown"

    raw_data: dict[str, Any] = field(default_factory=dict)


class BaseExtractor(ABC):
    """
    Common interface for all product extractors.
    """

    name = "base"

    @abstractmethod
    def extract(self, html: str, page_url: str) -> list[ExtractedProduct]:
        """
        Extract products from HTML.

        Returns a list because some pages can contain
        multiple structured products.
        """
        raise NotImplementedError

    @staticmethod
    def clean_text(value):
        if value is None:
            return ""

        if isinstance(value, list):
            value = " ".join(
                str(item) for item in value
            )

        return " ".join(str(value).split())
