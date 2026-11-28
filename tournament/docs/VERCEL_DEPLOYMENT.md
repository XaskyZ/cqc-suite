# Публичная тестовая версия

Адрес: https://cqc.kz (www.cqc.kz → cqc.kz; резервный https://cqc-tournament.vercel.app). Домен на hoster.kz до 09.11.2027, NS — Vercel DNS; `PUBLIC_BASE_URL=https://cqc.kz`, Telegram webhook — `https://cqc.kz/telegram/webhook/` (с 09.11.2026, deployment `dpl_6bcCSTtCSxhokjXYhfFdAMtMrvsD`).

Обновление матчевого процесса от 8 ноября 2026: deployment `dpl_EyxLqqJAqi9yYsnKk11Wuf5WBot7`, READY. Применены миграции 0009–0011. Перед ними сохранён приватный согласованный снимок данных 24 таблиц; это снимок строк, не замена полноценного резервного копирования PostgreSQL со схемой. Существующие записи сохранены. Публичные страницы и защищённые разделы организатора проверены после публикации. [Новые действия](MATCH_DAY.md).

9 ноября 2026: `TOURNAMENT_DEMO_MODE=0` (deployment `dpl_7aayZyb4xgcKrkaXv7CLWRU83FCM`, миграция 0012). Загружен реальный черновик турнира; регистрация закрыта, пока организатор не подтвердит условия в админке. Снимок базы до переключения: `.local/backups/cloud-before-real-20261109T105602Z.json.gz`. Ранее (8 ноября): демонстрационный режим. Вход через Telegram и сбор команд доступны. Тестовые условия не являются утверждённым регламентом.

## Размещение

Отдельный проект Vercel `cqc-tournament` в `araki-s-team`, Python 3.12 / Django. Отдельный бесплатный Supabase `cqc-tournament-preview` в `eu-central-1`. Другие проекты Supabase и `cqcstore` не изменялись.

База подключена через transaction pooler с TLS; prepared statements, server-side cursors и постоянные Django-соединения отключены. Роль `cqc_tournament_app` использует собственную схему `tournament`, закрытую для Supabase `anon` и `authenticated`. Браузер обращается только к Django, ключей БД в клиентском коде нет.

Перенесены только настройки демонстрационного турнира. Локальные игроки, команды, платежи, сессии и пароли не копировались. Создан новый организатор: доступ хранится в `.local/cloud-admin-access.txt`.

Переменные Vercel помечены sensitive. Деплой собран из разрешённых исходников в отдельной папке: `.env`, `.local`, базы, резервные копии и артефакты не загружаются. Дополнительная защита — `.vercelignore`.

## Telegram

Включён HTTPS webhook `/telegram/webhook/`, секретный заголовок, одна одновременная доставка, очередь Telegram сохранена. Локальный polling остановлен. Маркер `.local/cloud-webhook.json` заставляет `start.ps1` пропускать локальный бот. Telegram-вход следует начинать на публичном адресе.

Не запускайте polling одновременно с webhook. Возврат к локальному режиму требует отдельного переключения и проверки очереди; удаление маркера само по себе не переносит бот. [Подробности](TELEGRAM_WEBHOOK.md).

## Проверки

- Vercel READY, главная и CSS дают HTTP 200 без входа в Vercel.
- Публичные страницы проверены на 390 и 1440 px: переполнений, ошибок JS и неудачных загрузок не обнаружено.
- Организатор закрыт для гостей; `.env`, локальные доступы и приватные артефакты дают 404.
- Telegram-запрос создан и отменён через браузер с CSRF и защищёнными cookie. Нет webhook-secret — 403; неправильный update с правильным секретом — 400.
- Telegram подтвердил webhook; очередь пуста, ошибок доставки нет. Вход реального человека через переписку с ботом пока не проверен; тестовые сообщения не отправлялись.
- SQLite: 237 тестов, 235 PASS и 2 PostgreSQL-only skip. На реальном PostgreSQL прошли 15 выбранных проверок, включая обе конкурентные; временные QA-базы удалены.

## Фоновые задачи (cron)

Vercel Cron не используется: на тарифе Hobby он запускается не чаще раза в сутки. С 20.11.2026 раз в минуту тик
запускает планировщик Supabase (`pg_cron` + `pg_net`, задача `cqc-tick`, владелец — роль `postgres`):

```sql
select jobid, jobname, schedule, active from cron.job;                        -- задача
select status, start_time from cron.job_run_details order by start_time desc limit 5;
select status_code, content from net._http_response order by created desc limit 5;  -- ответы сайта
select cron.unschedule('cqc-tick');                                            -- отключить
```

Прежний crontab на VPS 92.38.49.246 (`/opt/cqc/store-tick.sh`) остался, но с VPS адреса Vercel недоступны
(сеть провайдера), поэтому он не срабатывает. Тик идемпотентен, двойной вызов безопасен.

Запрос — `POST https://cqc.kz/store/cron/tick/` с заголовком `X-CQC-Cron` (значение задано в `STORE_CRON_SECRET`, раньше выводилось из `STORE_BOT_TOKEN`,
копия — `/opt/cqc/store-cron.secret` на VPS). Ответ сайта содержит JSON по каждой части:
- `league`: автоподтверждение результатов через 2 часа, напоминания за 24 ч / 2 ч / 15 мин, тревога судье;
- `reminded`, `expired`, `stale`: магазин;
- `tournament`: уведомления турнира.

Части изолированы (`store/cron.py`, `_part`): сбой одной даёт `"failed"` в её поле, остальные отрабатывают.
Лига идёт первой.

## Обновление и ограничения

Исходники автоматически не публикуются: нужен новый Vercel deployment. Миграции выполняются отдельно с проверкой `DATABASE_URL`, никогда из HTTP-обработчика. Локальную SQLite в Vercel не загружать.

До реального приёма взносов нужны утверждённые условия, банковский тест, отдельный обработчик финансовой очереди, мониторинг и резервные копии PostgreSQL. `backup_database` поддерживает только локальную SQLite. Расписание очистки сессий, истёкших лимитов и старых webhook receipts пока не установлено. Бесплатные сервисы ограничивают ресурсы; неактивная база может приостанавливаться.

Источники: [Django на Vercel](https://vercel.com/docs/frameworks/full-stack/django), [подключения Supabase](https://supabase.com/docs/guides/database/connecting-to-postgres).

## Переезд на VPS и единый Telegram-бот (с 28.11.2026)

Сайт больше не на Vercel. `cqc.kz` и `www` (A-записи в Vercel DNS) ведут на VPS hoster.kz `83.141.107.164`
(Ubuntu 24.04, 1 vCPU / 1 ГБ + 2 ГБ swap). Код: `/opt/cqc/app` (`git archive HEAD`), venv `/opt/cqc/venv`,
переменные `/opt/cqc/prod.env` (LF-переводы строк!), служба `cqc-web` (waitress на 127.0.0.1:8000 за nginx,
TLS — certbot). База — локальный PostgreSQL 17 на VPS (БД `cqc`, роль `cqc_app`, схема `tournament`), перенесена из Supabase 28.11.2026;
ежедневный дамп `/etc/cron.daily/cqc-db-backup` → `/var/backups/cqc` (14 дней). Тик — systemd-таймер `cqc-tick.timer` раз в минуту
(`/opt/cqc/tick.sh` шлёт POST на `127.0.0.1:8000/store/cron/tick/` с `X-CQC-Cron`). Supabase, проект Vercel и копии на старом VPS удалены.
В `/etc/gai.conf` включён приоритет IPv4: IPv6 на VPS нет, а Python иначе ловит таймаут к api.telegram.org.

Выкатка: `git archive --format=tar.gz HEAD | ssh root@83.141.107.164 "tar -xzf - -C /opt/cqc/app"`, затем на сервере
`pip install -r requirements.txt`, `collectstatic`, (миграции — только по согласованию), `systemctl restart cqc-web`.

Турнир и магазин работают через одного бота **@CQC_store_bot**: `TELEGRAM_BOT_TOKEN` — его токен,
`STORE_BOT_TOKEN` не задан (магазин внутри бота турнира, webhook один — `/telegram/webhook/`).
`/start shop` и `/start ref_<id>` уходят в магазин, остальное — турниру. У @cqc_tournamentbot и @cqcstore_bot
webhook снят. `STORE_CRON_SECRET` хранит прежнее значение `X-CQC-Cron`.
Вход через Discord отключён (`DISCORD_CLIENT_*` не заданы — кнопка скрыта); автовыдача Smile One выключена (`SMILEONE_*` не заданы), коины выдаются вручную.
