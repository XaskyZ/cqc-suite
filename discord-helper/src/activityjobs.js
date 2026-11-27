/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
// Циклы и штаб системы активности:
//  • понедельник 12:00 (Алматы) — «Итоги недели» картинкой + роль «🔥 Актив недели» топ-3 + прирост звёзд MLBB;
//  • 1-е число 12:00 — «Зал славы месяца»;
//  • /статистика-сервера (штаб) — обзор с графиками, неактивные, активность составов.
import {
  AttachmentBuilder, EmbedBuilder, Events, MessageFlags, PermissionFlagsBits, SlashCommandBuilder,
} from 'discord.js';
import {
  ACHIEVEMENT, dayKey, grantAchievement, hourOf, markDirty, monthOf, periodStats, saveDays, serverSeries, shiftDay, weekStart, weeklyState,
} from './activity.js';
import { fmt, gdata, hoursText, levelFromXp, markLevelsDirty, udata, withMembers } from './levels.js';
import { loadProfiles } from './verify.js';
import { loadRoster, teamRoleMemberIds } from './roster.js';

export const WEEK_ROLE = '🔥 Актив недели';
const EPHEMERAL = MessageFlags.Ephemeral;
const NO_PINGS = { parse: [] };
const CHECK_MS = 10 * 60_000;
const RUN_HOUR = 12;
const INACTIVE_DAYS = 14;
const MIN_ACTIVE_FOR_DIGEST = 3;

const activityChannel = (guild) => guild.channels.cache.find((c) => c.isTextBased?.() && !c.isVoiceBased?.() && c.name.toLowerCase().includes('активность')) ?? null;
const rangeLabel = (from, to) => `${from.slice(8, 10)}.${from.slice(5, 7)} — ${to.slice(8, 10)}.${to.slice(5, 7)}`;
const starsOf = (rank) => (rank >= 136 ? rank - 136 : null);

/** Сводка периода: топы по опыту/войсу/сообщениям, итоги сервера. */
export function periodSummary(guildId, from, to) {
  const stats = periodStats(guildId, from, to);
  const rows = [...stats].map(([id, s]) => ({ id, ...s }));
  const by = (k) => [...rows].filter((r) => r[k] > 0).sort((a, b) => b[k] - a[k]);
  return {
    from, to,
    byXp: by('x'), byVoice: by('v'), byMsg: by('m'),
    totals: { m: rows.reduce((s, r) => s + r.m, 0), v: rows.reduce((s, r) => s + r.v, 0), active: rows.length },
  };
}

/** Прирост звёзд MLBB к прошлому снимку: [{id, gain, rank}] по убыванию. */
export function starGains(snap, profiles) {
  const out = [];
  for (const [id, p] of Object.entries(profiles)) {
    const before = snap[id];
    if (before == null || p.rank == null) continue;
    const gain = p.rank - before;
    if (gain > 0) out.push({ id, gain, rank: p.rank });
  }
  return out.sort((a, b) => b.gain - a.gain);
}

async function weekRole(guild) {
  let role = guild.roles.cache.find((r) => r.name === WEEK_ROLE);
  if (role) return role;
  role = await guild.roles.create({ name: WEEK_ROLE, colors: { primaryColor: 0xff8a2a }, hoist: false, mentionable: false, reason: 'Роль топ-3 активности недели' });
  // над ролями линий, чтобы цвет ника был виден всю неделю
  const anchor = guild.roles.cache.find((r) => r.name === 'EXP');
  if (anchor) await role.setPosition(anchor.position + 1).catch((e) => console.error('[activity] позиция роли:', e.message));
  return role;
}

async function rotateWeekRole(guild, winners) {
  const role = await weekRole(guild);
  await guild.members.fetch().catch(() => {});
  for (const m of role.members.values()) if (!winners.includes(m.id)) await m.roles.remove(role, 'Неделя закончилась').catch(() => {});
  for (const id of winners) {
    const m = guild.members.cache.get(id);
    if (m && !m.roles.cache.has(role.id)) await m.roles.add(role, 'Топ-3 активности недели').catch((e) => console.error('[activity] роль:', e.message));
  }
}

/** Итоги прошедшей недели. force — запустить сейчас (проверка штабом). */
export async function runWeekly(guild, { now = Date.now(), force = false } = {}) {
  const today = dayKey(now);
  const thisWeek = weekStart(today);
  const st = weeklyState(guild.id);
  if (!force && st.lastWeek === thisWeek) return null;
  const from = shiftDay(thisWeek, -7);
  const to = shiftDay(thisWeek, -1);
  const sum = periodSummary(guild.id, from, to);
  const profiles = loadProfiles();
  const gains = starGains(st.rankSnap ?? {}, profiles);
  // снимок рангов на начало новой недели
  st.rankSnap = Object.fromEntries(Object.entries(profiles).filter(([, p]) => p.rank != null).map(([id, p]) => [id, p.rank]));
  st.lastWeek = thisWeek;
  markDirty();
  saveDays(true);
  const ch = activityChannel(guild);
  if (!ch || sum.totals.active < MIN_ACTIVE_FOR_DIGEST) return null;

  const top = await withMembers(guild, sum.byXp.map((r) => ({ id: r.id, value: r.x, level: levelFromXp(gdata(guild.id).users[r.id]?.xp ?? 0) })), 3);
  const pick = async (list, key) => (await withMembers(guild, list.map((r) => ({ id: r.id, value: r[key] })), 1))[0] ?? null;
  const voiceKing = await pick(sum.byVoice, 'v');
  const chatKing = await pick(sum.byMsg, 'm');
  const users = gdata(guild.id).users;
  const streakRows = Object.entries(users).map(([id, u]) => ({ id, value: u.streak?.last >= to ? u.streak.count : 0 })).filter((r) => r.value > 0).sort((a, b) => b.value - a.value);
  const streakKing = (await withMembers(guild, streakRows, 1))[0] ?? null;
  const starKing = (await withMembers(guild, gains.map((g) => ({ id: g.id, value: g.gain })), 1))[0] ?? null;

  const winners = top.map((r) => r.id);
  await rotateWeekRole(guild, winners).catch((e) => console.error('[activity] ротация роли:', e.message));
  for (const id of winners) grantAchievement(udata(guild.id, id), 'top_week', now);
  markLevelsDirty();
  st.winners = winners;

  const { renderWeeklyCard } = await import('./activitycard.js');
  const png = await renderWeeklyCard({
    label: rangeLabel(from, to), top, voiceKing, chatKing, streakKing, starKing, totals: sum.totals,
  });
  const lines = [
    `## 🏆 Итоги недели · ${rangeLabel(from, to)}`,
    top.length ? `👑 Топ-3 недели: ${top.map((r) => `<@${r.id}>`).join(', ')} — роль **${WEEK_ROLE}** на неделю и достижение ${ACHIEVEMENT.top_week.emoji}` : null,
    voiceKing ? `🎙️ Король войса — <@${voiceKing.id}> (${hoursText(voiceKing.value)})` : null,
    chatKing ? `💬 Главный болтун — <@${chatKing.id}> (${fmt(chatKing.value)} сообщ.)` : null,
    streakKing ? `🔥 Самый стойкий — <@${streakKing.id}> (стрик ${streakKing.value} дн.)` : null,
    starKing ? `⭐ Рост в MLBB — <@${starKing.id}> (+${starKing.value}★)` : null,
    `-# Сообщений: ${fmt(sum.totals.m)} · в войсе: ${hoursText(sum.totals.v)} · активных: ${sum.totals.active}`,
  ].filter(Boolean);
  await ch.send({
    content: lines.join('\n'), files: [new AttachmentBuilder(png, { name: 'week.png' })],
    allowedMentions: { users: winners },
  });
  return { winners, sum };
}

/** Зал славы прошедшего месяца. */
export async function runMonthly(guild, { now = Date.now(), force = false } = {}) {
  const today = dayKey(now);
  const month = monthOf(today);
  const st = weeklyState(guild.id);
  if (!force && st.lastMonth === month) return null;
  const prevLast = shiftDay(`${month}-01`, -1);
  const from = `${monthOf(prevLast)}-01`;
  const sum = periodSummary(guild.id, from, prevLast);
  st.lastMonth = month;
  markDirty();
  saveDays(true);
  const ch = activityChannel(guild);
  if (!ch || sum.totals.active < MIN_ACTIVE_FOR_DIGEST) return null;
  const top = await withMembers(guild, sum.byXp.map((r) => ({ id: r.id, value: r.x })), 5);
  const monthName = new Date(`${from}T12:00:00Z`).toLocaleDateString('ru-RU', { month: 'long', year: 'numeric' });
  const medal = ['🥇', '🥈', '🥉', '4.', '5.'];
  const embed = new EmbedBuilder()
    .setColor(0xffd76a)
    .setTitle(`🏛️ Зал славы — ${monthName}`)
    .setDescription(top.map((r, i) => `${medal[i]} <@${r.id}> — **${fmt(r.value)} XP**`).join('\n') || '—')
    .addFields({ name: 'Месяц сервера', value: `💬 ${fmt(sum.totals.m)} сообщений · 🎙️ ${hoursText(sum.totals.v)} в войсе · 👥 ${sum.totals.active} активных` });
  await ch.send({ embeds: [embed], allowedMentions: NO_PINGS });
  return { top };
}

// ---------- штаб: /статистика-сервера ----------

export const statsCommands = [
  new SlashCommandBuilder()
    .setName('server-stats').setNameLocalizations({ ru: 'статистика-сервера' })
    .setDescription('Server activity stats (staff)').setDescriptionLocalizations({ ru: 'Статистика активности сервера (штаб)' })
    .setDefaultMemberPermissions(PermissionFlagsBits.ManageGuild)
    .addStringOption((o) => o.setName('section').setNameLocalizations({ ru: 'раздел' }).setDescription('Что показать')
      .addChoices({ name: 'обзор', value: 'overview' }, { name: 'неактивные', value: 'inactive' }, { name: 'составы', value: 'teams' }))
    .setContexts(0),
  new SlashCommandBuilder()
    .setName('weekly-digest').setNameLocalizations({ ru: 'итоги-недели' })
    .setDescription('Post weekly results now (admins)').setDescriptionLocalizations({ ru: 'Опубликовать итоги недели сейчас (админы)' })
    .setDefaultMemberPermissions(PermissionFlagsBits.Administrator)
    .setContexts(0),
];

/** Неактивные: на сервере, не бот, без активности INACTIVE_DAYS дней (или никогда). */
export function inactiveList(guild, members, now = Date.now()) {
  const users = gdata(guild.id).users;
  const cut = now - INACTIVE_DAYS * 86_400_000;
  return [...members.values()]
    .filter((m) => !m.user.bot)
    .map((m) => ({ m, last: users[m.id]?.lastActive || 0 }))
    .filter((r) => r.last < cut)
    .sort((a, b) => a.last - b.last);
}

async function overview(i) {
  const g = i.guild;
  const series = serverSeries(g.id, 30);
  const today = dayKey();
  const week = periodSummary(g.id, shiftDay(today, -6), today);
  const prev = periodSummary(g.id, shiftDay(today, -13), shiftDay(today, -7));
  const { renderStatsChart } = await import('./activitycard.js');
  const png = await renderStatsChart({
    series,
    kpis: [
      ['Участников', fmt(g.memberCount), null],
      ['Активных за 7 дней', fmt(week.totals.active), prev.totals.active ? week.totals.active - prev.totals.active : null],
      ['Сообщений за 7 дней', fmt(week.totals.m), prev.totals.m ? week.totals.m - prev.totals.m : null],
      ['Войс за 7 дней, ч', fmt(week.totals.v / 60), prev.totals.v ? Math.round((week.totals.v - prev.totals.v) / 60) : null],
    ],
  });
  return i.editReply({ files: [new AttachmentBuilder(png, { name: 'stats.png' })] });
}

async function inactive(i) {
  const members = await i.guild.members.fetch();
  const list = inactiveList(i.guild, members);
  const lines = list.slice(0, 40).map(({ m, last }) => `• ${m} — ${last ? `<t:${Math.floor(last / 1000)}:R>` : 'ни разу'}`);
  const embed = new EmbedBuilder().setColor(0x99aab5)
    .setTitle(`💤 Неактивны ${INACTIVE_DAYS}+ дней: ${list.length} из ${members.filter((m) => !m.user.bot).size}`)
    .setDescription(lines.join('\n').slice(0, 4000) || 'Все активны 🎉')
    .setFooter({ text: list.length > 40 ? `Показаны первые 40 · учёт ведётся с ${dayKey()} для тех, кого ещё не видели` : 'Активность = опыт за сообщение или войс' });
  return i.editReply({ embeds: [embed], allowedMentions: NO_PINGS });
}

async function teams(i) {
  const today = dayKey();
  const week = periodStats(i.guild.id, shiftDay(today, -6), today);
  const users = gdata(i.guild.id).users;
  const embed = new EmbedBuilder().setColor(0x5865f2).setTitle('🛡️ Активность составов за 7 дней');
  for (const team of Object.values(loadRoster().teams).slice(0, 25)) {
    const ids = [...teamRoleMemberIds(team)];
    const rows = ids.map((id) => ({ id, s: week.get(id) ?? { x: 0, v: 0, m: 0 }, last: users[id]?.lastActive || 0 }))
      .sort((a, b) => b.s.x - a.s.x);
    const total = rows.reduce((s, r) => s + r.s.v, 0);
    const value = rows.map((r) => `${r.s.x ? '🟢' : r.last > Date.now() - 14 * 86_400_000 ? '🟡' : '🔴'} <@${r.id}> · ${fmt(r.s.x)} XP · ${hoursText(r.s.v)}`).join('\n');
    embed.addFields({ name: `${team.emoji ?? ''} ${team.name} — войс ${hoursText(total)}`, value: (value || '—').slice(0, 1024) });
  }
  embed.setFooter({ text: '🟢 активен на неделе · 🟡 был за 14 дней · 🔴 давно не видно' });
  return i.editReply({ embeds: [embed], allowedMentions: NO_PINGS });
}

async function onInteraction(i) {
  if (!i.isChatInputCommand?.() || !['server-stats', 'weekly-digest'].includes(i.commandName)) return;
  try {
    if (i.commandName === 'weekly-digest') {
      if (!i.memberPermissions?.has(PermissionFlagsBits.Administrator)) return void i.reply({ content: 'Только для администраторов.', flags: EPHEMERAL });
      await i.deferReply({ flags: EPHEMERAL });
      const res = await runWeekly(i.guild, { force: true });
      return void i.editReply(res ? `✅ Итоги опубликованы, топ-3: ${res.winners.map((id) => `<@${id}>`).join(', ') || '—'}` : 'Мало данных за прошлую неделю (нужно ≥ 3 активных) или нет канала «активность».');
    }
    if (!i.memberPermissions?.has(PermissionFlagsBits.ManageGuild)) return void i.reply({ content: 'Только для штаба.', flags: EPHEMERAL });
    await i.deferReply({ flags: EPHEMERAL });
    const section = i.options.getString('section') ?? 'overview';
    await ({ overview, inactive, teams }[section])(i);
  } catch (err) {
    console.error('[activity] команда:', err);
    const payload = { content: `Не получилось: ${err.message}` };
    if (i.deferred || i.replied) i.editReply(payload).catch(() => {}); else i.reply({ ...payload, flags: EPHEMERAL }).catch(() => {});
  }
}

export function registerActivityJobs(client) {
  client.on(Events.InteractionCreate, onInteraction);
  client.once(Events.ClientReady, () => {
    const tick = async () => {
      const now = Date.now();
      if (hourOf(now) < RUN_HOUR) return;
      const today = dayKey(now);
      for (const guild of client.guilds.cache.values()) {
        const st = weeklyState(guild.id);
        if (!st.lastWeek) { // первый запуск — считаем с этой недели, снимок рангов для прироста звёзд
          st.lastWeek = weekStart(today);
          st.lastMonth = monthOf(today);
          st.rankSnap = Object.fromEntries(Object.entries(loadProfiles()).filter(([, p]) => p.rank != null).map(([id, p]) => [id, p.rank]));
          markDirty();
          continue;
        }
        // runWeekly/runMonthly сами пропускают уже подведённые недели/месяцы — пропущенный понедельник догонится
        await runWeekly(guild, { now }).catch((e) => console.error('[activity] итоги недели:', e.message));
        await runMonthly(guild, { now }).catch((e) => console.error('[activity] зал славы:', e.message));
      }
    };
    setInterval(() => tick().catch((e) => console.error('[activity] тик:', e.message)), CHECK_MS).unref();
  });
}

export const _test = { periodSummary, starGains, inactiveList, starsOf };
