
from decimal import Decimal

from django.conf import settings
from django.db import models
from django.utils import timezone


class AIProductImport(models.Model):
    """
    Independent AI-assisted product extraction and review record.

    This model does not depend on the existing product_importer
    application.
    """

    STATUS_CHOICES = [
        ("pending", "Pending"),
        ("reading", "Reading product page"),
        ("extracting", "Extracting information"),
        ("downloading", "Downloading images"),
        ("review", "Ready for review"),
        ("approved", "Approved"),
        ("published", "Published"),
        ("failed", "Failed"),
        ("cancelled", "Cancelled"),
    ]

    # -----------------------------------------------------
    # SOURCE
    # -----------------------------------------------------

    source_url = models.URLField(max_length=2000)

    source_domain = models.CharField(
        max_length=255,
        blank=True,
        default="",
    )

    # -----------------------------------------------------
    # EXTRACTION STATUS
    # -----------------------------------------------------

    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default="pending",
        db_index=True,
    )

    error_message = models.TextField(
        blank=True,
        default="",
    )

    # -----------------------------------------------------
    # EXTRACTED PRODUCT INFORMATION
    # -----------------------------------------------------

    title = models.CharField(
        max_length=255,
        blank=True,
        default="",
    )

    brand_name = models.CharField(
        max_length=150,
        blank=True,
        default="",
    )

    model_number = models.CharField(
        max_length=150,
        blank=True,
        default="",
    )

    barcode = models.CharField(
        max_length=100,
        blank=True,
        default="",
        db_index=True,
    )

    barcode_type = models.CharField(
        max_length=30,
        blank=True,
        default="",
    )

    mpn = models.CharField(
        max_length=150,
        blank=True,
        default="",
        db_index=True,
    )

    sku = models.CharField(
        max_length=150,
        blank=True,
        default="",
        db_index=True,
    )

    # -----------------------------------------------------
    # SOURCE PRICING
    # -----------------------------------------------------

    supplier_price = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        null=True,
        blank=True,
    )

    supplier_currency = models.CharField(
        max_length=10,
        blank=True,
        default="",
    )

    # -----------------------------------------------------
    # STORE PRICING
    # -----------------------------------------------------

    selling_price_kes = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True,
    )

    # -----------------------------------------------------
    # PRODUCT CONTENT
    # -----------------------------------------------------

    short_description = models.TextField(
        blank=True,
        default="",
    )

    detailed_description = models.TextField(
        blank=True,
        default="",
    )

    specifications = models.JSONField(
        default=dict,
        blank=True,
    )

    product_details = models.JSONField(
        default=dict,
        blank=True,
    )

    # -----------------------------------------------------
    # STOCK
    # -----------------------------------------------------

    stock = models.PositiveIntegerField(
        default=10,
    )

    stock_confirmed = models.BooleanField(
        default=False,
    )

    # -----------------------------------------------------
    # STORE CLASSIFICATION
    # -----------------------------------------------------

    selected_brand = models.ForeignKey(
        "app.Brand",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="ai_product_imports",
    )

    selected_category = models.ForeignKey(
        "app.Category",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="ai_product_imports",
    )

    # -----------------------------------------------------
    # AI EXTRACTION RECORD
    # -----------------------------------------------------

    extracted_data = models.JSONField(
        default=dict,
        blank=True,
    )

    identifier_sources = models.JSONField(
        default=dict,
        blank=True,
    )

    confidence_scores = models.JSONField(
        default=dict,
        blank=True,
    )

    ai_model = models.CharField(
        max_length=150,
        blank=True,
        default="",
    )

    extracted_text = models.TextField(
        blank=True,
        default="",
    )

    # -----------------------------------------------------
    # PUBLISHED PRODUCT
    # -----------------------------------------------------

    product = models.ForeignKey(
        "app.Product",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="ai_import_records",
    )

    # -----------------------------------------------------
    # ADMINISTRATION
    # -----------------------------------------------------

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="ai_product_imports",
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
    )

    updated_at = models.DateTimeField(
        auto_now=True,
    )

    completed_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "AI Product Import"
        verbose_name_plural = "AI Product Imports"

    def __str__(self):
        return self.title or self.source_url

    def mark_failed(self, message):
        self.status = "failed"
        self.error_message = str(message)
        self.completed_at = timezone.now()
        self.save(
            update_fields=[
                "status",
                "error_message",
                "completed_at",
                "updated_at",
            ]
        )


class AIProductImportImage(models.Model):
    """
    An image discovered during AI product extraction.

    The original URL is retained, while the downloaded image
    is stored independently in Gadget Soko media storage.
    """

    STATUS_CHOICES = [
        ("pending", "Pending"),
        ("downloading", "Downloading"),
        ("downloaded", "Downloaded"),
        ("failed", "Failed"),
    ]

    product_import = models.ForeignKey(
        AIProductImport,
        on_delete=models.CASCADE,
        related_name="images",
    )

    source_url = models.URLField(
        max_length=2000,
    )

    image = models.ImageField(
        upload_to="ai_product_imports/",
        blank=True,
        null=True,
    )

    alt_text = models.CharField(
        max_length=500,
        blank=True,
        default="",
    )

    position = models.PositiveIntegerField(
        default=0,
    )

    is_main = models.BooleanField(
        default=False,
    )

    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default="pending",
    )

    error_message = models.TextField(
        blank=True,
        default="",
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
    )

    class Meta:
        ordering = ["position", "id"]
        verbose_name = "AI Imported Product Image"
        verbose_name_plural = "AI Imported Product Images"

    def __str__(self):
        return (
            f"Image {self.position} - "
            f"{self.product_import.title or 'Imported product'}"
        )
