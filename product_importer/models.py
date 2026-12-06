
from django.conf import settings
from django.db import models
from django.utils import timezone


# =========================================================
# 1. IMPORT SOURCE
# =========================================================

class ImportSource(models.Model):
    """
    Stores supplier websites and their permitted import methods.
    """

    name = models.CharField(max_length=200)

    base_url = models.URLField(
        max_length=500,
        unique=True
    )

    platform = models.CharField(
        max_length=50,
        blank=True,
        default="unknown",
        help_text="Examples: WooCommerce, Shopify, Magento, Custom."
    )

    is_active = models.BooleanField(default=True)

    access_notes = models.TextField(
        blank=True,
        help_text="Record permitted APIs, feeds or access arrangements."
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        verbose_name = "Import Source"
        verbose_name_plural = "Import Sources"

    def __str__(self):
        return f"{self.name} ({self.platform})"


# =========================================================
# 2. IMPORT JOB
# =========================================================

class ImportJob(models.Model):
    """
    Represents one product importing operation.

    Supports:
    - Individual product imports
    - Multiple product URL imports
    - Catalogue imports
    """

    class ImportScope(models.TextChoices):
        SINGLE = "single", "Individual product"
        CATALOGUE = "catalogue", "Entire catalogue"
        BULK = "bulk", "Multiple product URLs"

    class PublishingMode(models.TextChoices):
        DRAFT = "draft", "Save as drafts"
        AUTOMATIC = "automatic", "Publish automatically"

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        QUEUED = "queued", "Queued"
        RUNNING = "running", "Running"
        REVIEW = "review", "Awaiting review"
        COMPLETED = "completed", "Completed"
        PARTIAL = "partial", "Completed with errors"
        FAILED = "failed", "Failed"
        CANCELLED = "cancelled", "Cancelled"

    source = models.ForeignKey(
        ImportSource,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="import_jobs"
    )

    selected_category = models.ForeignKey(
        "app.Category",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="product_import_jobs",
        help_text="Default store category for this import job."
    )

    selected_brand = models.ForeignKey(
        "app.Brand",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="product_import_jobs",
        help_text="Default store brand for this import job."
    )

    source_url = models.URLField(max_length=1000)

    scope = models.CharField(
        max_length=20,
        choices=ImportScope.choices,
        default=ImportScope.SINGLE
    )

    publishing_mode = models.CharField(
        max_length=20,
        choices=PublishingMode.choices,
        default=PublishingMode.DRAFT
    )

    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING
    )

    source_platform = models.CharField(
        max_length=50,
        default="unknown",
        blank=True
    )

    max_products = models.PositiveIntegerField(
        default=100,
        help_text="Maximum products to discover in a catalogue import."
    )

    use_ai = models.BooleanField(
        default=True,
        help_text="Allow AI-assisted descriptions, categorisation and SEO."
    )

    total_discovered = models.PositiveIntegerField(default=0)
    total_processed = models.PositiveIntegerField(default=0)
    total_imported = models.PositiveIntegerField(default=0)
    total_failed = models.PositiveIntegerField(default=0)
    total_duplicates = models.PositiveIntegerField(default=0)

    error_message = models.TextField(blank=True)

    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="product_import_jobs"
    )

    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["status", "created_at"]),
            models.Index(fields=["scope", "status"]),
        ]

    def __str__(self):
        return f"Import #{self.pk} - {self.get_status_display()}"

    @property
    def progress_percent(self):
        if not self.total_discovered:
            return 0

        return min(
            100,
            round(
                self.total_processed
                / self.total_discovered
                * 100
            )
        )

    def mark_started(self):
        self.status = self.Status.RUNNING

        if not self.started_at:
            self.started_at = timezone.now()

        self.save(
            update_fields=[
                "status",
                "started_at",
                "updated_at",
            ]
        )

    def mark_finished(self):
        self.finished_at = timezone.now()

        if self.total_failed:
            self.status = (
                self.Status.PARTIAL
                if self.total_imported or self.total_duplicates
                else self.Status.FAILED
            )

        elif self.publishing_mode == self.PublishingMode.DRAFT:
            self.status = self.Status.REVIEW

        else:
            self.status = self.Status.COMPLETED

        self.save(
            update_fields=[
                "status",
                "finished_at",
                "updated_at",
            ]
        )


# =========================================================
# 3. IMPORT ITEM
# =========================================================

class ImportItem(models.Model):
    """
    Represents one discovered supplier product.

    Preserves:
    - Original supplier information
    - Normalised product information
    - Flexible product-specific details
    - Administrator-reviewed information
    - Final published product relationship
    """

    class Status(models.TextChoices):
        DISCOVERED = "discovered", "Discovered"
        EXTRACTING = "extracting", "Extracting"
        EXTRACTED = "extracted", "Extracted"
        NEEDS_REVIEW = "needs_review", "Needs review"
        APPROVED = "approved", "Approved"
        IMPORTED = "imported", "Imported"
        DUPLICATE = "duplicate", "Duplicate"
        FAILED = "failed", "Failed"
        REJECTED = "rejected", "Rejected"

    # -----------------------------------------------------
    # IMPORT JOB
    # -----------------------------------------------------

    job = models.ForeignKey(
        ImportJob,
        on_delete=models.CASCADE,
        related_name="items"
    )

    # -----------------------------------------------------
    # SUPPLIER IDENTIFICATION
    # -----------------------------------------------------

    product_url = models.URLField(max_length=1000)

    external_id = models.CharField(
        max_length=255,
        blank=True,
        default=""
    )

    title = models.CharField(
        max_length=500,
        blank=True,
        default=""
    )

    brand_name = models.CharField(
        max_length=255,
        blank=True,
        default=""
    )

    source_category = models.CharField(
        max_length=255,
        blank=True,
        default=""
    )

    # -----------------------------------------------------
    # STORE BRAND AND CATEGORY
    # -----------------------------------------------------

    selected_brand = models.ForeignKey(
        "app.Brand",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="reviewed_import_items"
    )

    selected_category = models.ForeignKey(
        "app.Category",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="reviewed_import_items"
    )

    brand_was_cleared = models.BooleanField(default=False)

    # -----------------------------------------------------
    # ORIGINAL SUPPLIER PRICING
    # -----------------------------------------------------

    price = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
        help_text="Original supplier price. Never overwrite with KSh."
    )

    currency = models.CharField(
        max_length=10,
        blank=True,
        default="",
        help_text="Original supplier currency, e.g. USD, EUR or KES."
    )

    # -----------------------------------------------------
    # FINAL GADGET SOKO SELLING PRICE
    # -----------------------------------------------------

    selling_price_kes = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
        help_text=(
            "Final administrator-approved selling price in KSh. "
            "This is the price published on Gadget Soko."
        )
    )

    # -----------------------------------------------------
    # PRODUCT DESCRIPTIONS
    # -----------------------------------------------------

    short_description = models.TextField(
        blank=True,
        help_text="Short product summary extracted from the supplier."
    )

    detailed_description = models.TextField(
        blank=True,
        help_text="Full product description from the supplier."
    )

    # -----------------------------------------------------
    # TECHNICAL SPECIFICATIONS
    # -----------------------------------------------------

    specifications = models.JSONField(
        default=dict,
        blank=True,
        help_text=(
            "Structured technical specifications such as "
            "processor, memory, display, battery and connectivity."
        )
    )

    # -----------------------------------------------------
    # FLEXIBLE PRODUCT DETAILS
    # -----------------------------------------------------

    product_details = models.JSONField(
        default=dict,
        blank=True,
        help_text=(
            "Additional supplier product information including "
            "features, highlights, warranty, compatibility, "
            "included accessories, dimensions and custom sections."
        )
    )

    # -----------------------------------------------------
    # PRODUCT IMAGES
    # -----------------------------------------------------

    image_urls = models.JSONField(
        default=list,
        blank=True,
        help_text="Supplier product image URLs in display order."
    )

    # -----------------------------------------------------
    # ORIGINAL EXTRACTION
    # -----------------------------------------------------

    extracted_data = models.JSONField(
        default=dict,
        blank=True,
        help_text=(
            "Original extracted supplier information before "
            "normalisation or administrator editing."
        )
    )

    # -----------------------------------------------------
    # REVIEWED AND NORMALISED DATA
    # -----------------------------------------------------

    cleaned_data = models.JSONField(
        default=dict,
        blank=True,
        help_text=(
            "Normalised and reviewed product information "
            "ready for publication."
        )
    )

    # -----------------------------------------------------
    # VALIDATION
    # -----------------------------------------------------

    validation_errors = models.JSONField(
        default=list,
        blank=True
    )

    # -----------------------------------------------------
    # DUPLICATE DETECTION
    # -----------------------------------------------------

    duplicate_product = models.ForeignKey(
        "app.Product",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="import_duplicate_candidates"
    )

    # -----------------------------------------------------
    # PUBLISHED PRODUCT
    # -----------------------------------------------------

    product = models.ForeignKey(
        "app.Product",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="imported_from_items"
    )

    # -----------------------------------------------------
    # IMPORT STATUS
    # -----------------------------------------------------

    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.DISCOVERED
    )

    error_message = models.TextField(blank=True)

    # -----------------------------------------------------
    # TIMESTAMPS
    # -----------------------------------------------------

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    # -----------------------------------------------------
    # DATABASE SETTINGS
    # -----------------------------------------------------

    class Meta:
        ordering = ["-created_at"]

        constraints = [
            models.UniqueConstraint(
                fields=["job", "product_url"],
                name="unique_product_url_per_import_job"
            )
        ]

        indexes = [
            models.Index(fields=["job", "status"]),
            models.Index(fields=["external_id"]),
            models.Index(fields=["title"]),
        ]

        verbose_name = "Imported Product"
        verbose_name_plural = "Imported Products"

    # -----------------------------------------------------
    # HELPER METHODS
    # -----------------------------------------------------

    def get_product_details(self):
        """
        Return additional product information safely.
        """

        if isinstance(self.product_details, dict):
            return self.product_details

        return {}

    def get_specifications(self):
        """
        Return specifications in their stored structure.
        """

        if isinstance(self.specifications, (dict, list)):
            return self.specifications

        return {}

    def get_features(self):
        """
        Return extracted product features.
        """

        features = self.get_product_details().get("features", [])

        if isinstance(features, list):
            return features

        return []

    def get_sections(self):
        """
        Return custom product information sections.
        """

        sections = self.get_product_details().get("sections", [])

        if isinstance(sections, list):
            return [
                section
                for section in sections
                if isinstance(section, dict)
            ]

        return []

    def __str__(self):
        return self.title or self.product_url
