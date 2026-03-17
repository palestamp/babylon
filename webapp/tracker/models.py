from django.db import models

NONE_ACTIVITY_NAME = "None"


class Activity(models.Model):
    name = models.CharField(max_length=256)

    @classmethod
    def get_none(cls) -> "Activity":
        return cls.objects.get(name=NONE_ACTIVITY_NAME)


class LogRecord(models.Model):
    activity = models.ForeignKey(Activity, on_delete=models.CASCADE, related_name="records")
    start_time = models.DateTimeField(auto_now_add=True)

