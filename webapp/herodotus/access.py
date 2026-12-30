"""Who may use Herodotus: `herodotus.open_herodotus` opens it (`webapp/access.py`). The events, canvases and saved
searches are shared, so whoever opens it can also change them; superusers can, and others are granted the "Herodotus
user" group (migration `0002_roles`) in the admin.

Django REST Framework's views opt out of `LoginRequiredMiddleware`, and so of `AppAccessMiddleware`: the API checks
access itself, with `CanOpenHerodotus` as the default permission of every API view (`REST_FRAMEWORK` in the settings)."""

from typing import TYPE_CHECKING

from rest_framework.permissions import BasePermission

from webapp.access import can_open

if TYPE_CHECKING:  # these modules load the default permission themselves
    from rest_framework.request import Request
    from rest_framework.views import APIView


USER_GROUP = "Herodotus user"


class CanOpenHerodotus(BasePermission):
    def has_permission(self, request: Request, view: APIView) -> bool:
        return request.user.is_authenticated and can_open(request.user, "herodotus")
