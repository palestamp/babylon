from django.urls import path

from . import views
from .views import history, meals, measurements, stats

app_name = "training"

urlpatterns = [
    path("meals/", meals.meals, name="meals"),
    path("meals/capture/", meals.capture, name="meal_capture"),
    path("meals/<uuid:event>/photo/", meals.photo, name="meal_photo"),
    path("meals/<uuid:event>/correct/", meals.correct, name="meal_correct"),
    # weight, measurements and photos of oneself
    path("measurements/", measurements.measurements, name="measurements"),
    path("measurements/new/", measurements.measurements_new, name="measurements_new"),
    path("measurements/new/day/", measurements.measurements_day, name="measurements_day"),
    path("measurements/<int:pk>/edit/", measurements.measurements_edit, name="measurements_edit"),
    path("measurements/<int:pk>/delete/", measurements.measurements_delete, name="measurements_delete"),
    path("body-photos/<int:pk>/", measurements.body_photo, name="body_photo"),
    path("stats/", stats.stats, name="stats"),
    path("", views.home, name="home"),
    # a session: start, log, deviate, finish
    path("sessions/", history.sessions, name="sessions"),
    path("exercises/<int:pk>/history/", history.exercise_history, name="exercise_history"),
    path("sessions/start/", views.session_start, name="session_start"),
    path("sessions/<int:pk>/", views.session, name="session"),
    path("sessions/<int:pk>/finish/", views.session_finish, name="session_finish"),
    path("sessions/<int:pk>/delete/", views.session_delete, name="session_delete"),
    path("sessions/<int:pk>/end/", views.session_end, name="session_end"),
    path("sessions/<int:pk>/exercises/add/", views.session_exercise_add, name="session_exercise_add"),
    path("session-exercises/<int:pk>/skip/", views.session_exercise_skip, name="session_exercise_skip"),
    path("session-exercises/<int:pk>/swap/", views.session_exercise_swap, name="session_exercise_swap"),
    path("session-exercises/<int:pk>/sets/add/", views.set_add, name="set_add"),
    path("rest/", views.rest, name="rest"),
    path("sets/<int:pk>/log/", views.set_log, name="set_log"),
    path("sets/<int:pk>/unlog/", views.set_unlog, name="set_unlog"),
    path("sets/<int:pk>/remove/", views.set_remove, name="set_remove"),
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
    path("workouts/<int:pk>/muscles/", views.workout_muscles, name="workout_muscles"),
    path("workouts/<int:pk>/exercises/add/", views.planned_add, name="planned_add"),
    path("planned/<int:pk>/sets/", views.planned_save, name="planned_save"),
    path("planned/<int:pk>/reorder/", views.planned_reorder, name="planned_reorder"),
    path("planned/<int:pk>/delete/", views.planned_delete, name="planned_delete"),
    # load and recovery per muscle
    path("muscles/", views.muscles, name="muscles"),
    path("body/", views.body, name="body"),
    # the catalogue
    path("exercises/", views.exercises, name="exercises"),
    path("exercises/new/", views.exercise_new, name="exercise_new"),
    path("exercises/<int:pk>/edit/", views.exercise_edit, name="exercise_edit"),
    path("exercises/<int:pk>/muscles/", views.exercise_muscles, name="exercise_muscles"),
    path("exercises/muscles/fill/", views.exercise_muscles_fill, name="exercise_muscles_fill"),
    path("exercises/<int:pk>/archive/", views.exercise_archive, name="exercise_archive"),
    path("exercises/<int:pk>/delete/", views.exercise_delete, name="exercise_delete"),
]
