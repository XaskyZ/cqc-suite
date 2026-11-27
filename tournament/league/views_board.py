# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
"""Roster board page: anyone sees it; organizers, judges and captains change rosters by drag and drop (league/board.py)."""
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import JsonResponse
from django.shortcuts import render
from django.template.loader import render_to_string
from django.views.decorators.http import require_POST

from . import board


def _int(value):
    value = str(value or "")
    return int(value) if value.isdigit() and len(value) <= 9 else None


def board_page(request):
    ctx = board.snapshot(request.user)
    if request.GET.get("partial") == "1":
        return render(request, "league/partials/board_body.html", ctx)
    return render(request, "league/board.html", ctx)


@require_POST
def board_action(request):
    if not request.user.is_authenticated:
        return JsonResponse({"ok": False, "error": "Войдите через Discord, чтобы менять составы."}, status=403)
    action = request.POST.get("action", "")
    try:
        if action == "move":
            team = request.POST.get("team", "")
            board.move(request.user, _int(request.POST.get("player")), _int(team) if team else None, request.POST.get("role", ""))
        elif action == "captain":
            board.set_captain(request.user, _int(request.POST.get("team")), _int(request.POST.get("player")))
        elif action == "add":
            board.add_player(request.user, _int(request.POST.get("team")), request.POST.get("nick", ""), request.POST.get("discord_id", ""))
        elif action == "nick":
            board.set_nick(request.user, request.POST.get("nick", ""))
        else:
            return JsonResponse({"ok": False, "error": "Неизвестное действие."}, status=400)
    except PermissionDenied as exc:
        return JsonResponse({"ok": False, "error": str(exc) or "Нет доступа."}, status=403)
    except ValidationError as exc:
        return JsonResponse({"ok": False, "error": " ".join(exc.messages)}, status=400)
    html = render_to_string("league/partials/board_body.html", board.snapshot(request.user), request=request)
    return JsonResponse({"ok": True, "html": html})
