# © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved.
import random

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from .models import Match, Team, Tournament
from .services import _staff, team_readiness


def _source_outcome(source, outcome):
    """Only call after the source is resolved; None means a known empty slot."""
    if outcome == "winner":
        return source.winner_id
    if outcome != "loser":
        raise ValidationError("Некорректная связь матчей в сетке.")
    if source.resolution in (Match.Resolution.BYE, Match.Resolution.EMPTY):
        return None
    if not source.winner_id:
        return None
    return source.team_b_id if source.winner_id == source.team_a_id else source.team_a_id


def _advance(tournament, actor_user=None):
    """Resolve known empty branches, never treating an unresolved source as empty.

    Generation inserts every source before its consumers. This topological
    pass advances both played results and arbitrarily many consecutive byes.
    Tournament locking in callers serializes concurrent results.
    """
    matches = list(Match.objects.select_for_update().filter(tournament=tournament).order_by("pk"))
    by_id = {match.pk: match for match in matches}
    for match in matches:
        if match.completed_at:
            continue
        changed = []
        if actor_user is not None:
            from .match_services import _audit, _notify, _snapshot
            before = _snapshot(match)
        waiting = False
        for side in ("a", "b"):
            source_id = getattr(match, f"source_{side}_id")
            if source_id is None:
                continue
            source = by_id[source_id]
            if not source.completed_at:
                waiting = True
                continue
            expected = _source_outcome(source, getattr(match, f"source_{side}_outcome"))
            if getattr(match, f"team_{side}_id") != expected:
                setattr(match, f"team_{side}_id", expected)
                changed.append(f"team_{side}")
        if match.bracket == Match.Bracket.RESET:
            final = by_id[match.source_a_id]
            active = bool(final.completed_at and final.resolution in (Match.Resolution.PLAYED, Match.Resolution.FORFEIT)
                          and final.winner_id == final.team_b_id)
            if match.active != active:
                match.active = active
                changed.append("active")
        if match.active and not waiting:
            present = [team_id for team_id in (match.team_a_id, match.team_b_id) if team_id is not None]
            if len(present) == 2 and present[0] == present[1]:
                raise ValidationError("Ошибка сетки: команда не может играть сама с собой.")
            if len(present) < 2:
                match.resolution = Match.Resolution.BYE if present else Match.Resolution.EMPTY
                match.winner_id = present[0] if present else None
                match.completed_at = timezone.now()
                # A bye is advancement, not a scored victory or a team loss.
                match.score_a = match.score_b = None
                changed.extend(["resolution", "winner", "completed_at", "score_a", "score_b"])
        if changed:
            match.save(update_fields=changed)
            if actor_user is not None:
                audit = _audit(match, actor_user, "advancement", before)
                _notify(match, audit, "Обновлены участники следующего матча")


def _seed_slots(teams, size):
    """Balanced seeding: every first-round empty slot faces an actual team."""
    seeds = [1, 2]
    while len(seeds) < size:
        complement = len(seeds) * 2 + 1
        seeds = [value for seed in seeds for value in (seed, complement - seed)]
    return [teams[seed - 1] if seed <= len(teams) else None for seed in seeds]


def _draw(teams):
    """Random draw of seeds; module-level so tests can patch it."""
    teams = list(teams)
    random.SystemRandom().shuffle(teams)
    return teams


@transaction.atomic
def generate_bracket(tournament, actor_user, team_ids=None, shuffle=True):
    """Build double or single elimination for any 2..capacity teams.

    With team_ids the organizer picks the admitted teams himself (they are checked in on the spot);
    shuffle=False keeps the given order as the seeding.
    """
    _staff(actor_user)
    tournament = Tournament.objects.select_for_update().get(pk=tournament.pk)
    if tournament.matches.exists():
        raise ValidationError("Сетка уже сформирована; повторная генерация запрещена.")
    if not tournament.terms_confirmed:
        raise ValidationError("Сначала подтвердите условия турнира.")
    single = tournament.bracket_format == Tournament.Format.SINGLE
    if (not single and tournament.grand_final_reset is None) or any(value is None or value < 1 or value % 2 != 1 for value in (tournament.best_of, tournament.final_best_of)):
        raise ValidationError("Укажите формат матчей, финала и правило повторного финала.")
    eligible = tournament.teams.filter(status=Team.Status.CONFIRMED)
    if team_ids is not None:
        team_ids = list(dict.fromkeys(team_ids))
        picked = {team.pk: team for team in eligible.filter(pk__in=team_ids)}
        if len(picked) != len(team_ids):
            raise ValidationError("В сетку можно взять только допущенные команды.")
        if tournament.checkin_opens_at:
            Team.objects.filter(pk__in=team_ids, checked_in_at__isnull=True).update(checked_in_at=timezone.now(), checked_in_by=actor_user)
        teams = [picked[pk] for pk in team_ids]
        if shuffle:
            teams = _draw(teams)
    else:
        if tournament.checkin_opens_at:
            eligible = eligible.filter(checked_in_at__isnull=False)
        teams = _draw(eligible.order_by("created_at", "pk"))
    count = len(teams)
    if tournament.checkin_opens_at and count < 2:
        raise ValidationError("Для формирования сетки нужны минимум 2 команды, прошедшие чек-ин.")
    if count < 2 or count > tournament.max_teams:
        raise ValidationError(f"Для формирования сетки нужны от 2 до {tournament.max_teams} допущенных команд.")
    size = 1 << (count - 1).bit_length()
    for team in teams:
        errors = team_readiness(team)
        if errors:
            raise ValidationError([f"{team.name}: {error}" for error in errors])

    def make(key, bracket, round_number, index, source_a=None, outcome_a="winner", source_b=None, outcome_b="winner", **kwargs):
        return Match.objects.create(
            tournament=tournament, key=key, bracket=bracket, round=round_number, index=index,
            source_a=source_a, source_a_outcome=outcome_a if source_a else "",
            source_b=source_b, source_b_outcome=outcome_b if source_b else "",
            best_of=tournament.series_best_of(str(bracket), round_number),
            **kwargs,
        )

    upper = {}
    slots = _seed_slots(teams, size)
    if single and size == 2:
        make("F1", Match.Bracket.FINAL, 1, 1, team_a=slots[0], team_b=slots[1])
        return _finish(tournament, actor_user)
    upper[1] = [make(f"W1-{i + 1}", Match.Bracket.UPPER, 1, i + 1, team_a=slots[2 * i], team_b=slots[2 * i + 1]) for i in range(size // 2)]
    round_number = 2
    while len(upper[round_number - 1]) > (2 if single else 1):
        previous = upper[round_number - 1]
        upper[round_number] = [make(f"W{round_number}-{i + 1}", Match.Bracket.UPPER, round_number, i + 1, previous[2 * i], "winner", previous[2 * i + 1]) for i in range(len(previous) // 2)]
        round_number += 1
    if single:
        # The last round is the final itself: no lower bracket, no third-place match.
        semis = upper[round_number - 1]
        make("F1", Match.Bracket.FINAL, 1, 1, semis[0], "winner", semis[1], "winner")
        return _finish(tournament, actor_user)

    if size == 2:
        lower_final = upper[1][0]
        lower_outcome = "loser"
    else:
        previous = [make(f"L1-{i + 1}", Match.Bracket.LOWER, 1, i + 1, upper[1][2 * i], "loser", upper[1][2 * i + 1], "loser") for i in range(size // 4)]
        for upper_round in range(2, len(upper) + 1):
            lower_round = 2 * upper_round - 2
            # Cross adjacent lower-bracket branches to avoid immediate rematches.
            previous = [make(f"L{lower_round}-{i + 1}", Match.Bracket.LOWER, lower_round, i + 1, previous[i ^ 1] if len(previous) > 1 else previous[i], "winner", match, "loser") for i, match in enumerate(upper[upper_round])]
            if len(previous) > 1:
                lower_round += 1
                previous = [make(f"L{lower_round}-{i + 1}", Match.Bracket.LOWER, lower_round, i + 1, previous[2 * i], "winner", previous[2 * i + 1]) for i in range(len(previous) // 2)]
        lower_final, lower_outcome = previous[0], "winner"
    lower_final_bo = tournament.series_overrides().get("LF")
    if lower_final_bo and lower_final.bracket == Match.Bracket.LOWER:
        lower_final.best_of = lower_final_bo
        lower_final.save(update_fields=["best_of"])
    final = make("F1", Match.Bracket.FINAL, 1, 1, upper[len(upper)][0], "winner", lower_final, lower_outcome)
    if tournament.grand_final_reset:
        make("F2", Match.Bracket.RESET, 2, 1, final, "winner", final, "loser", active=False)
    return _finish(tournament, actor_user)


def _finish(tournament, actor_user):
    # Generation-time byes are not audited, so an untouched bracket stays resettable.
    _advance(tournament, None)
    tournament.registration_open = False
    tournament.save(update_fields=["registration_open"])
    return list(tournament.matches.all())


@transaction.atomic
def record_result(match, score_a, score_b, actor_user):
    from .match_services import _audit, _lock, _notify, _snapshot
    from .roles import require_fresh_match_staff, require_match_staff
    require_match_staff(actor_user)
    # Serialize all advancement in a tournament, including a grand-final reset.
    match = _lock(match)
    require_fresh_match_staff(actor_user)
    before = _snapshot(match)
    if match.completed_at or match.winner_id:
        raise ValidationError("Результат уже записан. Перезапись нарушит зависимые матчи.")
    if not match.active or not match.team_a_id or not match.team_b_id:
        raise ValidationError("Матч ещё не готов к проведению.")
    if match.team_a_id == match.team_b_id:
        raise ValidationError("Команда не может играть сама с собой.")
    for side in ("a", "b"):
        source = getattr(match, f"source_{side}")
        if source:
            if not source.completed_at:
                raise ValidationError("Сначала завершите предыдущие матчи.")
            expected = _source_outcome(source, getattr(match, f"source_{side}_outcome"))
            if getattr(match, f"team_{side}_id") != expected:
                raise ValidationError("Участники матча не соответствуют предыдущим результатам.")
    if any(isinstance(score, bool) or not isinstance(score, int) or score < 0 for score in (score_a, score_b)):
        raise ValidationError("Счёт должен состоять из неотрицательных целых чисел.")
    required = match.best_of // 2 + 1
    if match.best_of < 1 or match.best_of % 2 != 1 or not ((score_a == required and score_b < required) or (score_b == required and score_a < required)):
        raise ValidationError(f"Для BO{match.best_of} победитель должен выиграть ровно {required} карт.")
    match.score_a, match.score_b = score_a, score_b
    match.winner_id = match.team_a_id if score_a > score_b else match.team_b_id
    match.completed_at = timezone.now()
    match.resolution = Match.Resolution.PLAYED
    match.save(update_fields=["score_a", "score_b", "winner", "completed_at", "resolution"])
    _advance(match.tournament_id, actor_user)
    audit = _audit(match, actor_user, "result", before)
    _notify(match, audit, "Опубликован результат матча")
    return match


def reset_blockers(tournament):
    """Reasons why the bracket cannot be reset; empty list means it can."""
    from .models import MatchAudit, MatchReport
    reasons = []
    matches = Match.objects.filter(tournament=tournament)
    if not matches.exists():
        reasons.append("Сетка не сформирована.")
        return reasons
    if matches.filter(started_at__isnull=False).exists():
        reasons.append("Есть начатые матчи.")
    if matches.filter(resolution__in=[Match.Resolution.PLAYED, Match.Resolution.FORFEIT]).exists():
        reasons.append("Есть сыгранные матчи или технические поражения.")
    if MatchReport.objects.filter(match__tournament=tournament).exists():
        reasons.append("Есть обращения по матчам.")
    if MatchAudit.objects.filter(match__tournament=tournament).exists():
        reasons.append("В истории матчей есть записи (время, лобби, готовность); историю удалять нельзя.")
    return reasons


@transaction.atomic
def reset_bracket(tournament, actor_user, reason):
    from django.contrib.admin.models import CHANGE, LogEntry
    from django.contrib.contenttypes.models import ContentType
    from .match_services import _fresh_staff, _reason
    _staff(actor_user)
    reason = _reason(reason)
    tournament = Tournament.objects.select_for_update().get(pk=tournament.pk)
    _fresh_staff(actor_user)
    blockers = reset_blockers(tournament)
    if blockers:
        raise ValidationError("Сбросить сетку нельзя: " + " ".join(blockers))
    matches = list(Match.objects.select_for_update().filter(tournament=tournament).order_by("-pk"))
    count = len(matches)
    for match in matches:  # consumers have higher pk than their sources
        match.delete()
    LogEntry.objects.create(
        user_id=actor_user.pk, content_type=ContentType.objects.get_for_model(Tournament),
        object_id=str(tournament.pk), object_repr=str(tournament)[:200], action_flag=CHANGE,
        change_message=f"Сброс сетки ({count} матчей): {reason}"[:1000])
    return count


@transaction.atomic
def substitute_team(tournament, old_team_id, new_team, actor_user, reason=""):
    """Free substitution: the new team takes the old team's place everywhere in the bracket,
    in any round, with the results already recorded. Only the organizer's decision is needed."""
    from django.contrib.admin.models import CHANGE, LogEntry
    from django.contrib.contenttypes.models import ContentType
    from .match_services import _fresh_staff
    _staff(actor_user)
    tournament = Tournament.objects.select_for_update().get(pk=tournament.pk)
    _fresh_staff(actor_user)
    matches = Match.objects.select_for_update().filter(tournament=tournament)
    old_team = Team.objects.filter(pk=old_team_id, tournament=tournament).first()
    if not old_team or not matches.filter(Q(team_a=old_team) | Q(team_b=old_team)).exists():
        raise ValidationError("Заменяемой команды нет в сетке.")
    new_team = Team.objects.select_for_update().get(pk=new_team.pk)
    if new_team.tournament_id != tournament.pk or new_team.status == Team.Status.REJECTED:
        raise ValidationError("Новая команда должна быть командой этого турнира и не быть отклонённой.")
    if matches.filter(Q(team_a=new_team) | Q(team_b=new_team)).exists():
        raise ValidationError("Эта команда уже есть в сетке.")
    open_ids = list(matches.filter(completed_at__isnull=True).filter(Q(team_a=old_team) | Q(team_b=old_team)).values_list("pk", flat=True))
    matches.filter(team_a=old_team).update(team_a=new_team)
    matches.filter(team_b=old_team).update(team_b=new_team)
    matches.filter(winner=old_team).update(winner=new_team)
    Match.objects.filter(pk__in=open_ids).update(ready_a_at=None, ready_b_at=None)
    LogEntry.objects.create(
        user_id=actor_user.pk, content_type=ContentType.objects.get_for_model(Tournament),
        object_id=str(tournament.pk), object_repr=str(tournament)[:200], action_flag=CHANGE,
        change_message=f"Замена в сетке: {old_team.name} -> {new_team.name}. {str(reason or '').strip()}"[:1000])
    from .notifications import notify_teams
    notify_teams([new_team.pk], event_key=f"bracket:substitute:{old_team.pk}:{new_team.pk}:{timezone.now():%Y%m%d%H%M%S}",
                 title="Ваша команда в сетке турнира", body=f"Организатор поставил команду {new_team.name} в сетку вместо {old_team.name}.", path="/bracket/")
    return new_team


@transaction.atomic
def replace_team(match, old_team_id, new_team, actor_user, reason):
    from .match_services import _audit, _fresh_staff, _lock, _notify, _reason, _snapshot
    _staff(actor_user)
    reason = _reason(reason)
    match = _lock(match)
    _fresh_staff(actor_user)
    if match.source_a_id or match.source_b_id:
        raise ValidationError("Заменить команду можно только в матче первого раунда.")
    if match.completed_at or match.started_at or match.winner_id:
        raise ValidationError("Матч уже начат или завершён.")
    if old_team_id not in (match.team_a_id, match.team_b_id) or old_team_id is None:
        raise ValidationError("Заменяемая команда не участвует в этом матче.")
    new_team = Team.objects.select_for_update().get(pk=new_team.pk)
    if new_team.tournament_id != match.tournament_id or new_team.status != Team.Status.CONFIRMED:
        raise ValidationError("Новая команда должна быть допущена к турниру.")
    if Match.objects.filter(tournament_id=match.tournament_id).filter(Q(team_a=new_team) | Q(team_b=new_team)).exists():
        raise ValidationError("Эта команда уже есть в сетке.")
    errors = team_readiness(new_team)
    if errors:
        raise ValidationError([f"{new_team.name}: {error}" for error in errors])
    before = _snapshot(match)
    side = "a" if match.team_a_id == old_team_id else "b"
    setattr(match, f"team_{side}", new_team)
    match.ready_a_at = match.ready_b_at = None
    match.save(update_fields=[f"team_{side}", "ready_a_at", "ready_b_at"])
    audit = _audit(match, actor_user, "replace_team", before, reason)
    _notify(match, audit, "Изменён состав участников матча")
    return match


def swap_locked_ids(matches):
    """Teams that have already played (or are playing) a real game: their place in the bracket is fixed."""
    locked = set()
    for match in matches:
        if match.started_at or (match.completed_at and match.resolution not in (Match.Resolution.BYE, Match.Resolution.EMPTY)):
            locked.update(pk for pk in (match.team_a_id, match.team_b_id) if pk)
    return locked


@transaction.atomic
def swap_teams(tournament, first_id, second_id, actor_user):
    """Organizer swaps two teams' places in the bracket (before either has played): every slot,
    bye advancement included, changes hands, so the bracket stays consistent."""
    from django.contrib.admin.models import CHANGE, LogEntry
    from django.contrib.contenttypes.models import ContentType
    from .match_services import _fresh_staff
    _staff(actor_user)
    tournament = Tournament.objects.select_for_update().get(pk=tournament.pk)
    _fresh_staff(actor_user)
    if not first_id or not second_id or first_id == second_id:
        raise ValidationError("Выберите две разные команды.")
    if Match.objects.filter(tournament=tournament).filter(
            Q(team_a_id=first_id, team_b_id=second_id) | Q(team_a_id=second_id, team_b_id=first_id)).exists():
        raise ValidationError("Команды уже в одном матче.")
    matches = list(Match.objects.select_for_update().filter(tournament=tournament)
                   .filter(Q(team_a_id__in=(first_id, second_id)) | Q(team_b_id__in=(first_id, second_id))))
    teams = {team.pk: team for team in Team.objects.filter(tournament=tournament, pk__in=(first_id, second_id))}
    present = {pk for m in matches for pk in (m.team_a_id, m.team_b_id)}
    if len(teams) != 2 or first_id not in present or second_id not in present:
        raise ValidationError("Обе команды должны быть в сетке.")
    if swap_locked_ids(matches) & {first_id, second_id}:
        raise ValidationError("Команда уже играла матч — её место в сетке менять нельзя.")
    other = {first_id: second_id, second_id: first_id}
    for match in matches:
        match.team_a_id = other.get(match.team_a_id, match.team_a_id)
        match.team_b_id = other.get(match.team_b_id, match.team_b_id)
        match.winner_id = other.get(match.winner_id, match.winner_id)
        match.ready_a_at = match.ready_b_at = None
        match.save(update_fields=["team_a", "team_b", "winner", "ready_a_at", "ready_b_at"])
    a, b = teams[first_id], teams[second_id]
    LogEntry.objects.create(
        user_id=actor_user.pk, content_type=ContentType.objects.get_for_model(Tournament),
        object_id=str(tournament.pk), object_repr=str(tournament)[:200], action_flag=CHANGE,
        change_message=f"Обмен местами в сетке: {a.name} <-> {b.name}"[:1000])
    from .notifications import notify_teams
    notify_teams([a.pk, b.pk], event_key=f"bracket:swap:{a.pk}:{b.pk}:{timezone.now():%Y%m%d%H%M%S}",
                 title="Изменение в сетке", body=f"Организатор поменял местами команды {a.name} и {b.name}. Проверьте соперника и время.", path="/bracket/")
    return a, b


def _log(tournament, actor_user, text):
    from django.contrib.admin.models import CHANGE, LogEntry
    from django.contrib.contenttypes.models import ContentType
    LogEntry.objects.create(
        user_id=actor_user.pk, content_type=ContentType.objects.get_for_model(Tournament),
        object_id=str(tournament.pk), object_repr=str(tournament)[:200], action_flag=CHANGE, change_message=text[:1000])


@transaction.atomic
def set_match_stream(tournament, match_id, on, actor_user):
    """Organizer marks which match goes on the broadcast (or takes it off)."""
    from .match_services import _fresh_staff
    _staff(actor_user)
    _fresh_staff(actor_user)
    match = Match.objects.select_for_update().filter(tournament=tournament, pk=match_id).first()
    if match is None or match.resolution in (Match.Resolution.BYE, Match.Resolution.EMPTY):
        raise ValidationError("Матч не найден.")
    if match.on_stream != bool(on):
        match.on_stream = bool(on)
        match.save(update_fields=["on_stream"])
        _log(tournament, actor_user, f"Трансляция: {match.key} {'в эфире' if on else 'снят с эфира'}")
    return match


@transaction.atomic
def set_stream_url(tournament, url, actor_user):
    from urllib.parse import urlsplit
    from .match_services import _fresh_staff
    _staff(actor_user)
    _fresh_staff(actor_user)
    url = (url or "").strip()
    if url:
        parts = urlsplit(url)
        if parts.scheme != "https" or not parts.hostname or "." not in parts.hostname or parts.username or parts.password or len(url) > 300:
            raise ValidationError("Укажите ссылку на канал трансляции, начинающуюся с https://")
    tournament = Tournament.objects.select_for_update().get(pk=tournament.pk)
    tournament.stream_url = url
    tournament.save(update_fields=["stream_url"])
    _log(tournament, actor_user, f"Канал трансляции: {url or 'убран'}")
    return url
