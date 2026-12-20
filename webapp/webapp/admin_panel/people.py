"""People: accounts, and what each may open. A role is a group made by a migration (`library/access.py`,
`training/access.py`), so roles are given here, not edited."""

from typing import Any

from django import forms
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from django.contrib.auth.forms import UserChangeForm, UserCreationForm
from django.contrib.auth.models import Group, Permission, User
from django.db.models import ManyToManyField, Prefetch, QuerySet
from django.forms import ModelForm, ModelMultipleChoiceField
from django.http import HttpRequest
from django.utils.html import format_html
from django.utils.safestring import SafeString

from webapp.access import APP_PERMISSIONS

from .site import PanelAdmin, Summary

ROLES_HELP = "What they may open and do. Someone without a role can log in but opens nothing."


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
        if self.instance.pk == self.acting_pk:
            if not cleaned.get("is_active"):
                self.add_error("is_active", "This is you: another owner has to do this.")
            if not cleaned.get("is_superuser"):
                self.add_error("is_superuser", "This is you: another owner has to do this.")
        return cleaned


admin.site.unregister([User, Group])


@admin.register(User)
class PersonAdmin(PanelAdmin, UserAdmin):
    tab = "people"
    noun = "person"
    intro = "Who can log in, and what each of them may open."

    form = PersonForm
    add_form = UserCreationForm
    add_form_template = "admin/change_form.html"
    list_display = ["username", "roles", "owner", "can_log_in", "last_login"]
    list_filter = []
    search_fields = []
    filter_horizontal = ["user_permissions"]
    readonly_fields = ["last_login", "date_joined"]
    fieldsets = (
        (None, {"fields": ("username", "email", "password")}),
        ("Access", {"fields": ("is_active", "is_superuser", "groups")}),
        (
            "Single permissions",
            {
                "classes": ("collapse",),
                "description": "On top of the roles. Opening the planner is only here: it holds one person's calendar.",
                "fields": ("user_permissions",),
            },
        ),
        ("Activity", {"fields": ("last_login", "date_joined")}),
    )
    add_fieldsets = ((None, {"fields": ("username", "email", "password1", "password2", "groups")}),)

    def summary(self) -> Summary:
        people = User.objects.filter(is_active=True)
        owners = people.filter(is_superuser=True).count()
        off = User.objects.filter(is_active=False).count()
        return Summary(f"{people.count()} can log in, {owners} as owner" + (f"; {off} switched off" if off else ""))

    def get_queryset(self, request: HttpRequest) -> QuerySet[User]:
        return super().get_queryset(request).prefetch_related(Prefetch("groups", Group.objects.order_by("name")))

    def get_form(self, request: HttpRequest, obj: User | None = None, change: bool = False, **kwargs: Any) -> Any:
        form: Any = super().get_form(request, obj, change=change, **kwargs)  # a new class each time
        if obj is not None:
            form.acting_pk = request.user.pk
        return form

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
        return (obj is None or obj.pk != request.user.pk) and super().has_delete_permission(request, obj)

    @admin.display(description="roles")
    def roles(self, user: User) -> str:
        return ", ".join(group.name for group in user.groups.all()) or "–"

    @admin.display(description="owner", ordering="is_superuser")
    def owner(self, user: User) -> str:
        return "owner" if user.is_superuser else "–"

    @admin.display(description="can log in", boolean=True, ordering="is_active")
    def can_log_in(self, user: User) -> bool:
        return user.is_active
