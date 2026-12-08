from django.urls import path
from . import views

app_name = "product_identifier"

urlpatterns = [
    path("", views.finder_page, name="finder"),
    path("search/", views.finder_search, name="search"),
]
