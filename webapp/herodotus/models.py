from django.db import models
from django.core.exceptions import ValidationError


class Event(models.Model):
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    start_timestamp = models.DateTimeField()
    end_timestamp = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        ordering = ['start_timestamp']
        
    def clean(self):
        if self.start_timestamp and self.end_timestamp:
            if self.start_timestamp > self.end_timestamp:
                raise ValidationError("Start timestamp must be before end timestamp")
                
    def __str__(self):
        return f"{self.title} ({self.start_timestamp.date()})"
