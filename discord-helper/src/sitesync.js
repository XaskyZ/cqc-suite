// Синхронизация составов с доской на cqc.kz (/league/board/). Сайт — главный источник составов.
//  • бот → сайт: игроки (ник, ранг, пик, линии, фри агент) — при старте и раз в 10 минут;
//  • бот → сайт: разовый импорт команд из roster.json; правки составов в Discord — PUT состава команды;
//  • сайт → бот: раз в минуту GET roster?since — изменившиеся составы применяются в Discord (роли, карточки, панели).
import fs from 'node:fs';
import path from 'node:path';
import { Events } from 'discord.js';
import { ROOT, config } from './config.js';
import { SLOTS, loadRoster, rosterLog, setRosterChangeHook, updateTeam } from './roster.js';
import { loadProfiles } from './verify.js';

const API = (process.env.LEAGUE_API_URL ?? 'https://cqc.kz').replace(/\/$/, '');
const FILE = path.join(ROOT, 'data', 'sitesync.json');
const PULL_MS = 60_000;
const PLAYERS_MS = 10 * 60_000;
const FREE_AGENT_ROLE = 'Фри агент';
const LANES = SLOTS.map(([s]) => s);

let state = { imported: false, since: null, pushed: {} };
try { state = { ...state, ...JSON.parse(fs.readFileSync(FILE, 'utf8')) }; } catch { /* первый запуск */ }
const saveState = () => { fs.mkdirSync(path.dirname(FILE), { recursive: true }); fs.writeFileSync(`${FILE}.tmp`, JSON.stringify(state)); fs.renameSync(`${FILE}.tmp`, FILE); };

/** Имя команды для сайта: приписку «Тест 3» сокращаем до «Т3» («CCG Тест 3» → «CCG Т3»). */
export const siteName = (name) => String(name).replace(/\s*тест\s*(\d+)/i, ' Т$1').trim();
const importItem = (key, t) => ({ key, name: siteName(t.name), emoji: t.emoji ?? '', captainId: t.captainId ?? null, slots: t.slots ?? {}, subs: t.subs ?? [] });

async function api(method, route, body) {
  if (!config.leagueApiToken) throw new Error('нет LEAGUE_API_TOKEN');
  const res = await fetch(`${API}${route}`, {
    method, signal: AbortSignal.timeout(15_000),
    headers: { Authorization: `Bearer ${config.leagueApiToken}`, 'Content-Type': 'application/json; charset=utf-8' },
    body: body ? JSON.stringify(body) : undefined,
  });
  const json = await res.json().catch(() => ({ ok: false, error: `HTTP ${res.status}` }));
  if (!res.ok || json.ok === false) { const e = new Error(json.error ?? `сайт ответил ${res.status}`); e.status = res.status; throw e; }
  return json;
}

/** Игроки для сайта: все верифицированные на сервере + фри агенты без верификации. */
/** rosterIds — все, кто в составах команд: их отправляем всегда (даже без верификации), чтобы на доске были ники. */
export function playersPayload(members, profiles, rosterIds = new Set()) {
  const out = [];
  for (const m of members.values()) {
    if (m.user.bot) continue;
    const p = profiles[m.id];
    const agent = m.roles.cache.some((r) => r.name === FREE_AGENT_ROLE);
    if (!p && !agent && !rosterIds.has(m.id)) continue;
    const base = String(m.displayName ?? '').replace(/\s*\([^()]*\)\s*$/, '').trim() || m.user.username;
    out.push({
      discord_id: m.id, nick: p?.nick ?? base, rank: p?.rank ?? null, peak: p?.peak ?? null,
      lanes: (p?.lanes ?? []).filter((l) => LANES.includes(l)), free_agent: agent,
    });
  }
  return out;
}

/** Команда сайта → поля ростера бота. */
export function fromSite(team) {
  const slots = Object.fromEntries(LANES.map((l) => [l, team.slots?.[l] ?? null]));
  return { slots, subs: (team.subs ?? []).filter(Boolean), captainId: team.captain_discord_id ?? null };
}

/** Отличается ли состав сайта от локального. */
export function differs(local, site) {
  const s = fromSite(site);
  if ((local.captainId ?? null) !== s.captainId) return true;
  if (LANES.some((l) => (local.slots?.[l] ?? null) !== s.slots[l])) return true;
  const a = [...(local.subs ?? [])].sort().join(','); const b = [...s.subs].sort().join(',');
  return a !== b;
}

const toSite = (t) => ({ captain_discord_id: t.captainId ?? null, slots: Object.fromEntries(LANES.map((l) => [l, t.slots?.[l] ?? null])), subs: t.subs ?? [] });

let applying = false; // правки, пришедшие с сайта, обратно не отправляем
let pushSupported = true;

async function pushPlayers(guild) {
  const members = await guild.members.fetch().catch(() => guild.members.cache);
  const rosterIds = new Set(Object.values(loadRoster().teams).flatMap((t) => [...Object.values(t.slots ?? {}), ...(t.subs ?? []), t.captainId]).filter(Boolean));
  const r = await api('PUT', '/league/api/players/', playersPayload(members, loadProfiles(), rosterIds));
  return r;
}

async function importOnce() {
  if (state.imported) return;
  const teams = Object.entries(loadRoster().teams).map(([key, t]) => importItem(key, t));
  await api('POST', '/league/api/roster/import/', teams);
  state.imported = Date.now(); saveState();
  console.log(`[sitesync] импортировано команд: ${teams.length}`);
}

async function pull(guild) {
  const r = await api('GET', `/league/api/roster/${state.since ? `?since=${encodeURIComponent(state.since)}` : ''}`);
  if (r.changed === false) return;
  const data = loadRoster();
  applying = true;
  try {
    for (const site of r.teams ?? []) {
      const local = data.teams[site.key];
      if (!local) continue; // команда есть только на сайте — в Discord её заводят отдельно
      if (!differs(local, site)) continue;
      const s = fromSite(site);
      await updateTeam(guild, site.key, s);
      state.pushed[site.key] = JSON.stringify(toSite({ ...local, ...s }));
      rosterLog(guild, `🌐 Состав **${local.name}** обновлён с доски cqc.kz`);
    }
  } finally { applying = false; }
  state.since = r.updated_at ?? state.since;
  saveState();
}

/** Правки составов в Discord (панели менеджера/капитана) → на сайт, если сайт это поддерживает. */
async function pushChanged() {
  if (!pushSupported) return;
  // названия и новые команды: импорт создаёт отсутствующие и обновляет имя/эмодзи у существующих (составы не трогает)
  try { await api('POST', '/league/api/roster/import/', Object.entries(loadRoster().teams).map(([key, t]) => importItem(key, t))); }
  catch (e) { console.error(`[sitesync] названия команд не отправлены: ${e.message}`); }
  for (const [key, t] of Object.entries(loadRoster().teams)) {
    const body = toSite(t);
    const json = JSON.stringify(body);
    if (state.pushed[key] === json) continue;
    try {
      await api('PUT', `/league/api/roster/${encodeURIComponent(key)}/`, body);
      state.pushed[key] = json;
    } catch (e) {
      if (e.status === 404) {
        // команды ещё нет на сайте (создана в Discord) — заводим её на доске вместе с составом
        try {
          await api('POST', '/league/api/roster/import/', [importItem(key, t)]);
          state.pushed[key] = json;
          console.log(`[sitesync] команда ${t.name} добавлена на сайт`);
        } catch (err) { console.error(`[sitesync] команда ${t.name} не добавлена на сайт: ${err.message}`); }
        continue;
      }
      if (e.status === 405) { pushSupported = false; console.warn('[sitesync] сайт не принимает составы из Discord'); return; }
      // ошибка одной команды не должна блокировать отправку остальных
      console.error(`[sitesync] состав ${t.name} не принят сайтом: ${e.message}`);
    }
  }
  // команды, расформированные в Discord, убираем и с доски сайта (игроки возвращаются в пул)
  const alive = new Set(Object.keys(loadRoster().teams));
  for (const key of Object.keys(state.pushed)) {
    if (alive.has(key)) continue;
    try {
      await api('POST', '/league/api/roster/import/', [{ key, deleted: true }]);
      delete state.pushed[key];
      console.log(`[sitesync] команда ${key} убрана с сайта`);
    } catch (e) { console.error(`[sitesync] команда ${key} не убрана с сайта: ${e.message}`); }
  }
  saveState();
}

export function registerSiteSync(client) {
  if (!config.leagueApiToken) return;
  const guildOf = () => client.guilds.cache.get(config.homeGuildId);
  const run = (fn, what) => () => { const g = guildOf(); if (g) fn(g).catch((e) => console.error(`[sitesync] ${what}:`, e.message)); };
  let pushTimer = null;
  setRosterChangeHook(() => {
    if (applying) return;
    clearTimeout(pushTimer);
    pushTimer = setTimeout(() => pushChanged().catch((e) => console.error('[sitesync] отправка составов:', e.message)), 3000);
  });
  client.once(Events.ClientReady, async () => {
    const g = guildOf();
    if (!g) return;
    try {
      await pushPlayers(g);
      await importOnce();
      // после импорта считаем текущие составы уже отправленными
      for (const [key, t] of Object.entries(loadRoster().teams)) state.pushed[key] ??= JSON.stringify(toSite(t));
      saveState();
      await pull(g);
      await pushChanged(); // догоняем правки и новые команды, сделанные пока бот был выключен
    } catch (e) { console.error('[sitesync] старт:', e.message); }
    setInterval(run(pull, 'получение составов'), PULL_MS).unref();
    setInterval(run(pushPlayers, 'игроки'), PLAYERS_MS).unref();
  });
}

export const _test = { playersPayload, fromSite, differs, toSite };
