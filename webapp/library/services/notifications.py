import typing

from django.db.models import Window, F
from django.db.models.functions import Lead
from ..models import NotificationMessage


class NotificationWriter:
    def __init__(self, stream_id):
        self.stream_id = stream_id
    
    def write(self, message) -> None:
        message = NotificationMessage(
            stream_id=self.stream_id,
            text=message,
        )
        message.save()
    
    def clean(self):
        NotificationMessage.objects.filter(stream_id=self.stream_id).delete()
    
    def __enter__(self):
        return self
    
    def __exit__(self, exc_type, exc_value, traceback):
        self.clean()


class NotificationReader:
    def __init__(self, stream_id):
        self.stream_id = stream_id
    
    def read(self) -> typing.List[NotificationMessage]:
        return list(NotificationMessage.objects.filter(stream_id=self.stream_id)
                    .order_by('created_at')
                    .annotate(duration=Window(expression=Lead('created_at'))-F('created_at'))
                    .all())

