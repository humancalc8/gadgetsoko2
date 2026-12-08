
from django.contrib import admin
from django.urls import path, include
from django.conf import settings
from django.conf.urls.static import static
from django.contrib.auth import views as auth_views
from django.contrib.sitemaps.views import sitemap

from .sitemaps import ProductSitemap
from app.forms import AllUserPasswordResetForm


sitemaps = {
    "products": ProductSitemap,
}


urlpatterns = [
    path("admin/", admin.site.urls),

    # Main Gadget Soko website
    path("", include("app.urls")),

    # Authentication
    path("accounts/", include("allauth.urls")),

    # Existing product importer remains untouched
    # Its existing routes continue to be handled by app.urls.

    # New independent AI product importer
    path(
        "dashboard/ai-product-importer/",
        include("ai_product_importer.urls"),
    ),

    # Sitemap
    path(
        "sitemap.xml",
        sitemap,
        {"sitemaps": sitemaps},
        name="django.contrib.sitemaps.views.sitemap",
    ),

    # Password reset
    path(
        "password-reset/",
        auth_views.PasswordResetView.as_view(
            form_class=AllUserPasswordResetForm,
            template_name="auth/password_reset.html",
            email_template_name="auth/password_reset_email.html",
            html_email_template_name="auth/password_reset_email.html",
            subject_template_name="auth/password_reset_subject.txt",
        ),
        name="password_reset",
    ),

    path(
        "password-reset/done/",
        auth_views.PasswordResetDoneView.as_view(
            template_name="auth/password_reset_done.html",
        ),
        name="password_reset_done",
    ),

    path(
        "password-reset-confirm/<uidb64>/<token>/",
        auth_views.PasswordResetConfirmView.as_view(
            template_name="auth/password_reset_confirm.html",
        ),
        name="password_reset_confirm",
    ),

    path(
        "password-reset-complete/",
        auth_views.PasswordResetCompleteView.as_view(
            template_name="auth/password_reset_complete.html",
        ),
        name="password_reset_complete",
    ),path(
    "dashboard/product-finder/",
    include("product_identifier.urls"),
),

]


# Development media and static serving
if settings.DEBUG:
    urlpatterns += static(
        settings.MEDIA_URL,
        document_root=settings.MEDIA_ROOT,
    )

    urlpatterns += static(
        settings.STATIC_URL,
        document_root=settings.STATIC_ROOT,
    )
