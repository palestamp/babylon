from django.urls import path

from . import views

app_name = "tracker"

urlpatterns = [
    path("", views.activity_list, name="activity_list"),
    path("activities/add", views.activity_add, name="activity_add"),
    path("activities/<int:activity_id>/log", views.activity_log, name="activity_log"),
    path("stats", views.stats, name="stats"),
]
