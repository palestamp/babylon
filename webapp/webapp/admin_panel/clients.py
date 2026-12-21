"""Connected apps: the OAuth clients, and who is logged in through each. The tokens themselves have no pages."""

from datetime import datetime
from typing import Any

from django import forms
from django.contrib import admin, messages
from django.contrib.admin.options import ActionLocation
from django.db.models import Prefetch, QuerySet
from django.http import HttpRequest, HttpResponse
from django.utils import timezone
from django.utils.formats import localize
from oauth2_provider import admin as _registered_first  # noqa: F401  # what is unregistered here
from oauth2_provider.models import (
    get_access_token_model,
    get_application_model,
    get_grant_model,
    get_id_token_model,
    get_refresh_token_model,
)

from webapp.mcp_server.clients import LOGIN_KEPT, SETUP, disconnect, live_logins, new_client, save_with_secret

from .site import PanelAdmin, Summary

Application = get_application_model()


def local(moment: datetime) -> str:
    """As the lists show times; on the page of one object Django would print a datetime raw."""
    return str(localize(timezone.localtime(moment)))


class ClientForm(forms.ModelForm):
    class Meta:
        model = Application
        fields = ["name", "redirect_uris"]
        labels = {"redirect_uris": "Redirect URIs"}
        help_texts = {
            "name": "Shown when somebody is asked to let it in.",
            "redirect_uris": "Where it may send people back to after they log in, one per line. Filled in for claude.ai.",
        }

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        if kwargs.get("instance") is None:
            kwargs["instance"] = new_client()
        super().__init__(*args, **kwargs)
        self.fields["name"].required = True

    def clean_name(self) -> str:
        name: str = self.cleaned_data["name"]
        if Application.objects.filter(name=name).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("There is already an app with this name.")
        return name


admin.site.unregister(
    [Application, get_access_token_model(), get_refresh_token_model(), get_grant_model(), get_id_token_model()]
)


@admin.register(Application)
class ClientAdmin(PanelAdmin):
    tab = "connected apps"
    noun = "app"
    intro = (
        "Programs people let into their account, such as the claude.ai connector. Each sees what its person may open."
    )

    form = ClientForm
    list_display = ["name", "people", "last_active", "until"]
    fields = ["name", "redirect_uris", "client_id", "people", "last_active", "until"]
    readonly_fields = ["client_id", "people", "last_active", "until"]
    actions = ["disconnect"]

    def summary(self) -> Summary:
        connected = live_logins().values("application").distinct().count()
        return Summary(f"{Application.objects.count()} set up, {connected} in use")

    def get_queryset(self, request: HttpRequest) -> QuerySet[Any]:
        logins = Prefetch("refreshtoken_set", live_logins().select_related("user"), to_attr="logins")
        clients: QuerySet[Any] = super().get_queryset(request).prefetch_related(logins).order_by("name")
        return clients

    def get_fields(self, request: HttpRequest, obj: Any = None) -> Any:
        return ["name", "redirect_uris"] if obj is None else self.fields

    def save_model(self, request: HttpRequest, obj: Any, form: Any, change: bool) -> None:
        if change:
            super().save_model(request, obj, form, change)
        else:
            obj.raw_secret = save_with_secret(obj)

    def response_add(self, request: HttpRequest, obj: Any, post_url_continue: str | None = None) -> HttpResponse:
        values = {"Client ID": obj.client_id, "Client secret": obj.raw_secret}
        return self.show_once(request, f"{obj.name} is set up", values, SETUP)

    @admin.action(
        description="Disconnect: end all its logins",
        permissions=["change"],
        location=[ActionLocation.CHANGE_LIST, ActionLocation.CHANGE_FORM],
    )
    def disconnect(self, request: HttpRequest, queryset: QuerySet[Any]) -> None:
        for client in queryset:
            people = disconnect(client)
            self.log_change(request, client, "Disconnected.")
            messages.success(request, f"Disconnected {client.name}: {people} {'person' if people == 1 else 'people'}.")

    @admin.display(description="connected people")
    def people(self, client: Any) -> str:
        return ", ".join(sorted({login.user.get_username() for login in client.logins})) or "nobody"

    @admin.display(description="last active")
    def last_active(self, client: Any) -> str:
        return local(client.logins[0].created) if client.logins else "–"

    @admin.display(description="logged in until")
    def until(self, client: Any) -> str:
        return local(client.logins[0].created + LOGIN_KEPT) if client.logins else "–"
