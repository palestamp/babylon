"""API tokens, the library's only part of the admin: books and lists are edited on their own pages."""

from typing import Any

from django import forms
from django.contrib import admin, messages
from django.contrib.auth.models import User
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.formats import localize
from django.utils.html import format_html
from django.utils.safestring import SafeString
from django.utils.timezone import localtime
from django_lexorank import admin as _registered_first  # noqa: F401  # what is unregistered here
from django_lexorank.models import ScheduledRebalancing

from webapp.admin_panel.site import PanelAdmin, Summary
from webapp.mcp_server.auth import READ_SCOPES, effective_scopes

from .access import api_refusal
from .models import ApiToken

admin.site.unregister(ScheduledRebalancing)  # (how lists keep their order)


def token_opens(user: User) -> str:
    """What a token of `user` reads now, asked of the checks the two endpoints make."""
    apps = sorted(scope.partition(":")[0] for scope in effective_scopes(user, READ_SCOPES))
    opens = ["GraphQL"] if api_refusal(user) is None else []
    if apps:
        opens.append(f"MCP ({', '.join(apps)})")
    return " and ".join(opens) or "nothing"


class PersonField(forms.ModelChoiceField):
    def label_from_instance(self, obj: User) -> str:
        return f"{obj.username}: opens {token_opens(obj)}"


class ApiTokenForm(forms.ModelForm):
    user = PersonField(
        User.objects.filter(is_active=True).order_by("username"),
        label="Person",
        empty_label="Choose a person",
        help_text="The token reads as this person, whatever they may open at the time.",
    )
    expires_in_days = forms.IntegerField(
        min_value=1, max_value=3650, required=False, label="Days it works", help_text="Empty: until you revoke it."
    )

    class Meta:
        model = ApiToken
        fields = ["user", "purpose"]

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.fields["purpose"].required = True

    def clean(self) -> dict[str, Any]:
        """(Django's add view checks and saves in one transaction, so two sent at once can't both pass.)"""
        cleaned: dict[str, Any] = super().clean() or {}
        user, purpose = cleaned.get("user"), cleaned.get("purpose")
        existing = ApiToken.same_purpose(user, purpose) if user and purpose else None
        if existing is not None:
            made = localize(localtime(existing.created_at))
            self.add_error(
                "purpose",
                f"{user} already has a working token for this: #{existing.pk}, made {made}. If you didn't copy its key, "
                "revoke it and make a new one.",
            )
        return cleaned


@admin.register(ApiToken)
class ApiTokenAdmin(PanelAdmin):
    """Made and revoked, never changed. Only a hash is stored, so the key shows once, when it is made."""

    tab = "API tokens"
    noun = "token"
    intro = (
        "Keys for scripts: they read as their person, and never write. What that person may open decides whether the "
        "GraphQL API and the MCP server take them."
    )

    class Media:
        js = ["webapp/js/submit-once.js"]

    form = ApiTokenForm
    fields = ["user", "purpose", "expires_in_days"]
    list_display = ["name", "user", "state", "created_at", "expires_at", "revoke"]
    list_display_links = None
    list_select_related = ["user"]
    ordering = ["-pk"]

    def summary(self) -> Summary:
        working = ApiToken.working().count()
        rest = ApiToken.objects.count() - working
        return Summary(f"{working} working" + (f", {rest} no longer working" if rest else ""))

    def has_change_permission(self, request: HttpRequest, obj: ApiToken | None = None) -> bool:
        return False

    def has_view_permission(self, request: HttpRequest, obj: ApiToken | None = None) -> bool:
        return obj is None and super().has_view_permission(request, obj)  # (the list says it all)

    def save_model(self, request: HttpRequest, obj: ApiToken, form: forms.ModelForm, change: bool) -> None:
        obj.set_new_key(form.cleaned_data["expires_in_days"])
        super().save_model(request, obj, form, change)

    def response_add(self, request: HttpRequest, obj: ApiToken, post_url_continue: str | None = None) -> HttpResponse:
        usage = "Send it as a header: Authorization: Token <key>"
        about = {
            "Person": obj.user.username,
            "Opens now": token_opens(obj.user),
            "Works until": localize(localtime(obj.expires_at)) if obj.expires_at else "you revoke it",
        }
        return self.show_once(request, f"Token {obj.label}", {"Key": obj.raw_key}, usage, about)

    def delete_view(
        self, request: HttpRequest, object_id: str, extra_context: dict[str, Any] | None = None
    ) -> HttpResponse:
        return super().delete_view(request, object_id, {"title": "Revoke this token?", **(extra_context or {})})

    def response_delete(self, request: HttpRequest, obj_display: str, obj_id: int) -> HttpResponse:
        messages.success(request, f"Revoked {obj_display}.")
        return redirect("admin:library_apitoken_changelist")

    @admin.display(description="token", ordering="pk")
    def name(self, token: ApiToken) -> str:
        return token.label

    @admin.display(description="revoke")
    def revoke(self, token: ApiToken) -> SafeString:
        url = reverse("admin:library_apitoken_delete", args=[token.pk])
        return format_html('<a href="{}" aria-label="Revoke {}">Revoke…</a>', url, token.label)

    @admin.display(description="state")
    def state(self, token: ApiToken) -> str:
        if not token.user.is_active:
            return "off: the person can't log in"
        return "expired" if token.is_expired else "works"
