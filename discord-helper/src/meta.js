/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
// «Реальная мета» про-сцены MLBB: MPL Philippines (главное) и MPL Indonesia по данным Liquipedia.
// Мета = что чаще пикают/банят у лидеров лиг (по силе команд в сезоне) на текущем патче; прошлый патч — только для трендов.
// Источники: MPL PH/ID/MY Season_18 и MCC Season_8 (только Team Spirit и Team Yandex).
// Заготовки и сигнатурки — не мета, показываются отдельно.
// Файлы: data/meta-games.json (кэш игр), data/meta-patches.json (даты патчей), data/meta.json (id сообщений).
import fs from 'node:fs';
import path from 'node:path';
import { ChannelType, EmbedBuilder, Events, MessageFlags, SlashCommandBuilder } from 'discord.js';
import { ROOT, config } from './config.js';
import { publicationChannels } from './publication-channels.js';
import { GENERAL, NOTES, notesFor } from './coachnotes.js';
import { compareVersions, fetchPatchList, fetchPatchText } from './patches.js';

const DATA = path.join(ROOT, 'data');
const F_GAMES = path.join(DATA, 'meta-games.json');
const F_PATCHES = path.join(DATA, 'meta-patches.json');
const F_STATE = path.join(DATA, 'meta.json');
const F_PATCHNOTES = path.join(DATA, 'patches.json');

const API = 'https://liquipedia.net/mobilelegends/api.php';
const HEADERS = { 'User-Agent': 'PhoenixHelperBot/1.0 (https://github.com/XaskyZ)', 'Accept-Encoding': 'gzip' };
const MIN_GAP = 2_000; // не чаще 1 запроса в 2 с
const PARSE_GAP = 30_000; // action=parse не чаще раза в 30 с
const DAY = 24 * 60 * 60_000;
const FIRST_DELAY = 3 * 60_000;
const REFRESH_AGE = 23 * 60 * 60_000; // кэш игр моложе — не обновляем

// ---------- пороги ----------
const LEAGUES = {
  PH: { path: 'MPL/Philippines', tz: 8, season: 18 },
  ID: { path: 'MPL/Indonesia', tz: 7, season: 18 },
  MY: { path: 'MPL/Malaysia', tz: 8, season: 18 },
  // MCC: учитываем только игры этих команд (их драфты — с весом лидеров)
  MCC: { path: 'MLBB Continental Championships', tz: 3, season: 8, only: ['Team Spirit', 'Team Yandex'] },
};
const HALF_LIFE_DAYS = 7; // w = 0.5^(возраст/7)
const PREV_PATCH_WEIGHT = 0; // в ранжировании меты прошлый патч не учитывается (только тренды)
const W_LEADER = 1; // вес драфта команды: лидеры / середина / низ таблицы лиги
const W_MID = 0.5;
const W_LOW = 0.25;
const LEADER_MIN = 3; // лидеры = верхняя треть таблицы, минимум 3 команды
const MIN_WR_PICKS = 10; // винрейт героя показываем только при ≥10 пиках в окне
const MIN_WR_PAIR = 8; // винрейт связки — при ≥8 совместных играх
const TRIO_MIN_GAMES = 3;
const ST_PAIR_MIN_GAMES = 2;
const GAMES_VER = 3; // версия формата кэша игр (2 = есть сторона blue/red, 3 = сокращения героев склеены)
// Герои «через одну цель» (пик-офф/контроль одной цели): на про-сцене берут 2–3 таких, в ранге/у слабых команд не реализуемо.
// список согласовать с тренером
const SINGLE_TARGET = ['Chou', 'Kalea', 'Kaja', 'Franco', 'Saber', 'Martis', 'Paquito'];
const ST_NOTE = '⚠️ только для сыгранных';
// синонимы названий команд на страницах (norm → norm канона)
const TEAM_ALIAS = { onicph: 'onicphilippines' };
// сокращения героев в шаблонах Liquipedia → полное имя (иначе герой делится на два)
const HERO_ALIAS = {
  arlot: 'arlott', bea: 'beatrix', bene: 'benedetta', ceci: 'cecilion', dyr: 'dyrroth', esme: 'esmeralda',
  gatot: 'gatotkaca', guin: 'guinevere', haya: 'hayabusa', khu: 'khufra', lance: 'lancelot', lapu: 'lapu-lapu',
  leo: 'leomord', mathil: 'mathilda', matilda: 'mathilda', melis: 'melissa', mino: 'minotaur', nova: 'novaria',
  paq: 'paquito', phove: 'phoveus', rafa: 'rafaela', valen: 'valentina', xb: 'x.borg', xborg: 'x.borg',
  yss: 'yi sun-shin', yisunshin: 'yi sun-shin', yz: 'yu zhong',
};
const FORMING_GAMES = 20; // меньше игр на патче — «мета ещё формируется»
const FALLBACK_MIN_GAMES = 10; // меньше игр на новом патче — показываем мету прошлого патча с пометкой
const MIN_GAMES = 3; // меньше игр в окне — «мало данных»
const META_PRESENCE = 0.25;
const META_TEAMS = 4;
const SIG_SHARE = 0.6;
const SIG_MIN_PICKS = 4;
const PREP_MAX_PICKS = 2;
const PREP_MAX_PRESENCE = 0.08;
const PAIR_MIN_GAMES = 4;
const TREND_MIN_GAMES = 3; // минимум игр на каждом патче для тренда
const TREND_MIN_PRESENCE = 0.1;

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const norm = (s) => String(s ?? '').toLowerCase().replace(/ё/g, 'е').replace(/[^\p{L}\p{N}]+/gu, '');
const ST_SET = new Set(SINGLE_TARGET.map(norm));
const isST = (h) => ST_SET.has(norm(h));
const tk = (t) => TEAM_ALIAS[norm(t)] ?? norm(t); // ключ команды

// ---------- хранение ----------

function readJson(file, fallback) {
  try {
    return { ...fallback, ...JSON.parse(fs.readFileSync(file, 'utf8')) };
  } catch {
    return fallback;
  }
}

function writeJson(file, obj) {
  fs.mkdirSync(path.dirname(file), { recursive: true });
  const tmp = `${file}.tmp`;
  fs.writeFileSync(tmp, JSON.stringify(obj));
  fs.renameSync(tmp, file);
}

// ---------- HTTP с троттлингом ----------

let lastReq = 0;
let lastParse = 0;

async function wikiGet(params, { parse = false } = {}) {
  const wait = Math.max(lastReq + MIN_GAP - Date.now(), parse ? lastParse + PARSE_GAP - Date.now() : 0);
  if (wait > 0) await sleep(wait);
  lastReq = Date.now();
  if (parse) lastParse = lastReq;
  const res = await fetch(`${API}?${new URLSearchParams({ format: 'json', formatversion: '2', ...params })}`, { headers: HEADERS });
  lastReq = Date.now();
  if (!res.ok) throw new Error(`Liquipedia ${res.status}`);
  const json = await res.json();
  if (json.error) throw new Error(`Liquipedia: ${json.error.info ?? json.error.code}`);
  return json;
}

// ---------- разбор викитекста ----------

const MONTHS = ['january', 'february', 'march', 'april', 'may', 'june', 'july', 'august', 'september', 'october', 'november', 'december'];
const TZ = { MSK: 3, MYT: 8, SGT: 8, PHT: 8, PST: 8, WITA: 8, ICT: 7, WIB: 7, WIT: 9, UTC: 0, GMT: 0 };

// «August 21,2026 - 17:00 {{Abbr/SGT}}» → мс UTC; null — даты нет.
function parseDate(raw, defTz) {
  const m = raw?.match(/([A-Za-z]+)\s+(\d{1,2}),?\s*(\d{4})/);
  const mon = m ? MONTHS.findIndex((x) => x.startsWith(m[1].toLowerCase().slice(0, 3))) : -1;
  if (mon < 0) return null;
  const t = raw.match(/(\d{1,2}):(\d{2})/);
  const tz = TZ[raw.match(/abbr\/(\w+)/i)?.[1]?.toUpperCase()] ?? defTz;
  return Date.UTC(+m[3], mon, +m[2], t ? +t[1] : 0, t ? +t[2] : 0) - tz * 3_600_000;
}

const teamName = (seg, n) => seg.match(new RegExp(`\\|opponent${n}\\s*=\\s*\\{\\{TeamOpponent\\|([^|}\\n{]+)`))?.[1]?.trim() ?? null;

/** Игры (карты) со страницы турнира: только сыгранные — с 5 пиками у обеих сторон и победителем. */
export function parseGames(wikitext, league) {
  const games = [];
  const segs = wikitext.split(/\{\{Match\b/).slice(1);
  segs.forEach((seg, mi) => {
    const t1 = teamName(seg, 1);
    const t2 = teamName(seg, 2);
    const date = parseDate(seg.match(/\|date\s*=([^\n]*)/)?.[1], LEAGUES[league].tz);
    if (!t1 || !t2 || date == null) return;
    const matchPatch = seg.match(/\|(?:patch|version)\s*=\s*(\d+\.\d+\.\d+[a-z]?)/i)?.[1];
    seg.split(/\|map\d+\s*=\s*\{\{Map/).slice(1).forEach((blk, gi) => {
      const f = {};
      for (const m of blk.matchAll(/\|(t[12][hb][1-5])\s*=\s*([^\n|}]*)/g)) { const h = m[2].trim().toLowerCase(); f[m[1]] = HERO_ALIAS[h] ?? h; }
      const sd1 = blk.match(/\|team1side\s*=\s*(\w*)/i)?.[1]?.toLowerCase();
      const sd2 = blk.match(/\|team2side\s*=\s*(\w*)/i)?.[1]?.toLowerCase();
      const bl = sd1 === 'blue' || sd2 === 'red' ? 1 : sd1 === 'red' || sd2 === 'blue' ? 2 : 0; // blue = первый пик
      const winner = +(blk.match(/\|winner\s*=\s*(\d)/)?.[1] ?? 0);
      const list = (t, k) => [1, 2, 3, 4, 5].map((i) => f[`${t}${k}${i}`]).filter(Boolean);
      const p1 = list('t1', 'h');
      const p2 = list('t2', 'h');
      if (p1.length < 5 || p2.length < 5 || (winner !== 1 && winner !== 2)) return;
      const patch = blk.match(/\|(?:patch|version)\s*=\s*(\d+\.\d+\.\d+[a-z]?)/i)?.[1] ?? matchPatch ?? null;
      games.push({ id: `${league}-${mi}-${gi}`, league, date, patch, t1, t2, w: winner, bl, p1, p2, b1: list('t1', 'b'), b2: list('t2', 'b') });
    });
  });
  return games;
}

// ---------- обновление данных ----------

const cap = (s) => s.replace(/(^|[\s'-])(\p{L})/gu, (_, a, b) => a + b.toUpperCase());

// Имена героев (slug → красивое) из ml-stats; без них — просто с заглавной буквы.
async function loadNames() {
  try {
    const { loadHeroes } = await import('./mlstats.js');
    const { list } = await loadHeroes();
    return Object.fromEntries(list.filter((h) => h.nameEn).map((h) => [norm(h.nameEn), h.nameEn]));
  } catch {
    return {};
  }
}

// Страницы лиги текущего сезона (самый свежий с игрой; если пуст — предыдущий).
async function leaguePages(league) {
  const { path: base, season } = LEAGUES[league];
  const json = await wikiGet({ action: 'query', list: 'allpages', apprefix: `${base.replace(/ /g, '_')}/Season_`, aplimit: '500' });
  const titles = new Set(json.query.allpages.map((p) => p.title));
  const seasons = [...titles].map((t) => t.match(/\/Season (\d+)\/Regular Season$/)?.[1]).filter(Boolean).map(Number);
  const top = Math.max(season, ...seasons);
  const out = [];
  for (const s of [top, top - 1]) {
    const pages = ['Regular Season', 'Playoffs'].map((x) => `${base}/Season ${s}/${x}`).filter((t) => titles.has(t));
    if (pages.length) out.push(pages);
  }
  return out;
}

async function fetchLeagueGames(league) {
  for (const pages of await leaguePages(league)) {
    const games = [];
    for (const page of pages) {
      try {
        const json = await wikiGet({ action: 'parse', page: page.replace(/ /g, '_'), prop: 'wikitext' }, { parse: true });
        games.push(...parseGames(json.parse?.wikitext ?? '', league).map((g) => ({ ...g, id: `${page}|${g.id}` })));
      } catch (err) {
        console.error(`[meta] ${page}:`, err.message);
      }
    }
    if (games.length) return games; // иначе сезон ещё пуст — берём предыдущий
  }
  return [];
}

// Даты релиза трёх последних патчей (уже известные не перезапрашиваем).
async function refreshPatches() {
  const cache = readJson(F_PATCHES, { patches: {} });
  const list = await fetchPatchList();
  for (const v of list.slice(-3)) {
    if (cache.patches[v]) continue;
    const text = await fetchPatchText(v);
    const m = text.match(/\|\s*release\s*=\s*(\d{4})-(\d{2})-(\d{2})/);
    if (m) cache.patches[v] = Date.UTC(+m[1], +m[2] - 1, +m[3]);
  }
  cache.list = list.slice(-3);
  writeJson(F_PATCHES, cache);
  return cache;
}

let data = null; // { updatedAt, games, names, patches: [{ v, ts }] }
let refreshing = null;

function loadData() {
  if (data) return data;
  const g = readJson(F_GAMES, null);
  const p = readJson(F_PATCHES, { patches: {}, list: [] });
  if (!g?.games) return null;
  data = { ...g, patches: patchesOf(p) };
  return data;
}

const patchesOf = (p) => (p.list ?? []).filter((v) => p.patches[v]).map((v) => ({ v, ts: p.patches[v] })).sort((a, b) => compareVersions(a.v, b.v));

/** Полное обновление данных. Параллельные вызовы делят один промис. */
export function refreshData({ maxAge = 0 } = {}) {
  if (refreshing) return refreshing;
  const cur = loadData();
  if (cur && cur.ver === GAMES_VER && Date.now() - cur.updatedAt < maxAge) return Promise.resolve(cur);
  refreshing = (async () => {
    const pc = await refreshPatches();
    const games = [];
    for (const league of Object.keys(LEAGUES)) games.push(...(await fetchLeagueGames(league)));
    if (!games.length) throw new Error('игры не найдены');
    const slugs = new Set(games.flatMap((g) => [...g.p1, ...g.p2, ...g.b1, ...g.b2]));
    const known = await loadNames();
    const names = Object.fromEntries([...slugs].map((s) => [s, known[norm(s)] ?? cap(s)]));
    writeJson(F_GAMES, { ver: GAMES_VER, updatedAt: Date.now(), games, names });
    data = { ver: GAMES_VER, updatedAt: Date.now(), games, names, patches: patchesOf(pc) };
    return data;
  })().finally(() => { refreshing = null; });
  return refreshing;
}

// ---------- метрики ----------

/** Патч игры: поле патча, иначе последний патч с датой ≤ даты игры. */
export function patchOf(game, patches) {
  if (game.patch) return game.patch;
  let res = null;
  for (const p of patches) if (p.ts <= game.date) res = p.v;
  return res;
}

// items: { g, w, sw: [вес стороны 1, вес стороны 2] } — стороны с весом 0 не учитываются.
function tally(items) {
  const heroes = new Map();
  const get = (h) => {
    let s = heroes.get(h);
    if (!s) heroes.set(h, (s = { picks: 0, bans: 0, wins: 0, pickW: 0, banW: 0, winW: 0, games: 0, teams: new Map() }));
    return s;
  };
  let W = 0;
  for (const { g, w, sw } of items) {
    // Знаменатель — вес более весомой стороны: герой в игре стоит на одной стороне, и его вклад (ws этой
    // стороны) не превысит вклад игры. Со средним весом пики/баны лидеров давали присутствие >100%.
    W += w * Math.max(sw[0], sw[1]);
    const seen = new Set();
    for (const side of [1, 2]) {
      const ws = w * sw[side - 1];
      if (ws <= 0) continue;
      const team = side === 1 ? g.t1 : g.t2;
      const won = g.w === side;
      for (const h of g[`p${side}`]) {
        const s = get(h);
        s.picks++; s.pickW += ws; seen.add(h);
        if (won) { s.wins++; s.winW += ws; }
        s.teams.set(team, (s.teams.get(team) ?? 0) + 1);
      }
      for (const h of g[`b${side}`]) { const s = get(h); s.bans++; s.banW += ws; seen.add(h); }
    }
    for (const h of seen) get(h).games++;
  }
  return { n: items.length, W, heroes };
}

const presence = (s, T) => (s && T.W ? (s.pickW + s.banW) / T.W : 0);
const rate = (x, T) => (T.W ? x / T.W : 0);

// Совместные пики k героев (стороны с весом 0 пропускаем); pool — ограничение набора героев.
function combos(items, k, pool = null) {
  const m = new Map();
  const rec = (arr, start, cur, side, g) => {
    if (cur.length === k) {
      const key = cur.join('|');
      const e = m.get(key) ?? { heroes: [...cur], games: 0, wins: 0 };
      e.games++;
      if (g.w === side) e.wins++;
      m.set(key, e);
      return;
    }
    for (let i = start; i < arr.length; i++) { cur.push(arr[i]); rec(arr, i + 1, cur, side, g); cur.pop(); }
  };
  for (const { g, sw } of items) {
    for (const side of [1, 2]) {
      if (sw[side - 1] <= 0) continue;
      let p = [...new Set(g[`p${side}`])].sort();
      if (pool) p = p.filter((h) => pool(h));
      rec(p, 0, [], side, g);
    }
  }
  return [...m.values()];
}

// Разбор по фазам драфта. Liquipedia хранит пики t1h1..h5 по РОЛЯМ (h1 танк/эксп, h2 лес, h3 маг, h4 золото, h5 роум), а не по очереди —
// порядок пиков недоступен, поэтому «первый/последний пик» не считаем. Баны хранятся по порядку: b1–b3 — 1-я фаза, b4–b5 — 2-я.
function phases(items) {
  const m = { ban1: new Map(), ban2: new Map() };
  let D = 0;
  const add = (map, h, x) => map.set(h, (map.get(h) ?? 0) + x);
  for (const { g, w, sw } of items) {
    for (const side of [1, 2]) {
      const ws = w * sw[side - 1];
      const b = g[`b${side}`];
      if (ws <= 0 || b.length !== 5) continue;
      D += ws;
      b.slice(0, 3).forEach((h) => add(m.ban1, h, ws));
      b.slice(3).forEach((h) => add(m.ban2, h, ws));
    }
  }
  const top = (map, n = 3) => [...map].sort((a, b) => b[1] - a[1]).slice(0, n).map(([hero, x]) => ({ hero, share: D ? x / D : 0 }));
  return { ban1: top(m.ban1), ban2: top(m.ban2) };
}

/** Классификация героя: meta | signature | prep | null. */
function classify(h, s, win) {
  if (!s || win.n < MIN_GAMES) return null;
  const pres = presence(s, win);
  const [topTeam, topN] = [...s.teams].sort((a, b) => b[1] - a[1])[0] ?? [null, 0];
  if (s.picks >= SIG_MIN_PICKS && topN / s.picks > SIG_SHARE) return { kind: 'signature', team: topTeam, n: topN };
  if (pres >= META_PRESENCE && s.teams.size >= META_TEAMS) return { kind: 'meta' };
  if (s.picks >= 1 && s.picks <= PREP_MAX_PICKS && s.teams.size <= 1 && pres < PREP_MAX_PRESENCE) return { kind: 'prep', team: topTeam, n: topN };
  return null;
}

/** Сила команд по играм лиги в окне сезона (винрейт по картам): лидеры = верхняя треть (мин. 3), низ = нижняя треть. */
function leagueTiers(games, display) {
  const out = { weight: new Map(), leaders: {}, table: {} };
  for (const L of Object.keys(LEAGUES)) {
    const only = LEAGUES[L].only;
    if (only) {
      const keys = only.map(tk);
      out.leaders[L] = keys.map((k) => display.get(k) ?? k);
      for (const k of keys) out.weight.set(`${L}:${k}`, W_LEADER);
      continue;
    }
    const st = new Map();
    for (const g of games) {
      if (g.league !== L) continue;
      for (const side of [1, 2]) {
        const k = tk(side === 1 ? g.t1 : g.t2);
        const e = st.get(k) ?? { k, games: 0, wins: 0 };
        e.games++;
        if (g.w === side) e.wins++;
        st.set(k, e);
      }
    }
    const tbl = [...st.values()].sort((a, b) => b.wins / b.games - a.wins / a.games || b.games - a.games);
    const n = tbl.length;
    const nLead = n ? Math.min(n, Math.max(LEADER_MIN, Math.ceil(n / 3))) : 0;
    const nLow = Math.min(Math.floor(n / 3), n - nLead);
    tbl.forEach((e, i) => out.weight.set(`${L}:${e.k}`, i < nLead ? W_LEADER : i >= n - nLow ? W_LOW : W_MID));
    out.leaders[L] = tbl.slice(0, nLead).map((e) => display.get(e.k) ?? e.k);
    out.table[L] = tbl.map((e) => ({ team: display.get(e.k) ?? e.k, games: e.games, wins: e.wins }));
  }
  return out;
}

/** Вся аналитика по лиге: league 'all' | 'ph' | 'id' | 'my' | 'mcc'. */
export function analyze(d, league = 'all', now = Date.now()) {
  const L = String(league).toUpperCase();
  const patches = d.patches;
  const latest = patches.at(-1)?.v ?? null;
  // единое написание названий команд
  const spell = new Map();
  for (const g of d.games) for (const t of [g.t1, g.t2]) {
    const e = spell.get(tk(t)) ?? new Map();
    e.set(t, (e.get(t) ?? 0) + 1);
    spell.set(tk(t), e);
  }
  const display = new Map([...spell].map(([k, e]) => [k, [...e].sort((a, b) => b[1] - a[1])[0][0]]));
  const all = d.games.map((g) => ({ ...g, t1: display.get(tk(g.t1)), t2: display.get(tk(g.t2)) }));
  const tiers = leagueTiers(all, display);
  const sideW = (g, side) => tiers.weight.get(`${g.league}:${tk(side === 1 ? g.t1 : g.t2)}`) ?? (LEAGUES[g.league].only ? 0 : W_MID);
  const games = all.filter((g) => L === 'ALL' || g.league === L)
    .map((g) => ({ g, sw: [sideW(g, 1), sideW(g, 2)] })).filter((x) => x.sw[0] > 0 || x.sw[1] > 0);
  const byPatch = (p) => games.filter((x) => p && patchOf(x.g, patches) === p).map((x) => ({ ...x, w: 1 }));
  // Новый патч, на котором про-сцена ещё не играла (межсезонье) — показываем последний патч с играми.
  let ci = patches.length - 1;
  while (ci > 0 && byPatch(patches[ci].v).length < FALLBACK_MIN_GAMES) ci--;
  const cur = patches[ci]?.v ?? null;
  const prev = patches[ci - 1]?.v ?? null;
  const fallback = cur !== latest;
  const curItems = byPatch(cur);
  const prevItems = byPatch(prev);
  const win = [...curItems, ...(PREV_PATCH_WEIGHT > 0 ? prevItems.map((x) => ({ ...x, w: PREV_PATCH_WEIGHT })) : [])]
    .map((x) => ({ ...x, w: x.w * 0.5 ** (Math.max(0, now - x.g.date) / DAY / HALF_LIFE_DAYS) }));
  const T = { win: tally(win), cur: tally(curItems), prev: tally(prevItems) };
  const last = Math.max(0, ...curItems.map((x) => x.g.date));
  const counts = { all: curItems.length };
  for (const l of Object.keys(LEAGUES)) counts[l.toLowerCase()] = curItems.filter((x) => x.g.league === l).length;
  const rows = [...T.win.heroes].map(([h, s]) => {
    const c = T.cur.heroes.get(h);
    const p = T.prev.heroes.get(h);
    const pc = presence(c, T.cur);
    const pp = presence(p, T.prev);
    const trend = T.cur.n >= TREND_MIN_GAMES && T.prev.n >= TREND_MIN_GAMES && Math.max(pc, pp) >= TREND_MIN_PRESENCE ? (pc - pp) * 100 : null;
    return {
      hero: h, s, presence: presence(s, T.win), pick: rate(s.pickW, T.win), ban: rate(s.banW, T.win),
      wr: s.picks >= MIN_WR_PICKS ? s.winW / s.pickW : null, trend, cls: classify(h, s, T.win),
    };
  });
  const pairList = combos(win, 2).filter((x) => x.games >= PAIR_MIN_GAMES);
  let st = combos(win, 3, isST).filter((x) => x.games >= TRIO_MIN_GAMES);
  let stKind = 'trio';
  if (!st.length) { st = combos(win, 2, isST).filter((x) => x.games >= ST_PAIR_MIN_GAMES); stKind = 'pair'; }
  const leadersIn = L === 'ALL' ? Object.keys(LEAGUES) : [L];
  return {
    cur, prev, latest, fallback, latestGames: byPatch(latest).length,
    T, rows, last, win, tiers, counts, pairs: pairList, singleTarget: { kind: stKind, list: st },
    phases: phases(win), leaders: Object.fromEntries(leadersIn.map((l) => [l, tiers.leaders[l] ?? []])),
  };
}

// ---------- метки патча ----------

const MARK = { revamp: '🔄', buff: '🔺', nerf: '🔻', adjust: '⚖️' };

function patchMarks() {
  const st = readJson(F_PATCHNOTES, {});
  const map = new Map();
  for (const h of st.lastHeroes ?? []) if (h?.name && MARK[h.type]) map.set(norm(h.name), MARK[h.type]);
  return { map, version: st.lastHeroesVersion ?? st.lastPublished ?? null };
}

// ---------- оформление ----------

const FOOTER = 'По данным Liquipedia (CC BY-SA 3.0)';
const clip = (s, n) => (s.length > n ? `${s.slice(0, n - 1)}…` : s);
const pc = (v) => `${Math.round(v * 100)}%`;
const trendStr = (t) => (t == null ? '' : t >= 0.5 ? ` ▲+${Math.round(t)}` : t <= -0.5 ? ` ▼${Math.round(t)}` : ' ▬');
const dmy = (ts) => new Date(ts).toISOString().slice(0, 10).split('-').reverse().join('.');
const LEAGUE_LABEL = { all: 'PH + ID + MY + MCC', ph: 'MPL Philippines', id: 'MPL Indonesia', my: 'MPL Malaysia', mcc: 'MCC (Spirit, Yandex)' };

const nameOf = (d, h) => d.names?.[h] ?? cap(h);

function fieldValue(lines, empty = '—') {
  const out = [];
  let len = 0;
  for (const l of lines) {
    if (len + l.length + 1 > 1024) break;
    out.push(l);
    len += l.length + 1;
  }
  return out.join('\n') || empty;
}


// ---------- роли и заметки тренера ----------

const ROLES = ['Эксп/танк', 'Лес', 'Мид', 'Голд', 'Роум']; // слоты h1..h5 в Liquipedia = роли
const ROLE_ICON = ['🛡️', '🌲', '🔮', '🏹', '🧱'];
const ROLE_TOP = 5;

/** Частоты пиков по ролям (слот i = роль), с теми же весами, что и в мете. */
export function roleStats(A) {
  const roles = ROLES.map(() => ({ W: 0, heroes: new Map() }));
  for (const { g, w, sw } of A.win) {
    for (const side of [1, 2]) {
      const ws = w * sw[side - 1];
      if (ws <= 0) continue;
      const won = g.w === side;
      g[`p${side}`].forEach((h, i) => {
        const r = roles[i];
        if (!r) return;
        r.W += ws;
        const e = r.heroes.get(h) ?? { picks: 0, wins: 0, w: 0 };
        e.picks++; e.w += ws; if (won) e.wins++;
        r.heroes.set(h, e);
      });
    }
  }
  return roles;
}

/** Герои, которых тренер называет «в мете» (NOTES kind 'meta' текущего патча) — единый источник списка. */
export function coachMetaList(cur) {
  const names = new Set();
  for (const n of NOTES) if (n.kind === 'meta' && (!n.patch || n.patch === cur)) for (const h of [n.hero, ...n.with]) names.add(h);
  return [...names];
}

function coachGeneralLines(cur) {
  return GENERAL.map((g) => `• ${clip(g.text, 190)}${g.patch && g.patch !== cur ? ` *(с патча ${g.patch} — может быть неактуально)*` : ''}`);
}

function buildRolesEmbed(d, A) {
  const roles = roleStats(A);
  const fields = roles.map((r, i) => {
    const top = [...r.heroes].sort((a, b) => b[1].w - a[1].w).slice(0, ROLE_TOP).map(([h, e], k) =>
      `${k + 1}. **${nameOf(d, h)}** ${pc(r.W ? e.w / r.W : 0)}${e.picks >= MIN_WR_PICKS ? ` · ВР ${pc(e.wins / e.picks)}` : ''}`);
    return { name: `${ROLE_ICON[i]} ${ROLES[i]}`, value: fieldValue(top), inline: true };
  });
  const list = coachMetaList(A.cur);
  if (list.length) {
    const jungle = roles[1];
    const find = (n) => [...jungle.heroes].find(([h]) => norm(nameOf(d, h)) === norm(n) || norm(h) === norm(n))?.[1];
    const per = list.map((n) => ({ n, w: find(n)?.w ?? 0 }));
    const inList = per.reduce((a, x) => a + x.w, 0);
    const share = (w) => pc(jungle.W ? w / jungle.W : 0);
    fields.splice(2, 0, {
      name: '🌲 Проверка тренера (лес)',
      value: clip(`Тренер: в мете только ${list.join(', ')} — по данным: лес был одним из них в **${share(inList)}** игр (${per.map((x) => `${x.n} ${share(x.w)}`).join(' · ')})`, 1024),
    });
  }
  const e = new EmbedBuilder().setColor(0xff5a1f).setTitle(clip(`🧭 Мета по ролям · патч ${A.cur ?? '?'}`, 256))
    .setDescription('Топ-5 по взвешенной частоте пиков на роли (% от игр), только текущий патч; ВР при ≥10 пиках')
    .setFooter({ text: FOOTER });
  return { embed: e, fields };
}

export function buildMetaEmbeds({ league = 'all' } = {}) {
  const d = loadData();
  const embed = new EmbedBuilder().setColor(0xff5a1f).setFooter({ text: FOOTER });
  if (!d) return [embed.setTitle('🏆 Мета MPL').setDescription('⏳ Данные ещё собираются (первое обновление занимает пару минут), попробуй позже.')];
  const A = analyze(d, league);
  const marks = patchMarks();
  const mark = (h) => marks.map.get(norm(nameOf(d, h))) ?? marks.map.get(norm(h)) ?? '';
  embed.setTitle(clip(`🏆 Мета MPL · патч ${A.cur ?? '?'}`, 256));

  const key = LEAGUE_LABEL[league] ? league : 'all';
  const head = [
    `**${LEAGUE_LABEL[key]}** · игр на патче: **${A.counts[key]}** (PH ${A.counts.ph} / ID ${A.counts.id} / MY ${A.counts.my} / MCC ${A.counts.mcc}), данные по ${A.last ? dmy(A.last) : '—'}`,
    `Лидеры: ${Object.entries(A.leaders).filter(([, v]) => v.length).map(([l, v]) => `${l} — ${v.join(', ')}`).join('; ') || '—'}`,
    'Только игры текущего патча, свежие важнее, драфты лидеров весят больше',
  ];
  if (A.fallback) {
    head.unshift(`⚠️ На новом патче **${A.latest}** про-сцена ещё почти не играла (${A.latestGames} игр) — показана мета патча **${A.cur}**. Как наберутся игры, переключусь сам.`);
  }
  if (A.counts.all < FORMING_GAMES) head.push('⏳ мета ещё формируется: команды адаптируются к патчу');
  head.push('Порядок пиков недоступен (Liquipedia хранит пики по ролям, не по очереди) — по фазам только баны');
  if (marks.map.size) head.push(`Метки: 🔄 реворк · 🔺 бафф · 🔻 нерф · ⚖️ изменения (патч ${marks.version ?? '?'})`);
  embed.setDescription(clip(head.join('\n'), 4096));

  const rows = A.rows.filter((r) => r.s.games >= 1);
  const metaRows = rows.filter((r) => r.cls?.kind !== 'prep').sort((a, b) => b.presence - a.presence);
  const line = (r, i) => `${i + 1}. **${nameOf(d, r.hero)}** ${pc(r.presence)} (П ${pc(r.pick)} / Б ${pc(r.ban)}) · ВР ${r.wr == null ? '—' : pc(r.wr)}${[mark(r.hero), trendStr(r.trend)].filter(Boolean).map((x) => ` ${x.trim()}`).join('')}`;
  const fields = [];
  fields.push({ name: '🔥 Топ присутствия', value: fieldValue(metaRows.slice(0, 10).map(line)) });
  fields.push({
    name: '🚫 Топ банов',
    value: fieldValue([...rows].sort((a, b) => b.ban - a.ban).slice(0, 5).map((r, i) => `${i + 1}. **${nameOf(d, r.hero)}** — бан ${pc(r.ban)} ${mark(r.hero)}`.trim())),
  });
  const withTrend = rows.filter((r) => r.trend != null && r.cls?.kind !== 'prep');
  const tl = (r) => `**${nameOf(d, r.hero)}** ${pc(r.presence)} ${r.trend > 0 ? '+' : ''}${r.trend.toFixed(1)} п.п. ${mark(r.hero)}`.trim();
  const rising = withTrend.filter((r) => r.trend > 0).sort((a, b) => b.trend - a.trend).slice(0, 5).map(tl);
  const falling = withTrend.filter((r) => r.trend < 0).sort((a, b) => a.trend - b.trend).slice(0, 5).map(tl);
  const noTrend = A.T.cur.n < TREND_MIN_GAMES || A.T.prev.n < TREND_MIN_GAMES ? 'мало игр для тренда' : '—';
  fields.push({ name: '📈 На подъёме', value: fieldValue(rising, noTrend), inline: true });
  fields.push({ name: '📉 Выпадают', value: fieldValue(falling, noTrend), inline: true });
  const comboLine = (p) => {
    const st = p.heroes.filter(isST).length >= 2;
    return `**${p.heroes.map((h) => nameOf(d, h)).join(' + ')}** — ${p.games} игр${p.games >= MIN_WR_PAIR ? `, ВР ${pc(p.wins / p.games)}` : ''}${st ? ` ${ST_NOTE}` : ''}`;
  };
  const byGames = (a, b) => b.games - a.games || b.wins / b.games - a.wins / a.games;
  fields.push({ name: '🤝 Связки', value: fieldValue([...A.pairs].sort(byGames).slice(0, 5).map(comboLine), `нет пар с ≥${PAIR_MIN_GAMES} играми`) });
  const stList = [...A.singleTarget.list].sort(byGames).slice(0, 4).map(comboLine);
  fields.push({
    name: `🎯 Связки через одну цель (${A.singleTarget.kind === 'trio' ? 'трио' : 'пары'})`,
    value: fieldValue(stList, `нет связок (≥${TRIO_MIN_GAMES} игр — трио, ≥${ST_PAIR_MIN_GAMES} — пары)`),
  });
  const ph = A.phases;
  const plist = (arr) => arr.map((x) => `${nameOf(d, x.hero)} ${pc(x.share)}`).join(' · ') || '—';
  const phLines = [`🚫 Баны 1-й фазы: ${plist(ph.ban1)}`, `🚫 Баны 2-й фазы: ${plist(ph.ban2)}`];
  phLines.push('1️⃣ Первый пик / 🔚 последний пик: порядок пиков недоступен');
  fields.push({ name: '📋 По фазам драфта', value: fieldValue(phLines) });
  const special = rows.filter((r) => r.cls?.kind === 'signature' || r.cls?.kind === 'prep').sort((a, b) => b.s.picks - a.s.picks);
  const sl = (r) => `${r.cls.kind === 'signature' ? '✍️' : '🎯'} **${nameOf(d, r.hero)}** — ${r.cls.team} (${r.cls.n} из ${r.s.picks} пиков)`;
  const sig = special.filter((r) => r.cls.kind === 'signature').slice(0, 4).map(sl);
  const prep = special.filter((r) => r.cls.kind === 'prep').slice(0, 4).map(sl);
  fields.push({ name: '🎭 Заготовки и сигнатурки', value: fieldValue([...sig, ...prep], 'нет явных') });

  const coachLines = coachGeneralLines(A.cur);
  if (coachLines.length) fields.push({ name: '💬 Тренер о текущей мете', value: fieldValue(coachLines) });
  const roleBuilt = buildRolesEmbed(d, A);
  // сумма символов во ВСЕХ embed сообщения ≤ 6000: укорачиваем самые длинные поля первого embed
  const embedHead = (e) => (e.data.title?.length ?? 0) + (e.data.description?.length ?? 0) + FOOTER.length;
  const total = () => embedHead(embed) + embedHead(roleBuilt.embed)
    + [...fields, ...roleBuilt.fields].reduce((n, f) => n + f.name.length + f.value.length, 0);
  while (total() > 5900) {
    const f = [...fields].sort((a, b) => b.value.length - a.value.length)[0];
    const ls = f.value.split('\n');
    if (ls.length <= 1) break;
    f.value = ls.slice(0, -1).join('\n');
  }
  embed.addFields(fields.map((f) => ({ ...f, value: clip(f.value, 1024) })));
  roleBuilt.embed.addFields(roleBuilt.fields.map((f) => ({ ...f, value: clip(f.value, 1024) })));
  return [embed, roleBuilt.embed];
}

function buildHeroEmbed(query) {
  const d = loadData();
  if (!d) throw new Error('Данные ещё собираются, попробуй через пару минут.');
  const q = norm(query);
  const slugs = Object.keys(d.names);
  const hero = slugs.find((s) => norm(s) === q || norm(d.names[s]) === q)
    ?? slugs.find((s) => norm(d.names[s]).startsWith(q)) ?? slugs.find((s) => norm(d.names[s]).includes(q));
  if (!hero) throw new Error(`Герой «${query}» не найден в играх про-сцены.`);
  const A = analyze(d, 'all');
  const marks = patchMarks();
  const mk = marks.map.get(norm(nameOf(d, hero))) ?? '';
  const row = A.rows.find((r) => r.hero === hero);
  const fmt = (T) => {
    const s = T.heroes.get(hero);
    if (!T.n) return 'нет игр';
    if (!s) return `0 из ${T.n} игр`;
    const wr = s.picks ? ` · ВР ${s.picks >= MIN_WR_PICKS ? pc(s.wins / s.picks) : '—'} (${s.picks} пиков)` : '';
    return `присутствие **${pc(presence(s, T))}** · пик ${pc(s.picks / T.n)} · бан ${pc(s.bans / T.n)}${wr}\nигр: ${T.n}`;
  };
  const games = row?.s.games ?? 0;
  const kind = row?.cls?.kind;
  const label = !games ? 'нет данных' : kind === 'meta' ? '🔥 мета' : kind === 'signature' ? `✍️ сигнатурка (${row.cls.team})`
    : kind === 'prep' ? `🎯 заготовка (${row.cls.team})` : games < MIN_GAMES ? 'мало данных' : 'не мета (нишевый пик)';
  const teams = row ? [...row.s.teams].sort((a, b) => b[1] - a[1]).slice(0, 8).map(([t, n]) => `${t} (${n})`).join(', ') : '';
  const embed = new EmbedBuilder().setColor(0xff5a1f).setTitle(clip(`🏆 ${nameOf(d, hero)} на про-сцене ${mk}`.trim(), 256))
    .setDescription('MPL PH + ID + MY + MCC (драфты лидеров весят больше)')
    .addFields(
      { name: `Патч ${A.cur ?? '?'} (${A.fallback ? `последний с играми; новый ${A.latest} ещё не играли` : 'текущий'})`, value: fmt(A.T.cur) },
      { name: `Патч ${A.prev ?? '?'} (прошлый, только для сравнения)`, value: fmt(A.T.prev) },
      { name: 'Классификация', value: `${label}${mk ? `\nв патче ${marks.version ?? '?'}: ${mk}` : ''}` },
      { name: 'Берут команды (пиков)', value: clip(teams || '—', 1024) },
    ).setFooter({ text: FOOTER });
  const rs = roleStats(A);
  const mine = ROLES.map((n, i) => ({ n, w: rs[i].heroes.get(hero)?.w ?? 0 }));
  const sumW = mine.reduce((n, x) => n + x.w, 0);
  if (sumW > 0) {
    embed.addFields({ name: 'Роли на про-сцене', value: clip(`Роли на про-сцене: ${mine.filter((x) => x.w > 0).sort((a, b) => b.w - a.w).map((x) => `${x.n.split('/')[0].toLowerCase()} ${pc(x.w / sumW)}`).join(', ')}`, 1024) });
  }
  const cn = notesFor(nameOf(d, hero));
  if (cn.length) embed.addFields({ name: '💬 Заметки (тренер и команда)', value: fieldValue(cn.map((n) => `• ${clip(n.text, 300)}`)) });
  if (isST(hero)) {
    embed.addFields({ name: '⚠️ Пик через одну цель', value: 'Работает по одной цели (пик-офф/контроль): на про-сцене берут в связке 2–3 таких героев — для сыгранных команд, в ранге и у слабых команд не реализуемо.' });
  }
  return embed;
}

// ---------- slash-команды ----------

export const metaCommands = [
  new SlashCommandBuilder()
    .setName('meta').setNameLocalizations({ ru: 'мета' })
    .setDescription('Реальная мета про-сцены MLBB (драфты лидеров): топ пиков, баны, тренды, связки, фазы')
    .addStringOption((o) => o.setName('league').setNameLocalizations({ ru: 'лига' })
      .setDescription('Лига (по умолчанию все)')
      .addChoices({ name: 'Все', value: 'all' }, { name: 'PH', value: 'ph' }, { name: 'ID', value: 'id' }, { name: 'MY', value: 'my' }, { name: 'MCC', value: 'mcc' }))
    .toJSON(),
  new SlashCommandBuilder()
    .setName('hero-pro').setNameLocalizations({ ru: 'герой-про' })
    .setDescription('Герой на про-сцене: присутствие, пик/бан, винрейт, команды')
    .addStringOption((o) => o.setName('hero').setNameLocalizations({ ru: 'герой' })
      .setDescription('Герой').setRequired(true).setAutocomplete(true))
    .toJSON(),
];

const COMMAND_NAMES = new Set(metaCommands.map((c) => c.name));

async function handleAutocomplete(interaction) {
  const q = norm(interaction.options.getFocused());
  const names = loadData()?.names ?? {};
  const hits = Object.values(names).filter((n) => !q || norm(n).includes(q))
    .sort((a, b) => (norm(b).startsWith(q) ? 1 : 0) - (norm(a).startsWith(q) ? 1 : 0) || a.localeCompare(b)).slice(0, 25);
  await interaction.respond(hits.map((n) => ({ name: n.slice(0, 100), value: n.slice(0, 100) }))).catch(() => {});
}

async function handleCommand(interaction) {
  await interaction.deferReply();
  try {
    if (!loadData()) refreshData().catch((err) => console.error('[meta]', err.message));
    const embeds = interaction.commandName === 'meta'
      ? buildMetaEmbeds({ league: interaction.options.getString('league') ?? 'all' })
      : [buildHeroEmbed(interaction.options.getString('hero', true))];
    await interaction.editReply({ embeds });
  } catch (err) {
    await interaction.deleteReply().catch(() => {});
    await interaction.followUp({ content: `⚠️ ${err.message}`, flags: MessageFlags.Ephemeral }).catch(() => {});
  }
}

// ---------- автообновление сообщения ----------

let updating = false;

export async function updateMetaMessage(client) {
  if (updating) return;
  updating = true;
  try {
    const targets = publicationChannels(client, config.metaChannelIds, (c) =>
      c.type === ChannelType.GuildText && (config.metaChannelIds.length > 0 || c.name.toLowerCase().includes('мета-mpl')))
      .map(ch => ({g: ch.guild, ch}));
    if (!targets.length) return;
    await refreshData({ maxAge: REFRESH_AGE }).catch((err) => console.error('[meta] refresh:', err.message));
    if (!loadData()) return;
    const embeds = buildMetaEmbeds({ league: 'all' });
    const state = readJson(F_STATE, { guilds: {} });
    state.guilds ??= {};
    for (const { g, ch } of targets) {
      try {
        const rec = state.guilds[g.id];
        let msg = null;
        if (rec?.channelId === ch.id && rec.messageId) msg = await ch.messages.fetch(rec.messageId).catch(() => null);
        if (msg) await msg.edit({ embeds });
        else msg = await ch.send({ embeds });
        state.guilds[g.id] = { channelId: ch.id, messageId: msg.id };
      } catch (err) {
        console.error(`[meta] ${g.name}:`, err.message);
      }
    }
    writeJson(F_STATE, state);
  } catch (err) {
    console.error('[meta] daily:', err.message);
  } finally {
    updating = false;
  }
}

export function registerMeta(client) {
  client.on(Events.InteractionCreate, async (interaction) => {
    try {
      if (interaction.isAutocomplete() && COMMAND_NAMES.has(interaction.commandName)) await handleAutocomplete(interaction);
      else if (interaction.isChatInputCommand() && COMMAND_NAMES.has(interaction.commandName)) await handleCommand(interaction);
    } catch (err) {
      console.error('[meta] interaction:', err.message);
    }
  });
  client.once(Events.ClientReady, () => {
    setTimeout(() => {
      updateMetaMessage(client);
      setInterval(() => updateMetaMessage(client), DAY);
    }, FIRST_DELAY);
  });
}

export const _internal = { parseGames, parseDate, patchOf, analyze, refreshData, loadData, tally, classify, buildHeroEmbed, patchMarks, roleStats, coachMetaList, ROLES };
