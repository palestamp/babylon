"""People: accounts, and what each may open. A role is a group made by a migration (`library/access.py`,
`training/access.py`), so roles are given here, not edited."""

from typing import Any

from django import forms
from django.contrib import admin, messages
from django.contrib.auth.admin import UserAdmin
from django.contrib.auth.forms import AdminPasswordChangeForm, UserChangeForm, UserCreationForm
from django.contrib.auth.hashers import UNUSABLE_PASSWORD_PREFIX
from django.contrib.auth.models import Group, Permission, User
from django.db import transaction
from django.db.models import ManyToManyField, Prefetch, Q, QuerySet
from django.forms import ModelForm, ModelMultipleChoiceField
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseBase
from django.shortcuts import get_object_or_404, redirect
from django.template.loader import render_to_string
from django.template.response import TemplateResponse
from django.urls import URLPattern, path, reverse
from django.utils.html import format_html
from django.utils.safestring import SafeString
from oauth2_provider.models import get_application_model

from webapp.access import APP_PERMISSIONS, opened_by
from webapp.mcp_server.auth import effective_scopes
from webapp.mcp_server.clients import deadline, disconnect, logins, state, unfinished_logins

from .site import PanelAdmin, Summary

ROLES_HELP = "What they may open and do. Without a role or a single permission below, someone opens nothing."
THIS_IS_YOU = "This is you: another owner has to do this."
ACTING_PK = "acting_pk"  # on the account being edited: who is editing it
LAST_OWNER = "No other owner could log in after this: give another one a password first."


def usable_owners() -> QuerySet[User]:
    """The owners who can log in: active, with a password (the only way in)."""
    owners = User.objects.filter(is_superuser=True, is_active=True)
    return owners.exclude(password="").exclude(password__startswith=UNUSABLE_PASSWORD_PREFIX)


def last_usable_owner(user: User) -> bool:
    """Whether taking `user` away would leave nobody to run the place. Ask inside the transaction that does it (SQLite's
    are IMMEDIATE, so two owners can't take each other away at once)."""
    owners = usable_owners()
    return owners.filter(pk=user.pk).exists() and not owners.exclude(pk=user.pk).exists()


class RoleField(ModelMultipleChoiceField):
    """Groups as checkboxes that say what each allows, read from the group itself."""

    widget = forms.CheckboxSelectMultiple

    def label_from_instance(self, obj: Group) -> SafeString:
        allowed = ", ".join(permission.name.removeprefix("Can ") for permission in obj.permissions.all())
        return format_html('{} <span class="role-allows">{}</span>', obj.name, allowed)


class PersonForm(UserChangeForm):
    acting_pk: int | None = None  # who is using the form; set per request by `PersonAdmin.get_form`

    class Meta(UserChangeForm.Meta):
        labels = {"is_active": "Can log in", "is_superuser": "Owner"}
        help_texts = {
            "username": "",
            "is_active": "Off: the account, its API tokens and its connected apps stop working; nothing is deleted.",
            "is_superuser": "Opens every app and this admin, whatever the roles below say.",
        }

    def clean(self) -> dict[str, Any]:
        """You can't lock yourself out, so there is always an owner who can log in."""
        cleaned: dict[str, Any] = super().clean() or {}
        losing = [name for name in ("is_active", "is_superuser") if not cleaned.get(name)]
        if losing and self.instance.pk == self.acting_pk:
            for name in losing:
                self.add_error(name, THIS_IS_YOU)
        elif losing and last_usable_owner(self.instance):
            for name in losing:
                self.add_error(name, LAST_OWNER)
        return cleaned


class PersonPasswordForm(AdminPasswordChangeForm):
    """Django's password page also turns the password off, which must not lock the last owner out."""

    def clean(self) -> dict[str, Any]:
        cleaned: dict[str, Any] = super().clean() or {}
        if cleaned.get("set_usable_password") is False:
            # on the field: Django's page doesn't show errors of the form as a whole
            if self.user.pk == getattr(self.user, ACTING_PK, None):
                self.add_error("usable_password", THIS_IS_YOU)
            elif last_usable_owner(self.user):
                self.add_error("usable_password", LAST_OWNER)
        return cleaned


admin.site.unregister([User, Group])


@admin.register(User)
class PersonAdmin(PanelAdmin, UserAdmin):
    tab = "people"
    noun = "person"
    intro = "Who can log in, and what each of them may open."

    class Media:
        js = ["webapp/js/admin-people.js"]

    form = PersonForm
    add_form = UserCreationForm
    add_form_template = "admin/change_form.html"
    list_display = ["username", "opens", "owner", "can_log_in", "last_login"]
    list_filter = []
    search_fields = []
    filter_horizontal = ["user_permissions"]
    readonly_fields = ["opens", "connections", "last_login", "date_joined"]
    fieldsets = (
        (None, {"fields": ("username", "email", "password")}),
        ("Access", {"fields": ("opens", "is_active", "is_superuser", "groups")}),
        (
            "Single permissions",
            {
                "classes": ("collapse",),
                "description": "On top of the roles.",
                "fields": ("user_permissions",),
            },
        ),
        ("Connected apps", {"fields": ("connections",)}),
        ("Activity", {"fields": ("last_login", "date_joined")}),
    )
    add_fieldsets = ((None, {"fields": ("username", "email", "password1", "password2", "groups")}),)

    def summary(self) -> Summary:
        people = User.objects.filter(is_active=True).exclude(password="")
        people = people.exclude(password__startswith=UNUSABLE_PASSWORD_PREFIX)
        owners = usable_owners().count()
        off = User.objects.filter(is_active=False).count()
        return Summary(f"{people.count()} can log in, {owners} as owner" + (f"; {off} switched off" if off else ""))

    def get_queryset(self, request: HttpRequest) -> QuerySet[User]:
        permissions = Permission.objects.select_related("content_type")
        return (
            super()
            .get_queryset(request)
            .prefetch_related(
                Prefetch("groups", Group.objects.order_by("name")),
                Prefetch("groups__permissions", permissions),
                Prefetch("user_permissions", permissions),
            )
        )

    def get_form(self, request: HttpRequest, obj: User | None = None, change: bool = False, **kwargs: Any) -> Any:
        form: Any = super().get_form(request, obj, change=change, **kwargs)  # a new class each time
        if obj is not None:
            form.acting_pk = request.user.pk
            # a grant from outside the apps stays in the picker, or saving would drop it
            form.base_fields["user_permissions"].queryset = Permission.objects.filter(
                Q(content_type__app_label__in=APP_PERMISSIONS) | Q(user=obj)
            ).distinct()
        return form

    def user_change_password(self, request: HttpRequest, id: str, form_url: str = "") -> HttpResponse:
        with transaction.atomic():  # Django's view has none, and the form's check must hold until the save
            return super().user_change_password(request, id, form_url)

    change_password_form = PersonPasswordForm

    def get_urls(self) -> list[URLPattern]:
        view = self.admin_site.admin_view(self.disconnect_view)
        ours = path("<int:user_id>/disconnect/<int:client_id>/", view, name="auth_user_disconnect")
        return [ours, *super().get_urls()]

    def disconnect_view(self, request: HttpRequest, user_id: int, client_id: int) -> HttpResponseBase:
        """Ends one person's logins through one app, once confirmed."""
        person = self.get_object(request, str(user_id))
        if person is None:
            raise Http404
        client = get_object_or_404(get_application_model(), pk=client_id)
        page = reverse("admin:auth_user_change", args=[person.pk])
        if request.method == "POST":
            disconnect(client, person)
            self.log_change(request, person, f"Disconnected from {client.name}.")
            self.log_change(request, client, f"Disconnected {person.get_username()}.")
            messages.success(request, f"Disconnected {person.get_username()} from {client.name}.")
            return redirect(page)
        context = {
            **self.admin_site.each_context(request),
            "title": f"Disconnect {person.get_username()} from {client.name}?",
            "person": person,
            "client": client,
            "back": page,
        }
        return TemplateResponse(request, "admin/disconnect.html", context)

    def get_object(self, request: HttpRequest, object_id: str, from_field: str | None = None) -> User | None:
        user: User | None = super().get_object(request, object_id, from_field)
        if user is not None:
            setattr(user, ACTING_PK, request.user.pk)  # the password form is given the user, not the request
        return user

    def formfield_for_manytomany(
        self, db_field: ManyToManyField[Any, Any], request: HttpRequest, **kwargs: Any
    ) -> ModelMultipleChoiceField | None:
        if db_field.name == "groups":
            roles = Group.objects.order_by("name").prefetch_related("permissions")
            return RoleField(roles, required=False, label="Roles", help_text=ROLES_HELP)
        if db_field.name == "user_permissions":
            kwargs["queryset"] = Permission.objects.filter(content_type__app_label__in=APP_PERMISSIONS)
        return super().formfield_for_manytomany(db_field, request, **kwargs)

    def save_model(self, request: HttpRequest, obj: User, form: ModelForm[User], change: bool) -> None:
        obj.is_staff = obj.is_superuser  # Django's login to the admin asks for it
        super().save_model(request, obj, form, change)

    def has_delete_permission(self, request: HttpRequest, obj: User | None = None) -> bool:
        if obj is not None and (obj.pk == request.user.pk or last_usable_owner(obj)):
            return False
        return super().has_delete_permission(request, obj)

    @admin.display(description="opens")
    def opens(self, user: User) -> str:
        """The apps the account may open now, and what gives each."""
        if not user.is_active:
            return "nothing (switched off)"
        if user.is_superuser:
            return "everything (owner)"
        return ", ".join(f"{app.capitalize()} ({', '.join(sources)})" for app, sources in opened_by(user)) or "–"

    @admin.display(description="owner", ordering="is_superuser")
    def owner(self, user: User) -> str:
        return "owner" if user.is_superuser else "–"

    @admin.display(description="can log in", boolean=True, ordering="is_active")
    def can_log_in(self, user: User) -> bool:
        return user.is_active and user.has_usable_password()

    @admin.display(description="logins")
    def connections(self, person: User) -> SafeString:
        """Every app with a login of theirs, and what each login reaches."""
        apps: dict[int, dict[str, Any]] = {}

        def of(client: Any) -> dict[str, Any]:
            return apps.setdefault(client.pk, {"client": client, "logins": [], "unfinished": False})

        for login in logins().filter(user=person):
            until, how = deadline(login), state(login)
            granted = login.access_token.scope.split() if login.access_token else []
            reaches = effective_scopes(person, granted) if how == "works" else []
            row = {"login": login, "state": how, "until": until, "granted": sorted(granted), "reaches": sorted(reaches)}
            of(login.application)["logins"].append(row)
        for grant in unfinished_logins().filter(user=person):
            of(grant.application)["unfinished"] = True
        found = sorted(apps.values(), key=lambda app: app["client"].name.lower())
        return render_to_string("admin/connected_apps.html", {"person": person, "apps": found})
