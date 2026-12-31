"""The admin site: which sections it has, and what their pages share. `SECTIONS` is the whole menu: a model some package
registers on its own doesn't show up in it (and `tests/test_admin_panel.py` fails until it is listed or unregistered)."""

from dataclasses import dataclass
from typing import Any

from django.apps import apps
from django.conf import settings
from django.contrib import admin
from django.http import HttpRequest, HttpResponse
from django.template.response import TemplateResponse
from django.urls import reverse
from django.utils.functional import Promise

from webapp.release import current_release

# the models with a section, in the order of the tabs; each one's admin is a `PanelAdmin`
SECTIONS = (
    settings.AUTH_USER_MODEL,
    "library.ApiToken",
    "oauth2_provider.Application",
    "tasks.ScheduledTask",
    "django_tasks_database.DBTaskResult",
    "training.MealEstimate",
)


@dataclass(frozen=True)
class Summary:
    """A section in one line, for the overview; `problem` is what needs a look."""

    text: str
    problem: str = ""
    problem_url: str = ""  # where to look at the problem, if that isn't just the section


class PanelAdmin(admin.ModelAdmin):
    """What every section's pages have: a tab, one thing's name for the buttons, and a line of explanation."""

    tab = ""
    noun = ""
    intro: str | Promise = ""
    view_on_site = False
    delete_confirmation_max_display = 0  # how many of each kind go, not a list of every one

    def summary(self) -> Summary:
        raise NotImplementedError

    def changelist_view(self, request: HttpRequest, extra_context: dict[str, Any] | None = None) -> HttpResponse:
        context = {"title": self.tab[:1].upper() + self.tab[1:], "intro": self.intro, "noun": self.noun}
        return super().changelist_view(request, {**context, **(extra_context or {})})

    def add_view(
        self, request: HttpRequest, form_url: str = "", extra_context: dict[str, Any] | None = None
    ) -> HttpResponse:
        return super().add_view(request, form_url, {"title": f"Add {self.noun}", **(extra_context or {})})

    def change_view(
        self, request: HttpRequest, object_id: str, form_url: str = "", extra_context: dict[str, Any] | None = None
    ) -> HttpResponse:
        context = {"title": self.noun.capitalize(), **(extra_context or {})}
        return super().change_view(request, object_id, form_url, context)

    def show_once(
        self, request: HttpRequest, title: str, values: dict[str, str], usage: str, about: dict[str, str] | None = None
    ) -> HttpResponse:
        """The page after making a secret, the only place that ever shows it: it is rendered as the answer to the POST,
        so that it is never stored, not even in a message or the session. `about` is what isn't secret."""
        done = reverse(f"admin:{self.opts.app_label}_{self.opts.model_name}_changelist")
        context = {
            **self.admin_site.each_context(request),
            "title": title,
            "values": values,
            "about": about or {},
            "usage": usage,
            "done": done,
        }
        return TemplateResponse(request, "admin/secret_once.html", context)


class PanelSite(admin.AdminSite):
    site_title = "Babylon admin"
    site_header = "Babylon admin"
    index_title = "Overview"
    enable_nav_sidebar = False

    def __init__(self, name: str = "admin") -> None:
        super().__init__(name)
        self.disable_action("delete_selected")  # accounts and clients are removed one at a time, each on its page

    def has_permission(self, request: HttpRequest) -> bool:
        """Owners only: whoever can change accounts can give themselves everything anyway."""
        return request.user.is_active and request.user.is_superuser

    def sections(self) -> list[tuple[PanelAdmin, str]]:
        """Each section's admin and the URL of its list."""
        found = []
        for label in SECTIONS:
            model = apps.get_model(label)
            section = self.get_model_admin(model)
            assert isinstance(section, PanelAdmin)
            found.append((section, reverse(f"admin:{model._meta.app_label}_{model._meta.model_name}_changelist")))
        return found

    def each_context(self, request: HttpRequest) -> dict[str, Any]:
        index = reverse("admin:index")
        tabs = [{"title": "overview", "url": index, "active": request.path == index}]
        tabs += [
            {"title": section.tab, "url": url, "active": request.path.startswith(url)}
            for section, url in self.sections()
        ]
        section = next((tab["title"] for tab in tabs if tab["active"]), "")
        return {**super().each_context(request), "tabs": tabs, "section": section}

    def index(self, request: HttpRequest, extra_context: dict[str, Any] | None = None) -> TemplateResponse:
        cards = [{"title": section.tab, "url": url, "summary": section.summary()} for section, url in self.sections()]
        return super().index(request, {"cards": cards, "release": current_release(), **(extra_context or {})})

    def app_index(
        self, request: HttpRequest, app_label: str, extra_context: dict[str, Any] | None = None
    ) -> TemplateResponse:
        """Django's page per app says nothing the overview doesn't."""
        return self.index(request, extra_context)
