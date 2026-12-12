from django.urls import path

from . import views

app_name = "training"

urlpatterns = [
    path("", views.home, name="home"),
    # the plan: programs and their rotation
    path("plan/", views.plan, name="plan"),
    path("programs/new/", views.program_new, name="program_new"),
    path("programs/<int:pk>/rename/", views.program_rename, name="program_rename"),
    path("programs/<int:pk>/activate/", views.program_activate, name="program_activate"),
    path("programs/<int:pk>/delete/", views.program_delete, name="program_delete"),
    path("programs/<int:pk>/workouts/add/", views.workout_add, name="workout_add"),
    # a workout's editor
    path("workouts/<int:pk>/", views.workout, name="workout"),
    path("workouts/<int:pk>/edit/", views.workout_edit, name="workout_edit"),
    path("workouts/<int:pk>/reorder/", views.workout_reorder, name="workout_reorder"),
    path("workouts/<int:pk>/delete/", views.workout_delete, name="workout_delete"),
    path("workouts/<int:pk>/exercises/add/", views.planned_add, name="planned_add"),
    path("planned/<int:pk>/sets/", views.planned_save, name="planned_save"),
    path("planned/<int:pk>/reorder/", views.planned_reorder, name="planned_reorder"),
    path("planned/<int:pk>/delete/", views.planned_delete, name="planned_delete"),
    # the catalogue
    path("exercises/", views.exercises, name="exercises"),
    path("exercises/new/", views.exercise_new, name="exercise_new"),
    path("exercises/<int:pk>/edit/", views.exercise_edit, name="exercise_edit"),
    path("exercises/<int:pk>/archive/", views.exercise_archive, name="exercise_archive"),
    path("exercises/<int:pk>/delete/", views.exercise_delete, name="exercise_delete"),
]
