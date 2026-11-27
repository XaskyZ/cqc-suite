# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
"""Console tab 'players': participant search, filters, duplicate detection, CSV export."""
import csv
from collections import defaultdict

from django.core.paginator import Paginator
from django.db.models import Q
from django.http import HttpResponse
from django.urls import path

from ..models import Participant
from .common import console_view, get_tournament, render_tab
from .tab_teams import csv_cell

PER_PAGE = 25


def players_queryset(tournament):
    return Participant.objects.filter(tournament=tournament).select_related(
        "team", "payment", "account", "account__telegram_identity")


def filtered(request, tournament):
    qs = players_queryset(tournament)
    g = request.GET
    q = g.get("q", "").strip()
    if q:
        qs = qs.filter(Q(nickname__icontains=q) | Q(game_id__icontains=q) | Q(server_id__icontains=q) | Q(team__name__icontains=q))
    if g.get("active") in ("yes", "no"):
        qs = qs.filter(active=g["active"] == "yes")
    if g.get("reserve") in ("yes", "no"):
        qs = qs.filter(is_reserve=g["reserve"] == "yes")
    if g.get("payment") in ("awaiting", "review", "confirmed", "rejected"):
        qs = qs.filter(payment__status=g["payment"], payment__required=True)
    elif g.get("payment") == "none":
        qs = qs.filter(Q(payment__isnull=True) | Q(payment__required=False))
    if g.get("confirmed") in ("yes", "no"):
        qs = qs.filter(registration_confirmed=g["confirmed"] == "yes")
    return qs.order_by("team__name", "is_reserve", "pk")


def find_duplicates(tournament):
    """Groups of suspicious records: same game_id, same Telegram in several teams, same nickname."""
    people = list(players_queryset(tournament))
    out = {"game_id": [], "telegram": [], "nickname": []}
    by_game, by_nick, by_tg = defaultdict(list), defaultdict(list), defaultdict(list)
    for p in people:
        by_game[p.game_id.strip()].append(p)
        by_nick[p.nickname.strip().casefold()].append(p)
        tg = getattr(p.account, "telegram_identity", None) if p.account_id else None
        if tg and p.active:
            by_tg[tg.telegram_id].append(p)
    for key, items in by_game.items():
        if key and len(items) > 1 and (len({p.team_id for p in items}) > 1 or any(not p.active for p in items)):
            out["game_id"].append({"key": key, "items": items})
    for key, items in by_nick.items():
        if key and len(items) > 1:
            out["nickname"].append({"key": items[0].nickname, "items": items})
    for items in by_tg.values():
        if len({p.team_id for p in items}) > 1:
            tg = items[0].account.telegram_identity
            out["telegram"].append({"key": ("@" + tg.username) if tg.username else str(tg.telegram_id), "items": items})
    return out


@console_view
def index(request):
    tournament = get_tournament()
    qs = filtered(request, tournament)
    if request.GET.get("export") == "csv":
        return export(qs)
    page = Paginator(qs, PER_PAGE).get_page(request.GET.get("page"))
    params = request.GET.copy()
    params.pop("page", None)
    params.pop("export", None)
    dups = find_duplicates(tournament)
    return render_tab(request, "players", "arena/console/players.html", {
        "page": page, "players": page.object_list, "f": request.GET, "query": params.urlencode(),
        "dups": dups, "dup_total": sum(len(v) for v in dups.values()), "total": qs.count(),
    })


def export(qs):
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="cqc-players.csv"'
    response.write("﻿")
    writer = csv.writer(response, delimiter=";")
    writer.writerow(["Игрок", "Команда", "Game ID", "Server ID", "Запасной", "Активен", "Оплата", "Заявка подтверждена"])
    for p in qs:
        pay = p.payment.get_status_display() if getattr(p, "payment", None) and p.payment.required else "Не требуется"
        writer.writerow([csv_cell(v) for v in (
            p.nickname, p.team.name, p.game_id, p.server_id, "да" if p.is_reserve else "",
            "да" if p.active else "нет", pay, "да" if p.registration_confirmed else "нет")])
    return response


urlpatterns = [path("", index, name="console_players")]
