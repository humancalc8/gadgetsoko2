
from django import forms
from django.contrib import admin, messages
from django.contrib.admin.helpers import ActionForm
from django.db import transaction
from django.utils.html import format_html

from .models import (
    Category,
    Product,
    ProductImage,
    Product360Image,
    Order,
    OrderItem,
    CartItem,
    ProductView,
    Brand,
    SiteSettings,
    UserProfile,
    UserActivity,
    EmailOTP,
    SignupOTP,
)


# ================================================================
# BRAND
# ================================================================

@admin.register(Brand)
class BrandAdmin(admin.ModelAdmin):

    list_display = (
        "name",
        "brand_logo_preview",
    )

    search_fields = (
        "name",
    )

    ordering = (
        "name",
    )

    def brand_logo_preview(self, obj):

        if obj.logo:
            return format_html(
                '<img src="{}" width="50" height="50" '
                'style="object-fit:contain;border-radius:4px;">',
                obj.logo.url,
            )

        return "—"

    brand_logo_preview.short_description = "Logo"


# ================================================================
# CATEGORY
# ================================================================

@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):

    list_display = (
        "name",
        "show_on_homepage",
        "homepage_priority",
        "homepage_product_limit",
    )

    list_editable = (
        "show_on_homepage",
        "homepage_priority",
        "homepage_product_limit",
    )

    list_filter = (
        "show_on_homepage",
    )

    search_fields = (
        "name",
    )

    ordering = (
        "homepage_priority",
        "name",
    )

    fieldsets = (
        ("Category Information", {
            "fields": (
                "name",
            )
        }),
        ("Homepage Section Settings", {
            "fields": (
                "show_on_homepage",
                "homepage_priority",
                "homepage_description",
                "homepage_product_limit",
            ),
            "description": (
                "Control whether this category appears on the homepage "
                "and where its section is positioned."
            ),
        }),
    )


# ================================================================
# PRODUCT IMAGE INLINE
# ================================================================

class ProductImageInline(admin.TabularInline):

    model = ProductImage
    extra = 3

    readonly_fields = (
        "image_preview",
    )

    def image_preview(self, obj):

        if obj and obj.image:
            return format_html(
                '<img src="{}" width="80" height="80" '
                'style="object-fit:cover;border-radius:6px;">',
                obj.image.url,
            )

        return "—"

    image_preview.short_description = "Preview"


# ================================================================
# PRODUCT 360 IMAGE INLINE
# ================================================================

class Product360ImageInline(admin.TabularInline):

    model = Product360Image
    extra = 0

    fields = (
        "image",
        "image_preview",
        "angle",
        "position",
        "ai_generated",
    )

    readonly_fields = (
        "image_preview",
    )

    ordering = (
        "position",
    )

    def image_preview(self, obj):

        if obj and obj.image:
            return format_html(
                '<img src="{}" width="90" height="90" '
                'style="object-fit:contain;background:#f5f5f5;'
                'border-radius:6px;padding:4px;">',
                obj.image.url,
            )

        return "No image"

    image_preview.short_description = "Angle preview"


# ================================================================
# BULK PRODUCT CATEGORY FORM
# ================================================================

class ProductCategoryActionForm(ActionForm):

    category = forms.ModelChoiceField(
        queryset=Category.objects.all(),
        required=False,
        label="Assign category",
        empty_label="Choose a category...",
    )


# ================================================================
# PRODUCT ADMIN
# ================================================================

@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):

    list_display = (
        "product_image_preview",
        "name",
        "brand",
        "category",
        "price",
        "discount",
        "discounted_price_display",
        "stock",
        "discount_start_time",
    )

    list_filter = (
        "category",
        "brand",
    )

    search_fields = (
        "name",
    )

    list_editable = (
        "price",
        "discount",
        "stock",
        "discount_start_time",
    )

    inlines = [
        ProductImageInline,
        Product360ImageInline,
    ]

    readonly_fields = (
        "main_image_preview",
    )

    action_form = ProductCategoryActionForm

    actions = (
        "assign_category",
        "generate_360_images",
    )

    fieldsets = (
        ("Basic Info", {
            "fields": (
                "name",
                "brand",
                "category",
                "slug",
                "short_description",
                "specifications",
            )
        }),
        ("Pricing & Stock", {
            "fields": (
                "price",
                "discount",
                "shipping_fees",
                "stock",
            )
        }),
        ("Discount Schedule", {
            "fields": (
                "discount_start_time",
                "discount_duration_hours",
            )
        }),
        ("Main Image", {
            "fields": (
                "image",
                "main_image_preview",
            )
        }),
    )

    # ------------------------------------------------------------
    # BULK CATEGORY ASSIGNMENT
    # ------------------------------------------------------------

    @admin.action(
        description="Assign selected products to category"
    )
    def assign_category(self, request, queryset):

        category_id = request.POST.get("category")

        if not category_id:
            self.message_user(
                request,
                "Please choose a category from the dropdown first.",
                level=messages.ERROR,
            )
            return

        category = Category.objects.filter(
            pk=category_id
        ).first()

        if category is None:
            self.message_user(
                request,
                "The selected category does not exist.",
                level=messages.ERROR,
            )
            return

        with transaction.atomic():

            updated = queryset.update(
                category=category
            )

        self.message_user(
            request,
            f"Successfully assigned {updated} product(s) "
            f"to '{category.name}'.",
            level=messages.SUCCESS,
        )

    # ------------------------------------------------------------
    # AI 360 DEGREE IMAGE GENERATION
    # ------------------------------------------------------------

    @admin.action(
        description="Generate AI 360° images for selected products"
    )
    def generate_360_images(self, request, queryset):

        from .services.product_360_generator import (
            generate_product_360_images,
            Product360GenerationError,
        )

        successful = 0
        failed = 0
        skipped = 0

        for product in queryset.order_by("id"):

            if not product.image:

                skipped += 1

                self.message_user(
                    request,
                    f"{product.name}: skipped because no main image "
                    "has been uploaded.",
                    level=messages.WARNING,
                )

                continue

            if product.product_360_images.exists():

                skipped += 1

                self.message_user(
                    request,
                    f"{product.name}: skipped because 360° images "
                    "already exist.",
                    level=messages.WARNING,
                )

                continue

            try:

                generated_frames = generate_product_360_images(
                    product
                )

                successful += 1

                self.message_user(
                    request,
                    f"{product.name}: successfully generated "
                    f"{generated_frames} AI angle images.",
                    level=messages.SUCCESS,
                )

            except Product360GenerationError as exc:

                failed += 1

                self.message_user(
                    request,
                    f"{product.name}: {exc}",
                    level=messages.ERROR,
                )

            except Exception as exc:

                failed += 1

                self.message_user(
                    request,
                    f"{product.name}: unexpected generation error: "
                    f"{exc}",
                    level=messages.ERROR,
                )

        self.message_user(
            request,
            (
                "360° generation finished. "
                f"Successful: {successful}; "
                f"Failed: {failed}; "
                f"Skipped: {skipped}."
            ),
            level=(
                messages.SUCCESS
                if failed == 0
                else messages.WARNING
            ),
        )

    # ------------------------------------------------------------
    # PRODUCT IMAGE PREVIEW
    # ------------------------------------------------------------

    def product_image_preview(self, obj):

        img_url = None

        if obj.image:
            img_url = obj.image.url

        else:
            first = obj.images.first()

            if first and first.image:
                img_url = first.image.url

        if img_url:
            return format_html(
                '<img src="{}" width="55" height="55" '
                'style="object-fit:cover;border-radius:6px;'
                'border:1px solid #e2e8f0;">',
                img_url,
            )

        return "—"

    product_image_preview.short_description = "Product image"

    # ------------------------------------------------------------
    # MAIN IMAGE PREVIEW
    # ------------------------------------------------------------

    def main_image_preview(self, obj):

        if obj and obj.image:
            return format_html(
                '<img src="{}" width="120" height="120" '
                'style="object-fit:cover;border-radius:8px;">',
                obj.image.url,
            )

        return "No image uploaded"

    main_image_preview.short_description = "Current Image"

    # ------------------------------------------------------------
    # DISCOUNTED PRICE
    # ------------------------------------------------------------

    def discounted_price_display(self, obj):

        dp = obj.discounted_price

        if dp < obj.price:
            return format_html(
                '<span style="color:#16a34a;font-weight:bold;">'
                'KSh {}</span>',
                f"{dp:,.2f}",
            )

        return f"KSh {dp:,.2f}"

    discounted_price_display.short_description = "Sale Price"


# ================================================================
# ORDERS
# ================================================================

class OrderItemInline(admin.TabularInline):

    model = OrderItem
    extra = 0

    readonly_fields = (
        "line_total",
    )

    def line_total(self, obj):

        if obj and obj.pk:
            return f"KSh {obj.price * obj.quantity:,.2f}"

        return "—"

    line_total.short_description = "Line Total"


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):

    list_display = (
        "id",
        "name",
        "phone",
        "region",
        "status",
        "payment_status",
        "total_display",
        "created_at",
    )

    list_filter = (
        "status",
        "payment_status",
        "region",
        "created_at",
    )

    search_fields = (
        "name",
        "phone",
        "email",
        "mpesa_receipt",
    )

    readonly_fields = (
        "created_at",
        "checkout_request_id",
        "mpesa_receipt",
    )

    inlines = [
        OrderItemInline,
    ]

    def total_display(self, obj):
        return f"KSh {obj.total:,.2f}"

    total_display.short_description = "Total"


@admin.register(OrderItem)
class OrderItemAdmin(admin.ModelAdmin):

    list_display = (
        "order",
        "product",
        "quantity",
        "price",
        "line_total",
    )

    list_filter = (
        "order__status",
    )

    search_fields = (
        "product__name",
    )

    def line_total(self, obj):
        return f"KSh {obj.price * obj.quantity:,.2f}"

    line_total.short_description = "Total"


# ================================================================
# CART
# ================================================================

@admin.register(CartItem)
class CartItemAdmin(admin.ModelAdmin):

    list_display = (
        "user",
        "product",
        "quantity",
        "added_at",
    )

    search_fields = (
        "user__username",
        "product__name",
    )


# ================================================================
# USER PROFILE
# ================================================================

@admin.register(UserProfile)
class UserProfileAdmin(admin.ModelAdmin):

    list_display = (
        "avatar_preview",
        "user",
        "user_email",
        "phone",
        "region",
        "nairobi_area",
    )

    search_fields = (
        "user__username",
        "user__email",
        "phone",
    )

    list_filter = (
        "region",
    )

    readonly_fields = (
        "avatar_preview_large",
    )

    fieldsets = (
        ("Account", {
            "fields": (
                "user",
                "avatar",
                "avatar_preview_large",
                "phone",
            )
        }),
        ("Delivery Address", {
            "fields": (
                "region",
                "nairobi_area",
                "upcountry_county",
                "upcountry_town",
                "address_notes",
            )
        }),
    )

    def avatar_preview(self, obj):

        url = obj.get_avatar_url()

        if url:
            return format_html(
                '<img src="{}" width="40" height="40" '
                'style="border-radius:50%;object-fit:cover;'
                'border:2px solid #f4330c;">',
                url,
            )

        initial = (
            obj.user.username[0]
            if obj.user.username
            else "?"
        ).upper()

        return format_html(
            '<div style="width:40px;height:40px;border-radius:50%;'
            'background:linear-gradient(135deg,#f4330c,#ff8c00);'
            'display:flex;align-items:center;justify-content:center;'
            'color:#fff;font-weight:900;font-size:16px;">{}</div>',
            initial,
        )

    avatar_preview.short_description = "Avatar"

    def avatar_preview_large(self, obj):

        url = obj.get_avatar_url()

        if url:
            return format_html(
                '<img src="{}" width="100" height="100" '
                'style="border-radius:50%;object-fit:cover;'
                'border:3px solid #f4330c;">',
                url,
            )

        return "No avatar uploaded"

    avatar_preview_large.short_description = "Current Avatar"

    def user_email(self, obj):
        return obj.user.email

    user_email.short_description = "Email"


# ================================================================
# ANALYTICS
# ================================================================

@admin.register(ProductView)
class ProductViewAdmin(admin.ModelAdmin):

    list_display = (
        "user_email",
        "product",
        "viewed_at",
    )

    list_filter = (
        "viewed_at",
        "product",
    )

    search_fields = (
        "user__email",
        "product__name",
    )

    def user_email(self, obj):
        return obj.user.email

    user_email.short_description = "Customer Email"


@admin.register(UserActivity)
class UserActivityAdmin(admin.ModelAdmin):

    list_display = (
        "user",
        "action",
        "product",
        "timestamp",
    )

    list_filter = (
        "action",
        "timestamp",
    )

    search_fields = (
        "user__username",
    )


# ================================================================
# OTP MODELS
# ================================================================

@admin.register(EmailOTP)
class EmailOTPAdmin(admin.ModelAdmin):

    list_display = (
        "email",
        "otp",
        "created_at",
    )

    search_fields = (
        "email",
    )


@admin.register(SignupOTP)
class SignupOTPAdmin(admin.ModelAdmin):

    list_display = (
        "email",
        "username",
        "otp",
        "created_at",
    )

    search_fields = (
        "email",
        "username",
    )


# ================================================================
# SITE SETTINGS
# Singleton — no add permission if one exists.
# ================================================================

@admin.register(SiteSettings)
class SiteSettingsAdmin(admin.ModelAdmin):

    def has_add_permission(self, request):
        return not SiteSettings.objects.exists()
