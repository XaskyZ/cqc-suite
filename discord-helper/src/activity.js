/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
// Учёт активности: дневная статистика, стрики, титулы, достижения, тиммейты по войсу.
// Чистая логика без Discord — её вызывает levels.js при начислении опыта. Карточки — activitycard.js,
// еженедельные итоги и статистика штаба — activityjobs.js.
import fs from 'node:fs';
import path from 'node:path';
import { ROOT } from './config.js';

const FILE = path.join(ROOT, 'data', 'activity-days.json');
export const TZ = 'Asia/Almaty';
const KEEP_DAYS = 400;
export const STREAK_VOICE_MIN = 10; // столько минут войса засчитывают день в стрик
const STREAK_STEP = 0.02;
const STREAK_MAX_DAYS = 10; // бонус растёт до +20%
export const STREAK_MILESTONES = [3, 7, 14, 30, 50, 100, 200, 365];
const DAY = 86_400_000;

// ---------- время (Алматы) ----------

const dateFmt = new Intl.DateTimeFormat('en-CA', { timeZone: TZ });
const hourFmt = new Intl.DateTimeFormat('en-GB', { timeZone: TZ, hour: '2-digit', hourCycle: 'h23' });
export const dayKey = (now = Date.now()) => dateFmt.format(new Date(now));
export const hourOf = (now = Date.now()) => Number(hourFmt.format(new Date(now))) % 24;
export function shiftDay(key, days) {
  const d = new Date(`${key}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() + days);
  return d.toISOString().slice(0, 10);
}
/** Понедельник недели (ключ дня) для даты. */
export function weekStart(key) {
  const wd = new Date(`${key}T00:00:00Z`).getUTCDay(); // 0 = вс
  return shiftDay(key, -((wd + 6) % 7));
}
export const monthOf = (key) => key.slice(0, 7);

// ---------- титулы (вместо ролей уровней) ----------

export const TITLES = [
  [0, 'Гость', 0x95a5a6], [1, 'Новичок', 0x95a5a6], [5, 'Завсегдатай', 0x2ecc71], [10, 'Свой человек', 0x1abc9c],
  [15, 'Активист', 0x3498db], [20, 'Душа чата', 0x9b59b6], [30, 'Легенда чата', 0xf1c40f], [40, 'Хранитель CQC', 0xe67e22],
  [50, 'Феникс', 0xe74c3c], [75, 'Бессмертный феникс', 0xff7eb6], [100, 'Абсолют', 0xffd76a],
];
export function titleFor(level) {
  let t = TITLES[0];
  for (const row of TITLES) if (level >= row[0]) t = row;
  return { level: t[0], name: t[1], color: t[2] };
}
export const nextTitle = (level) => TITLES.find(([lvl]) => lvl > level) ?? null;

// ---------- профиль активности пользователя ----------

/** Дополняет запись пользователя из levels.json полями учёта (идемпотентно). */
export function ensureUser(u) {
  u.streak ??= { count: 0, best: 0, last: '' };
  u.hours ??= Array(24).fill(0);
  u.channels ??= {};
  u.buddies ??= {};
  u.achievements ??= {};
  u.fullMin ??= 0;
  u.lastActive ??= 0;
  // источники опыта с момента запуска учёта; base — XP, накопленный до него
  u.src ??= { voice: 0, msg: 0, admin: 0, base: u.xp ?? 0, since: Date.now() };
  return u;
}

/** Текущий стрик, если он ещё жив (активность сегодня или вчера), иначе 0. */
export function liveStreak(u, today) {
  const s = u.streak;
  if (!s?.count) return 0;
  return s.last === today || s.last === shiftDay(today, -1) ? s.count : 0;
}

export const streakMult = (u, today) => 1 + STREAK_STEP * Math.min(liveStreak(u, today), STREAK_MAX_DAYS);

/** Засчитать день в стрик. Возвращает новый счёт, если он вырос сегодня, иначе null. */
export function creditDay(u, today) {
  const s = u.streak;
  if (s.last === today) return null;
  s.count = s.last === shiftDay(today, -1) ? s.count + 1 : 1;
  s.best = Math.max(s.best, s.count);
  s.last = today;
  return s.count;
}

// ---------- дневная статистика ----------

let days = null;
let dirty = false;

function loadDays() {
  if (days) return days;
  try {
    days = JSON.parse(fs.readFileSync(FILE, 'utf8'));
  } catch {
    days = {};
  }
  days.guilds ??= {};
  days.weekly ??= {};
  return days;
}

export function saveDays(force = false) {
  if (!days || (!dirty && !force)) return;
  fs.mkdirSync(path.dirname(FILE), { recursive: true });
  fs.writeFileSync(`${FILE}.tmp`, JSON.stringify(days));
  fs.renameSync(`${FILE}.tmp`, FILE);
  dirty = false;
}

/** Состояние недельного цикла сервера (последняя неделя итогов, снимок рангов MLBB). */
export function weeklyState(guildId) {
  return (loadDays().weekly[guildId] ??= { lastWeek: '', lastMonth: '', rankSnap: {}, winners: [] });
}
export const markDirty = () => { dirty = true; };

function bucket(guildId, key, userId) {
  const g = (loadDays().guilds[guildId] ??= {});
  const d = (g[key] ??= {});
  dirty = true;
  return (d[userId] ??= { m: 0, v: 0, x: 0 });
}

export function pruneDays(today = dayKey()) {
  const cut = shiftDay(today, -KEEP_DAYS);
  for (const g of Object.values(loadDays().guilds)) for (const k of Object.keys(g)) if (k < cut) { delete g[k]; dirty = true; }
}

/** Сумма за дни [from, to] включительно: Map userId → {m, v, x, days}. */
export function periodStats(guildId, from, to) {
  const out = new Map();
  for (const [k, users] of Object.entries(loadDays().guilds[guildId] ?? {})) {
    if (k < from || k > to) continue;
    for (const [id, b] of Object.entries(users)) {
      const s = out.get(id) ?? { m: 0, v: 0, x: 0, days: 0 };
      s.m += b.m; s.v += b.v; s.x += b.x; s.days += 1;
      out.set(id, s);
    }
  }
  return out;
}

/** По дням для одного пользователя: { 'YYYY-MM-DD': {m,v,x} } — для хитмапа. */
export function userDays(guildId, userId) {
  const out = {};
  for (const [k, users] of Object.entries(loadDays().guilds[guildId] ?? {})) if (users[userId]) out[k] = users[userId];
  return out;
}

/** Ряд по серверу за последние n дней: [{day, m, v, active}] — для графиков штаба. */
export function serverSeries(guildId, n, today = dayKey()) {
  const g = loadDays().guilds[guildId] ?? {};
  return Array.from({ length: n }, (_, i) => {
    const day = shiftDay(today, i - n + 1);
    const users = Object.values(g[day] ?? {});
    return { day, m: users.reduce((s, b) => s + b.m, 0), v: users.reduce((s, b) => s + b.v, 0), active: users.length };
  });
}

// ---------- запись событий ----------

/** Сообщение, за которое начислен опыт. Возвращает { streak } — новый стрик, если день засчитан впервые. */
export function recordMessage(guildId, userId, u, { channelId, xp, now = Date.now() }) {
  ensureUser(u);
  const today = dayKey(now);
  const b = bucket(guildId, today, userId);
  b.m += 1; b.x += xp;
  u.hours[hourOf(now)] += 1;
  if (channelId) u.channels[channelId] = (u.channels[channelId] ?? 0) + 1;
  u.lastActive = now;
  return { streak: creditDay(u, today) };
}

/**
 * Минута в войсе (≥2 активных в канале). partners — кто был в том же канале, partySize — сколько активных.
 * Возвращает { streak, todayVoice }.
 */
export function recordVoiceMinute(guildId, userId, u, { xp, partners = [], partySize = 0, now = Date.now() }) {
  ensureUser(u);
  const today = dayKey(now);
  const b = bucket(guildId, today, userId);
  b.v += 1; b.x += xp;
  for (const p of partners) if (p !== userId) u.buddies[p] = (u.buddies[p] ?? 0) + 1;
  if (partySize >= 5) u.fullMin += 1;
  u.lastActive = now;
  const streak = b.v >= STREAK_VOICE_MIN ? creditDay(u, today) : null;
  return { streak, todayVoice: b.v };
}

/** Топ-N тиммейтов по минутам в войсе: [[id, minutes]]. */
export const topBuddies = (u, n = 3) => Object.entries(u.buddies ?? {}).sort((a, b) => b[1] - a[1]).slice(0, n);
export const favoriteChannel = (u) => Object.entries(u.channels ?? {}).sort((a, b) => b[1] - a[1])[0]?.[0] ?? null;
/** Час, когда человек пишет чаще всего (или null). */
export function peakHour(u) {
  const h = u.hours ?? [];
  const max = Math.max(0, ...h);
  return max ? h.indexOf(max) : null;
}

// ---------- достижения ----------

const sumHours = (u, from, to) => (u.hours ?? []).slice(from, to + 1).reduce((s, n) => s + n, 0);

// glyph — символ из DejaVu (рисуется на карточке), emoji — для сообщений в Discord.
export const ACHIEVEMENTS = [
  { id: 'first_steps', name: 'Первые шаги', desc: '10 сообщений', glyph: '✎', emoji: '✍️', check: (u) => u.msgCount >= 10 },
  { id: 'chatter', name: 'Болтун', desc: '500 сообщений', glyph: '✉', emoji: '💬', check: (u) => u.msgCount >= 500 },
  { id: 'voice_10', name: 'Голос CQC', desc: '10 часов в войсе', glyph: '♪', emoji: '🎙️', check: (u) => u.voiceMinutes >= 600 },
  { id: 'voice_100', name: 'Живёт в войсе', desc: '100 часов в войсе', glyph: '♫', emoji: '🎧', check: (u) => u.voiceMinutes >= 6000 },
  { id: 'marathon', name: 'Марафонец', desc: '5 часов войса за день', glyph: '◷', emoji: '⏳', check: (u, c) => (c.todayVoice ?? 0) >= 300 },
  { id: 'night_owl', name: 'Сова', desc: '30 сообщений с 01:00 до 05:00', glyph: '☾', emoji: '🦉', check: (u) => sumHours(u, 1, 4) >= 30 },
  { id: 'early_bird', name: 'Жаворонок', desc: '30 сообщений с 06:00 до 09:00', glyph: '☀', emoji: '🌅', check: (u) => sumHours(u, 6, 8) >= 30 },
  { id: 'streak_7', name: 'Неделя огня', desc: 'стрик 7 дней', glyph: '7', emoji: '🔥', check: (u) => (u.streak?.best ?? 0) >= 7 },
  { id: 'streak_30', name: 'Месяц огня', desc: 'стрик 30 дней', glyph: '30', emoji: '🔥', check: (u) => (u.streak?.best ?? 0) >= 30 },
  { id: 'streak_100', name: 'Вечный огонь', desc: 'стрик 100 дней', glyph: '100', emoji: '☄️', check: (u) => (u.streak?.best ?? 0) >= 100 },
  { id: 'social', name: 'Душа компании', desc: 'войс с 20 разными людьми', glyph: '☺', emoji: '🫂', check: (u) => Object.keys(u.buddies ?? {}).length >= 20 },
  { id: 'full_party', name: 'Фулл пати', desc: '1 час в войсе впятером и больше', glyph: '⚔', emoji: '⚔️', check: (u) => (u.fullMin ?? 0) >= 60 },
  { id: 'veteran', name: 'Ветеран', desc: '90 дней на сервере', glyph: '♜', emoji: '🛡️', check: (u, c) => Boolean(c.joinedAt) && c.now - c.joinedAt >= 90 * DAY },
  { id: 'mythic', name: 'Мифик', desc: 'ранг Мифический в MLBB', glyph: '◆', emoji: '💎', check: (u, c) => (c.gameRank ?? 0) >= 136 },
  { id: 'top_week', name: 'Актив недели', desc: 'топ-3 активности за неделю', glyph: '♛', emoji: '👑', check: () => false }, // выдаётся итогами недели
];
export const ACHIEVEMENT = Object.fromEntries(ACHIEVEMENTS.map((a) => [a.id, a]));

/** Проверить и записать новые достижения. Возвращает список только что полученных. */
export function checkAchievements(u, ctx = {}) {
  ensureUser(u);
  const now = ctx.now ?? Date.now();
  const fresh = [];
  for (const a of ACHIEVEMENTS) {
    if (u.achievements[a.id]) continue;
    if (a.check(u, { ...ctx, now })) { u.achievements[a.id] = now; fresh.push(a); }
  }
  return fresh;
}

/** Выдать достижение вручную (итоги недели). true — если новое. */
export function grantAchievement(u, id, now = Date.now()) {
  ensureUser(u);
  if (u.achievements[id]) return false;
  u.achievements[id] = now;
  return true;
}

export const _test = { reset: () => { days = { guilds: {}, weekly: {} }; dirty = false; } };
