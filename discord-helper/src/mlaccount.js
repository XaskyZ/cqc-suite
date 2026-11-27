/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
// Данные игрового аккаунта MLBB по коду подтверждения из игровой почты.
// Ходит в открытый Rone Arena API (обёртка над входом сайта mobilelegends.com): send-vc → login → профиль.
// Токен игрока живёт только на время одного запроса профиля и нигде не сохраняется.
import crypto from 'node:crypto';
import { config } from './config.js';
import { loadHeroes } from './mlstats.js';

const TIMEOUT_MS = 20_000;
const CAREER_TIMEOUT_MS = 90_000; // канал до CDN Moonton медленный, ответ крупный
const LANG = 'ru';

// Карьерная сводка берётся с того же GMS-шлюза Moonton, что и публичная статистика героев
// (src/mlstats.js, act 2669606), но на источник игрока и с его токеном в X-Token.
const GMS_PATH = '/api/gms/source/2669606/2674710';
const GMS_URL = `https://api.gms.moontontech.com${GMS_PATH}`;

export const LANES = { 1: ['Экспа', '⚔️'], 2: ['Мид', '🔮'], 3: ['Роум', '🛡️'], 4: ['Лес', '🌲'], 5: ['Голд', '🪙'] };

// Таблица Moonton (academy/ranks): [первый уровень диапазона, ранг, дивизион]. rank_level растёт на 1 за звезду.
const RANKS = [
  [1, 'Воин', 'III'], [5, 'Воин', 'II'], [8, 'Воин', 'I'],
  [11, 'Элита', 'III'], [16, 'Элита', 'II'], [21, 'Элита', 'I'],
  [26, 'Мастер', 'IV'], [31, 'Мастер', 'III'], [36, 'Мастер', 'II'], [41, 'Мастер', 'I'],
  [46, 'Грандмастер', 'V'], [52, 'Грандмастер', 'IV'], [58, 'Грандмастер', 'III'], [64, 'Грандмастер', 'II'], [70, 'Грандмастер', 'I'],
  [76, 'Эпик', 'V'], [82, 'Эпик', 'IV'], [88, 'Эпик', 'III'], [94, 'Эпик', 'II'], [100, 'Эпик', 'I'],
  [106, 'Легенда', 'V'], [112, 'Легенда', 'IV'], [118, 'Легенда', 'III'], [124, 'Легенда', 'II'], [130, 'Легенда', 'I'],
];
const MYTHIC_START = 136;
const MYTHIC = [[100, 'Мифический Бессмертный'], [50, 'Мифическая Слава'], [25, 'Мифическая Честь'], [0, 'Мифический']];

/** rank_level из профиля → «Эпик II · 3★» / «Мифическая Слава · 62★»; null, если уровень не распознан. */
export function rankName(level) {
  if (!Number.isInteger(level) || level < 1) return null;
  if (level >= MYTHIC_START) {
    const stars = level - MYTHIC_START;
    return `${MYTHIC.find(([min]) => stars >= min)[1]} · ${stars}★`;
  }
  const [start, name, division] = RANKS.findLast(([from]) => level >= from);
  return `${name} ${division} · ${level - start}★`;
}

export class MlAccountError extends Error {}

async function call(path, { method = 'GET', body, jwt, query } = {}) {
  const url = new URL(`${config.mlAccountApi}${path}`);
  for (const [k, v] of Object.entries(query ?? {})) url.searchParams.set(k, v);
  let res;
  try {
    res = await fetch(url, {
      method,
      headers: {
        accept: 'application/json',
        ...(body ? { 'content-type': 'application/json' } : {}),
        ...(jwt ? { authorization: `Bearer ${jwt}` } : {}),
      },
      body: body ? JSON.stringify(body) : undefined,
      signal: AbortSignal.timeout(TIMEOUT_MS),
    });
  } catch {
    throw new MlAccountError('сервис данных Moonton не отвечает, попробуй позже');
  }
  const json = await res.json().catch(() => null);
  if (res.status === 429) throw new MlAccountError('Moonton временно ограничил запросы, попробуй через пару минут');
  if (!res.ok || !json || json.code !== 0) {
    if (json?.code === 'UPSTREAM_REQUEST_FAILED' || /upstream/i.test(json?.message ?? '')) {
      throw new MlAccountError('сервис Moonton временно недоступен — попробуй через несколько минут');
    }
    const reason = json?.msg || json?.message || json?.detail?.message || `HTTP ${res.status}`;
    throw new MlAccountError(`Moonton ответил ошибкой: ${String(reason).slice(0, 120)}`);
  }
  return json.data;
}

// ---------- прямой путь: API официального сайта mobilelegends.com ----------

const SITE_UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36';
// Сетевая/HTTP-поломка прямого пути — повод попробовать запасной (обёртку). Ответ Moonton с ошибкой (неверный код и т.п.) — нет.
class TransportError extends Error {}

const MOONTON_MESSAGES = {
  '-20006': 'код уже отправлен недавно — подожди минуту и попробуй снова',
  '-20010': 'Moonton отклонил запрос — проверь игровой ID и сервер (число в скобках) и попробуй ещё раз',
  // встречаются на шаге ввода кода (по журналу: повторы в течение минуты после отправки кода)
  '-20007': 'код не подошёл — открой в игре самое новое письмо с кодом и введи его ещё раз',
  '-20008': 'код устарел или уже использован — нажми «Подтвердить аккаунт» и запроси новый код',
};

async function moonton(path, form = {}, { jwt, extraHeaders } = {}) {
  let res;
  try {
    res = await fetch(`${config.mlMoontonApi}/base/${path}`, {
      method: 'POST',
      headers: {
        'User-Agent': SITE_UA,
        'Content-Type': 'application/x-www-form-urlencoded; charset=UTF-8',
        Origin: 'https://www.mobilelegends.com',
        Referer: 'https://www.mobilelegends.com/',
        ...(jwt ? { authorization: jwt, 'x-token': jwt } : {}),
        ...extraHeaders,
      },
      body: new URLSearchParams(Object.entries(form).map(([k, v]) => [k, String(v)])),
      signal: AbortSignal.timeout(TIMEOUT_MS),
    });
  } catch (err) {
    throw new TransportError(err.message);
  }
  const json = await res.json().catch(() => null);
  if (!res.ok || !json) throw new TransportError(`HTTP ${res.status}`);
  if (json.code !== 0) {
    const reason = MOONTON_MESSAGES[String(json.code)] ?? (json.msg || `код ошибки ${json.code}`);
    throw new MlAccountError(`Moonton: ${reason}`);
  }
  return json.data;
}

/** Прямой путь (с одним повтором при сетевом сбое), затем — обёртка Rone Arena. */
async function direct(primary, fallback) {
  if (config.mlMoontonApi === 'off') return fallback();
  for (let attempt = 1; ; attempt++) {
    try {
      return await primary();
    } catch (err) {
      if (!(err instanceof TransportError)) throw err;
      if (attempt < 2) {
        console.error('[mlaccount] прямой API Moonton: сбой, повторяю:', err.message);
        await new Promise((r) => setTimeout(r, 1500));
        continue;
      }
      console.error('[mlaccount] прямой API Moonton недоступен, пробую Rone Arena:', err.message);
      return fallback();
    }
  }
}

export const sendCode = (roleId, zoneId) => direct(
  () => moonton('sendVc', { roleId, zoneId }),
  () => call('/user/auth/send-vc', { method: 'POST', body: { role_id: roleId, zone_id: zoneId } }),
);

export async function login(roleId, zoneId, vc) {
  const data = await direct(
    () => moonton('login', { roleId, zoneId, vc, referer: 'academy', type: 'web' }),
    () => call('/user/auth/login', { method: 'POST', body: { role_id: roleId, zone_id: zoneId, vc } }),
  );
  if (!data?.jwt) throw new MlAccountError('Moonton не выдал сессию — проверь код');
  return data.jwt;
}

const fetchBaseInfo = (jwt) => direct(
  () => moonton('getBaseInfo', {}, { jwt, extraHeaders: { 'x-actid': '2728785', 'x-appid': '2713644', 'x-lang': LANG } }),
  () => call('/user/info', { jwt, query: { lang: LANG } }),
);

const logout = (jwt) => direct(
  () => moonton('logout', {}, { jwt }),
  () => call('/user/auth/logout', { method: 'POST', jwt }),
);

// ---------- карьерная статистика (GMS) ----------

// Ответ GMS: data.records[0].stHeroStatistic.F_mStatistic — словарь срезов с ключом "сезон:режим".
// F_iSeasonId=0 — за всё время. F_iBattleType: 0 — СУММА всех режимов (её нельзя складывать с остальными,
// иначе двойной счёт), 1 — классика, 2 — РАНКЕД, 4 и 164 — брол/ивенты (проверено на живом ответе, сезон 42).
// Нас интересует только ранкед.
export const RANKED_BATTLE_TYPE = 2;
function statisticSlices(data) {
  const records = Array.isArray(data?.records) ? data.records : [];
  for (const rec of records) {
    const m = rec?.stHeroStatistic?.F_mStatistic ?? rec?.data?.stHeroStatistic?.F_mStatistic;
    if (m && typeof m === 'object') return Object.values(m);
  }
  return null;
}

// Названия классов героев (из src/mlstats.js) + эмодзи для карточки.
export const ROLE_LABELS = { 1: ['Танк', '🛡️'], 2: ['Файтер', '⚔️'], 3: ['Ассасин', '🗡️'], 4: ['Маг', '🔮'], 5: ['Стрелок', '🏹'], 6: ['Поддержка', '💗'] };

// «Ave»-поля Moonton масштабированы: урон/полученный урон/золото ≈ ×10, участие ≈ ÷10, KDA ÷100.
// Средние по набору записей взвешиваем по числу матчей.
function weightedAve(heroes, field, matchField = 'F_iTotalCnt') {
  let num = 0;
  let den = 0;
  for (const h of heroes) {
    const cnt = h[matchField] || 0;
    num += (h[field] || 0) * cnt;
    den += cnt;
  }
  return den ? num / den : 0;
}

// Агрегат одного героя за сезон по нескольким срезам (режимам).
function mergeHero(records) {
  const base = { F_iTotalCnt: 0, F_iWinCnt: 0, F_iTotalKillNum: 0, F_iTotalDeadNum: 0, F_iTotalAssistNum: 0, F_iMvpNum: 0, F_iKill5: 0, F_iBattleTime: 0 };
  for (const r of records) for (const k of Object.keys(base)) base[k] += r[k] || 0;
  // средние — взвешенно по матчам среза
  for (const k of ['F_iAveHurt', 'F_iAveBehurted', 'F_iAveMoney', 'F_iAveJoin', 'F_iAveKda']) base[k] = weightedAve(records, k);
  base.F_iHeroId = records[0].F_iHeroId;
  return base;
}

function seasonSummary(slices, seasonId, meta) {
  const parts = slices.filter((s) => s.F_iSeasonId === seasonId);
  const byHero = new Map();
  for (const s of parts) for (const h of Object.values(s.F_mHero ?? {})) {
    const arr = byHero.get(h.F_iHeroId) ?? [];
    arr.push(h);
    byHero.set(h.F_iHeroId, arr);
  }
  const heroes = [...byHero.values()].map((recs) => mergeHero(recs)).filter((h) => h.F_iTotalCnt > 0);
  if (!heroes.length) return null;
  const sum = (f) => heroes.reduce((a, h) => a + (h[f] || 0), 0);
  const matches = sum('F_iTotalCnt');
  const m = (id) => (typeof meta === 'function' ? meta(id) : null) ?? {};
  heroes.sort((a, b) => b.F_iTotalCnt - a.F_iTotalCnt);
  return {
    id: seasonId,
    matches,
    wins: sum('F_iWinCnt'),
    winrate: matches ? sum('F_iWinCnt') / matches : 0,
    kills: sum('F_iTotalKillNum') / matches,
    deaths: sum('F_iTotalDeadNum') / matches,
    assists: sum('F_iTotalAssistNum') / matches,
    kda: sum('F_iTotalDeadNum') ? (sum('F_iTotalKillNum') + sum('F_iTotalAssistNum')) / sum('F_iTotalDeadNum') : null,
    mvp: sum('F_iMvpNum') || null,
    penta: sum('F_iKill5') || null,
    minutes: sum('F_iBattleTime') / matches / 60,
    damage: Math.round(weightedAve(heroes, 'F_iAveHurt') * 10), // ≈ средний урон за матч
    damageTaken: Math.round(weightedAve(heroes, 'F_iAveBehurted') * 10),
    gold: Math.round(weightedAve(heroes, 'F_iAveMoney') * 10),
    participation: weightedAve(heroes, 'F_iAveJoin') / 10, // %
    heroCount: heroes.length,
    topHeroes: heroes.slice(0, 6).map((h) => {
      const info = m(h.F_iHeroId);
      return {
        id: h.F_iHeroId,
        name: info.name ?? `#${h.F_iHeroId}`,
        role: info.role ?? null,
        matches: h.F_iTotalCnt,
        winrate: h.F_iTotalCnt ? h.F_iWinCnt / h.F_iTotalCnt : null,
      };
    }),
  };
}

/** Сырой ответ GMS → сводка РАНКЕДА игрока (всё время + текущий сезон). null, если ранкед-срезов нет. */
export function summarizeCareer(data, { heroName, heroInfo } = {}) {
  const slices = statisticSlices(data)?.filter((s) => s.F_iBattleType === RANKED_BATTLE_TYPE);
  if (!slices?.length) return null;
  const name = (id) => (typeof heroInfo === 'function' ? heroInfo(id)?.name : null) ?? (typeof heroName === 'function' ? heroName(id) : null);
  const heroCount = (s) => Object.keys(s?.F_mHero ?? {}).length;
  const grand = slices.find((s) => s.F_iSeasonId === 0)
    ?? slices.reduce((best, s) => (heroCount(s) > heroCount(best) ? s : best), null);

  const heroes = Object.values(grand?.F_mHero ?? {}).map((h) => {
    const matches = h.F_iTotalCnt || 0;
    const wins = h.F_iWinCnt || 0;
    return { id: h.F_iHeroId, name: name(h.F_iHeroId) || `#${h.F_iHeroId}`, matches, wins, winrate: matches ? wins / matches : null };
  }).filter((h) => h.matches > 0);
  if (!heroes.length) return null;

  const matches = heroes.reduce((a, h) => a + h.matches, 0);
  const wins = heroes.reduce((a, h) => a + h.wins, 0);
  const seasonIds = [...new Set(slices.map((s) => s.F_iSeasonId).filter((s) => s > 0))];
  heroes.sort((a, b) => b.matches - a.matches);
  return {
    matches,
    wins,
    winrate: matches ? wins / matches : 0,
    seasons: seasonIds.length || null,
    heroCount: heroes.length,
    topHeroes: heroes.slice(0, 8),
    season: seasonIds.length ? seasonSummary(slices, Math.max(...seasonIds), heroInfo) : null,
  };
}

/**
 * Сырой ответ GMS → статистика РАНКЕДА по каждому герою. period: 'season' (текущий сезон) | 'all' (всё время).
 * @returns {{ seasonId: number|null, heroes: Array<{id, matches, wins, winrate, kills, deaths, assists, kda, mvp, damage, gold, participation}> }|null}
 */
export function heroBreakdown(data, { period = 'season' } = {}) {
  const ranked = statisticSlices(data)?.filter((s) => s.F_iBattleType === RANKED_BATTLE_TYPE);
  if (!ranked?.length) return null;
  const seasons = ranked.map((s) => s.F_iSeasonId).filter((x) => x > 0);
  const seasonId = period === 'all' ? 0 : (seasons.length ? Math.max(...seasons) : null);
  const slice = ranked.find((s) => s.F_iSeasonId === seasonId);
  if (!slice) return { seasonId, heroes: [] };
  const heroes = Object.values(slice.F_mHero ?? {}).filter((h) => h.F_iTotalCnt > 0).map((h) => {
    const k = h.F_iTotalKillNum || 0, d = h.F_iTotalDeadNum || 0, a = h.F_iTotalAssistNum || 0, n = h.F_iTotalCnt;
    return {
      id: h.F_iHeroId,
      matches: n,
      wins: h.F_iWinCnt || 0,
      winrate: (h.F_iWinCnt || 0) / n,
      kills: k / n, deaths: d / n, assists: a / n,
      kda: d ? (k + a) / d : k + a,
      mvp: h.F_iMvpNum || 0,
      damage: Math.round((h.F_iAveHurt || 0) * 10),
      gold: Math.round((h.F_iAveMoney || 0) * 10),
      participation: (h.F_iAveJoin || 0) / 10,
    };
  });
  return { seasonId: seasonId || null, heroes };
}

/** POST на источник игрока GMS с токеном аккаунта. Подпись шлётся, только если задан ключ в настройках. */
async function fetchCareer(jwt) {
  const body = JSON.stringify({ params: {} });
  const headers = {
    'Content-Type': 'application/json',
    'X-AppId': '2669606',
    'X-ActId': '2669607',
    'X-Token': jwt,
    'x-lang': LANG,
  };
  if (config.mlGmsKey) {
    headers.Authorization = crypto.createHmac('sha1', config.mlGmsKey).update(`POST\n${GMS_PATH}\n\n${body}`).digest('base64');
  }
  let res;
  try {
    res = await fetch(GMS_URL, { method: 'POST', headers, body, signal: AbortSignal.timeout(CAREER_TIMEOUT_MS) });
  } catch {
    console.error('[mlaccount] career: GMS не ответил');
    return null;
  }
  const json = await res.json().catch(() => null);
  if (json?.code !== 0 || !json?.data) {
    console.error(`[mlaccount] career: GMS code ${json?.code ?? '?'} ${String(json?.message ?? '').slice(0, 80)}`);
    return null;
  }
  return json.data;
}

/**
 * Профиль обязателен (getBaseInfo, работает). Карьерная сводка — по возможности, с того же GMS-шлюза.
 * @returns {Promise<{ info: object, career: object|null }>}
 */
export async function fetchProfile(jwt) {
  try {
    const info = await fetchBaseInfo(jwt);
    const byId = await loadHeroes().then((h) => h.byId).catch(() => null);
    const heroInfo = (id) => {
      const h = byId?.get(id);
      return h ? { name: h.name, role: h.roles?.[0] ?? null } : null;
    };
    const careerRaw = await fetchCareer(jwt);
    const career = summarizeCareer(careerRaw, { heroInfo });
    // careerRaw — сырой ответ GMS целиком (все режимы и сезоны): сохраняется отдельно,
    // чтобы сводку можно было пересчитать без повторного входа игрока.
    return { info, career, careerRaw };
  } finally {
    await logout(jwt).catch(() => {});
  }
}
