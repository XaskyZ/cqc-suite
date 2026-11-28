import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

export const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');

// Читает файлы вида `KEY = "value"` / `KEY=value`; ключи приводятся к верхнему регистру.
function parseEnvFile(name) {
  const file = path.join(ROOT, name);
  if (!fs.existsSync(file)) return {};
  const vars = {};
  for (const line of fs.readFileSync(file, 'utf8').split(/\r?\n/)) {
    const m = line.match(/^\s*([A-Za-z_][\w]*)\s*=\s*(.*?)\s*$/);
    if (!m || line.trim().startsWith('#')) continue;
    vars[m[1].toUpperCase()] = m[2].replace(/^(['"])(.*)\1$/, '$2');
  }
  return vars;
}

const fileVars = { ...parseEnvFile('bottoken.env'), ...parseEnvFile('.env') };
const get = (key) => process.env[key] || fileVars[key] || undefined;
const channelIds = (key) => (get(key) ?? '').split(',').map(id => id.trim()).filter(Boolean);

export const config = {
  discordToken: get('DISCORD_TOKEN') ?? get('TOKEN'),
  // Пусто → владелец приложения в Discord Developer Portal.
  ownerIds: (get('OWNER_ID') ?? '').split(',').map((s) => s.trim()).filter(Boolean),
  // Сервер для команд из ЛС, если бот состоит в нескольких.
  guildId: get('GUILD_ID'),
  // Домашний сервер (CQC): все функции бота работают только на нём, на остальных — только /объявление.
  homeGuildId: get('HOME_GUILD_ID') ?? get('GUILD_ID') ?? '1555337196691652669',
  leagueApiToken: get('LEAGUE_API_TOKEN'), // Bearer для API лиги cqc.kz (судейская панель)
  // Канал логов; пусто → первый текстовый канал, в имени которого есть «логи».
  logChannelId: get('LOG_CHANNEL_ID'),
  // Explicit publication destinations; omitted means the original name-based discovery.
  patchChannelIds: channelIds('PATCH_CHANNEL_IDS'),
  metaChannelIds: channelIds('META_CHANNEL_IDS'),
  archivedChannelIds: channelIds('ARCHIVED_CHANNEL_IDS'),
  ticketStaffChannelIds: channelIds('TICKET_STAFF_CHANNEL_IDS'),
  ticketLogChannelIds: channelIds('TICKET_LOG_CHANNEL_IDS'),
  model: get('CLAUDE_MODEL') ?? 'claude-sonnet-5-5',
  oauthToken: get('CLAUDE_CODE_OAUTH_TOKEN'),
  // CLAUDE_ENABLED=0 — выключает все вызовы Claude (ответы на упоминания, патчи, Telegram).
  claudeEnabled: get('CLAUDE_ENABLED') !== '0',
  // Обёртка над входом Moonton по коду из игры (анкеты фри агентов).
  mlAccountApi: (get('ML_ACCOUNT_API') ?? 'https://arena.rone.dev/api').replace(/\/+$/, ''),
  // Прямой вход по коду — тот же API, что у официального сайта mobilelegends.com (основной путь;
  // Rone Arena — запасной). 'off' — отключить прямой путь.
  mlMoontonApi: (get('ML_MOONTON_API') ?? 'https://sg-api.mobilelegends.com').replace(/\/+$/, ''),
  // Ключ подписи GMS для карьерной статистики; пусто — запрос без подписи (решаем после живого теста).
  mlGmsKey: get('ML_GMS_KEY') || null,
};
