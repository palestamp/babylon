"""
URL configuration for webapp project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/5.0/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""

from django.contrib import admin
from django.urls import include, path
from django.views.generic.base import TemplateView
from oauth2_provider import urls as oauth2_urls
from oauth2_provider import views as oauth2_views

from .feedback import feedback
from .mcp_server.views import mcp_endpoint

# Only what the MCP connector needs of django-oauth-toolkit: the metadata documents, authorize
# (behind the normal login), token and revoke. Its application and token management pages stay off.
oauth2_patterns = [
    *oauth2_urls.metadata_urlpatterns,
    path("o/authorize/", oauth2_views.AuthorizationView.as_view(), name="authorize"),
    path("o/token/", oauth2_views.TokenView.as_view(), name="token"),
    path("o/revoke_token/", oauth2_views.RevokeTokenView.as_view(), name="revoke-token"),
]

urlpatterns = [
    path("", include((oauth2_patterns, "oauth2_provider"))),
    path("admin/", admin.site.urls),
    path("library/mcp", mcp_endpoint, name="mcp"),  # under library/ for the connectors already set up
    path("library/", include("library.urls", namespace="library")),
    path("planner/", include("planner.urls", namespace="planner")),
    path("training/", include("training.urls", namespace="training")),
    path("lexicon/", include("lexicon.urls", namespace="lexicon")),
    path("herodotus/", include("herodotus.urls", namespace="herodotus")),
    path("accounts/", include("django.contrib.auth.urls")),
    path("feedback/", feedback, name="feedback"),
    path("", TemplateView.as_view(template_name="index.html"), name="home"),
]
