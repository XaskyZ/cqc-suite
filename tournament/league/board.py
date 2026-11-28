"""Roster board: the teams of the CQC Discord server and the pool of players, edited by drag and drop.

Rules (owner, 23.11.2026): the board is separate from the league seasons; organizers and judges edit every team, a
captain edits only their own team, may hand the captaincy to a teammate and add a player who is not in the pool.
A free agent is a player who declared it on Discord (the bot sends the flag). The bot sends players and their ranks and
takes the rosters from here (league/api.py)."""
import re

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Max, Q
from django.utils import timezone

from arena.roles import can_manage_matches

from . import services
from .models import BoardLog, BoardPlayer, BoardSlot, BoardTeam, DecidingMap, League, LeagueMatch, LeaguePlayer, LeagueTeam, Season

LANES = ("jungle", "roam", "mid", "exp", "gold")
ROLES = LANES + ("sub",)
MAX_SUBS = 5
ID_RE = re.compile(r"^\d{5,24}$")

# Moonton rank table (same as the bot): first rank_level of the range, rank, division; one level per star
RANKS = [
    (1, "Воин", "III"), (5, "Воин", "II"), (8, "Воин", "I"),
    (11, "Элита", "III"), (16, "Элита", "II"), (21, "Элита", "I"),
    (26, "Мастер", "IV"), (31, "Мастер", "III"), (36, "Мастер", "II"), (41, "Мастер", "I"),
    (46, "Грандмастер", "V"), (52, "Грандмастер", "IV"), (58, "Грандмастер", "III"), (64, "Грандмастер", "II"), (70, "Грандмастер", "I"),
    (76, "Эпик", "V"), (82, "Эпик", "IV"), (88, "Эпик", "III"), (94, "Эпик", "II"), (100, "Эпик", "I"),
    (106, "Легенда", "V"), (112, "Легенда", "IV"), (118, "Легенда", "III"), (124, "Легенда", "II"), (130, "Легенда", "I"),
]
MYTHIC_START = 136
MYTHIC = [(100, "Мифический Бессмертный"), (50, "Мифическая Слава"), (25, "Мифическая Честь"), (0, "Мифический")]


def rank_name(level):
    if not level:
        return ""
    if level >= MYTHIC_START:
        stars = level - MYTHIC_START
        return f"{next(name for low, name in MYTHIC if stars >= low)} · {stars}★"
    start, name, division = [r for r in RANKS if level >= r[0]][-1]
    return f"{name} {division} · {level - start}★"


def discord_id_of(user):
    identity = getattr(user, "discord_identity", None) if user and user.is_authenticated else None
    return str(identity.discord_id) if identity else None


def can_edit_all(user):
    return can_manage_matches(user)


def editable_team_ids(user):
    """Teams the user may change: all for organizers and judges, otherwise the teams they captain."""
    if can_edit_all(user):
        return set(BoardTeam.objects.values_list("pk", flat=True))
    did = discord_id_of(user)
    if not did:
        return set()
    return set(BoardTeam.objects.filter(captain__discord_id=did).values_list("pk", flat=True))


def _require(user, team):
    if team is None:
        return
    if can_edit_all(user):
        return
    did = discord_id_of(user)
    if not (did and team.captain_id and team.captain.discord_id == did):
        raise PermissionDenied(f"Состав «{team.name}» меняет только её капитан, судья или организатор.")


def _log(actor, text):
    BoardLog.objects.create(actor=actor if actor and actor.is_authenticated else None, text=text[:300])


def _next_sub_order(team):
    return (team.slots.filter(role="sub").aggregate(m=Max("order"))["m"] or 0) + 1


def _place(player, team, role, order=0):
    BoardSlot.objects.create(team=team, player=player, role=role, order=order if role == "sub" else LANES.index(role))


def _role_label(role):
    return dict(BoardSlot._meta.get_field("role").choices)[role]


@transaction.atomic
def move(actor, player_id, team_id, role):
    """Put a player into a team slot (role: a lane or "sub") or back to the pool (team_id None). A lane taken by
    someone else is swapped: that player goes to the moved player's old place, or to the pool."""
    if team_id is not None and role not in ROLES:
        raise ValidationError("Неизвестная позиция.")
    player = BoardPlayer.objects.select_for_update().filter(pk=player_id).first()
    if not player:
        raise ValidationError("Игрок не найден.")
    target = BoardTeam.objects.select_for_update().select_related("captain").filter(pk=team_id).first() if team_id is not None else None
    if team_id is not None and not target:
        raise ValidationError("Команда не найдена.")
    slot = BoardSlot.objects.select_for_update().select_related("team", "team__captain").filter(player=player).first()
    source = slot.team if slot else None
    _require(actor, source)
    _require(actor, target)
    if target is None:
        if not slot:
            return
        slot.delete()
        if source.captain_id == player.pk:
            BoardTeam.objects.filter(pk=source.pk).update(captain=None)
        _log(actor, f"{player.shown_nick}: {source.name} → свободные игроки")
        return
    if slot and slot.team_id == target.pk and slot.role == role and role != "sub":
        return
    if role == "sub":
        subs = target.slots.filter(role="sub").exclude(player=player).count()
        if subs >= MAX_SUBS:
            raise ValidationError(f"В «{target.name}» уже {MAX_SUBS} замен.")
    occupant = None
    if role != "sub":
        occupant = BoardSlot.objects.select_for_update().select_related("player").filter(team=target, role=role).exclude(player=player).first()
    old = (slot.team, slot.role) if slot else None
    if occupant:
        occupant.delete()
    if slot:
        slot.delete()
    _place(player, target, role, _next_sub_order(target))
    text = f"{player.shown_nick}: {source.name if source else 'свободные игроки'} → {target.name}, {_role_label(role)}"
    if occupant:
        if old:
            _place(occupant.player, old[0], old[1], _next_sub_order(old[0]))
            text += f"; {occupant.player.shown_nick} → {old[0].name}, {_role_label(old[1])}"
        else:
            text += f"; {occupant.player.shown_nick} → свободные игроки"
        # a captain who left the team by any way is no longer its captain
        if target.captain_id == occupant.player_id and not (old and old[0].pk == target.pk):
            BoardTeam.objects.filter(pk=target.pk).update(captain=None)
            text += f"; {target.name}: капитан снят"
    if source and source.pk != target.pk and source.captain_id == player.pk:
        BoardTeam.objects.filter(pk=source.pk).update(captain=None)
        text += f"; {source.name}: капитан снят"
    _log(actor, text)


@transaction.atomic
def set_captain(actor, team_id, player_id):
    team = BoardTeam.objects.select_for_update().select_related("captain").filter(pk=team_id).first()
    if not team:
        raise ValidationError("Команда не найдена.")
    _require(actor, team)
    player = BoardPlayer.objects.filter(pk=player_id, slot__team=team).first()
    if not player:
        raise ValidationError("Капитаном можно назначить только игрока этой команды.")
    if team.captain_id == player.pk:
        return
    team.captain = player
    team.save(update_fields=["captain"])
    _log(actor, f"{team.name}: капитан — {player.shown_nick}")


@transaction.atomic
def add_player(actor, team_id, nick, discord_id=""):
    """A player who is not in the pool: added straight into the team as a substitute. With a Discord ID that is
    already known, that player is used instead of a duplicate."""
    team = BoardTeam.objects.select_for_update().select_related("captain").filter(pk=team_id).first()
    if not team:
        raise ValidationError("Команда не найдена.")
    _require(actor, team)
    nick, discord_id = (nick or "").strip()[:100], (discord_id or "").strip()
    if discord_id and not ID_RE.match(discord_id):
        raise ValidationError("Discord ID — только цифры, например 662988651550081024.")
    player = BoardPlayer.objects.select_for_update().filter(discord_id=discord_id).first() if discord_id else None
    if player:
        busy = BoardSlot.objects.filter(player=player).select_related("team").first()
        if busy:
            raise ValidationError(f"{player.shown_nick} уже в «{busy.team.name}».")
    else:
        if not nick:
            raise ValidationError("Укажите ник игрока.")
        player = BoardPlayer.objects.create(nick=nick, discord_id=discord_id or None, from_bot=False, added_by=actor)
    if team.slots.filter(role="sub").count() >= MAX_SUBS:
        raise ValidationError(f"В «{team.name}» уже {MAX_SUBS} замен.")
    _place(player, team, "sub", _next_sub_order(team))
    _log(actor, f"{player.shown_nick}: добавлен в {team.name}, замена")
    return player


NICK_MAX = 32
# control characters, zero-width and bidi marks would make a nick look like someone else's or break the layout
NICK_BAD = re.compile(r"[\x00-\x1f\x7f​-‏‪-‮⁠-⁤﻿]")


def my_player(user):
    did = discord_id_of(user)
    return BoardPlayer.objects.filter(discord_id=did).first() if did else None


@transaction.atomic
def set_nick(actor, nick):
    """A player renames themselves on the board (owner, 23.11.2026). An empty nick returns the Discord one."""
    player = my_player(actor)
    if player is None:
        raise PermissionDenied("Вас нет на доске: бот добавит вас, когда вы будете на сервере CQC.")
    player = BoardPlayer.objects.select_for_update().get(pk=player.pk)
    nick = " ".join((nick or "").split())
    if NICK_BAD.search(nick):
        raise ValidationError("В нике есть невидимые или служебные символы.")
    if nick and len(nick) < 2:
        raise ValidationError("Ник — от 2 символов.")
    if len(nick) > NICK_MAX:
        raise ValidationError(f"Ник — не длиннее {NICK_MAX} символов.")
    if nick == player.nick:
        nick = ""  # the same as on Discord: nothing to keep
    if nick == player.site_nick:
        return player
    old = player.shown_nick
    player.site_nick = nick
    player.save(update_fields=["site_nick", "updated_at"])
    _log(actor, f"{old} → ник {player.shown_nick}" + ("" if nick else " (из Discord)"))
    return player


def snapshot(user):
    """Everything the board page shows."""
    editable = editable_team_ids(user)
    slots = {}
    for s in BoardSlot.objects.select_related("player"):
        slots.setdefault(s.team_id, []).append(s)
    teams = []
    for team in sorted(BoardTeam.objects.select_related("captain"), key=lambda t: services.team_order(t.name)):
        mine = sorted(slots.get(team.pk, []), key=lambda s: (s.order, s.pk))
        by_lane = {s.role: s.player for s in mine if s.role != "sub"}
        ranks = [s.player.rank for s in mine if s.player.rank]
        teams.append({"team": team, "editable": team.pk in editable,
                      "lanes": [{"role": r, "label": _role_label(r), "player": by_lane.get(r)} for r in LANES],
                      "subs": [s.player for s in mine if s.role == "sub"], "can_add_sub": sum(1 for s in mine if s.role == "sub") < MAX_SUBS,
                      "filled": len(by_lane), "avg_rank": rank_name(round(sum(ranks) / len(ranks))) if ranks else ""})
    taken = {s.player_id for group in slots.values() for s in group}
    pool = [p for p in BoardPlayer.objects.all() if p.pk not in taken]
    pool.sort(key=lambda p: (not p.free_agent, -(p.rank or 0), p.shown_nick.lower()))
    for p in pool + [s.player for group in slots.values() for s in group]:
        p.rank_label = rank_name(p.rank)
        p.lane_labels = ", ".join(_role_label(lane) for lane in p.lanes if lane in LANES)
    return {"teams": teams, "pool": pool, "can_drag_pool": bool(editable), "edit_all": can_edit_all(user), "me": my_player(user),
            "lane_choices": [(r, _role_label(r)) for r in LANES]}


# --- bot side -------------------------------------------------------------------------------------------------------

def _int_or_none(value):
    return value if isinstance(value, int) and 0 < value < 32768 else None


@transaction.atomic
def sync_players(items):
    """The bot sends players of the server: nick, rank, peak, lanes, free agent flag. Players are never deleted here:
    a player who left Discord stays until someone removes them from a team."""
    if not isinstance(items, list):
        raise ValidationError("Нужен список игроков.")
    created = updated = 0
    for item in items:
        if not isinstance(item, dict):
            raise ValidationError("Каждый игрок — объект.")
        did = str(item.get("discord_id", "")).strip()
        nick = str(item.get("nick", "")).strip()[:100]
        if not ID_RE.match(did) or not nick:
            raise ValidationError(f"Нужны discord_id и nick: {did or '—'}")
        raw_lanes = item.get("lanes") or []
        if not isinstance(raw_lanes, list):
            raise ValidationError("lanes — список линий.")
        lanes = [lane for lane in raw_lanes if isinstance(lane, str) and lane in LANES]
        values = {"nick": nick, "rank": _int_or_none(item.get("rank")), "peak": _int_or_none(item.get("peak")),
                  "lanes": lanes, "free_agent": bool(item.get("free_agent")), "from_bot": True}
        _, is_new = BoardPlayer.objects.update_or_create(discord_id=did, defaults=values)
        created += is_new
        updated += not is_new
    return {"created": created, "updated": updated}


def _player_for(did):
    did = str(did or "").strip()
    if not ID_RE.match(did):
        return None
    player, _ = BoardPlayer.objects.get_or_create(discord_id=did, defaults={"nick": did})
    return player


@transaction.atomic
def import_teams(items):
    """Teams from the bot's roster.json. A new team comes with its roster; an existing one only gets its name and
    emoji updated, because after the first import the site holds the rosters. {"key", "deleted": true} removes a team
    (its players go back to the pool)."""
    if not isinstance(items, list):
        raise ValidationError("Нужен список команд.")
    created, updated, deleted = [], [], []
    for item in items:
        if not isinstance(item, dict):
            raise ValidationError("Каждая команда — объект.")
        key = str(item.get("key", "")).strip()[:60]
        if not re.match(r"^[-a-zA-Z0-9_]+$", key):
            raise ValidationError(f"Неверный key команды: {key or '—'}")
        if item.get("deleted"):
            if BoardTeam.objects.filter(key=key).delete()[0]:
                deleted.append(key)
            continue
        item_slots, item_subs = item.get("slots") or {}, item.get("subs") or []
        if not isinstance(item_slots, dict) or not isinstance(item_subs, list):
            raise ValidationError("slots — объект {линия: discord_id}, subs — список.")
        name = str(item.get("name", "")).strip()[:100] or key
        team, is_new = BoardTeam.objects.get_or_create(key=key, defaults={"name": name, "emoji": str(item.get("emoji") or "")[:16]})
        if not is_new:
            BoardTeam.objects.filter(pk=team.pk).update(name=name, emoji=str(item.get("emoji") or "")[:16])
            updated.append(key)
            continue
        created.append(key)
        for lane in LANES:
            player = _player_for(item_slots.get(lane))
            if player and not BoardSlot.objects.filter(player=player).exists():
                _place(player, team, lane)
        for n, did in enumerate(item_subs[:MAX_SUBS], 1):
            player = _player_for(did)
            if player and not BoardSlot.objects.filter(player=player).exists():
                _place(player, team, "sub", n)
        captain = _player_for(item.get("captainId"))
        if captain:
            team.captain = captain
            team.save(update_fields=["captain"])
    if created or deleted:
        BoardLog.objects.create(text=f"Бот: команды {', '.join(created + deleted)}"[:300])
    sync_league(created)
    return {"created": created, "updated": updated, "deleted": deleted}


@transaction.atomic
def set_roster(key, data):
    """The bot sets a whole roster after a change made in Discord (manager or captain panels): last write wins.
    Players named here leave their other teams; players of this team not named go to the pool, except those added on
    the site without a Discord ID (the bot cannot name them): they keep a free lane or become substitutes."""
    team = BoardTeam.objects.select_for_update().filter(key=key).first()
    if not team:
        raise ValidationError(f"Команды {key} нет на доске.")
    if not isinstance(data, dict):
        raise ValidationError("Нужен объект состава.")
    lanes, subs = data.get("slots") or {}, data.get("subs") or []
    if not isinstance(lanes, dict) or not isinstance(subs, list):
        raise ValidationError("slots — объект {линия: discord_id}, subs — список.")
    if set(lanes) - set(LANES):
        raise ValidationError(f"Неизвестные линии: {', '.join(sorted(set(lanes) - set(LANES)))}")
    wanted = [(lane, str(did)) for lane, did in lanes.items() if did] + [("sub", str(did)) for did in subs if did]
    ids = [did for _, did in wanted]
    if any(not ID_RE.match(did) for did in ids):
        raise ValidationError("discord_id — только цифры.")
    if len(ids) != len(set(ids)):
        raise ValidationError("Один игрок указан дважды.")
    if len(subs) > MAX_SUBS:
        raise ValidationError(f"Не больше {MAX_SUBS} замен.")
    captain_id = str(data.get("captain_discord_id") or "")
    if captain_id and not ID_RE.match(captain_id):
        raise ValidationError("captain_discord_id — только цифры.")
    kept = [s.player for s in team.slots.select_related("player").filter(player__discord_id__isnull=True).order_by("order", "pk")]
    kept_roles = {s.player_id: s.role for s in team.slots.filter(player__discord_id__isnull=True)}
    players = {did: _player_for(did) for did in ids}
    others = BoardSlot.objects.select_for_update().select_related("team").filter(player__in=players.values()).exclude(team=team)
    left = sorted({s.team.name for s in others})
    for s in others:
        if s.team.captain_id == s.player_id:
            BoardTeam.objects.filter(pk=s.team_id).update(captain=None)
    others.delete()
    team.slots.all().delete()
    used, n = set(), 0
    for lane, did in wanted:
        if lane == "sub":
            n += 1
            _place(players[did], team, "sub", n)
        else:
            _place(players[did], team, lane)
            used.add(lane)
    for player in kept:  # site-only players: their lane if still free, otherwise a substitute place, otherwise the pool
        role = kept_roles[player.pk]
        if role != "sub" and role not in used:
            _place(player, team, role)
            used.add(role)
        elif n < MAX_SUBS:
            n += 1
            _place(player, team, "sub", n)
    team.captain = _player_for(captain_id) if captain_id else None
    team.save(update_fields=["captain"])
    BoardLog.objects.create(text=(f"Discord: состав {team.name} обновлён" + (f"; из {', '.join(left)}" if left else ""))[:300])
    sync_league()
    return roster(team.pk)[0]


def roster(team_id=None):
    """Rosters for the bot, in the shape of its roster.json."""
    slots = {}
    found = BoardSlot.objects.select_related("player").order_by("order", "pk")
    for s in found.filter(team_id=team_id) if team_id else found:
        slots.setdefault(s.team_id, []).append(s)
    teams = []
    found_teams = BoardTeam.objects.select_related("captain").order_by("key")
    for team in found_teams.filter(pk=team_id) if team_id else found_teams:
        mine = slots.get(team.pk, [])
        teams.append({
            "id": team.pk, "key": team.key, "name": team.name, "emoji": team.emoji,
            "captain_discord_id": team.captain.discord_id if team.captain else None,
            "slots": {lane: next((s.player.discord_id for s in mine if s.role == lane), None) for lane in LANES},
            "subs": [s.player.discord_id for s in mine if s.role == "sub" and s.player.discord_id],
            "players": [{"role": s.role, "nick": s.player.shown_nick, "discord_id": s.player.discord_id} for s in mine],
        })
    return teams


def version():
    last = BoardLog.objects.order_by("-created_at", "-pk").values_list("created_at", flat=True).first()
    return last


# ---------- лига ← доска ----------
# Команды лиги текущего сезона с board_key повторяют доску (а доска — Discord): имя, эмодзи, капитан, состав.
# Новая команда с доски попадает в лигу B; расформированная уходит из лиги (сыгравшая — в архив сезона).
ROLE_ORDER = {role: n for n, role in enumerate(ROLES)}


def stars_of(level):
    """Звёзды мифического ранга из rank_level Moonton; ниже мифа звёзд нет."""
    return level - MYTHIC_START if level and level >= MYTHIC_START else None


def _apply_board(team, bt, slots):
    """Переносит в команду лиги имя, эмодзи, капитана и состав с доски. True — если что-то изменилось."""
    changed = False
    fields = {"emoji": bt.emoji, "captain_discord_id": (bt.captain.discord_id or "") if bt.captain else "",
              "captain_name": bt.captain.shown_nick[:100] if bt.captain else ""}
    if bt.name != team.name and not LeagueTeam.objects.filter(league_id=team.league_id, name=bt.name).exclude(pk=team.pk).exists():
        fields["name"] = bt.name
    for key, value in fields.items():
        if getattr(team, key) != value:
            setattr(team, key, value)
            changed = True
    if changed:
        team.save(update_fields=list(fields))
    ordered = sorted(slots, key=lambda s: (ROLE_ORDER.get(s.role, 9), s.order, s.pk))
    want = [(s.player.shown_nick[:100], s.role, s.player.discord_id or "", stars_of(s.player.rank)) for s in ordered]
    have = list(team.players.order_by("order", "pk"))
    if [(p.nickname, p.role, p.discord_id, p.stars) for p in have] != want:
        users = {p.discord_id: p.user_id for p in have if p.discord_id and p.user_id}
        team.players.all().delete()
        LeaguePlayer.objects.bulk_create([LeaguePlayer(team=team, nickname=n, role=r, discord_id=d, stars=st, order=i,
                                                       user_id=users.get(d)) for i, (n, r, d, st) in enumerate(want)])
        changed = True
    return changed


@transaction.atomic
def sync_league(created_keys=()):
    season = Season.objects.filter(is_active=True).first()
    if not season:
        return {}
    board_teams = {t.key: t for t in BoardTeam.objects.select_related("captain")}
    slots = {}
    for s in BoardSlot.objects.select_related("player"):
        slots.setdefault(s.team_id, []).append(s)
    result = {"updated": [], "added": [], "removed": []}
    linked = set()
    for team in LeagueTeam.objects.select_for_update().filter(league__season=season).exclude(board_key=""):
        linked.add(team.board_key)
        bt = board_teams.get(team.board_key)
        if bt:
            if not team.withdrawn_at and _apply_board(team, bt, slots.get(bt.pk, [])):
                result["updated"].append(team.name)
            continue
        if team.withdrawn_at:
            continue
        played = (LeagueMatch.objects.filter(Q(home=team) | Q(away=team)).exists()
                  or DecidingMap.objects.filter(Q(winner=team) | Q(loser=team)).exists())
        if played:
            team.withdrawn_at = timezone.now()
            team.save(update_fields=["withdrawn_at"])
        else:
            team.delete()
        result["removed"].append(team.name)
    entry = League.objects.filter(season=season, tier=League.Tier.B).first()
    for key in created_keys:
        bt = board_teams.get(key)
        if not bt or key in linked or not entry or LeagueTeam.objects.filter(league=entry, name=bt.name).exists():
            continue
        team = LeagueTeam.objects.create(league=entry, name=bt.name, board_key=key)
        _apply_board(team, bt, slots.get(bt.pk, []))
        result["added"].append(team.name)
    return result
