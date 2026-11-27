/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
// Опыт и уровни + учёт активности: XP за сообщения и войс, стрики, титулы, достижения,
// канал «активность» с живым топом, команды /активность, /топ, /опыт.
// Данные — data/levels.json (XP и профиль активности), дневная статистика — activity.js.
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import {
  AttachmentBuilder, ChannelType, EmbedBuilder, Events, MessageFlags, PermissionFlagsBits, SlashCommandBuilder,
} from 'discord.js';
import { ROOT } from './config.js';
import { publicationEnabled } from './publication-channels.js';
import {
  ACHIEVEMENTS, STREAK_MILESTONES, checkAchievements, dayKey, ensureUser, liveStreak, monthOf, nextTitle, periodStats,
  pruneDays, recordMessage, recordVoiceMinute, saveDays, shiftDay, streakMult, TITLES, titleFor, weekStart,
} from './activity.js';
import { loadProfiles } from './verify.js';

const FILE = path.join(ROOT, 'data', 'levels.json');
const EPHEMERAL = MessageFlags.Ephemeral;
const NO_PINGS = { parse: [] };

// ---------- константы ----------

const MSG_XP_MIN = 15;
const MSG_XP_MAX = 25;
const MSG_COOLDOWN_MS = 60_000;
const MSG_MIN_LEN = 5;
const SKIP_CHANNEL_PARTS = ['флуд', 'команды-ботов'];

const VOICE_XP = 5; // за минуту
const VOICE_TICK_MS = 60_000;
const VOICE_LONG_MS = 3 * 60 * 60 * 1000; // после 3 ч непрерывной сессии — ×0.5
const VOICE_LONG_MULT = 0.5;
const VOICE_DAILY_CAP = 1500;
const TZ = 'Asia/Almaty';

export const BOOST_MULT = 1.5;
const SAVE_MS = 30_000;
const LB_REFRESH_MS = 30 * 60 * 1000;
const ANNOUNCE_EVERY = 5; // объявлять каждый 5-й уровень (и смену титула)
export const ACTIVITY_CHANNEL = 'активность';

// ---------- формула уровней (MEE6) ----------

/** XP на переход с уровня L на L+1. */
const stepXp = (L) => 5 * L * L + 50 * L + 100;
/** Суммарный XP, нужный для достижения уровня L. */
const xpForLevel = (L) => (5 * (L - 1) * L * (2 * L - 1)) / 6 + 25 * L * (L - 1) + 100 * L;
export function levelFromXp(xp) {
  let L = 0;
  let rest = Math.max(0, xp);
  while (rest >= stepXp(L)) { rest -= stepXp(L); L++; }
  return L;
}
/** Прогресс внутри уровня: { level, into, need }. */
export function progress(xp) {
  const level = levelFromXp(xp);
  return { level, into: xp - xpForLevel(level), need: stepXp(level) };
}

// ---------- хранение ----------

let cache = null;
let dirty = false;

function load() {
  if (cache) return cache;
  try {
    cache = JSON.parse(fs.readFileSync(FILE, 'utf8'));
  } catch {
    cache = { guilds: {} };
  }
  cache.guilds ??= {};
  return cache;
}

function save() {
  if (!cache) return;
  fs.mkdirSync(path.dirname(FILE), { recursive: true });
  const tmp = `${FILE}.tmp`;
  fs.writeFileSync(tmp, JSON.stringify(cache));
  fs.renameSync(tmp, FILE);
  dirty = false;
}

function saveIfDirty() {
  try {
    if (dirty) save();
    saveDays();
  } catch (err) { console.error('[levels] ошибка записи:', err); }
}
export const markLevelsDirty = () => { dirty = true; };

export function gdata(guildId) {
  return (load().guilds[guildId] ??= { users: {}, lb: { channelId: null, messageId: null }, info: { channelId: null, messageId: null } });
}

export function udata(guildId, userId) {
  const g = gdata(guildId);
  return ensureUser(g.users[userId] ??= { xp: 0, msgCount: 0, voiceMinutes: 0, lastMsgAt: 0, lastHash: '', dailyVoice: { date: '', xp: 0 } });
}

// ---------- утилиты ----------

const todayAlmaty = (now = Date.now()) => new Intl.DateTimeFormat('en-CA', { timeZone: TZ }).format(new Date(now));
const hashText = (s) => crypto.createHash('sha1').update(String(s).trim().toLowerCase()).digest('hex').slice(0, 16);
const rand = (a, b) => a + Math.floor(Math.random() * (b - a + 1));
export const fmt = (n) => Math.round(n).toLocaleString('ru-RU');
const medal = (i) => ['🥇', '🥈', '🥉'][i] ?? `**${i + 1}.**`;
const clean = (s) => String(s).replace(/[*_`~|>]/g, '');
export const hoursText = (min) => (min >= 60 ? `${Math.floor(min / 60)} ч ${min % 60} мин` : `${min} мин`);

function isBooster(guild, member) {
  const r = guild.roles.premiumSubscriberRole;
  return Boolean(r && member?.roles?.cache?.has(r.id));
}

/** Сколько XP начислить за минуту войса с учётом сессии и дневного лимита (чистая функция). */
function voiceGrant(user, sessionMs, today, mult = 1) {
  if (user.dailyVoice?.date !== today) user.dailyVoice = { date: today, xp: 0 };
  let base = VOICE_XP * (sessionMs >= VOICE_LONG_MS ? VOICE_LONG_MULT : 1) * mult;
  base = Math.floor(base);
  const left = VOICE_DAILY_CAP - user.dailyVoice.xp;
  return Math.max(0, Math.min(base, left));
}

/** Проверка кулдауна/повтора для сообщения. Возвращает XP (0 — не начислять). Меняет lastHash/lastMsgAt. */
function messageGrant(user, text, now, roll = rand) {
  const t = String(text ?? '').trim();
  if (t.length < MSG_MIN_LEN) return 0;
  const h = hashText(t);
  const repeat = user.lastHash === h;
  user.lastHash = h;
  if (repeat) return 0;
  if (now - user.lastMsgAt < MSG_COOLDOWN_MS) return 0;
  user.lastMsgAt = now;
  return roll(MSG_XP_MIN, MSG_XP_MAX);
}

// ---------- рейтинги ----------

export const PERIODS = { week: 'неделя', month: 'месяц', all: 'всё время' };
export const CATEGORIES = { xp: 'опыт', voice: 'войс', messages: 'сообщения', streak: 'стрик' };

/**
 * Рейтинг: [{ id, value, level }] по убыванию. period: week|month|all, category: xp|voice|messages|streak.
 * Стрик всегда текущий (период не влияет).
 */
export function ranking(guildId, { period = 'all', category = 'xp', now = Date.now() } = {}) {
  const users = gdata(guildId).users;
  const today = dayKey(now);
  let rows;
  if (category === 'streak') {
    rows = Object.entries(users).map(([id, u]) => ({ id, value: liveStreak(u, today), best: u.streak?.best ?? 0 }));
  } else if (period === 'all') {
    const pick = { xp: (u) => u.xp, voice: (u) => u.voiceMinutes, messages: (u) => u.msgCount }[category];
    rows = Object.entries(users).map(([id, u]) => ({ id, value: pick(u) ?? 0 }));
  } else {
    const from = period === 'week' ? weekStart(today) : `${monthOf(today)}-01`;
    const key = { xp: 'x', voice: 'v', messages: 'm' }[category];
    rows = [...periodStats(guildId, from, today)].map(([id, s]) => ({ id, value: s[key] }));
  }
  return rows
    .filter((r) => r.value > 0)
    .sort((a, b) => b.value - a.value)
    .map((r) => ({ ...r, level: levelFromXp(users[r.id]?.xp ?? 0) }));
}

/** Оставить в рейтинге только тех, кто ещё на сервере; добавить имя и аватар. */
export async function withMembers(guild, rows, limit) {
  const cand = rows.slice(0, limit + 30);
  let found = new Map();
  try {
    found = await guild.members.fetch({ user: cand.map((r) => r.id) });
  } catch {
    for (const r of cand) { const m = guild.members.cache.get(r.id); if (m) found.set(r.id, m); }
  }
  const out = [];
  for (const r of cand) {
    const m = found.get(r.id);
    if (!m || m.user.bot) continue;
    out.push({ ...r, name: m.displayName, avatar: m.displayAvatarURL({ extension: 'png', size: 128 }), member: m });
    if (out.length >= limit) break;
  }
  return out;
}

const valueText = (category, r) => ({
  xp: `${fmt(r.value)} XP`, voice: hoursText(r.value), messages: `${fmt(r.value)} сообщ.`, streak: `🔥 ${r.value} дн.`,
}[category]);

// ---------- канал активности ----------

const activityChannel = (guild) => guild.channels.cache.find((c) => publicationEnabled(c) && c.type === ChannelType.GuildText
  && (c.name.toLowerCase().includes(ACTIVITY_CHANNEL) || c.name.toLowerCase().includes('уровни'))) ?? null;

async function leaderboardEmbed(guild) {
  const week = await withMembers(guild, ranking(guild.id, { period: 'week' }), 10);
  const all = await withMembers(guild, ranking(guild.id, { period: 'all' }), 5);
  const streaks = await withMembers(guild, ranking(guild.id, { category: 'streak' }), 3);
  const line = (cat) => (r, i) => `${medal(i)} **${clean(r.name)}** · ${valueText(cat, r)}${cat === 'xp' ? ` · ур. ${r.level}` : ''}`;
  return new EmbedBuilder()
    .setColor(0xf1c40f)
    .setTitle('🏆 Топ активности CQC')
    .addFields(
      { name: '📅 Эта неделя', value: week.length ? week.map(line('xp')).join('\n') : 'Неделя только началась — будь первым!' },
      { name: '👑 За всё время', value: all.length ? all.map(line('xp')).join('\n') : '—', inline: true },
      { name: '🔥 Стрики', value: streaks.length ? streaks.map(line('streak')).join('\n') : '—', inline: true },
    )
    .setFooter({ text: 'Обновляется каждые 30 минут · /активность — твоя карточка · /топ — подробные рейтинги' })
    .setTimestamp();
}

/** Закреплённая памятка «как это работает» — числа из констант. */
function infoEmbed() {
  const titles = TITLES.filter(([lvl]) => lvl >= 1).map(([lvl, name]) => `ур. **${lvl}** — ${name}`).join(' · ');
  const ach = ACHIEVEMENTS.map((a) => `${a.emoji} **${a.name}** — ${a.desc}`).join('\n');
  return new EmbedBuilder()
    .setColor(0x5865f2)
    .setTitle('📈 Активность CQC — как это работает')
    .setDescription('Общайся и сиди в войсе — бот сам всё считает: опыт, уровень, титул, стрик и достижения. Ничего нажимать не нужно.')
    .addFields(
      { name: '💬 Сообщения', value: `**${MSG_XP_MIN}–${MSG_XP_MAX} XP**, не чаще раза в ${MSG_COOLDOWN_MS / 1000} сек, от ${MSG_MIN_LEN} символов. Не считаются: флуд, чаты войсов, повтор текста.` },
      { name: '🎙️ Войс', value: `**${VOICE_XP} XP/мин**, если в канале ≥ 2 человек без мьюта и заглушки. После ${VOICE_LONG_MS / 3_600_000} ч подряд — ×${VOICE_LONG_MULT}, лимит ${fmt(VOICE_DAILY_CAP)} XP в сутки.` },
      { name: '🔥 Стрик', value: 'День засчитан, если написал сообщение или провёл 10 минут в войсе. Каждый день стрика — **+2% опыта** (до +20%). Пропустил день — стрик сгорает.' },
      { name: '💎 Бустерам', value: `опыт ×${BOOST_MULT}`, inline: true },
      { name: '👑 Актив недели', value: 'топ-3 недели получают роль на неделю', inline: true },
      { name: '🎖️ Титулы', value: titles },
      { name: '🏅 Достижения', value: ach.slice(0, 1024) },
      { name: '⌨️ Команды', value: '`/активность` — твоя карточка · `/топ` — рейтинги за неделю, месяц и всё время по опыту, войсу, сообщениям, стрикам' },
    );
}

const queue = new Map(); // guildId → цепочка публикаций, чтобы не плодить дубликаты
function enqueue(guildId, fn) {
  const next = (queue.get(guildId) ?? Promise.resolve()).then(fn).catch((err) => console.error('[levels] канал:', err.message));
  queue.set(guildId, next);
  return next;
}

/** Памятка и живой топ: создать один раз (и закрепить), дальше править на месте. */
function ensurePinned(guild, slot, build) {
  return enqueue(guild.id, async () => {
    const ch = activityChannel(guild);
    if (!ch) return;
    const ref = (gdata(guild.id)[slot] ??= { channelId: null, messageId: null });
    const payload = { embeds: [await build()], allowedMentions: NO_PINGS };
    if (ref.messageId && ref.channelId === ch.id) {
      const ok = await ch.messages.edit(ref.messageId, payload).then(() => true, () => false);
      if (ok) return;
    }
    const msg = await ch.send(payload);
    await msg.pin().catch(() => {});
    Object.assign(ref, { channelId: ch.id, messageId: msg.id });
    dirty = true;
  });
}

const refreshBoard = (guild) => ensurePinned(guild, 'lb', () => leaderboardEmbed(guild));

/** Короткое событие в канал активности (уровень, стрик, достижение). */
function announce(guild, embed) {
  const ch = activityChannel(guild);
  if (!ch) return null;
  return ch.send({ embeds: [embed], allowedMentions: NO_PINGS }).catch((err) => console.error('[levels] объявление:', err.message));
}

function levelUpEmbed(member, xp, before, after) {
  const t = titleFor(after);
  const titleChanged = t.name !== titleFor(before).name;
  const { into, need } = progress(xp);
  const next = nextTitle(after);
  const e = new EmbedBuilder()
    .setColor(t.color)
    .setAuthor({ name: member.displayName, iconURL: member.displayAvatarURL() })
    .setTitle(titleChanged ? `🎖️ Новый титул: ${t.name}!` : `⬆️ Уровень ${after}!`)
    .setDescription(`<@${member.id}> — уровень **${after}**\n${bar(into / need)} ${fmt(into)} / ${fmt(need)} XP`);
  if (next) e.setFooter({ text: `До титула «${next[1]}» — ${next[0] - after} ур.` });
  return e;
}

const bar = (frac) => {
  const n = Math.max(0, Math.min(10, Math.floor(frac * 10)));
  return '▰'.repeat(n) + '▱'.repeat(10 - n);
};

/** Объявлять ли переход before → after: смена титула или пересечение кратного 5 уровня. */
export const shouldAnnounce = (before, after) => after > before
  && (titleFor(after).name !== titleFor(before).name || Math.floor(after / ANNOUNCE_EVERY) > Math.floor(before / ANNOUNCE_EVERY));

// ---------- начисление ----------

/** Прибавить XP; при значимом повышении — объявление. */
async function addXp(guild, member, amount, { announce: say = true } = {}) {
  const u = udata(guild.id, member.id);
  const before = levelFromXp(u.xp);
  u.xp = Math.max(0, u.xp + amount);
  dirty = true;
  const after = levelFromXp(u.xp);
  if (say && shouldAnnounce(before, after)) await announce(guild, levelUpEmbed(member, u.xp, before, after));
}

/** Объявить вехи стрика и новые достижения (после записи активности). */
async function afterActivity(guild, member, u, { streak, todayVoice }) {
  if (streak && STREAK_MILESTONES.includes(streak)) {
    await announce(guild, new EmbedBuilder().setColor(0xff7a1a)
      .setDescription(`🔥 <@${member.id}> держит стрик **${streak} ${streak % 10 === 1 && streak !== 11 ? 'день' : 'дней'} подряд**! Бонус к опыту: +${Math.min(streak, 10) * 2}%`));
  }
  const fresh = checkAchievements(u, {
    todayVoice, joinedAt: member.joinedTimestamp, gameRank: loadProfiles()[member.id]?.rank ?? 0,
  });
  for (const a of fresh) {
    await announce(guild, new EmbedBuilder().setColor(0xe8b341)
      .setDescription(`🏅 <@${member.id}> получает достижение ${a.emoji} **${a.name}** — ${a.desc}`));
  }
  if (fresh.length || streak) dirty = true;
}

async function onMessage(msg) {
  try {
    if (!msg.guild || msg.author.bot || msg.webhookId) return;
    if (msg.channel.isVoiceBased()) return;
    const cname = String(msg.channel.name ?? '').toLowerCase();
    if (SKIP_CHANNEL_PARTS.some((p) => cname.includes(p))) return;
    const u = udata(msg.guild.id, msg.author.id);
    const now = Date.now();
    let xp = messageGrant(u, msg.content, now);
    dirty = true;
    if (!xp) return;
    const member = msg.member ?? (await msg.guild.members.fetch(msg.author.id).catch(() => null));
    if (!member) return;
    xp = Math.round(xp * (isBooster(msg.guild, member) ? BOOST_MULT : 1) * streakMult(u, dayKey(now)));
    u.msgCount++;
    u.src.msg += xp;
    const ev = recordMessage(msg.guild.id, member.id, u, { channelId: msg.channelId, xp, now });
    await addXp(msg.guild, member, xp);
    await afterActivity(msg.guild, member, u, ev);
  } catch (err) {
    console.error('[levels] сообщение:', err);
  }
}

// ---------- войс ----------

const sessions = new Map(); // `${guildId}:${userId}` → время начала непрерывной сессии

const isActive = (vs, guild) => {
  const m = vs.member;
  return Boolean(m && !m.user.bot && vs.channelId && vs.channelId !== guild.afkChannelId
    && !vs.selfMute && !vs.selfDeaf && !vs.serverMute && !vs.serverDeaf);
};

async function voiceTick(client) {
  const now = Date.now();
  const today = todayAlmaty(now);
  const alive = new Set();
  for (const guild of client.guilds.cache.values()) {
    const states = [...guild.voiceStates.cache.values()];
    for (const vs of states) if (vs.member && !vs.member.user.bot && vs.channelId) {
      const key = `${guild.id}:${vs.id}`;
      alive.add(key);
      if (!sessions.has(key)) sessions.set(key, now);
    }
    const perChannel = new Map(); // channelId → [userId] активных
    for (const vs of states) if (isActive(vs, guild)) perChannel.set(vs.channelId, [...(perChannel.get(vs.channelId) ?? []), vs.id]);
    for (const vs of states) {
      const party = perChannel.get(vs.channelId) ?? [];
      if (!isActive(vs, guild) || party.length < 2) continue;
      try {
        const u = udata(guild.id, vs.id);
        const mult = (isBooster(guild, vs.member) ? BOOST_MULT : 1) * streakMult(u, today);
        const xp = voiceGrant(u, now - sessions.get(`${guild.id}:${vs.id}`), today, mult);
        u.voiceMinutes++;
        dirty = true;
        const ev = recordVoiceMinute(guild.id, vs.id, u, { xp, partners: party, partySize: party.length, now });
        if (xp) {
          u.dailyVoice.xp += xp;
          u.src.voice += xp;
          await addXp(guild, vs.member, xp);
        }
        await afterActivity(guild, vs.member, u, ev);
      } catch (err) {
        console.error('[levels] войс:', err);
      }
    }
  }
  for (const key of sessions.keys()) if (!alive.has(key)) sessions.delete(key);
}

// ---------- команды ----------

const userOpt = (o) => o.setName('user').setNameLocalizations({ ru: 'участник' }).setDescription('Участник').setDescriptionLocalizations({ ru: 'Участник' });
const amountOpt = (o) => o.setName('amount').setNameLocalizations({ ru: 'количество' }).setDescription('Сколько XP').setDescriptionLocalizations({ ru: 'Сколько XP' }).setRequired(true).setMinValue(1).setMaxValue(10_000_000);

export const levelCommands = [
  new SlashCommandBuilder()
    .setName('activity').setNameLocalizations({ ru: 'активность' })
    .setDescription('Activity card: level, streak, achievements').setDescriptionLocalizations({ ru: 'Карточка активности: уровень, стрик, достижения' })
    .addUserOption((o) => userOpt(o).setRequired(false))
    .setContexts(0),
  new SlashCommandBuilder()
    .setName('top').setNameLocalizations({ ru: 'топ' })
    .setDescription('Activity leaderboard').setDescriptionLocalizations({ ru: 'Топ активности сервера' })
    .addStringOption((o) => o.setName('period').setNameLocalizations({ ru: 'период' }).setDescription('За какой период')
      .addChoices(...Object.entries(PERIODS).map(([value, name]) => ({ name, value }))))
    .addStringOption((o) => o.setName('category').setNameLocalizations({ ru: 'категория' }).setDescription('По чему')
      .addChoices(...Object.entries(CATEGORIES).map(([value, name]) => ({ name, value }))))
    .setContexts(0),
  new SlashCommandBuilder()
    .setName('xp').setNameLocalizations({ ru: 'опыт' })
    .setDescription('Manage XP (admins)').setDescriptionLocalizations({ ru: 'Управление опытом (админы)' })
    .setDefaultMemberPermissions(PermissionFlagsBits.Administrator)
    .setContexts(0)
    .addSubcommand((s) => s.setName('give').setNameLocalizations({ ru: 'выдать' }).setDescription('Give XP').setDescriptionLocalizations({ ru: 'Выдать опыт' })
      .addUserOption((o) => userOpt(o).setRequired(true)).addIntegerOption(amountOpt))
    .addSubcommand((s) => s.setName('take').setNameLocalizations({ ru: 'забрать' }).setDescription('Take XP').setDescriptionLocalizations({ ru: 'Забрать опыт' })
      .addUserOption((o) => userOpt(o).setRequired(true)).addIntegerOption(amountOpt))
    .addSubcommand((s) => s.setName('reset').setNameLocalizations({ ru: 'сбросить' }).setDescription('Reset XP').setDescriptionLocalizations({ ru: 'Обнулить опыт' })
      .addUserOption((o) => userOpt(o).setRequired(true)))
    .addSubcommand((s) => s.setName('details').setNameLocalizations({ ru: 'подробно' }).setDescription('Where the XP comes from').setDescriptionLocalizations({ ru: 'Откуда опыт: источники, дни, с кем в войсе' })
      .addUserOption((o) => userOpt(o).setRequired(true))),
];

/** Разбор фарма опыта для штаба: источники, множители, последние 14 дней, партнёры по войсу. */
export function detailsEmbed(guild, member, now = Date.now()) {
  const u = udata(guild.id, member.id);
  const today = dayKey(now);
  const src = u.src;
  const tracked = src.voice + src.msg + src.admin;
  const legacy = Math.max(0, u.xp - tracked);
  const share = (n) => (u.xp ? ` (${Math.round((n / u.xp) * 100)}%)` : '');
  const days = Array.from({ length: 14 }, (_, k) => shiftDay(today, -k));
  const per = periodStats(guild.id, days[13], today);
  const own = days.map((d) => [d, periodStats(guild.id, d, d).get(member.id)]).filter(([, s]) => s);
  const dayLines = own.map(([d, s]) => `\`${d.slice(8)}.${d.slice(5, 7)}\` ${fmt(s.x).padStart(5)} XP · 🎙️ ${hoursText(s.v)} · 💬 ${s.m}`);
  const buddies = Object.entries(u.buddies ?? {}).sort((a, b) => b[1] - a[1]).slice(0, 6)
    .map(([id, min]) => `<@${id}> — ${hoursText(min)}`);
  const chans = Object.entries(u.channels ?? {}).sort((a, b) => b[1] - a[1]).slice(0, 4).map(([id, n]) => `<#${id}> — ${n}`);
  const mults = [
    isBooster(guild, member) ? `💎 бустер ×${BOOST_MULT}` : null,
    liveStreak(u, today) ? `🔥 стрик ${liveStreak(u, today)} дн. ×${streakMult(u, today).toFixed(2)}` : null,
  ].filter(Boolean);
  const week = per.get(member.id);
  return new EmbedBuilder()
    .setColor(0x5865f2)
    .setAuthor({ name: `Опыт: ${member.displayName}`, iconURL: member.displayAvatarURL() })
    .setDescription(`**${fmt(u.xp)} XP** · уровень ${levelFromXp(u.xp)} · в войсе всего ${hoursText(u.voiceMinutes)} · сообщений ${fmt(u.msgCount)}`)
    .addFields(
      {
        name: '📊 Источники',
        value: [
          `🎙️ войс: **${fmt(src.voice)}**${share(src.voice)}`,
          `💬 сообщения: **${fmt(src.msg)}**${share(src.msg)}`,
          `🛠️ выдано/снято админами: **${fmt(src.admin)}**${share(Math.abs(src.admin))}`,
          legacy ? `📦 до запуска учёта (<t:${Math.floor(src.since / 1000)}:d>): **${fmt(legacy)}**${share(legacy)} — по войсу ≈${fmt(Math.min(legacy, u.voiceMinutes * VOICE_XP))}` : null,
        ].filter(Boolean).join('\n'),
      },
      { name: '⚙️ Сегодня', value: `войс-лимит: ${fmt(u.dailyVoice?.date === today ? u.dailyVoice.xp : 0)} / ${fmt(VOICE_DAILY_CAP)} XP${mults.length ? `\nмножители: ${mults.join(' · ')}` : ''}`, inline: false },
      { name: '📅 Последние 14 дней', value: dayLines.join('\n') || 'нет данных (учёт по дням идёт с запуска)' },
      { name: '🤝 С кем сидит в войсе', value: buddies.join('\n') || '—', inline: true },
      { name: '💬 Где пишет', value: chans.join('\n') || '—', inline: true },
    )
    .setFooter({ text: week ? `За 14 дней: ${fmt(week.x)} XP · ${hoursText(week.v)} войса · ${week.m} сообщ. · ${week.days} дн. активности` : 'Совпадения по партнёрам и ровные «полные лимиты» каждый день — повод присмотреться' });
}

/** Всё для карточки активности одного участника. */
export function cardData(guild, member, now = Date.now()) {
  const u = udata(guild.id, member.id);
  const today = dayKey(now);
  const all = ranking(guild.id, { period: 'all' });
  const week = ranking(guild.id, { period: 'week', now });
  return {
    u, today,
    place: all.findIndex((r) => r.id === member.id) + 1,
    total: all.length,
    weekPlace: week.findIndex((r) => r.id === member.id) + 1,
    weekXp: week.find((r) => r.id === member.id)?.value ?? 0,
    streak: liveStreak(u, today),
    gameRank: loadProfiles()[member.id]?.rank ?? null,
  };
}

async function onInteraction(i) {
  if (!i.isChatInputCommand() || !i.guild || !['activity', 'top', 'xp'].includes(i.commandName)) return;
  try {
    if (i.commandName === 'activity') {
      const user = i.options.getUser('user') ?? i.user;
      const member = await i.guild.members.fetch(user.id).catch(() => null);
      if (!member || user.bot) return void i.reply({ content: 'Участник не найден на сервере.', flags: EPHEMERAL });
      await i.deferReply();
      const { renderActivityCard } = await import('./activitycard.js');
      const png = await renderActivityCard(i.guild, member, cardData(i.guild, member));
      return void i.editReply({ files: [new AttachmentBuilder(png, { name: 'activity.png' })], allowedMentions: NO_PINGS });
    }
    if (i.commandName === 'top') {
      await i.deferReply();
      const period = i.options.getString('period') ?? 'week';
      const category = i.options.getString('category') ?? 'xp';
      const rows = await withMembers(i.guild, ranking(i.guild.id, { period, category }), 10);
      const { renderTopCard } = await import('./activitycard.js');
      const png = await renderTopCard({ rows, period, category, me: i.user.id, myPlace: ranking(i.guild.id, { period, category }).findIndex((r) => r.id === i.user.id) + 1 });
      return void i.editReply({ files: [new AttachmentBuilder(png, { name: 'top.png' })], allowedMentions: NO_PINGS });
    }
    // /xp
    if (!i.memberPermissions?.has(PermissionFlagsBits.Administrator)) {
      return void i.reply({ content: 'Только для администраторов.', flags: EPHEMERAL });
    }
    const sub = i.options.getSubcommand();
    const user = i.options.getUser('user', true);
    const member = await i.guild.members.fetch(user.id).catch(() => null);
    if (!member || user.bot) return void i.reply({ content: 'Участник не найден или это бот.', flags: EPHEMERAL });
    const amount = i.options.getInteger('amount') ?? 0;
    const u = udata(i.guild.id, user.id);
    if (sub === 'details') return void i.reply({ embeds: [detailsEmbed(i.guild, member)], flags: EPHEMERAL, allowedMentions: NO_PINGS });
    if (sub === 'give') { await addXp(i.guild, member, amount); u.src.admin += amount; }
    else if (sub === 'take') { const n = Math.min(amount, u.xp); await addXp(i.guild, member, -n, { announce: false }); u.src.admin -= n; }
    else {
      u.src = { voice: 0, msg: 0, admin: 0, base: 0, since: Date.now() };
      await addXp(i.guild, member, -u.xp, { announce: false });
      u.msgCount = 0; u.voiceMinutes = 0; u.dailyVoice = { date: '', xp: 0 };
    }
    dirty = true;
    await i.reply({ content: `Готово: <@${user.id}> — ${fmt(u.xp)} XP, уровень ${levelFromXp(u.xp)}.`, flags: EPHEMERAL, allowedMentions: NO_PINGS });
  } catch (err) {
    console.error('[levels] команда:', err);
    const payload = { content: 'Не получилось выполнить команду.', flags: EPHEMERAL };
    if (i.deferred || i.replied) i.editReply(payload).catch(() => {});
    else i.reply(payload).catch(() => {});
  }
}

// ---------- подключение ----------

export function registerLevels(client) {
  load();
  client.on(Events.MessageCreate, onMessage);
  client.on(Events.InteractionCreate, onInteraction);

  client.once(Events.ClientReady, () => {
    for (const guild of client.guilds.cache.values()) {
      ensurePinned(guild, 'info', async () => infoEmbed());
      refreshBoard(guild);
    }
    setInterval(saveIfDirty, SAVE_MS).unref();
    setInterval(() => voiceTick(client).catch((err) => console.error('[levels] тикер:', err)), VOICE_TICK_MS).unref();
    setInterval(() => {
      pruneDays();
      for (const guild of client.guilds.cache.values()) refreshBoard(guild);
    }, LB_REFRESH_MS).unref();
  });

  const shutdown = (sig) => {
    saveIfDirty();
    saveDays(true);
    // свой обработчик отключает стандартное завершение — выходим сами, если других нет
    if (process.listenerCount(sig) <= 1) process.exit(0);
  };
  process.on('SIGTERM', () => shutdown('SIGTERM'));
  process.on('SIGINT', () => shutdown('SIGINT'));
}

export const _internal = {
  stepXp, xpForLevel, levelFromXp, voiceGrant, messageGrant, isActive, todayAlmaty, bar, levelUpEmbed, infoEmbed,
  shouldAnnounce, ranking, cardData, gdata, udata, addXp, announce,
};
