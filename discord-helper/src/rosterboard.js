/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
// Доска составов в штабе: по карточке на команду с 5 выпадающими списками (линии) + пул игроков.
// Выбрал игрока в списке — он сразу в составе (роли, карточки, панели капитанов обновляются сами).
// Очистил список — слот освобождается. Права: менеджер организации или админ.
import fs from 'node:fs';
import path from 'node:path';
import {
  ActionRowBuilder, ButtonBuilder, ButtonStyle, ChannelType, EmbedBuilder, Events, MessageFlags, StringSelectMenuBuilder, UserSelectMenuBuilder,
} from 'discord.js';
import { ROOT, config } from './config.js';
import {
  SLOTS, ensureMembers, isOrgManager, loadRoster, movePlayer, rosterLog, setRosterChangeHook, updateTeam,
} from './roster.js';
import { loadProfiles } from './verify.js';
import { rankName } from './mlaccount.js';
import { LANES as STACK_LANES, autoBuild, createStack, disbandStack, findPlayer, loadStacks, placePlayer, removeFromStacks } from './stacks.js';

export const BOARD_CHANNEL = 'доска-составов';
const FA_CATEGORY = '1570431066479665233'; // «ФРИ АГЕНТЫ»
const PERMS_LIKE = '1570431143688405053'; // права — как у «оценки» (менеджеры агентов + админы)
const AGENT_MANAGER_ROLE = 'Менеджер агентов';
/** Менять составы с доски: менеджер организации, менеджер агентов или админ. */
const canEdit = (m) => isOrgManager(m) || Boolean(m?.roles?.cache?.some((r) => r.name === AGENT_MANAGER_ROLE));
const FILE = path.join(ROOT, 'data', 'rosterboard.json');
const NO_PINGS = { parse: [] };
const LANES = { jungle: 'лес', roam: 'роум', mid: 'мид', exp: 'экспа', gold: 'голд' };
const FREE_AGENT_ROLE = 'Фри агент';
const POOL_MAX = 15;

let state = { channelId: null, poolId: null, teams: {} };
try { state = { ...state, ...JSON.parse(fs.readFileSync(FILE, 'utf8')) }; } catch { /* первый запуск */ }
const saveState = () => { fs.mkdirSync(path.dirname(FILE), { recursive: true }); fs.writeFileSync(`${FILE}.tmp`, JSON.stringify(state)); fs.renameSync(`${FILE}.tmp`, FILE); };

const clean = (s) => String(s ?? '').replace(/[*_`~|>\\]/g, '').trim();
/** «Ник (ранг · линии)» по профилю верификации или имени в Discord. */
export function playerLabel(id, members, profiles) {
  const m = members.get(id);
  const p = profiles[id];
  const base = clean(m?.displayName ?? '').replace(/\s*\([^()]*\)\s*$/, '') || 'вышел с сервера';
  const nick = p?.nick ? clean(p.nick) : base;
  const rank = p?.rank ? rankName(p.rank)?.replace(' · ', ' ') : null;
  return `**${nick}**${rank ? ` · ${rank}` : ''}`;
}

const starsOf = (rank) => (rank ?? 0);
/** Средний ранг заполненных слотов (уровень rank_level) или null. */
export function avgRank(ids, profiles) {
  const r = ids.map((id) => profiles[id]?.rank).filter(Boolean);
  return r.length ? Math.round(r.reduce((s, x) => s + starsOf(x), 0) / r.length) : null;
}

const fitMark = (id, slot, profiles) => {
  const l = profiles[id]?.lanes;
  return l?.length && !l.includes(slot) ? ' ⚠️ *не его линия*' : '';
};
const PAGE1 = ['jungle', 'roam', 'mid', 'exp'];
const btn = (id, label, emoji) => new ButtonBuilder().setCustomId(id).setLabel(label).setEmoji(emoji).setStyle(ButtonStyle.Secondary);

/** Редактор: страница main — 4 линии, more — голд, запасные, капитан (лимит 5 рядов). */
export function teamPayload(team, key, members, profiles, { page = 'main', note = '' } = {}) {
  const filled = SLOTS.filter(([s]) => team.slots?.[s]).length;
  const ids = SLOTS.map(([s]) => team.slots?.[s]).filter(Boolean);
  const avg = avgRank(ids, profiles);
  const lines = SLOTS.map(([s, title, emoji]) => `${emoji} ${title}: ${team.slots?.[s] ? `${playerLabel(team.slots[s], members, profiles)}${fitMark(team.slots[s], s, profiles)}` : '— *свободно*'}`);
  const subs = (team.subs ?? []).map((id) => playerLabel(id, members, profiles));
  const embed = new EmbedBuilder()
    .setColor(team.color ?? 0x5865f2)
    .setTitle(`${team.emoji ?? ''} ${team.name} · ${filled}/5`.trim())
    .setDescription([
      ...(note ? [note, ''] : []),
      `👑 Капитан: ${team.captainId ? playerLabel(team.captainId, members, profiles) : '—'}${avg ? ` · средний ранг: ${rankName(avg)?.replace(' · ', ' ')}` : ''}`,
      '',
      ...lines,
      subs.length ? `\n🔁 Запасные: ${subs.join(', ')}` : '',
    ].join('\n').slice(0, 4096))
    .setFooter({ text: 'Выбор игрока = сразу в состав · пустой выбор = освободить · 🔄 если редактор устарел' });
  const slotRow = ([s, title, emoji]) => {
    const sel = new UserSelectMenuBuilder().setCustomId(`board:slot:${key}:${s}`)
      .setPlaceholder(`${emoji} ${title} — выбрать игрока`).setMinValues(0).setMaxValues(1);
    if (team.slots?.[s]) sel.setDefaultUsers(team.slots[s]);
    return new ActionRowBuilder().addComponents(sel);
  };
  let components;
  if (page === 'more') {
    const subsSel = new UserSelectMenuBuilder().setCustomId(`board:subs:${key}`).setPlaceholder('🔁 Запасные (до 5)').setMinValues(0).setMaxValues(5);
    if (team.subs?.length) subsSel.setDefaultUsers(team.subs.slice(0, 5));
    const cap = new UserSelectMenuBuilder().setCustomId(`board:cap:${key}`).setPlaceholder('👑 Капитан').setMinValues(0).setMaxValues(1);
    if (team.captainId) cap.setDefaultUsers(team.captainId);
    components = [
      slotRow(SLOTS.find(([s]) => s === 'gold')),
      new ActionRowBuilder().addComponents(subsSel),
      new ActionRowBuilder().addComponents(cap),
      new ActionRowBuilder().addComponents(btn(`board:nav:${key}:main`, 'К линиям', '◀'), btn(`board:ref:${key}:more`, 'Обновить', '🔄')),
    ];
  } else {
    components = [
      ...SLOTS.filter(([s]) => PAGE1.includes(s)).map(slotRow),
      new ActionRowBuilder().addComponents(btn(`board:nav:${key}:more`, 'Голд · запасные · капитан', '▶'), btn(`board:ref:${key}:main`, 'Обновить', '🔄')),
    ];
  }
  return { embeds: [embed], components, allowedMentions: NO_PINGS };
}

/** Пул: без команды — фри агенты и верифицированные, по рангу. */
export function poolPayload(members, data, profiles) {
  const taken = new Set(Object.values(data.teams).flatMap((t) => [...Object.values(t.slots ?? {}), ...(t.subs ?? []), t.captainId]).filter(Boolean));
  const rows = [...members.values()]
    .filter((m) => !m.user.bot && !taken.has(m.id) && (profiles[m.id]?.rank || m.roles.cache.some((r) => r.name === FREE_AGENT_ROLE)))
    .map((m) => ({ m, p: profiles[m.id], agent: m.roles.cache.some((r) => r.name === FREE_AGENT_ROLE) }))
    .sort((a, b) => (b.agent - a.agent) || ((b.p?.rank ?? 0) - (a.p?.rank ?? 0)));
  const lines = rows.slice(0, POOL_MAX).map(({ m, p, agent }) => `${agent ? '🧲' : '•'} ${playerLabel(m.id, members, profiles)}${p?.lanes?.length ? ` · ${p.lanes.map((l) => LANES[l] ?? l).join('/')}` : ''}`);
  const embed = new EmbedBuilder().setColor(0xa6ec3a)
    .setTitle(`🎯 Пул игроков без команды · ${rows.length}`)
    .setDescription([
      `По линиям: ${Object.entries(LANES).map(([k, v]) => `${v} ${rows.filter((r) => r.p?.lanes?.includes(k)).length}`).join(' · ')}`,
      '',
      ...lines,
      rows.length > POOL_MAX ? `…и ещё ${rows.length - POOL_MAX} (ищи ник в списках редактора)` : '',
    ].join('\n').slice(0, 4096))
    .setFooter({ text: '🧲 — фри агенты (ищут команду) · сортировка по рангу' });
  return { embeds: [embed], components: [], allowedMentions: NO_PINGS };
}

async function boardChannel(guild) {
  let ch = (state.channelId && guild.channels.cache.get(state.channelId))
    ?? guild.channels.cache.find((c) => c.type === ChannelType.GuildText && c.name.includes(BOARD_CHANNEL));
  if (!ch) {
    const like = guild.channels.cache.get(PERMS_LIKE);
    ch = await guild.channels.create({ name: `📋┃${BOARD_CHANNEL}`, type: ChannelType.GuildText, parent: FA_CATEGORY, topic: 'Доска составов: выбирай игроков в списках у команд — роли и карточки обновятся сами.',
      permissionOverwrites: like ? [...like.permissionOverwrites.cache.values()] : undefined });
  }
  if (state.channelId !== ch.id) { state = { channelId: ch.id, poolId: null, teams: {} }; saveState(); }
  return ch;
}

/** Компактная сводка: строка на команду — заполненность и короткие ники по линиям. */
export function overviewPayload(data, members, profiles) {
  const short = (id) => {
    if (!id) return '—';
    const p = profiles[id];
    const base = clean(members.get(id)?.displayName ?? '?').replace(/\s*\([^()]*\)\s*$/, '');
    return clean(p?.nick ?? base).slice(0, 14);
  };
  const lines = Object.values(data.teams).map((t) => {
    const filled = SLOTS.filter(([s]) => t.slots?.[s]).length;
    const slots = SLOTS.map(([s, title]) => `${title.slice(0, 3).toLowerCase()} ${short(t.slots?.[s])}`).join(' · ');
    return `${t.emoji ?? '•'} **${clean(t.name)}** ${filled}/5${filled < 5 ? ' ⚠️' : ''}\n-# ${slots}${t.subs?.length ? ` · зап. ${t.subs.length}` : ''}`;
  });
  const embed = new EmbedBuilder().setColor(0x5865f2).setTitle(`📋 Составы CQC · ${lines.length}`)
    .setDescription(lines.join('\n').slice(0, 4096) || 'Команд нет.')
    .setFooter({ text: 'Выбери команду в меню ниже — откроется редактор (виден только тебе)' });
  const select = new StringSelectMenuBuilder().setCustomId('board:team').setPlaceholder('✏️ Редактировать состав команды…')
    .addOptions(Object.entries(data.teams).slice(0, 25).map(([key, t]) => ({
      label: `${t.name} · ${SLOTS.filter(([s]) => t.slots?.[s]).length}/5`.slice(0, 100), value: key, emoji: t.emoji || undefined,
    })));
  return { embed, row: new ActionRowBuilder().addComponents(select) };
}

let queue = Promise.resolve();
export function refreshBoard(guild) {
  queue = queue.catch(() => {}).then(async () => {
    const ch = await boardChannel(guild);
    await ensureMembers(guild).catch(() => {});
    const members = guild.members.cache;
    const data = loadRoster();
    const profiles = loadProfiles();
    const payload = agentsPayload(members, data, profiles);
    const msg = state.poolId ? await ch.messages.fetch(state.poolId).catch(() => null) : null;
    state.poolId = msg ? (await msg.edit(payload)).id : (await ch.send(payload)).id;
    // старые карточки команд из прошлой версии доски — убираем
    for (const id of Object.values(state.teams ?? {})) await ch.messages.delete(id).catch(() => {});
    state.teams = {};
    saveState();
  });
  return queue;
}

// ---------- свободные агенты и тестовые стаки (главное сообщение доски) ----------

const teamOfPlayer = (data, id) => Object.entries(data.teams).find(([, t]) => Object.values(t.slots ?? {}).includes(id) || (t.subs ?? []).includes(id) || t.captainId === id);
const LANE_SHORT = { jungle: 'лес', roam: 'роум', mid: 'мид', exp: 'экспа', gold: 'голд' };
const nickOf = (id, members, profiles) => clean(profiles[id]?.nick ?? members.get(id)?.displayName?.replace(/\s*\([^()]*\)\s*$/, '') ?? 'вышел');

/** Агенты: все с ролью «Фри агент». */
function agentList(members, data, profiles) {
  return [...members.values()]
    .filter((m) => !m.user.bot && m.roles.cache.some((r) => r.name === FREE_AGENT_ROLE))
    .map((m) => ({ m, p: profiles[m.id], team: teamOfPlayer(data, m.id), at: findPlayer(m.id) }))
    .sort((a, b) => ((b.p?.rank ?? 0) - (a.p?.rank ?? 0)));
}

/** Главное сообщение: список агентов (ник + игровой ID) + текущие тестовые стаки + управление. */
export function agentsPayload(members, data, profiles) {
  const agents = agentList(members, data, profiles);
  const lines = agents.map(({ m, p, team, at }, n) => {
    const id = p?.roleId ? `\`${p.roleId} (${p.zoneId})\`` : '*не верифицирован*';
    const lanes = p?.lanes?.length ? ` · ${p.lanes.map((l) => LANE_SHORT[l] ?? l).join('/')}` : '';
    const rank = p?.rank ? ` · ${rankName(p.rank)?.replace(' · ', ' ')}` : '';
    const tag = at ? ` · 🧩 стак ${at.stack.id}` : team ? ` · в ${clean(team[1].name)}` : '';
    return `${n + 1}. **${nickOf(m.id, members, profiles)}** · ${id}${rank}${lanes}${tag}`;
  });
  const list = new EmbedBuilder().setColor(0x2ecc71).setTitle(`🧲 Свободные агенты · ${agents.length}`)
    .setDescription(lines.join('\n').slice(0, 4096) || 'Сейчас никого.');
  const st = loadStacks();
  const stackLines = st.map((s) => {
    const filled = STACK_LANES.filter(([l]) => s.slots[l]).length;
    const slots = STACK_LANES.map(([l, , emoji]) => `${emoji} ${s.slots[l] ? nickOf(s.slots[l], members, profiles) : '—'}`).join(' · ');
    return `**🧩 Стак ${s.id}** ${filled}/5\n${slots}`;
  });
  const stacksEmbed = new EmbedBuilder().setColor(0xe8b341).setTitle('🧩 Тестовые стаки')
    .setDescription(stackLines.join('\n\n').slice(0, 4096) || 'Пока нет. Нажми «⚡ Собрать автоматически» или выбери игрока в меню.')
    .setFooter({ text: 'Тестовые стаки — для праков, на составы команд и роли не влияют' });
  const components = [];
  const pickable = agents.slice(0, 25);
  if (pickable.length) {
    components.push(new ActionRowBuilder().addComponents(new StringSelectMenuBuilder().setCustomId('board:agent')
      .setPlaceholder('➕ Поставить игрока в стак…')
      .addOptions(pickable.map(({ m, p, at }) => ({
        label: nickOf(m.id, members, profiles).slice(0, 100) || m.user.username,
        description: `${p?.roleId ? `${p.roleId} (${p.zoneId})` : 'не верифицирован'}${p?.lanes?.length ? ` · ${p.lanes.map((l) => LANE_SHORT[l]).join('/')}` : ''}${at ? ` · сейчас стак ${at.stack.id}` : ''}`.slice(0, 100),
        value: m.id,
      })))));
  }
  components.push(new ActionRowBuilder().addComponents(
    new ButtonBuilder().setCustomId('board:st:auto').setLabel('Собрать автоматически').setEmoji('⚡').setStyle(ButtonStyle.Primary),
    new ButtonBuilder().setCustomId('board:st:call').setLabel('Позвать на прак').setEmoji('📣').setStyle(ButtonStyle.Success).setDisabled(!st.length),
    new ButtonBuilder().setCustomId('board:st:kick').setLabel('Убрать из стака').setEmoji('➖').setStyle(ButtonStyle.Secondary).setDisabled(!st.length),
    new ButtonBuilder().setCustomId('board:st:drop').setLabel('Распустить стак').setEmoji('🗑').setStyle(ButtonStyle.Danger).setDisabled(!st.length),
  ));
  return { embeds: [list, stacksEmbed], components, allowedMentions: NO_PINGS };
}

const stackOptions = ({ withNew = false } = {}) => [
  ...loadStacks().map((s) => ({ label: `Стак ${s.id} · ${STACK_LANES.filter(([l]) => s.slots[l]).length}/5`, value: String(s.id), emoji: '🧩' })),
  ...(withNew ? [{ label: 'Новый стак', value: 'new', emoji: '➕' }] : []),
].slice(0, 25);

let soon = null;
const refreshSoon = (guild) => { clearTimeout(soon); soon = setTimeout(() => refreshBoard(guild).catch((e) => console.error('Доска стаков:', e.message)), 1200); };

async function onAgentFlow(i) {
  if (!canEdit(i.member)) return void i.reply({ content: 'Собирать стаки могут менеджеры (организации и агентов) и админы.', flags: MessageFlags.Ephemeral });
  const members = i.guild.members.cache; const profiles = loadProfiles();
  const parts = i.customId.split(':');
  const label = (id) => `**${nickOf(id, members, profiles)}**`;
  if (i.customId === 'board:agent') { // шаг 1: игрок → стак
    const uid = i.values[0];
    const sel = new StringSelectMenuBuilder().setCustomId(`board:agst:${uid}`).setPlaceholder('В какой стак?').addOptions(stackOptions({ withNew: true }));
    return void i.reply({ content: `${label(uid)} → в какой стак?`, components: [new ActionRowBuilder().addComponents(sel)], flags: MessageFlags.Ephemeral, allowedMentions: NO_PINGS });
  }
  if (parts[1] === 'agst') { // шаг 2: стак → линия
    const uid = parts[2];
    const stackId = i.values[0] === 'new' ? createStack().id : Number(i.values[0]);
    const st = loadStacks().find((s) => s.id === stackId);
    if (!st) return void i.update({ content: 'Стак уже распущен.', components: [] });
    const lanes = profiles[uid]?.lanes ?? [];
    const sel = new StringSelectMenuBuilder().setCustomId(`board:agln:${uid}:${stackId}`).setPlaceholder('На какую линию?')
      .addOptions(STACK_LANES.map(([l, title, emoji]) => ({
        label: `${title}${st.slots[l] ? ` — сейчас ${nickOf(st.slots[l], members, profiles).slice(0, 30)} (вернётся в пул)` : ' — свободно'}`.slice(0, 100),
        description: lanes.includes(l) ? 'его линия ✅' : undefined, value: l, emoji,
      })));
    if (i.values[0] === 'new') refreshSoon(i.guild);
    return void i.update({ content: `${label(uid)} → **Стак ${stackId}**, на какую линию?`, components: [new ActionRowBuilder().addComponents(sel)] });
  }
  if (parts[1] === 'agln') { // шаг 3: поставить
    const [, , uid, stackId] = parts;
    const lane = i.values[0];
    const { replaced } = placePlayer(Number(stackId), lane, uid);
    refreshSoon(i.guild);
    const title = STACK_LANES.find(([l]) => l === lane)[1];
    return void i.update({ content: `✅ ${label(uid)} → Стак ${stackId}, ${title}${replaced ? `; ${label(replaced)} вернулся в пул` : ''}`, components: [] });
  }
  if (parts[1] === 'stpick') { // выбор стака для кнопок
    const action = parts[2];
    const id = Number(i.values[0]);
    const st = loadStacks().find((s) => s.id === id);
    if (!st) return void i.update({ content: 'Стак уже распущен.', components: [] });
    if (action === 'drop') {
      disbandStack(id); refreshSoon(i.guild);
      return void i.update({ content: `🗑 Стак ${id} распущен — игроки вернулись в пул.`, components: [] });
    }
    if (action === 'call') {
      const chat = i.guild.channels.cache.find((c) => c.isTextBased?.() && c.name.includes('чат-агентов'));
      if (!chat) return void i.update({ content: 'Не нашёл канал «чат-агентов».', components: [] });
      const ids = STACK_LANES.map(([l]) => st.slots[l]).filter(Boolean);
      const text = [`📣 **Стак ${id} — на прак!** (собрал ${clean(i.member.displayName)})`,
        ...STACK_LANES.map(([l, title, emoji]) => `${emoji} ${title}: ${st.slots[l] ? `<@${st.slots[l]}>` : '—'}`),
        'Заходите в войс — время и лобби скажет менеджер в этом чате 👇'].join('\n');
      await chat.send({ content: text, allowedMentions: { users: ids } });
      return void i.update({ content: `📣 Стак ${id} позван в ${chat}.`, components: [] });
    }
    if (action === 'kick') {
      const opts = STACK_LANES.filter(([l]) => st.slots[l]).map(([l, title, emoji]) => ({ label: `${title}: ${nickOf(st.slots[l], members, profiles)}`.slice(0, 100), value: st.slots[l], emoji }));
      if (!opts.length) return void i.update({ content: 'Стак пустой.', components: [] });
      const sel = new StringSelectMenuBuilder().setCustomId('board:stkick').setPlaceholder('Кого убрать?').addOptions(opts);
      return void i.update({ content: `Стак ${id}: кого вернуть в пул?`, components: [new ActionRowBuilder().addComponents(sel)] });
    }
  }
  if (i.customId === 'board:stkick') {
    removeFromStacks(i.values[0]); refreshSoon(i.guild);
    return void i.update({ content: `➖ ${label(i.values[0])} вернулся в пул.`, components: [] });
  }
  return undefined;
}

async function onStackButton(i) {
  if (!canEdit(i.member)) return void i.reply({ content: 'Собирать стаки могут менеджеры (организации и агентов) и админы.', flags: MessageFlags.Ephemeral });
  const action = i.customId.split(':')[2];
  if (action === 'auto') {
    const players = agentList(i.guild.members.cache, loadRoster(), loadProfiles()).filter(({ team }) => !team)
      .map(({ m, p }) => ({ id: m.id, rank: p?.rank ?? 0, lanes: p?.lanes ?? [] }));
    const made = autoBuild(players);
    refreshSoon(i.guild);
    return void i.reply({ content: made.length ? `⚡ Собрано: ${made.map((s) => `Стак ${s.id}`).join(', ')}. Поправь вручную, если нужно.` : 'Свободных агентов вне стаков меньше 5 — новый стак не собрать.', flags: MessageFlags.Ephemeral });
  }
  const sel = new StringSelectMenuBuilder().setCustomId(`board:stpick:${action}`).setPlaceholder('Какой стак?').addOptions(stackOptions());
  const q = { call: 'Какой стак позвать на прак?', drop: 'Какой стак распустить?', kick: 'Из какого стака убрать игрока?' }[action];
  return void i.reply({ content: q, components: [new ActionRowBuilder().addComponents(sel)], flags: MessageFlags.Ephemeral });
}


/** Редактор одной команды — эфемерно (виден только тому, кто открыл). */
function editorPayload(guild, key, page = 'main', note = '') {
  const data = loadRoster();
  const team = data.teams[key];
  if (!team) return { content: 'Команда не найдена — открой редактор заново.', embeds: [], components: [] };
  const p = teamPayload(team, key, guild.members.cache, loadProfiles(), { page, note });
  return { content: '', embeds: p.embeds, components: p.components, allowedMentions: NO_PINGS };
}

const DENY = 'Менять составы с доски могут менеджеры (организации и агентов) и админы.';
const teamOf = (userId, exceptKey) => Object.entries(loadRoster().teams).find(([k, t]) => k !== exceptKey
  && (Object.values(t.slots ?? {}).includes(userId) || (t.subs ?? []).includes(userId)));

async function onSelect(i) {
  const [, kind, key, slot] = i.customId.split(':');
  if (!canEdit(i.member)) return void i.reply({ content: DENY, flags: MessageFlags.Ephemeral });
  const userId = i.values[0];
  if (kind === 'slot' && userId) {
    // капитана другой команды случайно не забираем: сначала подтверждение
    const other = teamOf(userId, key);
    if (other && other[1].captainId === userId) {
      return void i.reply({
        content: `⚠️ <@${userId}> — капитан команды **${other[1].name}**. Перенести в **${loadRoster().teams[key]?.name}** (${SLOTS.find(([s]) => s === slot)?.[1]})?`,
        components: [new ActionRowBuilder().addComponents(
          new ButtonBuilder().setCustomId(`board:mv:${key}:${slot}:${userId}`).setLabel('Да, перенести').setStyle(ButtonStyle.Danger),
          new ButtonBuilder().setCustomId('board:cancel').setLabel('Отмена').setStyle(ButtonStyle.Secondary),
        )],
        flags: MessageFlags.Ephemeral, allowedMentions: NO_PINGS,
      });
    }
  }
  await i.deferUpdate();
  const team = loadRoster().teams[key];
  if (!team) return void i.followUp({ content: 'Команда не найдена — доска обновится.', flags: MessageFlags.Ephemeral });
  let note;
  let page = 'main';
  if (kind === 'slot') {
    const [, title] = SLOTS.find(([s]) => s === slot) ?? [];
    if (slot === 'gold') page = 'more';
    if (userId) {
      if (team.slots?.[slot] === userId) return undefined;
      const lines = await movePlayer(i.guild, userId, key, slot);
      note = `✅ ${lines.join('; ')}`;
      rosterLog(i.guild, `📋 ${i.user} с доски: <@${userId}> → ${lines.join('; ')}`);
    } else {
      const prev = team.slots?.[slot];
      if (!prev) return undefined;
      await updateTeam(i.guild, key, { slots: { [slot]: null } });
      note = `✅ <@${prev}> убран из слота «${title}»`;
      rosterLog(i.guild, `📋 ${i.user} с доски: <@${prev}> убран из **${team.name}** (${title})`);
    }
  } else if (kind === 'cap') {
    page = 'more';
    await updateTeam(i.guild, key, { captainId: userId ?? null });
    note = userId ? `✅ Капитан: <@${userId}>` : '✅ Капитан снят';
    rosterLog(i.guild, `📋 ${i.user} с доски: капитан **${team.name}** → ${userId ? `<@${userId}>` : '—'}`);
  } else {
    page = 'more';
    const inSlots = new Set(Object.values(team.slots ?? {}).filter(Boolean));
    const subs = i.values.filter((id) => !inSlots.has(id) && !teamOf(id, key));
    await updateTeam(i.guild, key, { subs });
    const skipped = i.values.length - subs.length;
    note = `✅ Запасные: ${subs.length ? subs.map((id) => `<@${id}>`).join(', ') : '—'}${skipped ? `\n⚠️ Пропущено ${skipped}: игрок уже в основе этой или в другой команде` : ''}`;
    rosterLog(i.guild, `📋 ${i.user} с доски: запасные **${team.name}** → ${subs.map((id) => `<@${id}>`).join(', ') || '—'}`);
  }
  return void i.editReply(editorPayload(i.guild, key, page, note)).catch(() => {});
}

async function onTeamPick(i) {
  if (!canEdit(i.member)) return void i.reply({ content: DENY, flags: MessageFlags.Ephemeral });
  return void i.reply({ ...editorPayload(i.guild, i.values[0]), flags: MessageFlags.Ephemeral, allowedMentions: NO_PINGS });
}

async function onButton(i) {
  const [, kind, key, arg, userId] = i.customId.split(':');
  if (kind === 'cancel') return void i.update({ content: 'Отменено.', components: [] });
  if (!canEdit(i.member)) return void i.reply({ content: DENY, flags: MessageFlags.Ephemeral });
  if (kind === 'mv') {
    await i.update({ content: '⏳ Переношу…', components: [] });
    const lines = await movePlayer(i.guild, userId, key, arg);
    rosterLog(i.guild, `📋 ${i.user} с доски: <@${userId}> → ${lines.join('; ')}`);
    return void i.editReply({ content: `✅ ${lines.join('; ')}`, components: [], allowedMentions: NO_PINGS });
  }
  // nav / ref: перерисовать редактор по актуальным данным
  return void i.update(editorPayload(i.guild, key, arg === 'more' ? 'more' : 'main', kind === 'ref' ? '🔄 Обновлено' : ''));
}
export function registerRosterBoard(client) {
  client.on(Events.InteractionCreate, (i) => {
    if (i.isButton?.() && i.customId.startsWith('board:st:')) {
      onStackButton(i).catch((e) => console.error('Доска стаков:', e.message));
      return;
    }
    if (i.isStringSelectMenu?.() && /^board:(agent|agst|agln|stpick|stkick)/.test(i.customId)) {
      onAgentFlow(i).catch(async (e) => {
        console.error('Доска составов:', e.message);
        const msg = { content: `❌ Не получилось: ${e.message}`, components: [] };
        if (i.deferred || i.replied) await i.editReply(msg).catch(() => {}); else await i.reply({ ...msg, flags: MessageFlags.Ephemeral }).catch(() => {});
      });
      return;
    }
    if (i.isStringSelectMenu?.() && i.customId === 'board:team') {
      onTeamPick(i).catch((e) => console.error('Доска составов:', e.message));
      return;
    }
    if (i.isButton?.() && i.customId.startsWith('board:')) {
      onButton(i).catch((e) => console.error('Доска составов:', e.message));
      return;
    }
    if (!i.isUserSelectMenu?.() || !/^board:(slot|subs|cap):/.test(i.customId)) return;
    onSelect(i).catch(async (e) => {
      console.error('Доска составов:', e.message);
      await i.followUp({ content: `❌ Не получилось: ${e.message}`, flags: MessageFlags.Ephemeral }).catch(() => {});
    });
  });
  let timer = null;
  setRosterChangeHook((guild) => { clearTimeout(timer); timer = setTimeout(() => refreshBoard(guild).catch((e) => console.error('Доска составов:', e.message)), 2500); });
  client.once(Events.ClientReady, () => {
    const g = client.guilds.cache.get(config.homeGuildId);
    if (g) refreshBoard(g).catch((e) => console.error('Доска составов:', e.message));
  });
}

export const _test = { teamPayload, fitMark, poolPayload, playerLabel, avgRank, overviewPayload, agentsPayload };
