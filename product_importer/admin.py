from decimal import Decimal

from django import forms
from django.contrib import admin, messages
from django.core.exceptions import ValidationError
from django.utils.html import format_html
from django.utils import timezone
from .models import ImportSource, ImportJob, ImportItem
from .services.catalogue_job import CatalogueJobService
from .services.item_processor import ProductItemProcessor
from .services.validator import ProductValidator
from .services.publishing_service import ProductPublishingService

# =========================================================
# IMPORT ITEM FORM
# =========================================================

class ImportItemAdminForm(forms.ModelForm):

    class Meta:
        model = ImportItem
        fields = "__all__"

    def clean(self):
        cleaned_data = super().clean()

        price = cleaned_data.get("price")
        currency = (
            cleaned_data.get("currency") or ""
        ).strip().upper()

        exchange_rate = cleaned_data.get("exchange_rate_to_kes")
        margin = cleaned_data.get("profit_margin_percent")

        if currency:
            cleaned_data["currency"] = currency

        if margin is not None:

            if price is None or price <= 0:
                self.add_error(
                    "price",
                    "Enter a valid supplier price before setting a margin."
                )

            if not currency:
                self.add_error(
                    "currency",
                    "Enter the supplier currency."
                )

            if margin < Decimal("0") or margin >= Decimal("100"):
                self.add_error(
                    "profit_margin_percent",
                    "Margin must be at least 0% and below 100%."
                )

            if currency == "KES":
                cleaned_data["exchange_rate_to_kes"] = Decimal("1")

            elif currency and (
                exchange_rate is None or exchange_rate <= 0
            ):
                self.add_error(
                    "exchange_rate_to_kes",
                    "Enter a valid exchange rate for this currency."
                )

        return cleaned_data

# =========================================================
# IMPORT SOURCE ADMIN
# =========================================================

@admin.register(ImportSource)
class ImportSourceAdmin(admin.ModelAdmin):

    list_display = (
        "name",
        "base_url",
        "platform",
        "is_active",
        "created_at",
    )

    list_filter = ("platform", "is_active")

    search_fields = ("name", "base_url")

    list_editable = ("is_active",)

    readonly_fields = ("created_at", "updated_at")

    fieldsets = (
        ("Website Information", {
            "fields": (
                "name",
                "base_url",
                "platform",
                "is_active",
            )
        }),
        ("Access Information", {
            "fields": ("access_notes",)
        }),
        ("Timestamps", {
            "fields": ("created_at", "updated_at")
        }),
    )

# =========================================================
# IMPORT ITEM INLINE
# =========================================================

class ImportItemInline(admin.TabularInline):

    model = ImportItem
    extra = 0
    show_change_link = True
    can_delete = False

    fields = (
        "title",
        "price",
        "currency",
        "selling_price_kes",
        "status",
        "product",
    )

    readonly_fields = fields

# =========================================================
# IMPORT JOB ADMIN
# =========================================================

@admin.register(ImportJob)
class ImportJobAdmin(admin.ModelAdmin):

    list_display = (
        "id",
        "source_url_short",
        "scope",
        "publishing_mode",
        "status_badge",
        "progress_display",
        "total_imported",
        "total_failed",
        "created_at",
    )

    list_filter = (
        "status",
        "scope",
        "publishing_mode",
        "source_platform",
        "created_at",
    )

    search_fields = (
        "source_url",
        "source__name",
        "error_message",
    )

    readonly_fields = (
        "source_platform",
        "status",
        "total_discovered",
        "total_processed",
        "total_imported",
        "total_failed",
        "total_duplicates",
        "error_message",
        "started_at",
        "finished_at",
        "created_at",
        "updated_at",
    )

    autocomplete_fields = ("source", "requested_by")

    inlines = (ImportItemInline,)

    actions = ("run_selected_jobs",)

    fieldsets = (
        ("Import Configuration", {
            "fields": (
                "source",
                "source_url",
                "scope",
                "publishing_mode",
                "max_products",
                "use_ai",
                "requested_by",
                "selected_brand",
                "selected_category",
            )
        }),
        ("Execution Status", {
            "fields": (
                "status",
                "source_platform",
                "started_at",
                "finished_at",
                "error_message",
            )
        }),
        ("Import Statistics", {
            "fields": (
                "total_discovered",
                "total_processed",
                "total_imported",
                "total_failed",
                "total_duplicates",
            )
        }),
        ("Timestamps", {
            "fields": ("created_at", "updated_at")
        }),
    )

    def has_add_permission(self, request):
        return True

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser

    @admin.display(description="Source URL")
    def source_url_short(self, obj):
        return obj.source_url[:65]

    @admin.display(description="Status")
    def status_badge(self, obj):

        colors = {
            "pending": "#64748b",
            "queued": "#2563eb",
            "running": "#0891b2",
            "review": "#d97706",
            "completed": "#15803d",
            "partial": "#d97706",
            "failed": "#dc2626",
            "cancelled": "#64748b",
        }

        color = colors.get(obj.status, "#64748b")

        return format_html(
            '<span style="color:{};font-weight:600;">{}</span>',
            color,
            obj.get_status_display(),
        )

    @admin.display(description="Progress")
    def progress_display(self, obj):
        return f"{obj.progress_percent}%"

    # -----------------------------------------------------
    # RUN IMPORT JOBS
    # -----------------------------------------------------

    @admin.action(description="Run selected import jobs")
    def run_selected_jobs(self, request, queryset):

        completed = 0
        partial = 0
        failed = 0
        skipped = 0

        processor = ProductItemProcessor()

        try:
            for job in queryset.order_by("id"):

                job.refresh_from_db()

                if job.status not in (
                    ImportJob.Status.PENDING,
                    ImportJob.Status.QUEUED,
                ):
                    skipped += 1
                    continue

                try:
                    # Catalogue jobs must discover product URLs first.
                    if (
                        job.scope == ImportJob.ImportScope.CATALOGUE
                        and not job.items.exists()
                    ):
                        discovery_result = CatalogueJobService().run(job)

                        if not discovery_result.get("success"):
                            raise ValueError(
                                "Catalogue discovery did not complete successfully."
                            )

                        job.refresh_from_db()

                        if not job.items.exists():
                            raise ValueError(
                                "Catalogue discovery completed but found "
                                "no product items to extract."
                            )

                    # Individual jobs are given an ImportItem by
                    # ProductItemProcessor when one does not exist.
                    result = processor.process_job(job)

                    successful = int(
                        result.get(
                            "successful",
                            result.get("processed", 0),
                        )
                    )

                    item_failures = int(result.get("failed", 0))

                    job.refresh_from_db()

                    if successful > 0 and item_failures == 0:
                        completed += 1

                        self.message_user(
                            request,
                            (
                                f"Job #{job.pk}: {successful} product(s) "
                                f"successfully extracted. "
                                f"Status: {job.get_status_display()}."
                            ),
                            messages.SUCCESS,
                        )

                    elif successful > 0 and item_failures > 0:
                        partial += 1

                        self.message_user(
                            request,
                            (
                                f"Job #{job.pk}: {successful} extracted, "
                                f"{item_failures} failed. "
                                f"Status: {job.get_status_display()}."
                            ),
                            messages.WARNING,
                        )

                    else:
                        failed += 1

                        self.message_user(
                            request,
                            (
                                f"Job #{job.pk} did not extract any products. "
                                f"{job.error_message or 'Check the job and item errors.'}"
                            ),
                            messages.ERROR,
                        )

                except Exception as exc:
                    failed += 1

                    job.refresh_from_db()

                    # Do not overwrite a useful error already recorded
                    # by the catalogue service or item processor.
                    if not job.error_message:
                        job.error_message = str(exc)[:4000]

                    if job.status not in (
                        ImportJob.Status.FAILED,
                        ImportJob.Status.PARTIAL,
                    ):
                        job.status = ImportJob.Status.FAILED

                    job.finished_at = job.finished_at or __import__(
                        "django.utils.timezone",
                        fromlist=["now"],
                    ).now()

                    job.save(update_fields=[
                        "status",
                        "error_message",
                        "finished_at",
                        "updated_at",
                    ])

                    self.message_user(
                        request,
                        f"Job #{job.pk} failed: {exc}",
                        messages.ERROR,
                    )

        finally:
            processor.close()

        self.message_user(
            request,
            (
                f"Finished. Successful jobs: {completed}. "
                f"Partially successful jobs: {partial}. "
                f"Failed jobs: {failed}. "
                f"Skipped jobs: {skipped}."
            ),
            messages.SUCCESS if failed == 0 and partial == 0
            else messages.WARNING,
        )

# =========================================================
# IMPORT ITEM ADMIN
# =========================================================

@admin.register(ImportItem)
class ImportItemAdmin(admin.ModelAdmin):

    form = ImportItemAdminForm

    list_display = (
        "title",
        "job",
        "brand_name",
        "supplier_price_display",
        "cost_price_display",
        "profit_margin_display",
        "selling_price_display",
        "status",
        "product",
        "created_at",
    )

    list_filter = (
        "status",
        "currency",
        "job__scope",
        "created_at",
    )

    search_fields = (
        "title",
        "brand_name",
        "external_id",
        "product_url",
    )

    autocomplete_fields = (
        "job",
        "duplicate_product",
        "selected_brand",
        "selected_category",
    )

    readonly_fields = (
        "status",
        "product",
        "cost_price_kes",
        "selling_price_kes",
        "gross_profit_display",
        "calculated_margin_display",
        "extracted_data",
        "created_at",
        "updated_at",
    )

    fieldsets = (
        ("Source Information", {
            "fields": (
                "job",
                "product_url",
                "external_id",
                "status",
                "error_message",
            )
        }),
        ("Product Information", {
            "fields": (
                "title",
                "brand_name",
                "source_category",
                "selected_brand",
                "selected_category",
                "short_description",
                "detailed_description",
                "specifications",
                "product_details",
                "image_urls",
            )
        }),
        ("Supplier Pricing", {
            "fields": ("price", "currency"),
            "description": (
                "Original supplier price and currency. "
                "These values are preserved."
            ),
        }),
        ("Currency Conversion and Profit Margin", {
            "fields": (
                "exchange_rate_to_kes",
                "cost_price_kes",
                "profit_margin_percent",
                "selling_price_kes",
                "gross_profit_display",
                "calculated_margin_display",
            ),
            "description": (
                "Enter the exchange rate and desired gross profit margin. "
                "The KSh cost and selling price are recalculated when saved."
            ),
        }),
        ("Data Processing", {
            "fields": (
                "extracted_data",
                "cleaned_data",
                "validation_errors",
            ),
            "classes": ("collapse",),
        }),
        ("Duplicate Detection", {
            "fields": ("duplicate_product",)
        }),
        ("Store Product", {
            "fields": ("product",)
        }),
        ("Timestamps", {
            "fields": ("created_at", "updated_at")
        }),
    )

    actions = (
        "mark_needs_review",
        "recalculate_selected_prices",
        "approve_selected_items",
        "publish_approved_items",
        "mark_rejected",
    )

    # -----------------------------------------------------
    # PRICE DISPLAY
    # -----------------------------------------------------

    @admin.display(description="Supplier Price")
    def supplier_price_display(self, obj):
        if obj.price is None:
            return "—"

        return f"{obj.currency or 'Unknown'} {obj.price:,.2f}"

    @admin.display(description="Cost (KSh)", ordering="cost_price_kes")
    def cost_price_display(self, obj):
        if obj.cost_price_kes is None:
            return "—"

        return f"KSh {obj.cost_price_kes:,.2f}"

    @admin.display(description="Margin")
    def profit_margin_display(self, obj):
        if obj.profit_margin_percent is None:
            return "—"

        return f"{obj.profit_margin_percent}%"

    @admin.display(
        description="Selling Price",
        ordering="selling_price_kes",
    )
    def selling_price_display(self, obj):
        if obj.selling_price_kes is None:
            return "Not calculated"

        formatted_price = f"KSh {obj.selling_price_kes:,.2f}"

        return format_html("<strong>{}</strong>", formatted_price)

    @admin.display(description="Gross Profit")
    def gross_profit_display(self, obj):
        profit = obj.gross_profit_kes

        if profit is None:
            return "Not calculated"

        formatted_profit = f"KSh {profit:,.2f}"

        return format_html(
            '<strong style="color:#15803d;">{}</strong>',
            formatted_profit,
        )

    @admin.display(description="Actual Gross Margin")
    def calculated_margin_display(self, obj):
        margin = obj.calculated_margin_percent

        if margin is None:
            return "Not calculated"

        return f"{margin}%"

    # -----------------------------------------------------
    # SAVE AND CALCULATE PRICE
    # -----------------------------------------------------

    def save_model(self, request, obj, form, change):

        obj.currency = (obj.currency or "").strip().upper()

        if obj.currency == "KES":
            obj.exchange_rate_to_kes = Decimal("1")

        if obj.profit_margin_percent is not None:
            try:
                obj.calculate_selling_price()
            except ValidationError as exc:
                self.message_user(
                    request,
                    (
                        "Product saved, but its selling price "
                        f"was not calculated: {exc}"
                    ),
                    messages.WARNING,
                )

        super().save_model(request, obj, form, change)

    # -----------------------------------------------------
    # MARK FOR REVIEW
    # -----------------------------------------------------

    @admin.action(description="Mark selected products for review")
    def mark_needs_review(self, request, queryset):

        updated = queryset.filter(
            status__in=[
                ImportItem.Status.DISCOVERED,
                ImportItem.Status.EXTRACTED,
            ]
        ).update(status=ImportItem.Status.NEEDS_REVIEW)

        self.message_user(
            request,
            f"{updated} products marked for review.",
            messages.SUCCESS,
        )

    # -----------------------------------------------------
    # RECALCULATE SELLING PRICES
    # -----------------------------------------------------

    @admin.action(description="Recalculate selected selling prices")
    def recalculate_selected_prices(self, request, queryset):

        successful = 0
        failed = 0

        for item in queryset.order_by("id"):
            try:
                item.calculate_selling_price(save=True)
                successful += 1

            except ValidationError as exc:
                failed += 1

                self.message_user(
                    request,
                    f"{item.title}: {exc}",
                    messages.WARNING,
                )

        self.message_user(
            request,
            (
                f"Price recalculation finished. "
                f"Successful: {successful}; failed: {failed}."
            ),
            messages.SUCCESS if failed == 0 else messages.WARNING,
        )

    # -----------------------------------------------------
    # APPROVAL
    # -----------------------------------------------------

    @admin.action(description="Approve selected products after validation")
    def approve_selected_items(self, request, queryset):

        validator = ProductValidator()

        approved = 0
        failed = 0
        duplicates = 0
        skipped = 0

        for item in queryset.select_related("job").order_by("id"):

            if item.status not in (
                ImportItem.Status.NEEDS_REVIEW,
                ImportItem.Status.EXTRACTED,
            ):
                skipped += 1
                continue

            try:
                item.currency = (item.currency or "").strip().upper()

                if item.currency == "KES":
                    item.exchange_rate_to_kes = Decimal("1")

                item.calculate_selling_price(save=True)

                validation = validator.validate(item)
                duplicate = validation.get("duplicate_product")

                if duplicate:
                    item.duplicate_product = duplicate
                    item.status = ImportItem.Status.DUPLICATE
                    item.validation_errors = list(
                        validation.get("errors", [])
                    )
                    item.error_message = (
                        f"Approval stopped: this item matches "
                        f"existing product #{duplicate.pk}."
                    )

                    item.save(update_fields=[
                        "duplicate_product",
                        "status",
                        "validation_errors",
                        "error_message",
                        "exchange_rate_to_kes",
                        "cost_price_kes",
                        "selling_price_kes",
                        "updated_at",
                    ])

                    duplicates += 1
                    continue

                errors = list(validation.get("errors", []))

                if item.cost_price_kes is None:
                    errors.append(
                        "Supplier cost has not been converted into KSh."
                    )

                if item.selling_price_kes is None:
                    errors.append(
                        "A valid KSh selling price must be calculated."
                    )

                if item.profit_margin_percent is None:
                    errors.append(
                        "A gross profit margin is required."
                    )

                if item.currency != "KES" and (
                    item.exchange_rate_to_kes is None
                    or item.exchange_rate_to_kes <= 0
                ):
                    errors.append(
                        "A valid exchange rate is required."
                    )

                if errors:
                    item.validation_errors = errors
                    item.error_message = (
                        "Approval failed: " + "; ".join(errors)
                    )

                    item.save(update_fields=[
                        "validation_errors",
                        "error_message",
                        "exchange_rate_to_kes",
                        "cost_price_kes",
                        "selling_price_kes",
                        "updated_at",
                    ])

                    failed += 1
                    continue

                item.validation_errors = []
                item.error_message = ""

                item.cleaned_data = {
                    **(item.cleaned_data or {}),
                    **validation.get("cleaned_data", {}),
                }

                item.status = ImportItem.Status.APPROVED

                item.save(update_fields=[
                    "validation_errors",
                    "error_message",
                    "cleaned_data",
                    "status",
                    "exchange_rate_to_kes",
                    "cost_price_kes",
                    "selling_price_kes",
                    "updated_at",
                ])

                approved += 1

            except (ValidationError, ValueError, TypeError) as exc:
                failed += 1

                item.validation_errors = [str(exc)]
                item.error_message = f"Approval failed: {exc}"

                item.save(update_fields=[
                    "validation_errors",
                    "error_message",
                    "updated_at",
                ])

            except Exception as exc:
                failed += 1

                self.message_user(
                    request,
                    f"Item #{item.pk} approval error: {exc}",
                    messages.ERROR,
                )

        self.message_user(
            request,
            (
                f"Approval finished. Approved: {approved}; "
                f"duplicates: {duplicates}; "
                f"failed validation: {failed}; skipped: {skipped}."
            ),
            messages.SUCCESS if failed == 0 else messages.WARNING,
        )

    # -----------------------------------------------------
    # PUBLISH APPROVED PRODUCTS
    # -----------------------------------------------------

    @admin.action(description="Publish selected approved products")
    def publish_approved_items(self, request, queryset):

        service = ProductPublishingService()

        published = 0
        failed = 0
        duplicates = 0
        skipped = 0

        try:
            for item in queryset.select_related("job").order_by("id"):

                if (
                    item.status != ImportItem.Status.APPROVED
                    or item.product_id
                ):
                    skipped += 1
                    continue

                try:
                    result = service.publish_item(
                        item,
                        allow_draft=True,
                    )

                    if result.get("success"):
                        published += 1

                    elif result.get("duplicate"):
                        duplicates += 1

                    else:
                        failed += 1

                        self.message_user(
                            request,
                            (
                                f"Item #{item.pk} ({item.title}) "
                                f"could not be published: "
                                f"{result.get('error', 'Unknown error')}"
                            ),
                            messages.ERROR,
                        )

                except Exception as exc:
                    failed += 1

                    self.message_user(
                        request,
                        f"Item #{item.pk} ({item.title}) failed: {exc}",
                        messages.ERROR,
                    )

        finally:
            service.close()

        self.message_user(
            request,
            (
                f"Publishing finished. Published: {published}; "
                f"duplicates: {duplicates}; failed: {failed}; "
                f"skipped: {skipped}."
            ),
            messages.SUCCESS if failed == 0 else messages.WARNING,
        )

    # -----------------------------------------------------
    # REJECT PRODUCTS
    # -----------------------------------------------------

    @admin.action(description="Reject selected imported products")
    def mark_rejected(self, request, queryset):

        updated = queryset.exclude(
            status=ImportItem.Status.IMPORTED
        ).update(status=ImportItem.Status.REJECTED)

        self.message_user(
            request,
            f"{updated} products rejected.",
            messages.WARNING,
        )