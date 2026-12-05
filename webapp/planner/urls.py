from django.urls import path

from . import views

app_name = "planner"

urlpatterns = [
    path("", views.series_list, name="series_list"),
    path("week/", views.week, name="week"),
    path("priorities/", views.priorities_page, name="priorities"),
    path("settings/", views.settings_page, name="settings"),
    path("series/new/", views.series_new, name="series_new"),
    path("series/<int:pk>/", views.series_detail, name="series_detail"),
    path("series/<int:pk>/edit/", views.series_edit, name="series_edit"),
    path("series/<int:pk>/delete/", views.series_delete, name="series_delete"),
    path("series/<int:pk>/steps/add/", views.step_add, name="step_add"),
    path("series/<int:pk>/skip/", views.occurrence_skip, name="occurrence_skip"),
    path("series/<int:pk>/move-occurrence/", views.occurrence_move, name="occurrence_move"),
    path("retimes/<int:pk>/remove/", views.retime_remove, name="retime_remove"),
    path("skips/<int:pk>/restore/", views.occurrence_restore, name="occurrence_restore"),
    path("steps/<int:pk>/edit/", views.step_edit, name="step_edit"),
    path("steps/<int:pk>/delete/", views.step_delete, name="step_delete"),
    path("steps/<int:pk>/done/", views.step_done, name="step_done"),
    path("parts/<int:pk>/done/", views.part_done, name="part_done"),
    path("parts/<int:pk>/time/", views.part_time, name="part_time"),
    path("parts/<int:pk>/start/", views.part_start, name="part_start"),
    path("postpone/", views.postpone, name="postpone"),
    path("resize/", views.resize, name="resize"),
    path("reschedule/", views.reschedule, name="reschedule"),
    path("undo/", views.undo, name="undo"),
    path("parts/<int:pk>/commit/", views.part_commit, name="part_commit"),
    path("steps/<int:pk>/move/", views.step_move, name="step_move"),
    path("steps/<int:pk>/reorder/", views.step_reorder, name="step_reorder"),
]
