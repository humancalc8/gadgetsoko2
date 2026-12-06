
from decimal import Decimal
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.models import User
from django.db import models
from django.db.models.signals import post_save
from django.dispatch import receiver
from django.urls import reverse
from django.utils import timezone
from django.utils.timezone import now
from django.utils.text import slugify


# =========================================================
# 1. BRAND
# =========================================================

class Brand(models.Model):

    name = models.CharField(
        max_length=100,
        unique=True
    )

    logo = models.ImageField(
        upload_to="brands/",
        blank=True,
        null=True
    )

    def __str__(self):
        return self.name


# =========================================================
# 2. CATEGORY
# =========================================================

class Category(models.Model):

    name = models.CharField(
        max_length=100,
        unique=True
    )

    show_on_homepage = models.BooleanField(
        default=False,
        verbose_name="Show on homepage"
    )

    homepage_priority = models.PositiveIntegerField(
        default=0,
        verbose_name="Homepage display priority",
        help_text="Lower numbers appear first."
    )

    homepage_description = models.CharField(
        max_length=200,
        blank=True,
        verbose_name="Homepage section description"
    )

    homepage_product_limit = models.PositiveIntegerField(
        default=4,
        verbose_name="Products to display"
    )

    class Meta:
        verbose_name_plural = "Categories"

    def __str__(self):
        return self.name


# =========================================================
# 3. PRODUCT
# =========================================================

class Product(models.Model):

    # -----------------------------------------------------
    # BASIC INFORMATION
    # -----------------------------------------------------

    name = models.CharField(
        max_length=255
    )

    price = models.DecimalField(
        max_digits=10,
        decimal_places=2
    )

    discount = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal("0.00")
    )

    shipping_fees = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=Decimal("0.00")
    )

    stock = models.PositiveIntegerField(
        default=0
    )

    category = models.ForeignKey(
        Category,
        on_delete=models.CASCADE,
        related_name="products"
    )

    brand = models.ForeignKey(
        Brand,
        on_delete=models.CASCADE,
        related_name="products",
        null=True,
        blank=True
    )

    # -----------------------------------------------------
    # PRODUCT IMAGES
    # -----------------------------------------------------

    image = models.ImageField(
        upload_to="products/",
        null=True,
        blank=True
    )

    # -----------------------------------------------------
    # PRODUCT DESCRIPTIONS
    # -----------------------------------------------------

    short_description = models.TextField(
        max_length=300,
        blank=True,
        null=True
    )

    detailed_description = models.TextField(
        blank=True,
        null=True
    )

    specifications = models.TextField(
        blank=True,
        null=True
    )

    # -----------------------------------------------------
    # FLEXIBLE PRODUCT CONTENT
    # -----------------------------------------------------

    product_details = models.JSONField(
        default=dict,
        blank=True,
        help_text=(
            "Flexible product information including features, "
            "product-specific sections, included accessories, "
            "warranty, compatibility, dimensions and other details."
        )
    )

    # -----------------------------------------------------
    # SEO
    # -----------------------------------------------------

    focus_keyword = models.CharField(
        max_length=255,
        blank=True,
        null=True
    )

    seo_title = models.CharField(
        max_length=255,
        blank=True,
        null=True
    )

    meta_description = models.TextField(
        max_length=320,
        blank=True,
        null=True
    )

    seo_score = models.PositiveIntegerField(
        default=0
    )

    seo_analysis = models.JSONField(
        default=dict,
        blank=True
    )

    # -----------------------------------------------------
    # DISCOUNT
    # -----------------------------------------------------

    discount_duration_hours = models.PositiveIntegerField(
        default=0
    )

    discount_start_time = models.DateTimeField(
        null=True,
        blank=True
    )

    # -----------------------------------------------------
    # PRODUCT STATISTICS
    # -----------------------------------------------------

    views = models.PositiveIntegerField(
        default=0
    )

    # -----------------------------------------------------
    # SLUG
    # -----------------------------------------------------

    slug = models.SlugField(
        unique=True,
        blank=True,
        null=True
    )

    # -----------------------------------------------------
    # AI MEDIA
    # -----------------------------------------------------

    ai_image_prompt = models.TextField(
        blank=True,
        null=True
    )

    ai_video_prompt = models.TextField(
        blank=True,
        null=True
    )

    ai_video = models.FileField(
        upload_to="products/videos/",
        blank=True,
        null=True
    )

    # -----------------------------------------------------
    # PRODUCT PROPERTIES
    # -----------------------------------------------------

    @property
    def is_out_of_stock(self):
        return self.stock <= 0

    @property
    def discount_expiry(self):

        if (
            self.discount_start_time
            and self.discount_duration_hours
        ):
            return (
                self.discount_start_time
                + timedelta(
                    hours=self.discount_duration_hours
                )
            )

        return None

    @property
    def is_discount_active(self):

        expiry = self.discount_expiry

        if expiry:
            return timezone.now() < expiry

        return False

    @property
    def discounted_price(self):

        if (
            self.discount
            and self.discount > 0
            and self.is_discount_active
        ):
            return self.price * (
                Decimal("1.00")
                - (
                    self.discount
                    / Decimal("100.00")
                )
            )

        return self.price

    @property
    def final_price(self):
        return self.discounted_price

    # -----------------------------------------------------
    # SAVINGS
    # -----------------------------------------------------

    def savings(self):

        if self.discounted_price < self.price:
            return self.price - self.discounted_price

        return Decimal("0.00")

    # -----------------------------------------------------
    # DISCOUNT STATUS
    # -----------------------------------------------------

    def update_discount_status(self):

        expiry = self.discount_expiry

        if expiry and timezone.now() > expiry:

            self.discount = Decimal("0.00")

            self.save(
                update_fields=["discount"]
            )

    # -----------------------------------------------------
    # FLEXIBLE CONTENT HELPERS
    # -----------------------------------------------------

    def get_product_details(self):
        """
        Return flexible product information safely.
        """

        if isinstance(self.product_details, dict):
            return self.product_details

        return {}

    def get_product_sections(self):
        """
        Return product-specific content sections.
        """

        sections = self.get_product_details().get(
            "sections",
            []
        )

        if isinstance(sections, list):
            return [
                section
                for section in sections
                if isinstance(section, dict)
            ]

        return []

    def get_product_features(self):
        """
        Return product feature highlights.
        """

        features = self.get_product_details().get(
            "features",
            []
        )

        if isinstance(features, list):
            return [
                feature
                for feature in features
                if isinstance(feature, str) and feature.strip()
            ]

        return []

    def get_product_whats_in_the_box(self):

        contents = self.get_product_details().get(
            "whats_in_the_box",
            []
        )

        if isinstance(contents, list):
            return contents

        return []

    # -----------------------------------------------------
    # URL
    # -----------------------------------------------------

    def get_absolute_url(self):

        return reverse(
            "product_detail",
            kwargs={"pk": self.pk}
        )

    # -----------------------------------------------------
    # STRING REPRESENTATION
    # -----------------------------------------------------

    def __str__(self):
        return self.name


# =========================================================
# 4. PRODUCT IMAGES
# =========================================================

class ProductImage(models.Model):

    product = models.ForeignKey(
        Product,
        on_delete=models.CASCADE,
        related_name="images"
    )

    image = models.ImageField(
        upload_to="products/"
    )

    views = models.PositiveIntegerField(
        default=0
    )

    alt_text = models.CharField(
        max_length=200,
        blank=True,
        default=""
    )

    class Meta:
        ordering = ["id"]

    def __str__(self):
        return f"{self.product.name} Image"


# =========================================================
# 5. CART SYSTEM
# =========================================================

class CartItem(models.Model):

    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="cart_items"
    )

    product = models.ForeignKey(
        Product,
        on_delete=models.CASCADE
    )

    quantity = models.PositiveIntegerField(
        default=1
    )

    added_at = models.DateTimeField(
        default=now
    )

    session_id = models.CharField(
        max_length=100,
        null=True,
        blank=True
    )

    class Meta:
        unique_together = ("user", "product")

    def __str__(self):
        return (
            f"{self.user.username} - "
            f"{self.product.name} x {self.quantity}"
        )


# =========================================================
# 6. ORDERS AND TRACKING
# =========================================================

class Order(models.Model):

    STATUS_CHOICES = [
        ("Pending", "Pending"),
        ("STK_Sent", "STK Push Sent"),
        ("Paid", "Paid"),
        ("Processing", "Processing"),
        ("Shipped", "Shipped"),
        ("Delivered", "Delivered"),
        ("Failed", "Failed"),
        ("Cancelled", "Cancelled"),
    ]

    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        null=True,
        blank=True
    )

    name = models.CharField(
        max_length=100
    )

    email = models.EmailField(
        null=True,
        blank=True
    )

    phone = models.CharField(
        max_length=15
    )

    destination = models.CharField(
        max_length=255
    )

    region = models.CharField(
        max_length=20,
        default="nairobi"
    )

    location_area = models.CharField(
        max_length=255,
        default="N/A"
    )

    address = models.TextField(
        default=""
    )

    shipping_fee = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=0
    )

    payment_method = models.CharField(
        max_length=20,
        default="mpesa"
    )

    payment_status = models.CharField(
        max_length=50,
        default="Pending"
    )

    total = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=0
    )

    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default="Pending"
    )

    checkout_request_id = models.CharField(
        max_length=100,
        blank=True,
        null=True
    )

    mpesa_receipt = models.CharField(
        max_length=50,
        blank=True,
        null=True
    )

    created_at = models.DateTimeField(
        auto_now_add=True
    )

    def calculate_shipping(self):
        """
        Nairobi orders have free shipping.
        Upcountry orders use the highest item shipping fee.
        """

        if self.region.lower() == "nairobi":
            return Decimal("0.00")

        items = self.items.select_related("product")

        if items.exists():
            return max(
                (
                    item.product.shipping_fees
                    for item in items
                ),
                default=Decimal("0.00")
            )

        return Decimal("0.00")

    def __str__(self):
        return f"Order {self.id} - {self.name}"


class OrderItem(models.Model):

    order = models.ForeignKey(
        Order,
        on_delete=models.CASCADE,
        related_name="items"
    )

    product = models.ForeignKey(
        Product,
        on_delete=models.CASCADE
    )

    quantity = models.PositiveIntegerField()

    price = models.DecimalField(
        max_digits=10,
        decimal_places=2
    )

    @property
    def get_total(self):
        return self.price * self.quantity

    def __str__(self):
        return f"{self.product.name} x {self.quantity}"


# =========================================================
# 7. ANALYTICS
# =========================================================

class UserActivity(models.Model):

    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE
    )

    action = models.CharField(
        max_length=20
    )

    product = models.ForeignKey(
        Product,
        on_delete=models.SET_NULL,
        null=True,
        blank=True
    )

    timestamp = models.DateTimeField(
        auto_now_add=True
    )

    extra_info = models.TextField(
        blank=True,
        null=True
    )

    def __str__(self):
        return f"{self.user.username} - {self.action}"


# =========================================================
# 8. SITE SETTINGS
# =========================================================

class SiteSettings(models.Model):

    shipping_fee_nairobi = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=0.00
    )

    discounts_active = models.BooleanField(
        default=True
    )

    class Meta:
        verbose_name_plural = "Site Settings"

    def __str__(self):
        return "Site Settings"


# =========================================================
# 9. PRODUCT VIEWS
# =========================================================

class ProductView(models.Model):

    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="viewed_products"
    )

    product = models.ForeignKey(
        Product,
        on_delete=models.CASCADE
    )

    viewed_at = models.DateTimeField(
        auto_now_add=True
    )

    class Meta:
        ordering = ["-viewed_at"]
        unique_together = ("user", "product")

    def __str__(self):
        return f"{self.user.username} viewed {self.product.name}"


# =========================================================
# 10. EMAIL OTP
# =========================================================

class EmailOTP(models.Model):

    email = models.EmailField(
        unique=True
    )

    otp = models.CharField(
        max_length=6
    )

    created_at = models.DateTimeField(
        auto_now_add=True
    )

    def is_expired(self):
        return timezone.now() > (
            self.created_at + timedelta(minutes=10)
        )

    def __str__(self):
        return f"{self.email} - {self.otp}"


# =========================================================
# 11. SIGNUP OTP
# =========================================================

class SignupOTP(models.Model):

    email = models.EmailField(
        unique=True
    )

    username = models.CharField(
        max_length=150
    )

    password = models.CharField(
        max_length=255
    )

    otp = models.CharField(
        max_length=6
    )

    created_at = models.DateTimeField(
        auto_now_add=True
    )

    def is_expired(self):
        return timezone.now() > (
            self.created_at + timedelta(minutes=10)
        )

    def __str__(self):
        return self.email


# =========================================================
# 12. USER PROFILE
# =========================================================

class UserProfile(models.Model):

    user = models.OneToOneField(
        User,
        on_delete=models.CASCADE,
        related_name="profile"
    )

    avatar = models.ImageField(
        upload_to="avatars/",
        null=True,
        blank=True
    )

    phone = models.CharField(
        max_length=15,
        blank=True,
        null=True
    )

    region = models.CharField(
        max_length=20,
        choices=[
            ("nairobi", "Nairobi"),
            ("outside", "Upcountry"),
        ],
        default="nairobi"
    )

    nairobi_area = models.CharField(
        max_length=100,
        blank=True,
        null=True
    )

    upcountry_county = models.CharField(
        max_length=100,
        blank=True,
        null=True
    )

    upcountry_town = models.CharField(
        max_length=100,
        blank=True,
        null=True
    )

    address_notes = models.TextField(
        blank=True,
        null=True
    )

    def get_avatar_url(self):

        try:
            if self.avatar and self.avatar.name:
                return self.avatar.url

        except (ValueError, OSError):
            pass

        return None

    def __str__(self):
        return f"{self.user.username}'s profile"


@receiver(post_save, sender=User)
def create_or_save_user_profile(sender, instance, created, **kwargs):

    if created:
        UserProfile.objects.get_or_create(
            user=instance
        )


# =========================================================
# 13. BLOG CATEGORY
# =========================================================

class BlogCategory(models.Model):

    name = models.CharField(
        max_length=150,
        unique=True
    )

    slug = models.SlugField(
        max_length=180,
        unique=True,
        blank=True
    )

    description = models.TextField(
        blank=True,
        null=True
    )

    meta_title = models.CharField(
        max_length=255,
        blank=True,
        null=True
    )

    meta_description = models.TextField(
        max_length=320,
        blank=True,
        null=True
    )

    created_at = models.DateTimeField(
        auto_now_add=True
    )

    updated_at = models.DateTimeField(
        auto_now=True
    )

    class Meta:
        ordering = ["name"]
        verbose_name = "Blog Category"
        verbose_name_plural = "Blog Categories"

    def save(self, *args, **kwargs):

        if not self.slug:
            base_slug = slugify(self.name)[:180] or "category"
            slug = base_slug
            counter = 1

            while BlogCategory.objects.filter(
                slug=slug
            ).exclude(pk=self.pk).exists():

                suffix = f"-{counter}"
                slug = f"{base_slug[:180 - len(suffix)]}{suffix}"
                counter += 1

            self.slug = slug

        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


# =========================================================
# 14. BLOG POST
# =========================================================

class BlogPost(models.Model):

    STATUS_CHOICES = (
        ("draft", "Draft"),
        ("published", "Published"),
    )

    title = models.CharField(max_length=255)

    slug = models.SlugField(
        max_length=280,
        unique=True,
        blank=True
    )

    category = models.ForeignKey(
        BlogCategory,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="posts"
    )

    excerpt = models.TextField(
        max_length=500,
        blank=True,
        null=True
    )

    content = models.TextField()

    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="blog_posts"
    )

    # -----------------------------------------------------
    # FEATURED IMAGE
    # -----------------------------------------------------

    featured_image = models.ImageField(
        upload_to="blog/featured/",
        blank=True,
        null=True
    )

    featured_image_alt = models.CharField(
        max_length=255,
        blank=True,
        null=True
    )

    featured_image_caption = models.CharField(
        max_length=500,
        blank=True,
        null=True
    )

    # -----------------------------------------------------
    # SEO
    # -----------------------------------------------------

    focus_keyword = models.CharField(
        max_length=255,
        blank=True,
        null=True
    )

    secondary_keywords = models.JSONField(
        default=list,
        blank=True
    )

    search_intent = models.CharField(
        max_length=100,
        blank=True,
        null=True
    )

    seo_title = models.CharField(
        max_length=255,
        blank=True,
        null=True
    )

    meta_description = models.TextField(
        max_length=320,
        blank=True,
        null=True
    )

    canonical_url = models.URLField(
        blank=True,
        null=True
    )

    # -----------------------------------------------------
    # SOCIAL SEO
    # -----------------------------------------------------

    og_title = models.CharField(
        max_length=255,
        blank=True,
        null=True
    )

    og_description = models.TextField(
        max_length=320,
        blank=True,
        null=True
    )

    twitter_title = models.CharField(
        max_length=255,
        blank=True,
        null=True
    )

    twitter_description = models.TextField(
        max_length=320,
        blank=True,
        null=True
    )

    # -----------------------------------------------------
    # AI
    # -----------------------------------------------------

    ai_prompt = models.TextField(
        blank=True,
        null=True
    )

    ai_generated = models.BooleanField(
        default=False
    )

    ai_generation_data = models.JSONField(
        default=dict,
        blank=True
    )

    # -----------------------------------------------------
    # SEO ANALYSIS
    # -----------------------------------------------------

    seo_score = models.PositiveIntegerField(default=0)

    seo_analysis = models.JSONField(
        default=dict,
        blank=True
    )

    readability_score = models.PositiveIntegerField(default=0)

    word_count = models.PositiveIntegerField(default=0)

    # -----------------------------------------------------
    # PUBLISHING
    # -----------------------------------------------------

    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default="draft"
    )

    published_at = models.DateTimeField(
        blank=True,
        null=True
    )

    scheduled_at = models.DateTimeField(
        blank=True,
        null=True
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    # -----------------------------------------------------
    # STATISTICS
    # -----------------------------------------------------

    views = models.PositiveIntegerField(default=0)

    # -----------------------------------------------------
    # METHODS
    # -----------------------------------------------------

    def save(self, *args, **kwargs):

        if not self.slug:
            base_slug = slugify(self.title)[:280] or "article"
            slug = base_slug
            counter = 1

            while BlogPost.objects.filter(
                slug=slug
            ).exclude(pk=self.pk).exists():

                suffix = f"-{counter}"
                slug = f"{base_slug[:280 - len(suffix)]}{suffix}"
                counter += 1

            self.slug = slug

        if self.status == "published" and not self.published_at:
            self.published_at = timezone.now()

        if self.content:
            self.word_count = len(self.content.split())

        super().save(*args, **kwargs)

    def get_absolute_url(self):
        return reverse(
            "blog_detail",
            kwargs={"slug": self.slug}
        )

    def __str__(self):
        return self.title


# =========================================================
# 15. BLOG IMAGES
# =========================================================

class BlogImage(models.Model):

    post = models.ForeignKey(
        BlogPost,
        on_delete=models.CASCADE,
        related_name="images"
    )

    image = models.ImageField(
        upload_to="blog/images/"
    )

    alt_text = models.CharField(
        max_length=255,
        blank=True,
        null=True
    )

    caption = models.CharField(
        max_length=500,
        blank=True,
        null=True
    )

    position = models.PositiveIntegerField(default=0)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["position", "id"]

    def __str__(self):
        return f"{self.post.title} - Image {self.position}"


# =========================================================
# 16. 360 DEGREE PRODUCT VIEWER
# =========================================================

class Product360Image(models.Model):

    product = models.ForeignKey(
        Product,
        on_delete=models.CASCADE,
        related_name="product_360_images"
    )

    image = models.ImageField(
        upload_to="products/360/"
    )

    angle = models.PositiveIntegerField(
        default=0,
        help_text="Horizontal rotation angle in degrees (0-359)."
    )

    elevation = models.SmallIntegerField(
        default=0,
        help_text="Camera elevation: -90 bottom, 0 eye-level, 90 top."
    )

    position = models.PositiveIntegerField(
        default=0,
        help_text="Display order for this product's 360 viewer."
    )

    ai_generated = models.BooleanField(default=True)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["position", "id"]

        verbose_name = "360 Degree Product Image"

        verbose_name_plural = "360 Degree Product Images"

        constraints = [
            models.UniqueConstraint(
                fields=["product", "position"],
                name="unique_product_360_position"
            )
        ]

    def __str__(self):
        return (
            f"{self.product.name} - "
            f"Azimuth {self.angle}° - "
            f"Elevation {self.elevation}°"
        )
