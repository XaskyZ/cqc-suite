# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
"""Design mockups for the owners to compare on any device. Staff only; static demo pages, no site data."""
from pathlib import Path

from django.conf import settings
from django.http import Http404, HttpResponse
from django.urls import path

from .common import console_view, render_tab

MOCKUPS = [
    ("hud", "1. Трансляция (HUD)", "Скошенные панели, бегущая строка, пиксельный логотип из кубиков. Самый громкий вариант."),
    ("energy", "2. Энергия", "Медленные лаймовые потоки на тёмном фоне, тихий интерфейс, светящиеся нити между разделами."),
    ("aurora", "3. Ночная степь", "Звёздное небо с северным сиянием и контурами холмов, строгий интерфейс с засечками."),
    ("voxel", "4. Воксельная арена", "Трёхмерный мир из кубов, камера летит по нему при прокрутке."),
]
# Mockups are single files with inline CSS/JS and Google Fonts, so they get their own CSP (see SecurityHeadersMiddleware).
MOCKUP_CSP = ("default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline' https://fonts.googleapis.com; "
              "font-src https://fonts.gstatic.com; img-src 'self' data: blob:; connect-src 'none'; "
              "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")


@console_view
def index(request):
    return render_tab(request, "", "arena/console/design.html", {"mockups": [{"slug": s, "title": t, "about": a} for s, t, a in MOCKUPS]},
                      title="Макеты дизайна")


@console_view
def show(request, slug):
    if slug not in {s for s, _, _ in MOCKUPS}:
        raise Http404
    html = (Path(settings.BASE_DIR) / "templates" / "mockups" / f"{slug}.html").read_text(encoding="utf-8")
    response = HttpResponse(html)
    response.custom_csp = MOCKUP_CSP
    response["Cache-Control"] = "no-store, private"
    response["X-Robots-Tag"] = "noindex, nofollow"
    return response


urlpatterns = [
    path("console/design/", index, name="console_design"),
    path("console/design/<slug:slug>/", show, name="console_design_show"),
]
