# API лиги для Discord-бота CQC

Все запросы с заголовком `Authorization: Bearer <LEAGUE_API_TOKEN>` (env на Vercel). Без токена или с неверным — `401`.
Если `LEAGUE_API_TOKEN` не задан, API закрыт. Персональные данные — только Discord ID и ники.

| Запрос | Что отдаёт |
|---|---|
| `GET /league/api/state/` | Активный сезон; по каждой лиге: таблица, команды (`captain_discord_id`, `withdrawn` + `withdrawn_at` — команда выбыла из сезона, игроки с `discord_id`), матчи (`id`, `tour`, `scheduled_at` ISO UTC, `status`, счёт, `url`). |
| `GET /league/api/changes/?since=<ISO>` | События матчей после метки, по возрастанию, до 200 за раз. Следующий запрос — с `since=next_since`; `more: true` — есть ещё. Без `since` — с начала. |
| `POST /league/api/identity/` | JSON `{"discord_id","game_id","server_id","nick"}` — подтверждённый игровой аккаунт. Идемпотентно. |
| `POST /league/api/judge/` | Судья из панели Discord: JSON `{"match_id","action","winner_team_id","score_home","score_away","reason","actor_discord_id"}`. Ответ `{"ok":true,"match":{…}}`. |

`identity`: сайт запоминает аккаунт и при входе этого человека через Discord создаёт ему игровой профиль без повторного
ввода ID. Уже заполненный профиль не перезаписывается; ID, занятые другим профилем, не забираются. Если человек уже входил
через Discord, профиль создаётся сразу (`applied: true`).

В `state` у матча также есть `home_ready`, `away_ready` (капитан подтвердил готовность) и `lobby` (создано лобби MLBB).

`judge`: `action` — `forfeit` (техлуз, нужен `winner_team_id` — id команды-победителя из `teams`), `double_forfeit`,
`result` (`score_home`/`score_away`: 2:0, 1:1 или 0:2), `reopen` (отменить результат). `actor_discord_id` — Discord ID судьи:
он должен войти на cqc.kz через Discord и быть организатором или судьёй матчей, иначе `403`. Ошибка правил (неверный счёт,
команда не из матча, сезон завершён) — `400` с текстом в `error`; нет матча — `404`. Действие пишется в журнал матча
от имени этого судьи, как из консоли.

Статусы матча: `scheduled`, `reported`, `disputed`, `confirmed`, `forfeit`, `double_forfeit`.
Действия событий: `ready`, `lineup`, `report`, `accept`, `dispute`, `auto_confirm`, `auto_forfeit`, `auto_double_forfeit`, `judge_result`, `forfeit`, `double_forfeit`, `reopen`, `reschedule_decline_kept`, `time`, `reschedule_request`, `reschedule_agree`, `reschedule_decline`, `reschedule_declined`, `reschedule_closed`.

## Доска составов (/league/board/)

Доска отдельна от сезонов лиги: на ней все команды сервера. Сайт хранит составы, бот присылает игроков и забирает составы.

| Метод | Тело / ответ |
|---|---|
| `PUT /league/api/players/` | `[{"discord_id", "nick", "rank", "peak", "lanes": ["jungle","roam","mid","exp","gold"], "free_agent": bool}]` (или `{"players": [...]}`). `rank`/`peak` — rank_level Moonton. Игроки обновляются по `discord_id`, не удаляются. Ответ `{"ok", "created", "updated"}`. |
| `POST /league/api/roster/import/` | `[{"key", "name", "emoji", "captainId", "slots": {lane: discord_id}, "subs": [discord_id]}]` (или `{"teams": [...]}`). Новая команда создаётся с составом; у существующей обновляются только имя и эмодзи — дальше составы ведёт сайт. `{"key", "deleted": true}` удаляет команду, её игроки становятся свободными. |
| `GET /league/api/roster/?since=<updated_at>` | `{"ok", "changed", "updated_at", "teams": [{"id", "key", "name", "emoji", "captain_discord_id", "slots": {lane: discord_id or null}, "subs": [discord_id], "players": [{"role", "nick", "discord_id"}]}]}`. Если с `since` ничего не менялось — `{"changed": false}` без `teams`. У игроков, добавленных на сайте без Discord ID, `discord_id` = null. `nick` — ник на доске: свой ник, заданный игроком на сайте, если он есть, иначе ник из Discord; смена ника меняет `updated_at`. |
| `PUT /league/api/roster/<key>/` | `{"captain_discord_id", "slots": {lane: discord_id or null}, "subs": [discord_id]}` — весь состав команды после правки в Discord, последняя запись побеждает. Названные игроки уходят из других команд; игроки этой команды, которых нет в теле, становятся свободными, кроме добавленных на сайте без Discord ID (остаются на своей линии, если она свободна, иначе в заменах). В журнал пишется «Discord: …». Ответ `{"ok", "team": <как в GET roster>, "updated_at"}`. |

Права на сайте: организатор и судья (match_manager) меняют все команды; капитан (вход через Discord, его ID = капитан команды) — только свою: берёт игроков из свободных, передаёт капитанство игроку своей команды, добавляет игрока не из списка. До 5 замен.
