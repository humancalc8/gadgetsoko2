
from django.contrib import admin, messages
from django.utils.html import format_html

from .models import ImportSource, ImportJob, ImportItem
from .services.catalogue_job import CatalogueJobService
from .services.item_processor import ProductItemProcessor
from .services.validator import ProductValidator
from .services.publishing_service import (
    ProductPublishingService,
    ProductPublishingError,
)
from django.contrib import messages
from app.services.product_360_generator import (
    generate_product_360_images,
    Product360GenerationError,
)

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
            "fields": ("name", "base_url", "platform", "is_active")
        }),
        ("Access Information", {
            "fields": ("access_notes",)
        }),
        ("Timestamps", {
            "fields": ("created_at", "updated_at")
        }),
    )


class ImportItemInline(admin.TabularInline):
    model = ImportItem
    extra = 0
    show_change_link = True
    can_delete = False

    fields = (
        "title",
        "price",
        "currency",
        "status",
        "product",
    )

    readonly_fields = fields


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

    @admin.action(description="Run selected import jobs")
    def run_selected_jobs(self, request, queryset):
        completed = 0
        failed = 0
        skipped = 0

        for job in queryset.order_by("id"):
            job.refresh_from_db()

            if job.status not in (
                ImportJob.Status.PENDING,
                ImportJob.Status.QUEUED,
            ):
                skipped += 1
                continue

            try:
                if (
                    job.scope == ImportJob.ImportScope.CATALOGUE
                    and job.status == ImportJob.Status.PENDING
                ):
                    CatalogueJobService().run(job)
                    job.refresh_from_db()

                result = ProductItemProcessor().process_job(job)
                completed += 1

                self.message_user(
                    request,
                    (
                        f"Job #{job.pk}: "
                        f"{result['successful']} extracted, "
                        f"{result['failed']} failed. "
                        f"Status: {result['status']}."
                    ),
                    messages.SUCCESS if result["failed"] == 0
                    else messages.WARNING,
                )

            except Exception as exc:
                failed += 1

                self.message_user(
                    request,
                    f"Job #{job.pk} failed: {exc}",
                    messages.ERROR,
                )

        self.message_user(
            request,
            (
                f"Finished. Successful jobs: {completed}. "
                f"Failed jobs: {failed}. Skipped jobs: {skipped}."
            ),
            messages.SUCCESS if failed == 0 else messages.WARNING,
        )
from django.contrib import messages
from app.services.product_360_generator import (
    generate_product_360_images,
    Product360GenerationError,
)

@admin.register(ImportItem)
class ImportItemAdmin(admin.ModelAdmin):
    list_display = (
        "title",
        "job",
        "brand_name",
        "price",
        "currency",
        "status",
        "product",
        "created_at",
    )

    list_filter = (
        "status",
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
    )

    readonly_fields = (
        "status",
        "product",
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
                "price",
                "currency",
                "short_description",
                "detailed_description",
                "specifications",
                "image_urls",
            )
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
        "approve_selected_items",
        "publish_approved_items",
        "mark_rejected",
    )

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

    @admin.action(description="Approve selected products after validation")
    def approve_selected_items(self, request, queryset):
        validator = ProductValidator()

        approved = 0
        failed = 0
        skipped = 0

        for item in queryset.select_related("job").order_by("id"):
            if item.status not in (
                ImportItem.Status.NEEDS_REVIEW,
                ImportItem.Status.EXTRACTED,
            ):
                skipped += 1
                continue

            try:
                validation = validator.validate(item)
                errors = list(validation["errors"])

                # A matching store category is NOT required.
                # Unknown categories are handled during publishing
                # by assigning the product to "Uncategorized".

                if (item.currency or "").strip().upper() != "KES":
                    errors.append(
                        "Currency must be explicitly confirmed as KES."
                    )

                if errors:
                    item.validation_errors = errors
                    item.error_message = (
                        "Approval failed: " + "; ".join(errors)
                    )
                    item.save(update_fields=[
                        "validation_errors",
                        "error_message",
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
                    "updated_at",
                ])

                approved += 1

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
                f"failed validation: {failed}; skipped: {skipped}."
            ),
            messages.SUCCESS if failed == 0 else messages.WARNING,
        )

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
