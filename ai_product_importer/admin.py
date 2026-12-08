
from django.contrib import admin

from .models import AIProductImport, AIProductImportImage


class AIProductImportImageInline(admin.TabularInline):
    model = AIProductImportImage
    extra = 0
    readonly_fields = ("created_at",)


@admin.register(AIProductImport)
class AIProductImportAdmin(admin.ModelAdmin):
    list_display = (
        "title",
        "barcode",
        "model_number",
        "status",
        "created_at",
    )

    list_filter = (
        "status",
        "created_at",
    )

    search_fields = (
        "title",
        "barcode",
        "model_number",
        "mpn",
        "sku",
        "source_url",
    )

    readonly_fields = (
        "created_at",
        "updated_at",
        "completed_at",
    )

    inlines = [AIProductImportImageInline]


@admin.register(AIProductImportImage)
class AIProductImportImageAdmin(admin.ModelAdmin):
    list_display = (
        "product_import",
        "position",
        "is_main",
        "status",
    )

    list_filter = (
        "status",
        "is_main",
    )
