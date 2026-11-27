# CQC Suite

© 2026 XaskyZ. Три проекта: `discord-helper`, `tournament`, `cqcstore`.

## discord-helper — Discord-бот (Node.js 22+)

```sh
cd discord-helper
npm install
# .env: DISCORD_TOKEN=..., опционально CLAUDE_CODE_OAUTH_TOKEN, GUILD_ID, HOME_GUILD_ID, OWNER_ID
npm start
```

Тесты: `node --test tests/*.test.mjs`

## tournament — сайт турнира + Telegram-бот (Python 3.13, Django)

```powershell
cd tournament
copy .env.example .env   # заполнить DJANGO_SECRET_KEY, TELEGRAM_BOT_TOKEN
.\setup.ps1
.\start.ps1               # http://127.0.0.1:8000/, остановка: .\stop.ps1
```

Вручную: `python server.py` и `python manage.py run_bot` в двух терминалах.
Тесты: `python manage.py test`

## cqcstore — магазин-прототип + Telegram-бот (Node.js 22.13+)

```sh
cd cqcstore
npm ci
npm run dev
# бот: .env.bot.local с TELEGRAM_BOT_TOKEN=..., затем
npm run bot:dev
```

Тесты: `node --test tests/*.test.mjs`
