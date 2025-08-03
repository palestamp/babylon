from django.contrib import admin
from .models import Event


@admin.register(Event)
class EventAdmin(admin.ModelAdmin):
    list_display = ["title", "start_timestamp", "end_timestamp", "created_at"]
    list_filter = ["start_timestamp", "created_at"]
    search_fields = ["title", "description"]
    ordering = ["start_timestamp"]
    date_hierarchy = "start_timestamp"
