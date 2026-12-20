from importlib import import_module

from django.contrib.admin.apps import AdminConfig


class PanelConfig(AdminConfig):
    """Django's admin with our site; replaces `django.contrib.admin` in `INSTALLED_APPS`."""

    default = False  # (named in full there)
    default_site = "webapp.admin_panel.site.PanelSite"

    def ready(self) -> None:
        super().ready()
        # after autodiscovery: these take the place of what Django and the OAuth package registered
        for module in ("people", "clients"):
            import_module(f"webapp.admin_panel.{module}")
