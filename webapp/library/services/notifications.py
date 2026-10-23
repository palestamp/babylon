import typing
from types import TracebackType

from django.db.models import Window, F
from django.db.models.functions import Lead
from ..models import NotificationMessage


class NotificationWriter:
    def __init__(self, stream_id: str) -> None:
        self.stream_id = stream_id

    def write(self, message: str) -> None:
        notification = NotificationMessage(
            stream_id=self.stream_id,
            text=message,
        )
        notification.save()

    def clean(self) -> None:
        NotificationMessage.objects.filter(stream_id=self.stream_id).delete()

    def __enter__(self) -> typing.Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.clean()


class NotificationReader:
    def __init__(self, stream_id: str) -> None:
        self.stream_id = stream_id

    def read(self) -> typing.List[NotificationMessage]:
        return list(NotificationMessage.objects.filter(stream_id=self.stream_id)
                    .order_by('created_at')
                    .annotate(duration=Window(expression=Lead('created_at'))-F('created_at'))
                    .all())

