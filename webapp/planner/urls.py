from django.urls import path
from django.views.generic import RedirectView

from . import views

app_name = "planner"

urlpatterns = [
    path("", views.week, name="week"),
    path("add/", views.quick_series, name="quick_series"),
    path("add/step/", views.quick_step, name="quick_step"),
    path("week/", RedirectView.as_view(pattern_name="planner:week", query_string=True)),  # where the week was
    path("manifest.webmanifest", views.manifest, name="manifest"),
    path("cloud-maps/<int:year>/<int:week>/<int:size>/<int:depth>.webp", views.week_clouds, name="clouds"),
    path("year/", views.year, name="year"),
    path("series/", views.series_list, name="series_list"),
    path("priorities/", views.priorities_page, name="priorities"),
    path("labels/new/", views.label_new, name="label_new"),
    path("labels/<int:pk>/edit/", views.label_edit, name="label_edit"),
    path("labels/<int:pk>/delete/", views.label_delete, name="label_delete"),
    path("labels/<int:pk>/times/new/", views.label_time_new, name="label_time_new"),
    path("labels/times/<int:pk>/edit/", views.label_time_edit, name="label_time_edit"),
    path("labels/times/<int:pk>/delete/", views.label_time_delete, name="label_time_delete"),
    path("labels/times/<int:pk>/skip/", views.label_time_skip, name="label_time_skip"),
    path("labels/skips/<int:pk>/restore/", views.label_skip_restore, name="label_skip_restore"),
    path("labels/retimes/<int:pk>/remove/", views.label_retime_remove, name="label_retime_remove"),
    path("settings/", views.settings_page, name="settings"),
    path("google/sync/", views.google_sync_now, name="google_sync"),
    path("google/hours/", views.work_hours, name="work_hours"),
    path("series/new/", views.series_new, name="series_new"),
    path("series/<int:pk>/", views.series_detail, name="series_detail"),
    path("series/<int:pk>/edit/", views.series_edit, name="series_edit"),
    path("series/<int:pk>/delete/", views.series_delete, name="series_delete"),
    path("series/<int:pk>/steps/add/", views.step_add, name="step_add"),
    path("series/<int:pk>/skip/", views.occurrence_skip, name="occurrence_skip"),
    path("times/<int:pk>/skip/", views.event_time_skip, name="event_time_skip"),
    path("times/skips/<int:pk>/restore/", views.event_time_restore, name="event_time_restore"),
    path("skips/<int:pk>/restore/", views.occurrence_restore, name="occurrence_restore"),
    path("steps/<int:pk>/edit/", views.step_edit, name="step_edit"),
    path("steps/<int:pk>/about/", views.step_about, name="step_about"),
    path("steps/<int:pk>/delete/", views.step_delete, name="step_delete"),
    path("steps/<int:pk>/done/", views.step_done, name="step_done"),
    path("parts/<int:pk>/done/", views.part_done, name="part_done"),
    path("parts/<int:pk>/partly-done/", views.part_partly_done, name="part_partly_done"),
    path("place/", views.place, name="place"),
    path("days/off/", views.day_off, name="day_off"),
    path("days/budget/", views.day_budget, name="day_budget"),
    path("undo/", views.undo, name="undo"),
    path("parts/<int:pk>/fix/", views.part_fix, name="part_fix"),
    path("parts/<int:pk>/preview/", views.part_preview, name="part_preview"),
    path("parts/<int:pk>/unpin/", views.part_unpin, name="part_unpin"),
    path("steps/<int:pk>/move/", views.step_move, name="step_move"),
    path("steps/<int:pk>/reorder/", views.step_reorder, name="step_reorder"),
]
