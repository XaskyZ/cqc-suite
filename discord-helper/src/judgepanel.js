/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
// Судейская панель CQC Лиги: матчи вечера с сайта cqc.kz (готовность, лобби, статус, таймер 10 минут)
// и кнопки судьи — техлуз, двойной техлуз, счёт, переигровка. Действия уходят в API сайта от имени нажавшего.
import fs from 'node:fs';
import path from 'node:path';
import {
  ActionRowBuilder, ButtonBuilder, ButtonStyle, ChannelType, EmbedBuilder, Events, MessageFlags, PermissionFlagsBits,
  StringSelectMenuBuilder,
} from 'discord.js';
import { ROOT, config } from './config.js';
import { logEvent } from './logs.js';

const API = (process.env.LEAGUE_API_URL ?? 'https://cqc.kz').replace(/\/$/, '');
const TOKEN = () => config.leagueApiToken;
const FILE = path.join(ROOT, 'data', 'judgepanel.json');
export const JUDGE_CHANNEL = 'судейская-лига';
const STAFF_CATEGORY = '1567906581499093112';
const JUDGE_ROLES = ['Ивент-менеджер'];
const GRACE_MIN = 10;
const FORA_MIN = 5; // фора сверх правила 10 минут (решение владельца лиги)
const DEADLINE_MIN = GRACE_MIN + FORA_MIN;
const REFRESH_MS = 60_000;
const TZ = 'Asia/Almaty';
const EPHEMERAL = MessageFlags.Ephemeral;
const NO_PINGS = { parse: [] };
const ephemeral = (content, extra = {}) => ({ content, flags: EPHEMERAL, allowedMentions: NO_PINGS, ...extra });

const dayOf = (iso) => new Intl.DateTimeFormat('en-CA', { timeZone: TZ }).format(new Date(iso));
export const hhmm = (ms) => new Intl.DateTimeFormat('ru-RU', { timeZone: TZ, hour: '2-digit', minute: '2-digit' }).format(new Date(ms));
const STATUS = {
  scheduled: '⏳ не сыгран', reported: '📝 результат внесён', disputed: '⚠️ спор', confirmed: '✅ подтверждён',
  forfeit: '🏳️ техлуз', double_forfeit: '🏳️ двойной техлуз',
};

let state = { messageId: null, channelId: null };
try { state = { ...state, ...JSON.parse(fs.readFileSync(FILE, 'utf8')) }; } catch { /* первый запуск */ }
const saveState = () => { fs.mkdirSync(path.dirname(FILE), { recursive: true }); fs.writeFileSync(`${FILE}.tmp`, JSON.stringify(state)); fs.renameSync(`${FILE}.tmp`, FILE); };

async function api(method, route, body) {
  if (!TOKEN()) throw new Error('нет LEAGUE_API_TOKEN в .env бота');
  const res = await fetch(`${API}${route}`, {
    method, signal: AbortSignal.timeout(10_000),
    headers: { Authorization: `Bearer ${TOKEN()}`, 'Content-Type': 'application/json' },
    body: body ? JSON.stringify(body) : undefined,
  });
  const json = await res.json().catch(() => ({ ok: false, error: `HTTP ${res.status}` }));
  if (!res.ok || json.ok === false) throw new Error(json.error ?? `сайт ответил ${res.status}`);
  return json;
}

// Вечер не кончается в полночь: несыгранные матчи последних 18 часов остаются в панели (катки после 00:00).
const CARRY_OVER_MS = 18 * 3600_000;
const OPEN = new Set(['scheduled', 'reported', 'disputed']);

/** Матчи вечера (по дате Алматы) + незакрытые матчи последних 18 ч со всех лиг + карта «имя команды → id». */
export function tonight(stateJson, now = Date.now()) {
  const today = dayOf(now);
  const teamIds = {};
  const matches = [];
  for (const l of stateJson.leagues ?? []) {
    for (const t of l.teams ?? []) teamIds[t.name] = t.id;
    for (const m of l.matches ?? []) {
      if (!m.scheduled_at) continue;
      const start = Date.parse(m.scheduled_at);
      const carried = OPEN.has(m.status) && start < now && now - start < CARRY_OVER_MS;
      if (dayOf(m.scheduled_at) === today || carried) matches.push({ ...m, tier: m.tier ?? l.tier });
    }
  }
  matches.sort((a, b) => a.scheduled_at.localeCompare(b.scheduled_at) || a.tier.localeCompare(b.tier) || a.tour - b.tour || a.id - b.id);
  return { matches, teamIds };
}

const yesNo = (v) => (v === true ? '✅' : v === false ? '❌' : '—');

/** Строка матча для панели: время, пара, готовность, лобби, статус, таймер. */
export function matchLine(m, now = Date.now(), { after = null } = {}) {
  const start = Date.parse(m.scheduled_at);
  const deadline = start + DEADLINE_MIN * 60_000;
  const score = m.score_home != null ? ` **${m.score_home}:${m.score_away}**` : '';
  const lines = [`**${hhmm(start)}** · Лига ${m.tier} · тур ${m.tour} · **${m.home}** vs **${m.away}**${score}`,
    `${STATUS[m.status] ?? m.status} · готовность: ${m.home} ${yesNo(m.home_ready)} / ${m.away} ${yesNo(m.away_ready)} · лобби: ${yesNo(m.lobby)}`];
  if (m.status === 'scheduled' && after != null) {
    lines.push(`⏭️ играется **после окончания тура ${after}** (без дедлайна)`);
  } else if (m.status === 'scheduled') {
    const left = Math.ceil((deadline - now) / 60_000);
    lines.push(now < start ? `⏰ время на старт истекает в **${hhmm(deadline)}** (матч через ${Math.ceil((start - now) / 60_000)} мин)`
      : left > 0 ? `⏰ время на старт истекает в **${hhmm(deadline)}** — осталось **${left} мин**`
        : `🚨 время на старт истекло в **${hhmm(deadline)}** — не начали? Техлуз`);
  }
  return lines.join('\n');
}

/** Для матчей, стоящих в одно время в одной лиге: тур не первый → играется после предыдущего тура. */
export function queueAfter(matches) {
  const first = {};
  for (const m of matches) { const k = `${m.tier}|${m.scheduled_at}`; first[k] = Math.min(first[k] ?? Infinity, m.tour); }
  return (m) => (m.tour > first[`${m.tier}|${m.scheduled_at}`] ? m.tour - 1 : null);
}

/** Несыгранные матчи без даты — только для сведения: без дедлайнов и без кнопок. */
export function undatedText(stateJson) {
  const rows = [];
  for (const l of stateJson.leagues ?? []) {
    // матчи выбывших команд (withdrawn) — не показываем: их не сыграют
    const out = new Set((l.teams ?? []).filter((t) => t.withdrawn || t.withdrawn_at).map((t) => t.name));
    const list = (l.matches ?? []).filter((m) => !m.scheduled_at && m.status === 'scheduled' && !out.has(m.home) && !out.has(m.away)).sort((a, b) => a.tour - b.tour || a.id - b.id);
    if (!list.length) continue;
    const tours = [...new Set(list.map((m) => m.tour))];
    rows.push(`Лига ${l.tier} · тур${tours.length > 1 ? 'ы' : ''} ${tours.join(', ')}: ${list.map((m) => `${m.home}–${m.away}`).join(' · ')}`);
  }
  return rows.length ? `📅 **Дата уточняется** (без дедлайна):\n${rows.join('\n')}` : '';
}

export function panelPayload(stateJson, now = Date.now()) {
  const { matches } = tonight(stateJson, now);
  const afterOf = queueAfter(matches);
  const undated = undatedText(stateJson);
  const embed = new EmbedBuilder().setColor(0xe8b341).setTitle(`⚖️ Судейская панель · ${new Intl.DateTimeFormat('ru-RU', { timeZone: TZ, day: '2-digit', month: 'long' }).format(new Date(now))}`)
    .setDescription([
      matches.length
        ? `Правило: команда, которая за **${GRACE_MIN} минут (+${FORA_MIN} мин форы)** от времени матча не зашла в лобби и не начала игру, получает **техлуз**.\n\n${matches.map((m) => matchLine(m, now, { after: afterOf(m) })).join('\n\n')}`
        : 'Сегодня матчей лиги нет.',
      undated,
    ].filter(Boolean).join('\n\n').slice(0, 4096))
    .setFooter({ text: `Обновляется раз в минуту · последнее: ${hhmm(now)} · выбери матч ниже, чтобы вынести решение` });
  const components = [];
  if (matches.length) {
    components.push(new ActionRowBuilder().addComponents(new StringSelectMenuBuilder().setCustomId('judge:pick').setPlaceholder('Выбрать матч для решения')
      .addOptions(matches.slice(0, 25).map((m) => ({
        label: `${hhmm(Date.parse(m.scheduled_at))} ${m.home} vs ${m.away}`.slice(0, 100),
        description: `Лига ${m.tier}, тур ${m.tour} · ${STATUS[m.status] ?? m.status}`.slice(0, 100), value: String(m.id),
      })))));
  }
  return { embeds: [embed], components, allowedMentions: NO_PINGS };
}

const isJudge = (member) => member?.permissions?.has(PermissionFlagsBits.Administrator)
  || member?.roles?.cache?.some((r) => JUDGE_ROLES.includes(r.name));

// Действия: id → [подпись, тело запроса по матчу и id команд]
function actions(m, teamIds) {
  return {
    fh: [`🏳️ Техлуз ${m.home}`, { action: 'forfeit', winner_team_id: teamIds[m.away] }, `техлуз команде ${m.home} (победа ${m.away} 2:0)`],
    fa: [`🏳️ Техлуз ${m.away}`, { action: 'forfeit', winner_team_id: teamIds[m.home] }, `техлуз команде ${m.away} (победа ${m.home} 2:0)`],
    dd: ['🏳️ Двойной техлуз', { action: 'double_forfeit' }, 'двойной техлуз (0:2 обеим)'],
    s20: ['2:0', { action: 'result', score_home: 2, score_away: 0 }, `счёт ${m.home} 2:0 ${m.away}`],
    s11: ['1:1', { action: 'result', score_home: 1, score_away: 1 }, `счёт ${m.home} 1:1 ${m.away}`],
    s02: ['0:2', { action: 'result', score_home: 0, score_away: 2 }, `счёт ${m.home} 0:2 ${m.away}`],
    ro: ['↩️ Переиграть/открыть', { action: 'reopen' }, 'матч открыт заново'],
  };
}

async function findMatch(id) {
  const st = await api('GET', '/league/api/state/');
  const { teamIds } = tonight(st);
  for (const l of st.leagues ?? []) for (const t of l.teams ?? []) teamIds[t.name] = t.id;
  for (const l of st.leagues ?? []) {
    const m = (l.matches ?? []).find((x) => String(x.id) === String(id));
    if (m) {
      const same = (l.matches ?? []).map((x) => ({ ...x, tier: x.tier ?? l.tier }));
      return { m: { ...m, tier: m.tier ?? l.tier }, teamIds, after: queueAfter(same)({ ...m, tier: m.tier ?? l.tier }) };
    }
  }
  throw new Error('матч не найден на сайте');
}

function controls(m, teamIds) {
  const a = actions(m, teamIds);
  const btn = (k, style) => new ButtonBuilder().setCustomId(`judge:ask:${m.id}:${k}`).setLabel(a[k][0].slice(0, 80)).setStyle(style);
  return [
    new ActionRowBuilder().addComponents(btn('fh', ButtonStyle.Danger), btn('fa', ButtonStyle.Danger), btn('dd', ButtonStyle.Danger)),
    new ActionRowBuilder().addComponents(btn('s20', ButtonStyle.Primary), btn('s11', ButtonStyle.Primary), btn('s02', ButtonStyle.Primary), btn('ro', ButtonStyle.Secondary)),
  ];
}

async function onInteraction(i) {
  const id = i.customId ?? '';
  if (!id.startsWith('judge:')) return;
  if (!isJudge(i.member)) return void i.reply(ephemeral('Решения выносят только ивент-менеджеры и админы.'));
  const [, kind, matchId, key] = id.split(':');
  try {
    if (kind === 'pick') {
      await i.deferReply({ flags: EPHEMERAL });
      const { m, teamIds, after } = await findMatch(i.values[0]);
      return void i.editReply({ content: `**${m.home} vs ${m.away}** · Лига ${m.tier}, тур ${m.tour}\n${matchLine(m, Date.now(), { after })}\n\nВыбери решение (будет подтверждение):`, components: controls(m, teamIds) });
    }
    // Два подтверждения по очереди: «Точно ма?» → «Прям уверен сын ба?» → решение.
    if (kind === 'ask' || kind === 'ask2') {
      const { m, teamIds } = await findMatch(matchId);
      const [, , what] = actions(m, teamIds)[key];
      const first = kind === 'ask';
      const row = new ActionRowBuilder().addComponents(
        new ButtonBuilder().setCustomId(first ? `judge:ask2:${matchId}:${key}` : `judge:do:${matchId}:${key}`)
          .setLabel(first ? 'Да' : 'Да, уверен').setStyle(ButtonStyle.Danger),
        new ButtonBuilder().setCustomId(`judge:pick-back:${matchId}`).setLabel('Отмена').setStyle(ButtonStyle.Secondary),
      );
      const q = first ? 'Точно ма? 🤨' : 'Прям уверен сын ба? 🧐';
      return void i.update({ content: `${q}\n**${m.home} vs ${m.away}** — ${what}.`, components: [row] });
    }
    if (kind === 'pick-back') {
      const { m, teamIds } = await findMatch(matchId);
      return void i.update({ content: `**${m.home} vs ${m.away}** — отменено. Выбери решение:`, components: controls(m, teamIds) });
    }
    if (kind === 'do') {
      await i.deferUpdate();
      const { m, teamIds } = await findMatch(matchId);
      const [, body, what] = actions(m, teamIds)[key];
      if (body.action === 'forfeit' && !body.winner_team_id) throw new Error('не нашёл id команды на сайте');
      const reason = body.action === 'result' ? `Счёт выставлен судьёй в Discord` : `Решение судьи в Discord: ${what}. Правило 10 минут (лобби/старт)`;
      await api('POST', '/league/api/judge/', { match_id: Number(matchId), ...body, reason, actor_discord_id: i.user.id });
      logEvent(i.guild, `⚖️ ${i.user} · **${m.home} vs ${m.away}** (Лига ${m.tier}, тур ${m.tour}) — ${what}`);
      await i.editReply({ content: `✅ Готово: **${m.home} vs ${m.away}** — ${what}. На сайте обновлено.`, components: [] });
      return void refresh(i.client).catch(() => {});
    }
  } catch (err) {
    console.error('Судейская панель:', err.message, `[нажал ${i.user?.username} ${i.user?.id}]`);
    const msg = `❌ Не получилось: ${err.message}`;
    if (i.deferred || i.replied) await i.editReply({ content: msg, components: [] }).catch(() => {});
    else await i.reply(ephemeral(msg)).catch(() => {});
  }
}

async function judgeChannel(guild) {
  let ch = guild.channels.cache.find((c) => c.type === ChannelType.GuildText && c.name.includes(JUDGE_CHANNEL));
  if (!ch) {
    ch = await guild.channels.create({ name: `⚖️┃${JUDGE_CHANNEL}`, type: ChannelType.GuildText, parent: STAFF_CATEGORY, topic: 'Судейство CQC Лиги: матчи вечера и решения (техлуз, счёт). Только ивент-менеджеры и админы.' });
    await ch.lockPermissions().catch(() => {});
  }
  return ch;
}

let busy = false;
export async function refresh(client) {
  if (busy || !TOKEN()) return;
  busy = true;
  try {
    const guild = client.guilds.cache.get(config.homeGuildId);
    if (!guild) return;
    const ch = await judgeChannel(guild);
    const payload = panelPayload(await api('GET', '/league/api/state/'));
    const msg = state.messageId && state.channelId === ch.id ? await ch.messages.fetch(state.messageId).catch(() => null) : null;
    if (msg) await msg.edit(payload);
    else {
      const sent = await ch.send(payload);
      await sent.pin().catch(() => {});
      state = { messageId: sent.id, channelId: ch.id };
      saveState();
    }
  } catch (err) {
    console.error('Судейская панель (обновление):', err.message);
  } finally { busy = false; }
}

export function registerJudgePanel(client) {
  client.on(Events.InteractionCreate, (i) => { if (i.isButton?.() || i.isStringSelectMenu?.()) onInteraction(i); });
  client.once(Events.ClientReady, () => {
    refresh(client);
    setInterval(() => refresh(client), REFRESH_MS).unref();
  });
}

export const _test = { tonight, matchLine, panelPayload, actions, isJudge };
