from django.urls import include, path
from rest_framework.routers import DefaultRouter

from . import views

app_name = "herodotus"

# Create router for ViewSets
router = DefaultRouter()
router.register(r"events", views.EventViewSet)
router.register(r"canvases", views.CanvasViewSet)
router.register(r"saved-searches", views.SavedSearchViewSet)

urlpatterns = [
    # Main timeline view
    path("", views.timeline_view, name="timeline"),
    # API endpoints
    path("api/", include(router.urls)),
]
