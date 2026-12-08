
from django.urls import path

from . import views


urlpatterns = [
    path(
        "",
        views.ai_import_dashboard,
        name="ai_import_dashboard",
    ),
    path(
        "create/",
        views.ai_import_create,
        name="ai_import_create",
    ),
    path(
        "<int:pk>/",
        views.ai_import_detail,
        name="ai_import_detail",
    ),
    path(
        "<int:pk>/run/",
        views.ai_import_run,
        name="ai_import_run",
    ),
    path(
        "<int:pk>/main-image/<int:image_id>/",
        views.ai_import_set_main_image,
        name="ai_import_set_main_image",
    ),
    path(
        "<int:pk>/approve/",
        views.ai_import_approve,
        name="ai_import_approve",
    ),
    path(
        "<int:pk>/publish/",
        views.ai_import_publish,
        name="ai_import_publish",
    ),
]
