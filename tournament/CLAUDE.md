# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

CQC Tournament — Django 5.2 site for an MLBB tournament (team registration, entry-fee review, double-elimination bracket, match day) plus a Telegram bot sharing the same DB. UI, docs and README are in Russian. Windows/PowerShell project; always use the venv interpreter `.\.venv\Scripts\python.exe`.

## Commands

```powershell
.\setup.ps1                     # venv, deps, scripts/init_local.py (.env), migrate, bootstrap, collectstatic
.\start.ps1 / .\stop.ps1        # hidden website (server.py, Waitress :8000) + bot (manage.py run_bot); logs/PIDs in .local/
.\.venv\Scripts\python.exe manage.py check
$env:TOURNAMENT_DEMO_MODE='0'; .\.venv\Scripts\python.exe manage.py test arena --noinput; Remove-Item Env:TOURNAMENT_DEMO_MODE
.\.venv\Scripts\python.exe manage.py test arena.tests.test_brackets            # one module
.\.venv\Scripts\python.exe manage.py test arena.tests.test_brackets.IncompleteBracketTests.<method>
.\.venv\Scripts\python.exe scripts/demo_mode.py on|off   # switch demo/real DB (stop services first)
```

Run tests with `TOURNAMENT_DEMO_MODE=0` (as in README). `test_match_concurrency` is skipped on SQLite — it needs a real PostgreSQL `DATABASE_URL` (row locking). Other management commands: `bootstrap`, `backup_database` (SQLite only), `send_notifications`, `purge_rate_limits`, `run_bot`.

## Environments and databases

- `config/settings.py` loads `.env` (setdefault) then env vars. `config/database.py`: `DATABASE_URL` → PostgreSQL only (pooler-safe: no server-side cursors, no prepared statements, `conn_max_age=0`); otherwise SQLite in `.local/`.
- `TOURNAMENT_DEMO_MODE=1` uses a separate `.local/tournament-demo.sqlite3`; real draft is `.local/tournament.sqlite3`. Demo mode disables real payments/cashier notifications and must never point at the real DB.
- Production (since 2026-11-28): VPS hoster.kz `root@83.141.107.164`, service `cqc-web` (waitress behind nginx + certbot) + local PostgreSQL 17 on the same VPS at https://cqc.kz, real payment mode. Single Telegram bot @CQC_store_bot for tournament and store (webhook `/telegram/webhook/`, `STORE_BOT_TOKEN` unset). Vercel hosting and Supabase are gone (Vercel only still serves the DNS zone). Minute tick: `cqc-tick.timer`. Deploys are manual; migrations are run separately, never from a request. See `docs/VERCEL_DEPLOYMENT.md` (section «Переезд на VPS»), `docs/TELEGRAM_WEBHOOK.md`.

## Architecture (single app `arena/`)

Views are thin; business rules live in `*_services.py` modules and are enforced server-side with `transaction.atomic` + `select_for_update` (state transitions must stay race-safe on PostgreSQL).

- **Registration/roster**: `team_services.py`/`team_views.py` (draft → submit, invite tokens, role changes, return-to-draft), `roster_recovery.py` (organizer withdraws a participant; old participation archived, not deleted).
- **Payments**: `services.py` — fee per paid participant, statuses pending/review/confirmed/rejected, `PaymentAudit` journal, optional bank operation id (unique when given), one-click and bulk confirmation (`approve_all_in_review`), automatic team admission once every fee is confirmed (`admit_if_ready`), team admission checks (`registration_errors`). `providers.py` is the payment-provider boundary: only manual Kaspi Pay link + human review; no automatic bank verification.
- **Telegram**: `telegram.py` (cashier review flow driven by the `Outbox` table, `TelegramReviewSession`, `BotState` offset), `telegram_auth.py` (site login via bot challenge), `telegram_webhook.py` (hosted mode). Event notifications: `notifications.py`/`notification_models.py`, sent by `send_notifications`, gated by `EVENT_TELEGRAM_ENABLED`.
- **Bracket & matches**: `bracket.py` (double elimination padded to power of two, deterministic byes, overwriting played results is blocked), `match_services.py`/`match_views.py` (ready check, lobby, reports to judge, tech losses, corrections with `MatchAudit`, stale-form protection).
- **Game accounts**: `game_accounts.py`, `game_lookup.py` (MLBB nickname lookup provider, disabled by default), `account_disputes.py`.
- **Other**: `rules.py`/`rule_models.py` (rules acceptance), `rate_limits.py` (DB-backed `RateLimitBucket`, multi-instance safe), `context_processors.py` (global tournament context — single `Tournament`, first by pk).
- Tests in `arena/tests/` mock Telegram; no real messages or payments are sent.

## Domain constraints

- Tournament parameters lock once rosters/payments exist; registration can't be bypassed server-side when closed. Values not confirmed by the organizer render as «Уточняется» — don't invent rules (see `docs/TOURNAMENT_RULES_DRAFT.md`, not official).
- Financial history is never deleted: rejections/withdrawals archive; refunds are manual.
- Personal participant URLs are secrets; keep them out of logs. Never copy `.local/`, `.env`, DBs or `artifacts/` into deployments.
- Related project `cqcstore` must not be modified.
