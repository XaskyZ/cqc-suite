/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
// Учёт приглашений: кто кого привёл и по какой ссылке.
//  • при входе участника — сравниваем счётчики приглашений до/после → ссылка и пригласивший → запись в «логи»;
//  • история уже пришедших подтягивается один раз из поиска участников Discord (source_invite_code);
//  • /приглашения (штаб) — топ приглашающих за неделю / месяц / всё время и лучшие ссылки.
import fs from 'node:fs';
import path from 'node:path';
import { EmbedBuilder, Events, MessageFlags, PermissionFlagsBits, SlashCommandBuilder } from 'discord.js';
import { config, ROOT } from './config.js';
import { logEvent } from './logs.js';

const FILE = path.join(ROOT, 'data', 'invites.json');
const VANITY = 'vanity';
const NO_PINGS = { parse: [] };
const DAY = 86_400_000;

let store = null;
function load() {
  if (store) return store;
  try { store = JSON.parse(fs.readFileSync(FILE, 'utf8')); } catch { store = {}; }
  store.joins ??= []; // { userId, code, inviterId, at }
  store.codes ??= {}; // code → { inviterId, channelId } — помним и удалённые ссылки
  return store;
}
function save() {
  fs.mkdirSync(path.dirname(FILE), { recursive: true });
  fs.writeFileSync(`${FILE}.tmp`, JSON.stringify(store));
  fs.renameSync(`${FILE}.tmp`, FILE);
}

const uses = new Map(); // code → uses (последний известный снимок)

/** Какая ссылка «выросла» между снимками: код или null (если не одна однозначная). */
export function usedInvite(before, after) {
  const grown = [];
  for (const [code, n] of after) if (n > (before.get(code) ?? 0)) grown.push(code);
  // ссылка с лимитом использований могла исчезнуть именно на этом входе
  if (!grown.length) for (const [code, n] of before) if (!after.has(code) && n >= 0) grown.push(code);
  return grown.length === 1 ? grown[0] : null;
}

async function snapshot(guild) {
  const map = new Map();
  const inv = await guild.invites.fetch().catch(() => null);
  for (const i of inv?.values() ?? []) {
    map.set(i.code, i.uses ?? 0);
    load().codes[i.code] ??= { inviterId: i.inviter?.id ?? null, channelId: i.channelId ?? null };
  }
  const vanity = guild.vanityURLCode ? await guild.fetchVanityData().catch(() => null) : null;
  if (vanity) map.set(VANITY, vanity.uses ?? 0);
  return map;
}

/** Один раз: история входов из поиска участников Discord (код приглашения у каждого участника). */
async function backfill(guild) {
  const s = load();
  if (s.backfilled) return;
  const res = await fetch(`https://discord.com/api/v10/guilds/${guild.id}/members-search`, {
    method: 'POST', headers: { Authorization: `Bot ${config.discordToken}`, 'Content-Type': 'application/json' }, body: JSON.stringify({ limit: 1000 }),
  }).catch(() => null);
  if (!res?.ok) return;
  const j = await res.json();
  const known = new Set(s.joins.map((x) => x.userId));
  for (const m of j.members ?? []) {
    const id = m.member?.user?.id ?? m.user?.id;
    if (!id || known.has(id) || !m.source_invite_code) continue;
    const code = m.source_invite_code === guild.vanityURLCode ? VANITY : m.source_invite_code;
    s.joins.push({ userId: id, code, inviterId: s.codes[code]?.inviterId ?? null, at: Date.parse(m.member?.joined_at ?? m.joined_at ?? '') || null, backfill: true });
  }
  s.backfilled = Date.now();
  save();
  console.log(`[invites] история: ${s.joins.length} входов`);
}

async function onJoin(member) {
  if (member.user.bot) return;
  const before = new Map(uses);
  const after = await snapshot(member.guild);
  uses.clear(); for (const [k, v] of after) uses.set(k, v);
  const code = usedInvite(before, after);
  const s = load();
  const inviterId = code && code !== VANITY ? s.codes[code]?.inviterId ?? null : null;
  s.joins.push({ userId: member.id, code, inviterId, at: Date.now() });
  save();
  const invitedBefore = inviterId ? s.joins.filter((x) => x.inviterId === inviterId).length : 0;
  const how = code === VANITY ? `по короткой ссылке **discord.gg/${member.guild.vanityURLCode}**`
    : code ? `по ссылке \`${code}\`${inviterId ? ` от <@${inviterId}> (это его ${invitedBefore}-й приглашённый)` : ''}`
      : 'по неизвестной ссылке (вошли сразу несколько человек или временная ссылка)';
  logEvent(member.guild, `🔗 ${member} пришёл ${how}`, { kind: 'join' });
}

// ---------- /приглашения ----------

export const inviteCommands = [
  new SlashCommandBuilder()
    .setName('invites').setNameLocalizations({ ru: 'приглашения' })
    .setDescription('Who brings people to the server (staff)').setDescriptionLocalizations({ ru: 'Кто приводит людей на сервер (штаб)' })
    .setDefaultMemberPermissions(PermissionFlagsBits.ManageGuild)
    .addStringOption((o) => o.setName('period').setNameLocalizations({ ru: 'период' }).setDescription('За какой период')
      .addChoices({ name: 'неделя', value: 'week' }, { name: 'месяц', value: 'month' }, { name: 'всё время', value: 'all' }))
    .setContexts(0),
];

/** Сводка: топ приглашающих и ссылок за период; «осталось» — кто ещё на сервере. */
export function inviteStats(joins, { since = 0, stillHere = () => true } = {}) {
  const list = joins.filter((j) => (j.at ?? 0) >= since);
  const byInviter = new Map(); const byCode = new Map();
  for (const j of list) {
    const k = j.code === VANITY ? VANITY : j.inviterId ?? (j.code ? `?${j.code}` : '?');
    const r = byInviter.get(k) ?? { joined: 0, stayed: 0 }; r.joined++; if (stillHere(j.userId)) r.stayed++; byInviter.set(k, r);
    if (j.code) byCode.set(j.code, (byCode.get(j.code) ?? 0) + 1);
  }
  const sort = (m) => [...m].sort((a, b) => (b[1].joined ?? b[1]) - (a[1].joined ?? a[1]));
  return { total: list.length, inviters: sort(byInviter), codes: sort(byCode) };
}

async function onInteraction(i) {
  if (!i.isChatInputCommand?.() || i.commandName !== 'invites') return;
  if (!i.memberPermissions?.has(PermissionFlagsBits.ManageGuild)) return void i.reply({ content: 'Только для штаба.', flags: MessageFlags.Ephemeral });
  await i.deferReply({ flags: MessageFlags.Ephemeral });
  const period = i.options.getString('period') ?? 'week';
  const since = period === 'week' ? Date.now() - 7 * DAY : period === 'month' ? Date.now() - 30 * DAY : 0;
  const members = await i.guild.members.fetch().catch(() => i.guild.members.cache);
  const st = inviteStats(load().joins, { since, stillHere: (id) => members.has(id) });
  const who = (k) => (k === VANITY ? `🔗 discord.gg/${i.guild.vanityURLCode ?? 'vanity'}` : k.startsWith('?') ? `ссылка ${k.slice(1)} (автор неизвестен)` : k === '?' ? 'неизвестно' : `<@${k}>`);
  const top = st.inviters.slice(0, 15).map(([k, r], n) => `${['🥇', '🥈', '🥉'][n] ?? `${n + 1}.`} ${who(k)} — **${r.joined}**${r.stayed !== r.joined ? ` (осталось ${r.stayed})` : ''}`);
  const codes = st.codes.slice(0, 5).map(([c, n]) => `\`${c === VANITY ? `discord.gg/${i.guild.vanityURLCode}` : c}\` — ${n}`);
  const embed = new EmbedBuilder().setColor(0x5865f2)
    .setTitle(`🔗 Приглашения · ${{ week: 'неделя', month: 'месяц', all: 'всё время' }[period]}`)
    .setDescription(`Пришло: **${st.total}**\n\n${top.join('\n') || 'Пока никого.'}`)
    .addFields({ name: 'Лучшие ссылки', value: codes.join('\n') || '—' })
    .setFooter({ text: 'Учёт по счётчикам ссылок Discord · история до запуска — из данных Discord о входе' });
  return void i.editReply({ embeds: [embed], allowedMentions: NO_PINGS });
}

export function registerInvites(client) {
  client.on(Events.GuildMemberAdd, (m) => onJoin(m).catch((e) => console.error('[invites] вход:', e.message)));
  client.on(Events.InviteCreate, (inv) => {
    uses.set(inv.code, inv.uses ?? 0);
    load().codes[inv.code] = { inviterId: inv.inviter?.id ?? null, channelId: inv.channelId ?? null };
    save();
  });
  client.on(Events.InteractionCreate, (i) => onInteraction(i).catch((e) => console.error('[invites] команда:', e.message)));
  client.once(Events.ClientReady, async () => {
    const guild = client.guilds.cache.get(config.homeGuildId);
    if (!guild) return;
    const snap = await snapshot(guild);
    for (const [k, v] of snap) uses.set(k, v);
    save();
    await backfill(guild).catch((e) => console.error('[invites] история:', e.message));
  });
}

export const _test = { usedInvite, inviteStats };
