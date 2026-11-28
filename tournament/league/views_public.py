from django.db.models import Count, Prefetch, Q
from django.shortcuts import render

from .models import League, LeagueMatch, LeaguePlayer, LeagueTeam, Season
from . import services
from .services import WEEKDAYS, league_tz, standings

TIERS = ("S", "A", "B")
ZONES = {
    "A": "Лига A: 1–2 места — кандидаты в лигу S, последнее место — стыковой матч с лигой B.",
    "B": "Лига B: 1 место — стыковой матч за место в лиге A.",
}


def points_text(n):
    n = abs(int(n))
    word = "очков" if 11 <= n % 100 <= 14 else {1: "очко", 2: "очка", 3: "очка", 4: "очка"}.get(n % 10, "очков")
    return f"{n} {word}"


def active_season():
    return Season.objects.filter(is_active=True).first()


def _default_tier(user):
    if user.is_authenticated:
        team = LeagueTeam.objects.filter(captain=user, league__season__is_active=True).select_related("league").first()
        if team is None:
            player = LeaguePlayer.objects.filter(user=user, team__league__season__is_active=True).select_related("team__league").first()
            team = player.team if player else None
        if team:
            return team.league.tier
    return "A"


def _when(match, tz):
    if not match.scheduled_at:
        return ""
    local = match.scheduled_at.astimezone(tz)
    return f"{WEEKDAYS[local.weekday()]} {local:%d.%m · %H:%M}"


def _zone(tier, index, total):
    if tier == "A":
        if index < 2:
            return "up"
        if index == total - 1 and total > 3:
            return "playoff"
    if tier == "B" and index == 0:
        return "playoff"
    return ""


def _tours(league, teams, tz):
    matches = list(league.matches.select_related("home", "away"))
    by_tour = {}
    for m in matches:
        by_tour.setdefault(m.tour, []).append(m)
    current = None
    for tour in sorted(by_tour):
        if not all(m.is_finished for m in by_tour[tour]):
            current = tour
            break
    tours = []
    for tour in sorted(by_tour):
        group = by_tour[tour]
        state = "done" if all(m.is_finished for m in group) else ("now" if tour == current else "next")
        for m in group:
            m.when = _when(m, tz)
        playing = {t for m in group for t in (m.home_id, m.away_id)}
        tours.append({"number": tour, "state": state, "matches": group,
                      "rest": [t for t in teams if t.pk not in playing]})
    return matches, tours


def _season_for(request):
    """?season=<id> opens an archived season; otherwise the active one, or the last closed one."""
    wanted = request.GET.get("season", "")
    if wanted.isdigit() and len(wanted) <= 9:
        found = Season.objects.filter(pk=int(wanted)).first()
        if found:
            return found
    return active_season() or Season.objects.filter(closed_at__isnull=False).order_by("-closed_at").first()


def league_home(request):
    season = _season_for(request)
    tier = request.GET.get("tier", "").upper()
    if tier not in TIERS:
        tier = _default_tier(request.user)
    ctx = {"season": season, "tier": tier, "tiers": TIERS, "league": None, "rows": [], "tours": [],
           "archive": list(Season.objects.filter(closed_at__isnull=False).order_by("-closed_at")),
           "season_q": f"&season={season.pk}" if season and not season.is_active else ""}
    if season:
        league = League.objects.filter(season=season, tier=tier).first()
        ctx["league"] = league
        counts = dict(League.objects.filter(season=season).annotate(n=Count("teams", filter=Q(teams__withdrawn_at__isnull=True)))
                      .values_list("tier", "n"))
        ctx["tabs"] = [(t, counts.get(t, 0)) for t in TIERS]
        # a team that left the season is archived: gone from the table, its played matches stay in the tours
        rows = [r for r in standings(league) if not r.team.withdrawn_at] if league else []
        if rows:
            total = len(rows)
            for i, row in enumerate(rows):
                row.rank = i + 1
                row.zone = _zone(tier, i, total)
            matches, tours = _tours(league, [r.team for r in rows], league_tz())
            finished = [m for m in matches if m.is_finished]
            leader_left = None
            if rows:
                leader_left = sum(1 for m in matches if not m.is_finished and rows[0].team.pk in (m.home_id, m.away_id))
            ctx.update(
                rows=rows, tours=tours, zones_text=ZONES.get(tier, ""),
                leader=rows[0], second=rows[1] if total > 1 else None, leader_left=leader_left,
                gap=points_text(rows[0].points - rows[1].points) if total > 1 else None,
                stats={"matches": len(matches), "finished": len(finished),
                       "maps": sum((m.score_home or 0) + (m.score_away or 0) for m in finished if m.status != "double_forfeit"),
                       "teams": total},
            )
    return render(request, "league/home.html", ctx)


def league_teams(request):
    season = active_season()
    groups = []
    if season:
        players = Prefetch("players", queryset=LeaguePlayer.objects.order_by("order", "pk"))
        for league in League.objects.filter(season=season).order_by("tier"):
            teams = sorted(league.teams.filter(withdrawn_at__isnull=True).prefetch_related(players).order_by("name"),
                           key=lambda t: services.team_order(t.name))
            groups.append({"league": league, "teams": teams})
    return render(request, "league/teams.html", {"season": season, "groups": groups})
