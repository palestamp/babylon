from django.urls import path

from . import views

app_name = "scraper"
urlpatterns = [
    path(
        "api/execute-searches/",
        views.execute_searches,
        name="execute_searches",
    ),
    path(
        "api/search-status/",
        views.search_status,
        name="search_status",
    ),
]