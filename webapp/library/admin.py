"""API tokens, the library's only part of the admin: books and lists are edited on their own pages."""

from django import forms
from django.contrib import admin, messages
from django.contrib.auth.models import User
from django.db.models import Q, QuerySet
from django.http import HttpRequest, HttpResponse
from django.utils import timezone
from django_lexorank import admin as _registered_first  # noqa: F401  # what is unregistered here
from django_lexorank.models import ScheduledRebalancing

from webapp.admin_panel.site import PanelAdmin, Summary

from .models import ApiToken

admin.site.unregister(ScheduledRebalancing)  # (how lists keep their order)


class ApiTokenForm(forms.ModelForm):
    user = forms.ModelChoiceField(
        User.objects.filter(is_active=True).order_by("username"),
        label="Person",
        empty_label=None,
        help_text="The token reads what this person may open, as them.",
    )
    expires_in_days = forms.IntegerField(
        min_value=1, max_value=3650, required=False, label="Days it works", help_text="Empty: until you revoke it."
    )

    class Meta:
        model = ApiToken
        fields = ["user"]


@admin.register(ApiToken)
class ApiTokenAdmin(PanelAdmin):
    """Made and revoked, never changed. Only a hash is stored, so the key shows once, when it is made."""

    tab = "API tokens"
    noun = "token"
    intro = "Keys for scripts: they read the GraphQL API and the MCP server as their person, and never write."

    form = ApiTokenForm
    fields = ["user", "expires_in_days"]
    list_display = ["user", "state", "created_at", "expires_at"]
    list_display_links = None
    list_select_related = ["user"]
    ordering = ["-created_at"]
    actions = ["revoke"]

    def summary(self) -> Summary:
        now = timezone.now()
        working = ApiToken.objects.filter(Q(expires_at=None) | Q(expires_at__gt=now), user__is_active=True).count()
        rest = ApiToken.objects.count() - working
        return Summary(f"{working} working" + (f", {rest} no longer working" if rest else ""))

    def has_change_permission(self, request: HttpRequest, obj: ApiToken | None = None) -> bool:
        return False

    def has_view_permission(self, request: HttpRequest, obj: ApiToken | None = None) -> bool:
        return obj is None and super().has_view_permission(request, obj)  # (the list says it all)

    def get_changeform_initial_data(self, request: HttpRequest) -> dict[str, str | list[str]]:
        return {"user": str(request.user.pk)}

    def save_model(self, request: HttpRequest, obj: ApiToken, form: forms.ModelForm, change: bool) -> None:
        obj.set_new_key(form.cleaned_data["expires_in_days"])
        super().save_model(request, obj, form, change)

    def response_add(self, request: HttpRequest, obj: ApiToken, post_url_continue: str | None = None) -> HttpResponse:
        usage = "Send it as a header: Authorization: Token <key>"
        return self.show_once(request, f"A token for {obj.user.username}", {"Key": obj.raw_key}, usage)

    @admin.action(description="Revoke", permissions=["delete"])
    def revoke(self, request: HttpRequest, queryset: QuerySet[ApiToken]) -> None:
        self.log_deletions(request, queryset)
        count = queryset.count()
        queryset.delete()
        messages.success(request, f"Revoked {count} token{'' if count == 1 else 's'}.")

    @admin.display(description="state")
    def state(self, token: ApiToken) -> str:
        if not token.user.is_active:
            return "off: the person can't log in"
        return "expired" if token.is_expired else "works"
