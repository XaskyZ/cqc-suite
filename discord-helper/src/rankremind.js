/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
import { Events } from 'discord.js';
import fs from 'node:fs';
import path from 'node:path';
import { ROOT } from './config.js';
import { loadProfiles } from './verify.js';
import { gdata } from './levels.js';
import { rankName } from './mlaccount.js';

const FILE = path.join(ROOT, 'data', 'rankremind.json');
const VERIFY_CHANNEL_ID = '1572334360378740751';
const DAY = 86400000;
const WEEK = 7 * DAY;
const USER_COOLDOWN = 14 * DAY;
const MAX_PER_RUN = 60;
const SEND_DELAY_MS = 1500;
const TZ = 'Asia/Almaty';

let cache = null;
export function loadState() {
  if (cache) return cache;
  try { cache = JSON.parse(fs.readFileSync(FILE, 'utf8')); } catch { cache = {}; }
  cache.lastWeek ??= null;
  cache.lastSent ??= {};
  return cache;
}
function saveState() {
  try {
    fs.mkdirSync(path.dirname(FILE), { recursive: true });
    fs.writeFileSync(FILE + '.tmp', JSON.stringify(cache, null, 2));
    fs.renameSync(FILE + '.tmp', FILE);
  } catch (err) { console.error('[rankremind] ошибка записи:', err); }
}

/** Локальные части времени в Asia/Almaty. */
export function almatyParts(now) {
  const p = Object.fromEntries(new Intl.DateTimeFormat('en-US', {
    timeZone: TZ, year: 'numeric', month: '2-digit', day: '2-digit',
    hour: '2-digit', minute: '2-digit', hourCycle: 'h23', weekday: 'short',
  }).formatToParts(new Date(now)).map((x) => [x.type, x.value]));
  return { y: +p.year, m: +p.month, d: +p.day, hour: +p.hour, minute: +p.minute, sunday: p.weekday === 'Sun' };
}

/** ISO-неделя вида «2026-W47» по локальной дате Алматы. */
export function isoWeekKey(now) {
  const { y, m, d } = almatyParts(now);
  const t = new Date(Date.UTC(y, m - 1, d));
  const dow = t.getUTCDay() || 7;
  t.setUTCDate(t.getUTCDate() + 4 - dow);
  const yStart = Date.UTC(t.getUTCFullYear(), 0, 1);
  const week = Math.ceil(((t - yStart) / DAY + 1) / 7);
  return `${t.getUTCFullYear()}-W${String(week).padStart(2, '0')}`;
}

/** Воскресенье, 18:00 и позже, и на этой неделе ещё не запускались. */
export function shouldRun(state, now) {
  const p = almatyParts(now);
  return p.sunday && p.hour >= 18 && state.lastWeek !== isoWeekKey(now);
}

export function isStale(profile, now) {
  return !!profile.needsRefresh || !(now - (profile.at ?? 0) <= WEEK);
}

/** Возвращает [{ userId, profile, days }] — активные, с устаревшими данными, вне кулдауна. */
export function pickTargets(profiles, users, state, now) {
  const out = [];
  for (const [userId, profile] of Object.entries(profiles ?? {})) {
    if (!isStale(profile, now)) continue;
    const last = users?.[userId]?.lastActive ?? 0;
    if (!(now - last <= WEEK)) continue;
    if (now - (state.lastSent?.[userId] ?? 0) < USER_COOLDOWN) continue;
    out.push({ userId, profile, days: profile.at ? Math.max(1, Math.floor((now - profile.at) / DAY)) : null });
  }
  return out;
}

export function buildMessage(profile, days) {
  const rank = profile.rank != null ? (rankName(profile.rank) ?? `уровень ${profile.rank}`) : null;
  const who = `**${profile.nick ?? 'твой аккаунт'}**${rank ? ` (${rank})` : ''}`;
  const age = days ? `Данные о нём не обновлялись уже ${days} дн.` : 'Данные о нём давно не обновлялись.';
  return {
    content: `Привет! У тебя в игре ${who}. ${age}\n`
      + `Загляни в <#${VERIFY_CHANNEL_ID}> и нажми «🔄 Обновить ранг» (всё так же, по коду из игры) — `
      + 'тогда роль ранга, карточка /профиль и топы будут актуальными.',
    allowedMentions: { parse: [] },
  };
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function runOnce(client, now = Date.now()) {
  const state = loadState();
  state.lastWeek = isoWeekKey(now);
  saveState();
  const guild = client.guilds.cache.first();
  if (!guild) return;
  const targets = pickTargets(loadProfiles(), gdata(guild.id).users, state, now);
  let sent = 0;
  for (const t of targets) {
    if (sent >= MAX_PER_RUN) break;
    const member = await guild.members.fetch(t.userId).catch(() => null);
    if (!member || member.user.bot) continue;
    if (sent > 0) await sleep(SEND_DELAY_MS);
    sent++;
    state.lastSent[t.userId] = now;
    await member.send(buildMessage(t.profile, t.days)).catch(() => {});
  }
  saveState();
  console.log(`[rankremind] отправлено напоминаний: ${sent}`);
}

export function registerRankRemind(client) {
  client.once(Events.ClientReady, () => {
    let busy = false;
    setInterval(async () => {
      if (busy || !shouldRun(loadState(), Date.now())) return;
      busy = true;
      try { await runOnce(client); } catch (err) { console.error('[rankremind]', err); }
      busy = false;
    }, 10 * 60 * 1000);
  });
}

export const _internal = { pickTargets, shouldRun, isoWeekKey, buildMessage, isStale };
