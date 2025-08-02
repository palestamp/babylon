from django.urls import path, include
from rest_framework.routers import DefaultRouter

from . import views

app_name = "herodotus"

# Create router for ViewSet
router = DefaultRouter()
router.register(r'events', views.EventViewSet)

urlpatterns = [
    # Main timeline view
    path('', views.timeline_view, name='timeline'),
    
    # API endpoints
    path('api/', include(router.urls)),
]