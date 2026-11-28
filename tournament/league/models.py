"""League seasons ("праки"): tiers S/A/B, round-robin BO2 matches, 1 point per map won.

Rules approved by the owner on 19.11.2026:
- BO2, a match ends 2:0 or 1:1; one point per map won.
- The winner reports the result (a draw: either captain); the opponent may dispute within 2 hours, otherwise the
  score is confirmed automatically.
- One team cannot play: technical loss, 2:0 for the opponent (unless a reschedule was agreed).
- Both teams did not play (force majeure or no-show): double technical loss, 0:2 for both, no points.
- Reschedule: requested by a captain, agreed by the opponent, approved by a judge.
"""
import uuid

from django.conf import settings
from django.db import models


class Season(models.Model):
    name = models.CharField(max_length=100)
    is_active = models.BooleanField(default=True)
    closed_at = models.DateTimeField(null=True, blank=True)  # the season is over: tables are final, nothing changes
    stream_url = models.URLField(blank=True, max_length=300)  # where the league matches are broadcast
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-is_active", "-created_at"]

    @property
    def stream_platform(self):
        url = self.stream_url.lower()
        for key, name in (("tiktok.com", "TikTok"), ("twitch.tv", "Twitch"), ("youtube.com", "YouTube"), ("youtu.be", "YouTube")):
            if key in url:
                return name
        return ""

    def __str__(self):
        return self.name


class League(models.Model):
    class Tier(models.TextChoices):
        S = "S", "Лига S"
        A = "A", "Лига A"
        B = "B", "Лига B"

    TIER_INFO = {
        "S": "Турнирный уровень. Вход — топ-2 лиги A с полностью верифицированным составом.",
        "A": "Средние команды. Матчи по воскресеньям.",
        "B": "Любители. Новые команды начинают здесь. Матчи по субботам и воскресеньям.",
    }
    # игровые дни недели по умолчанию (0 = пн … 6 = вс): подставляются в форму расписания
    TIER_DAYS = {"A": (6,), "B": (5, 6)}

    season = models.ForeignKey(Season, on_delete=models.CASCADE, related_name="leagues")
    tier = models.CharField(max_length=1, choices=Tier.choices)
    best_of = models.PositiveSmallIntegerField(default=2)
    legs = models.PositiveSmallIntegerField(default=2)
    # match day without a judge: no report N hours after the start -> "overdue" in the judge queue; M more hours ->
    # technical loss to the side that did not confirm readiness (both -> double); both ready -> the judge decides
    overdue_hours = models.PositiveSmallIntegerField(default=1, help_text="Через сколько часов после начала матч без отчёта считается просроченным")
    forfeit_hours = models.PositiveSmallIntegerField(default=23, help_text="Через сколько часов после просрочки ставится автотехлуз")
    champion = models.ForeignKey("LeagueTeam", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    final_table = models.JSONField(default=list, blank=True)  # snapshot written when the season is closed

    class Meta:
        ordering = ["tier"]
        constraints = [models.UniqueConstraint(fields=["season", "tier"], name="one_league_per_tier")]

    def __str__(self):
        return f"{self.get_tier_display()} · {self.season}"

    @property
    def info(self):
        return self.TIER_INFO.get(self.tier, "")


class LeagueTeam(models.Model):
    league = models.ForeignKey(League, on_delete=models.PROTECT, related_name="teams")
    name = models.CharField(max_length=100)
    emoji = models.CharField(max_length=16, blank=True)
    logo = models.CharField(max_length=200, blank=True, help_text="Путь к логотипу в static, например league/logos/rize.png")
    captain = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                related_name="league_teams")
    captain_discord_id = models.CharField(max_length=24, blank=True)
    captain_name = models.CharField(max_length=100, blank=True)
    claim_token = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    withdrawn_at = models.DateTimeField(null=True, blank=True)  # left the season: played results stay, team is archived
    board_key = models.CharField(max_length=60, blank=True, db_index=True,
                                 help_text="Ключ команды на доске составов (из Discord): имя, капитан и состав берутся оттуда")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint(fields=["league", "name"], name="unique_team_name_in_league")]

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        # a new captain Discord ID means a new captain: drop the linked account and invalidate the old claim link
        if self.pk:
            old = LeagueTeam.objects.filter(pk=self.pk).values_list("captain_discord_id", flat=True).first()
            if old is not None and old != self.captain_discord_id:
                self.captain = None
                self.claim_token = uuid.uuid4()
                if kwargs.get("update_fields") is not None:
                    kwargs["update_fields"] = list(set(kwargs["update_fields"]) | {"captain", "claim_token"})
        super().save(*args, **kwargs)

    @property
    def badge(self):
        """Team mark for templates: the logo when there is one, otherwise the emoji."""
        from django.templatetags.static import static
        from django.utils.html import format_html
        if self.logo:
            return format_html('<img class="team-logo" src="{}" alt="" width="24" height="24" loading="lazy">', static(self.logo))
        return format_html('<span class="team-emoji">{}</span>', self.emoji) if self.emoji else ""

    @property
    def avg_stars(self):
        stars = [p.stars for p in self.players.all() if p.stars]
        return round(sum(stars) / len(stars)) if stars else None


class LeaguePlayer(models.Model):
    class Role(models.TextChoices):
        JUNGLE = "jungle", "Лес"
        ROAM = "roam", "Роум"
        MID = "mid", "Мид"
        EXP = "exp", "Экспа"
        GOLD = "gold", "Голд"
        SUB = "sub", "Замена"

    team = models.ForeignKey(LeagueTeam, on_delete=models.CASCADE, related_name="players")
    nickname = models.CharField(max_length=100)
    role = models.CharField(max_length=8, choices=Role.choices)
    discord_id = models.CharField(max_length=24, blank=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                             related_name="league_players")
    stars = models.PositiveSmallIntegerField(null=True, blank=True, help_text="Звёзды верифицированного игрока")
    order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["order", "pk"]

    def __str__(self):
        return self.nickname


class LeagueMatch(models.Model):
    class Status(models.TextChoices):
        SCHEDULED = "scheduled", "Ожидается"
        REPORTED = "reported", "Результат отправлен"
        DISPUTED = "disputed", "Оспорен"
        CONFIRMED = "confirmed", "Сыгран"
        FORFEIT = "forfeit", "Техлуз"
        DOUBLE_FORFEIT = "double_forfeit", "Двойной техлуз"

    FINISHED = (Status.CONFIRMED, Status.FORFEIT, Status.DOUBLE_FORFEIT)

    league = models.ForeignKey(League, on_delete=models.CASCADE, related_name="matches")
    tour = models.PositiveSmallIntegerField()
    home = models.ForeignKey(LeagueTeam, on_delete=models.PROTECT, related_name="home_matches")
    away = models.ForeignKey(LeagueTeam, on_delete=models.PROTECT, related_name="away_matches")
    scheduled_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.SCHEDULED)
    score_home = models.PositiveSmallIntegerField(null=True, blank=True)
    score_away = models.PositiveSmallIntegerField(null=True, blank=True)
    reported_by = models.ForeignKey(LeagueTeam, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    reported_at = models.DateTimeField(null=True, blank=True)
    dispute_reason = models.TextField(blank=True)
    evidence_url = models.URLField(max_length=1000, blank=True, help_text="Скриншот результата от отправившей команды")
    mlbb_lobby_id = models.CharField(max_length=32, blank=True)  # current lobby of the MLBB Tournament Tool (one per game)
    forfeit_reason = models.TextField(blank=True)
    ready_home_at = models.DateTimeField(null=True, blank=True)
    ready_away_at = models.DateTimeField(null=True, blank=True)
    lineup_home = models.JSONField(default=list, blank=True)
    lineup_away = models.JSONField(default=list, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["tour", "scheduled_at", "pk"]
        constraints = [models.CheckConstraint(condition=~models.Q(home=models.F("away")), name="league_match_two_teams")]

    def __str__(self):
        return f"Тур {self.tour}: {self.home} — {self.away}"

    @property
    def is_finished(self):
        return self.status in self.FINISHED

    def side(self, team):
        team_id = getattr(team, "pk", team)
        if team_id == self.home_id:
            return "home"
        if team_id == self.away_id:
            return "away"
        return None

    def opponent(self, team):
        return self.away if self.side(team) == "home" else self.home


class MatchEvent(models.Model):
    """Append-only journal of everything that happened to a league match."""
    match = models.ForeignKey(LeagueMatch, on_delete=models.CASCADE, related_name="events")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    action = models.CharField(max_length=32)
    note = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-pk"]


class RescheduleRequest(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Ждёт соперника"
        AGREED = "agreed", "Соперник согласен, ждёт судью"
        APPROVED = "approved", "Перенесён"
        DECLINED = "declined", "Отклонён"

    match = models.ForeignKey(LeagueMatch, on_delete=models.CASCADE, related_name="reschedules")
    requested_by = models.ForeignKey(LeagueTeam, on_delete=models.CASCADE, related_name="+")
    proposed_at = models.DateTimeField()
    note = models.CharField(max_length=300, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    declined_by_opponent = models.BooleanField(default=False)
    judge_reviewed_at = models.DateTimeField(null=True, blank=True, help_text="Судья рассмотрел отказ соперника")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]


class BotIdentity(models.Model):
    """A game account confirmed by the CQC Discord bot. When this Discord user signs in to the site, the account
    becomes their game profile without typing the IDs again."""
    discord_id = models.CharField(max_length=24, unique=True)
    game_id = models.CharField(max_length=40)
    server_id = models.CharField(max_length=40)
    nickname = models.CharField(max_length=100)
    applied_to = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.nickname} ({self.discord_id})"


class DecidingMap(models.Model):
    """A deciding map between teams level on points, map difference and head-to-head at the end of the season."""
    league = models.ForeignKey(League, on_delete=models.CASCADE, related_name="deciders")
    winner = models.ForeignKey(LeagueTeam, on_delete=models.PROTECT, related_name="+")
    loser = models.ForeignKey(LeagueTeam, on_delete=models.PROTECT, related_name="+")
    note = models.CharField(max_length=300, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "pk"]
        constraints = [models.CheckConstraint(condition=~models.Q(winner=models.F("loser")), name="decider_two_teams")]


class LobbyGame(models.Model):
    """One game of a match played in an MLBB Tournament Tool lobby. Each BO2 game gets its own lobby, so the
    match keeps only the current lobby id; every lobby is recorded here with the last state the tool returned."""
    match = models.ForeignKey(LeagueMatch, on_delete=models.CASCADE, related_name="games")
    lobby_id = models.CharField(max_length=32, unique=True)
    status = models.CharField(max_length=20, blank=True)
    win_camp = models.PositiveSmallIntegerField(default=0)  # 1 blue side, 2 red side, 0 unknown
    blue_kills = models.PositiveSmallIntegerField(default=0)
    red_kills = models.PositiveSmallIntegerField(default=0)
    raw = models.JSONField(default=dict, blank=True)  # full getMatchUrl data
    first_seen = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["first_seen", "pk"]

    @property
    def finished(self):
        return self.status == "result"

    @property
    def winner_side(self):
        return {1: "синяя", 2: "красная"}.get(self.win_camp, "")


class BoardPlayer(models.Model):
    """A player of the CQC Discord server on the roster board. The board is separate from league seasons: it holds
    the teams of the whole server, and the Discord bot takes the rosters from here."""
    discord_id = models.CharField(max_length=24, unique=True, null=True, blank=True)  # null: added on the site by name
    nick = models.CharField(max_length=100)  # from Discord (the bot sync overwrites it)
    site_nick = models.CharField(max_length=32, blank=True)  # set by the player on the site; wins over the Discord nick
    rank = models.PositiveSmallIntegerField(null=True, blank=True)  # Moonton rank_level, one per star
    peak = models.PositiveSmallIntegerField(null=True, blank=True)
    lanes = models.JSONField(default=list, blank=True)
    free_agent = models.BooleanField(default=False)  # the player declared on Discord that they look for a team
    from_bot = models.BooleanField(default=True)
    added_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["nick", "pk"]

    def __str__(self):
        return self.shown_nick

    @property
    def no_nick(self):
        """A player the bot named only by Discord ID (in a roster, but not in the players sync yet)."""
        return bool(self.discord_id) and self.nick == self.discord_id

    @property
    def shown_nick(self):
        if self.site_nick:
            return self.site_nick
        return f"Игрок …{self.discord_id[-4:]}" if self.no_nick else self.nick


class BoardTeam(models.Model):
    key = models.SlugField(max_length=60, unique=True)
    name = models.CharField(max_length=100)
    emoji = models.CharField(max_length=16, blank=True)
    captain = models.ForeignKey(BoardPlayer, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name", "pk"]

    def __str__(self):
        return self.name


class BoardSlot(models.Model):
    """One player in one team: a lane (one player per lane) or a substitute. A player is in at most one team."""
    team = models.ForeignKey(BoardTeam, on_delete=models.CASCADE, related_name="slots")
    player = models.OneToOneField(BoardPlayer, on_delete=models.CASCADE, related_name="slot")
    role = models.CharField(max_length=8, choices=LeaguePlayer.Role.choices)
    order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["order", "pk"]
        constraints = [models.UniqueConstraint(fields=["team", "role"], condition=~models.Q(role="sub"), name="board_one_player_per_lane")]


class BoardLog(models.Model):
    """Every roster change on the board; the newest entry is the board version the bot polls."""
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    text = models.CharField(max_length=300)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at", "-pk"]
