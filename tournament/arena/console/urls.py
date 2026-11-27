# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
from importlib import import_module

from django.shortcuts import redirect
from django.urls import include, path

from .common import console_view
from .tabs import SLUGS


@console_view(judge=True)
def root(request):
    return redirect("console_overview" if request.user.is_staff else "console_league")


urlpatterns = [path("console/", root, name="console")]
from . import design
urlpatterns += design.urlpatterns
from .. import feedback as _feedback
urlpatterns += _feedback.console_urls()
urlpatterns += [path(f"console/{slug}/", include(import_module(f"arena.console.tab_{slug}"))) for slug in SLUGS]
