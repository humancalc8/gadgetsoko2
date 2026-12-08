from django.conf import settings
from django.db import models


class ProductIdentifier(models.Model):
    TYPE_CHOICES = [
        ("barcode", "Barcode"),
        ("qr", "QR code"),
        ("model", "Model number"),
        ("mpn", "Manufacturer part number"),
        ("sku", "SKU"),
        ("serial", "Serial number"),
        ("alias", "Other identifier / alias"),
    ]

    product = models.ForeignKey(
        "app.Product", on_delete=models.CASCADE,
        related_name="identifiers",
    )
    identifier_type = models.CharField(max_length=20, choices=TYPE_CHOICES)
    value = models.CharField(max_length=255)
    normalized_value = models.CharField(max_length=255, db_index=True)
    source = models.CharField(max_length=255, blank=True, default="")
    verified = models.BooleanField(default=False)
    notes = models.TextField(blank=True, default="")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL,
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["identifier_type", "value"]
        constraints = [
            models.UniqueConstraint(
                fields=["identifier_type", "normalized_value"],
                name="unique_product_identifier_value_type",
            )
        ]
        indexes = [
            models.Index(fields=["normalized_value", "identifier_type"]),
        ]

    def save(self, *args, **kwargs):
        self.normalized_value = normalize_identifier(self.value)
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.get_identifier_type_display()}: {self.value} — {self.product}"


def normalize_identifier(value):
    import re
    return re.sub(r"[^A-Za-z0-9]", "", str(value or "")).upper()


class ProductSerialNumber(models.Model):
    """A serial number identifies a particular physical unit, not a model."""
    product = models.ForeignKey(
        "app.Product", on_delete=models.CASCADE,
        related_name="serial_numbers",
    )
    serial_number = models.CharField(max_length=255, unique=True)
    normalized_serial = models.CharField(max_length=255, unique=True, db_index=True)
    unit_reference = models.CharField(max_length=100, blank=True, default="")
    notes = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    def save(self, *args, **kwargs):
        self.normalized_serial = normalize_identifier(self.serial_number)
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.serial_number} — {self.product}"
