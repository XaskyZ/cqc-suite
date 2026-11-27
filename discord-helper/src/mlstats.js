/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
// MLBB-статистика: герои, контрпики, драфт, тир-лист, проверка аккаунта.
// Источник — неофициальный API Moonton GMS (логика перенесена из ml-stats-web) + api.isan.eu.org для ников.
// Данные ежедневной сводки — data/mlstats.json (id сообщения по серверам).
import fs from 'node:fs';
import path from 'node:path';
import {
  ActionRowBuilder, ButtonBuilder, ButtonStyle, ChannelType, EmbedBuilder, Events, MessageFlags,
  SlashCommandBuilder, StringSelectMenuBuilder,
} from 'discord.js';
import { ROOT } from './config.js';
import { publicationEnabled } from './publication-channels.js';
import { GENERAL, draftHints, notesFor } from './coachnotes.js';

const FILE = path.join(ROOT, 'data', 'mlstats.json');
const EPHEMERAL = MessageFlags.Ephemeral;

// ---------- константы API ----------

const GMS_BASE = 'https://api.gms.moontontech.com/api/gms/source/2669606';
const SRC_HERO = '2756564';
const SRC_RANK = { 1: '2756567', 3: '2756568', 7: '2756569', 15: '2756565', 30: '2756570' };
const SRC_TREND = { 7: '2674709', 15: '2687909', 30: '2690860' };
const TIMEOUT_MS = 90_000; // канал VPS → CDN Moonton медленный: ответы по 200–300 КБ идут 5–20 с
const HEROES_TTL = 12 * 60 * 60 * 1000;
const STATS_TTL = 60 * 60 * 1000;
const MIN_PICK_RATE = 0.01; // минимальный пикрейт для тир-листа (1%)
const FOOTER = 'Статистика Moonton, не равна реальной мете';

const ROLE_NAMES = { 1: 'Танк', 2: 'Файтер', 3: 'Ассасин', 4: 'Маг', 5: 'Стрелок', 6: 'Поддержка' };
const LANE_NAMES = { 1: 'Опыт', 2: 'Мид', 3: 'Роум', 4: 'Лес', 5: 'Голда' };
const ROLE_CHOICES = Object.entries(ROLE_NAMES).map(([v, name]) => ({ name, value: Number(v) }));

// ---------- утилиты ----------

const clean = (v, max = 64) => String(v ?? '').replace(/<[^>]*>/g, '').replace(/[\u0000-\u001F\u007F]/g, '').trim().slice(0, max);
const cdnUrl = (url) => (/^https:\/\/[a-z0-9.-]+\.(youngjoygame|moonton|moontontech)\.com\//i.test(String(url ?? '')) ? String(url) : '');
const pct = (v) => `${(Number(v || 0) * 100).toFixed(1)}%`;
const spct = (v) => {
  const n = Number(v || 0) * 100;
  return `${n > 0 ? '+' : ''}${n.toFixed(1)}%`;
};
const norm = (s) => String(s ?? '').toLowerCase().replace(/ё/g, 'е').trim();

class MlError extends Error {}

async function fetchTimeout(url, options = {}) {
  try {
    return await fetch(url, { ...options, signal: AbortSignal.timeout(TIMEOUT_MS) });
  } catch (err) {
    if (err.name === 'TimeoutError' || err.name === 'AbortError') throw new MlError('Сервис не ответил за 15 секунд, попробуй позже.');
    throw new MlError('Не удалось связаться с сервисом, попробуй позже.');
  }
}

/** POST к источнику GMS → массив records. */
async function gms(sourceId, payload, lang = 'en') {
  const headers = { 'Content-Type': 'application/json' };
  if (lang !== 'en') headers['x-lang'] = lang;
  const res = await fetchTimeout(`${GMS_BASE}/${sourceId}`, { method: 'POST', headers, body: JSON.stringify(payload) });
  if (!res.ok) throw new MlError(`API Moonton вернуло HTTP ${res.status}.`);
  const json = await res.json().catch(() => null);
  if (json?.code !== 0 || !json?.data) throw new MlError(`API Moonton вернуло ошибку (code ${json?.code ?? '?'}).`);
  return json.data.records ?? [];
}

/** Кэш в памяти с TTL; параллельные запросы одного ключа делят один промис. */
const memo = new Map();
// Кэш «отдай старое, обнови в фоне»: после первой загрузки команды не ждут медленный API.
function cached(key, ttl, load) {
  const hit = memo.get(key);
  if (hit && Date.now() - hit.ts < ttl) return hit.promise;
  if (hit?.settled && !hit.refreshing) {
    hit.refreshing = true;
    load().then(
      (value) => memo.set(key, { ts: Date.now(), promise: Promise.resolve(value), settled: true }),
      () => { hit.refreshing = false; },
    );
    return hit.promise;
  }
  if (hit?.refreshing) return hit.promise;
  const promise = load();
  const entry = { ts: Date.now(), promise, settled: false };
  memo.set(key, entry);
  promise.then(() => { entry.settled = true; }, () => { if (memo.get(key) === entry) memo.delete(key); });
  return promise;
}

// ---------- герои ----------

const relIds = (rel) => (Array.isArray(rel?.target_hero_id) ? rel.target_hero_id : []).map(Number).filter(Boolean);

function heroFields() {
  return ['hero_id', 'hero.data.name', 'hero.data.smallmap', 'hero.data.sortid', 'hero.data.roadsort', 'relation'];
}

async function fetchHeroList(lang) {
  const records = await gms(SRC_HERO, {
    pageSize: 200, pageIndex: 1, filters: [],
    sorts: [{ data: { field: 'hero_id', order: 'desc' }, type: 'sequence' }],
    fields: heroFields(),
  }, lang);
  return records.map((rec) => {
    const d = rec?.data;
    const h = d?.hero?.data;
    if (!d?.hero_id || !h?.name) return null;
    return {
      id: Number(d.hero_id),
      name: clean(h.name, 40),
      icon: cdnUrl(h.smallmap),
      roles: (Array.isArray(h.sortid) ? h.sortid : []).map((s) => Number(s?.data?.sort_id)).filter(Boolean),
      lanes: (Array.isArray(h.roadsort) ? h.roadsort : []).map((s) => Number(s?.data?.road_sort_id)).filter(Boolean),
      weak: relIds(d.relation?.weak),
      strong: relIds(d.relation?.strong),
    };
  }).filter(Boolean);
}

/** Список героев: имя RU (если есть, иначе EN) + оба имени для поиска. */
export function loadHeroes() {
  return cached('heroes', HEROES_TTL, async () => {
    const [en, ru] = await Promise.all([fetchHeroList('en'), fetchHeroList('ru').catch(() => [])]);
    if (!en.length) throw new MlError('Moonton вернуло пустой список героев.');
    const ruById = new Map(ru.map((h) => [h.id, h]));
    const list = en.map((h) => {
      const r = ruById.get(h.id);
      return { ...h, nameEn: h.name, nameRu: r?.name ?? '', name: r?.name || h.name };
    });
    return { list, byId: new Map(list.map((h) => [h.id, h])) };
  });
}

/** Поиск героя по RU/EN имени: точное совпадение → начало → вхождение. */
function findHero(heroes, query) {
  const q = norm(query);
  if (!q) return null;
  const keys = (h) => [norm(h.nameEn), norm(h.nameRu)].filter(Boolean);
  return heroes.list.find((h) => keys(h).includes(q))
    ?? heroes.list.find((h) => keys(h).some((k) => k.startsWith(q)))
    ?? heroes.list.find((h) => keys(h).some((k) => k.includes(q)))
    ?? null;
}

function suggestHeroes(heroes, query) {
  const q = norm(query);
  const keys = (h) => [norm(h.nameEn), norm(h.nameRu)].filter(Boolean);
  const hits = q ? heroes.list.filter((h) => keys(h).some((k) => k.includes(q))) : heroes.list;
  hits.sort((a, b) => (keys(b).some((k) => k.startsWith(q)) ? 1 : 0) - (keys(a).some((k) => k.startsWith(q)) ? 1 : 0)
    || a.name.localeCompare(b.name, 'ru'));
  return hits.slice(0, 25).map((h) => ({
    name: (h.nameRu && h.nameRu !== h.nameEn ? `${h.nameRu} (${h.nameEn})` : h.name).slice(0, 100),
    value: h.name.slice(0, 100),
  }));
}

// ---------- статистика ----------

const SUB_FIELDS_PARSE = (list) => (Array.isArray(list) ? list : [])
  .map((s) => ({ id: Number(s?.heroid), delta: Number(s?.increase_win_rate ?? 0) }))
  .filter((s) => s.id);

/** Статистика героя за 7 дней (по рангу): matchType 1 — против врагов, 0 — с союзниками. */
function heroStat(heroId, matchType, rank = '101') {
  const rk = RANK_NAME[rank] ? String(rank) : '101';
  return cached(`hs:${heroId}:${matchType}:${rk}`, STATS_TTL, async () => {
    const records = await gms(SRC_RANK[7], {
      pageSize: 1, pageIndex: 1,
      filters: [
        { field: 'main_heroid', operator: 'eq', value: heroId },
        { field: 'bigrank', operator: 'eq', value: rk },
        { field: 'match_type', operator: 'eq', value: String(matchType) },
      ],
      sorts: [],
    });
    const d = records?.[0]?.data;
    if (!d) return null;
    return {
      wr: Number(d.main_hero_win_rate ?? 0),
      pr: Number(d.main_hero_appearance_rate ?? 0),
      br: Number(d.main_hero_ban_rate ?? 0),
      losesTo: SUB_FIELDS_PARSE(d.sub_hero_last), // против кого герой теряет винрейт
      beats: SUB_FIELDS_PARSE(d.sub_hero),
    };
  });
}

const parseTrend = (arr) => (Array.isArray(arr) ? arr : [])
  .map((p) => ({ date: String(p?.date ?? ''), wr: Number(p?.win_rate ?? 0) }))
  .filter((p) => p.date)
  .sort((a, b) => (a.date < b.date ? -1 : 1));

/** Изменение винрейта за 7 дней по дневному тренду (null, если данных нет). */
function heroDelta(heroId, rank = '101') {
  const rk = RANK_NAME[rank] ? String(rank) : '101';
  return cached(`dl:${heroId}:${rk}`, STATS_TTL, async () => {
    const records = await gms(SRC_TREND[7], {
      pageSize: 1, pageIndex: 1,
      filters: [
        { field: 'main_heroid', operator: 'eq', value: heroId },
        { field: 'bigrank', operator: 'eq', value: rk },
        { field: 'match_type', operator: 'eq', value: '1' },
      ],
      sorts: [],
      fields: ['main_heroid', 'win_rate'],
    });
    const points = parseTrend(records?.[0]?.data?.win_rate);
    return points.length >= 2 ? points.at(-1).wr - points[0].wr : null;
  });
}

/** Дневной тренд героя за 30 дней: [{date, wr}] по возрастанию даты. */
function heroTrend(heroId, rank = '101') {
  const rk = RANK_NAME[rank] ? String(rank) : '101';
  return cached(`tr:${heroId}:${rk}`, STATS_TTL, async () => {
    const records = await gms(SRC_TREND[30], {
      pageSize: 1, pageIndex: 1,
      filters: [
        { field: 'main_heroid', operator: 'eq', value: heroId },
        { field: 'bigrank', operator: 'eq', value: rk },
        { field: 'match_type', operator: 'eq', value: '1' },
      ],
      sorts: [],
    });
    return parseTrend(records?.[0]?.data?.win_rate);
  });
}

/** Δ винрейта всех героев за период одним запросом (как на сайте): Map<id, delta>. */
function trendDeltas(days, rank = '101') {
  const d = SRC_TREND[days] ? days : 7;
  const rk = RANK_NAME[rank] ? String(rank) : '101';
  return cached(`td:${rk}:${days}`, STATS_TTL, async () => {
    const records = await gms(SRC_TREND[d], {
      pageSize: 200, pageIndex: 1,
      filters: [
        { field: 'bigrank', operator: 'eq', value: rk },
        { field: 'match_type', operator: 'eq', value: '0' },
      ],
      sorts: [],
      fields: ['main_heroid', 'win_rate'],
    });
    const map = new Map();
    for (const rec of records) {
      const id = Number(rec?.data?.main_heroid);
      const pts = parseTrend(rec?.data?.win_rate);
      if (!id || pts.length < 2) continue;
      const base = days === 1 ? pts.at(-2) : pts[0]; // «1 день» — изменение за сутки
      map.set(id, pts.at(-1).wr - base.wr);
    }
    return map;
  });
}

const stripHtml = (v) => String(v ?? '').replace(/<[^>]*>/g, '').replace(/[\u0000-\u0009\u000B-\u001F\u007F]/g, '')
  .replace(/\n{3,}/g, '\n\n').trim();

async function fetchDetail(heroId, lang) {
  const records = await gms(SRC_HERO, {
    pageSize: 1, pageIndex: 1,
    filters: [{ field: 'hero_id', operator: 'eq', value: heroId }],
    sorts: [],
  }, lang);
  const d = records?.[0]?.data;
  if (!d) return null;
  const h = d.hero?.data ?? {};
  const rel = (r) => ({ ids: relIds(r), desc: stripHtml(r?.desc) });
  return {
    art: cdnUrl(h.painting || d.head_big || h.smallmap),
    abilities: (Array.isArray(h.abilityshow) ? h.abilityshow : []).map(Number),
    skills: (Array.isArray(h.heroskilllist) ? h.heroskilllist : []).flatMap((g, gi) => (Array.isArray(g?.skilllist) ? g.skilllist : [])
      .map((s) => ({
        id: Number(s?.skillid),
        group: gi,
        name: stripHtml(s?.skillname),
        desc: stripHtml(s?.skilldesc),
        cd: stripHtml(s?.['skillcd&cost']),
        tags: (Array.isArray(s?.skilltag) ? s.skilltag : []).map((t) => stripHtml(t?.tagname)).filter(Boolean),
      }))),
    rel: { weak: rel(d.relation?.weak), strong: rel(d.relation?.strong), assist: rel(d.relation?.assist) },
  };
}

/** Карточка героя: арт, атрибуты, навыки (RU, если неполно — EN), советы Moonton. */
function heroDetail(heroId) {
  return cached(`dt:${heroId}`, HEROES_TTL, async () => {
    const [en, ru] = await Promise.all([fetchDetail(heroId, 'en'), fetchDetail(heroId, 'ru').catch(() => null)]);
    const base = en ?? ru;
    if (!base) throw new MlError('Moonton не вернуло данные героя.');
    const ruSkills = new Map((ru?.skills ?? []).map((s) => [s.id, s]));
    const skills = base.skills.map((s) => {
      const r = ruSkills.get(s.id);
      const okDesc = r && r.desc.length >= Math.min(20, s.desc.length) && r.desc.length >= s.desc.length * 0.4;
      return {
        ...s,
        name: r?.name || s.name,
        desc: okDesc ? r.desc : s.desc,
        tags: r?.tags?.length ? r.tags : s.tags,
        en: !okDesc,
      };
    });
    const pick = (k) => ({ ids: base.rel[k].ids, desc: ru?.rel?.[k]?.desc || base.rel[k].desc });
    return {
      art: base.art,
      abilities: base.abilities,
      skills,
      rel: { weak: pick('weak'), strong: pick('strong'), assist: pick('assist') },
    };
  });
}

/** Коды рангов (bigrank) — те же, что в фильтре сайта ml-stats-web. */
const RANKS = [
  ['101', 'Все ранги'], ['5', 'Эпик'], ['6', 'Легенда'], ['7', 'Мифик'], ['8', 'Миф. Честь'], ['9', 'Миф. Слава'],
];
const RANK_NAME = Object.fromEntries(RANKS);

/** Статистика всех героев за период и ранг: [{id, wr, pr, br}]. */
function rankStats(days, rank = '101') {
  const d = SRC_RANK[days] ? days : 7;
  const rk = RANK_NAME[rank] ? String(rank) : '101';
  return cached(`rank:${rk}:${d}`, STATS_TTL, async () => {
    const records = await gms(SRC_RANK[d], {
      pageSize: 200, pageIndex: 1,
      filters: [
        { field: 'bigrank', operator: 'eq', value: rk },
        { field: 'match_type', operator: 'eq', value: '0' },
      ],
      sorts: [],
      fields: ['main_heroid', 'main_hero_appearance_rate', 'main_hero_ban_rate', 'main_hero_win_rate'],
    });
    const list = records.map((rec) => {
      const x = rec?.data;
      if (!x?.main_heroid) return null;
      return {
        id: Number(x.main_heroid),
        wr: Number(x.main_hero_win_rate ?? 0),
        pr: Number(x.main_hero_appearance_rate ?? 0),
        br: Number(x.main_hero_ban_rate ?? 0),
      };
    }).filter(Boolean);
    if (!list.length) throw new MlError('Moonton не вернуло статистику героев.');
    return list;
  });
}

// ---------- проверка аккаунта ----------

async function fetchPlayer(userId, zoneId) {
  const res = await fetchTimeout(`https://api.isan.eu.org/nickname/ml?id=${encodeURIComponent(userId)}&zone=${encodeURIComponent(zoneId)}`, {
    headers: { Accept: 'application/json' },
  });
  const json = await res.json().catch(() => null);
  if (json?.success === true && typeof json.name === 'string' && json.name) {
    const region = json.region ?? json.country;
    return { name: clean(json.name, 48), region: typeof region === 'string' ? clean(region, 32) : null };
  }
  if (json?.success === false) return null; // аккаунт не найден
  throw new MlError('Сервис проверки ников сейчас недоступен, попробуй позже.');
}

// ---------- построение embed ----------

const heroLine = (heroes, s) => `**${heroes.byId.get(s.id)?.name ?? s.id}** ${spct(s.delta)}`;
const SPARK = '▁▂▃▄▅▆▇█';
const sparkline = (values) => {
  if (!values.length) return '';
  const min = Math.min(...values);
  const max = Math.max(...values);
  return values.map((v) => (max === min ? SPARK[3] : SPARK[Math.round(((v - min) / (max - min)) * 7)])).join('');
};
const bar = (v) => {
  const n = Math.round(Math.min(Math.max(Number(v) || 0, 0), 100) / 10);
  return '█'.repeat(n) + '░'.repeat(10 - n);
};
const dayMonth = (iso) => String(iso).slice(5).split('-').reverse().join('.');
const trunc = (t, n) => (t.length > n ? `${t.slice(0, n - 1).trimEnd()}…` : t);

const HERO_TABS = [
  ['st', '📊 Статистика'], ['ct', '🛡 Контрпики'], ['al', '🤝 Союзники'], ['sk', '✨ Навыки'], ['tp', '💡 Советы'], ['tr', '📈 Тренд 30д'],
];
const TAB_IDS = HERO_TABS.map(([t]) => t);
const RANK_TABS = new Set(['st', 'ct', 'al', 'tr']);
const H1 = 'mlstats:h1';
const heroCid = (act, id, tab, rank, from) => `${H1}:${act}:${id}:${tab}:${rank}:${from}`;

function heroComponents(id, tab, rank, from) {
  const btn = (t, label, act = 't') => new ButtonBuilder().setCustomId(heroCid(act, id, t, rank, from)).setLabel(label)
    .setStyle(t === tab && act === 't' ? ButtonStyle.Primary : ButtonStyle.Secondary);
  const row1 = new ActionRowBuilder().addComponents(HERO_TABS.slice(0, 5).map(([t, l]) => btn(t, l)));
  const row2 = new ActionRowBuilder().addComponents(btn('tr', HERO_TABS[5][1]));
  if (from !== '-') row2.addComponents(btn(tab, '◀ К каталогу', 'b'));
  const rows = [row1, row2];
  if (RANK_TABS.has(tab)) {
    rows.push(new ActionRowBuilder().addComponents(new StringSelectMenuBuilder().setCustomId(heroCid('r', id, tab, rank, from))
      .setPlaceholder('Ранг').addOptions(RANKS.map(([value, label]) => ({ label, value, default: value === rank })))));
  }
  return rows;
}

/** Карточка героя на вкладке: { embed, components }. */
export async function buildHeroView(heroId, tab = 'st', rank = '101', from = '-') {
  const heroes = await loadHeroes();
  const hero = heroes.byId.get(heroId);
  if (!hero) throw new MlError('Герой не найден.');
  if (!TAB_IDS.includes(tab)) tab = 'st';
  if (!RANK_NAME[rank]) rank = '101';
  const nameOf = (id) => heroes.byId.get(id)?.name ?? id;
  const roles = hero.roles.map((r) => ROLE_NAMES[r]).filter(Boolean).join(' · ');
  const lanes = hero.lanes.map((r) => LANE_NAMES[r]).filter(Boolean).join(' · ');
  const head = [hero.nameRu && hero.nameRu !== hero.nameEn ? hero.nameEn : '', [roles && `Роль: ${roles}`, lanes && `Линия: ${lanes}`].filter(Boolean).join(' · ')].filter(Boolean);
  const scope = `7 дн. · ${RANK_NAME[rank]}`;
  const embed = new EmbedBuilder().setColor(0x5865f2).setTitle(hero.name).setFooter({ text: FOOTER });
  if (RANK_TABS.has(tab) && tab !== 'tr') embed.setFooter({ text: `${scope}. ${FOOTER}` });
  const lines = [...head];
  const listBlock = (title, arr) => {
    const items = arr.filter((s) => heroes.byId.has(s.id)).slice(0, 8);
    return items.length ? { name: title, value: items.map((s) => heroLine(heroes, s)).join('\n'), inline: true } : null;
  };

  if (tab === 'st') {
    const [vs, ally, delta, detail] = await Promise.all([
      heroStat(hero.id, 1, rank).catch(() => null), heroStat(hero.id, 0, rank).catch(() => null),
      heroDelta(hero.id, rank).catch(() => null), heroDetail(hero.id).catch(() => null),
    ]);
    const stat = vs ?? ally;
    if (stat) {
      const dTxt = delta != null && Math.abs(delta) >= 0.0005 ? ` (${spct(delta)} за 7 дн.)` : '';
      embed.addFields(
        { name: 'Винрейт', value: `${pct(stat.wr)}${dTxt}`, inline: true },
        { name: 'Пикрейт', value: pct(stat.pr), inline: true },
        { name: 'Банрейт', value: pct(stat.br), inline: true },
      );
    } else embed.addFields({ name: 'Статистика', value: `Данных (${scope}) нет.` });
    const ab = detail?.abilities ?? [];
    if (ab.length === 4 && ab.every((v) => !Number.isNaN(v))) {
      const labels = ['Живучесть', 'Атака', 'Эффекты', 'Сложность'];
      embed.addFields({ name: 'Атрибуты', value: `\`\`\`\n${labels.map((l, i) => `${l.padEnd(10)} ${bar(ab[i])} ${ab[i]}`).join('\n')}\n\`\`\`` });
    }
    const cn = notesFor(hero.nameEn || hero.name);
    if (cn.length) {
      embed.addFields({ name: '💬 Заметки (тренер и команда)', value: trunc(cn.map((n) => `• ${n.text}`).join('\n'), 1024) });
    }
    const img = detail?.art || hero.icon;
    if (img) embed.setImage(img);
  } else {
    if (hero.icon) embed.setThumbnail(hero.icon);
    if (tab === 'ct') {
      const vs = await heroStat(hero.id, 1, rank).catch(() => null);
      lines.push('**Контрпики** — изменение винрейта героя в матчах против них.');
      const f = [listBlock('📉 Теряет винрейт против', vs?.losesTo ?? []), listBlock('📈 Выигрывает чаще против', vs?.beats ?? [])].filter(Boolean);
      if (f.length) embed.addFields(f); else lines.push(`Данных (${scope}) нет.`);
    } else if (tab === 'al') {
      const ally = await heroStat(hero.id, 0, rank).catch(() => null);
      lines.push('**Союзники** — изменение винрейта героя в паре с ними.');
      const f = [listBlock('🤝 Лучшие союзники', ally?.beats ?? []), listBlock('⚠️ Хуже всего в паре с', ally?.losesTo ?? [])].filter(Boolean);
      if (f.length) embed.addFields(f); else lines.push(`Данных (${scope}) нет.`);
    } else if (tab === 'sk') {
      const detail = await heroDetail(hero.id);
      const n = detail.skills.length;
      if (!n) lines.push('Навыки не найдены.');
      const max = Math.min(1000, Math.max(150, Math.floor(5000 / Math.max(n, 1)) - 80));
      let anyEn = false;
      embed.addFields(detail.skills.slice(0, 20).map((s) => {
        if (s.en) anyEn = true;
        const form = s.group > 0 ? `[Форма ${s.group + 1}] ` : '';
        const meta = [s.tags.join(', '), s.cd].filter(Boolean).join(' · ');
        return { name: trunc(`${form}${s.name || 'Навык'}`, 256), value: trunc(`${meta ? `*${meta}*\n` : ''}${s.desc || '—'}`, Math.min(max + 60, 1024)) };
      }));
      if (anyEn) lines.push('_Часть описаний только на английском (русского у Moonton нет)._');
    } else if (tab === 'tp') {
      const detail = await heroDetail(hero.id);
      lines.push('Советы геймдизайнеров Moonton (тексты на английском).');
      const blocks = [['🛡 Кем контрить', detail.rel.weak], ['⚔️ Против кого силён', detail.rel.strong], ['🤝 Хорошая связка', detail.rel.assist]];
      for (const [title, r] of blocks) {
        const names = r.ids.filter((id) => heroes.byId.has(id)).map(nameOf).join(', ');
        if (!names && !r.desc) continue;
        embed.addFields({ name: title, value: trunc(`${names ? `**${names}**\n` : ''}${r.desc}`, 1024) });
      }
      if (!embed.data.fields?.length) lines.push('Советов нет.');
    } else if (tab === 'tr') {
      const pts = await heroTrend(hero.id, rank).catch(() => []);
      if (pts.length < 2) lines.push('Данных тренда нет.');
      else {
        const vals = pts.map((p) => p.wr);
        const lo = pts.reduce((a, p) => (p.wr < a.wr ? p : a));
        const hi = pts.reduce((a, p) => (p.wr > a.wr ? p : a));
        lines.push(`**Винрейт за ${pts.length} дн.** · ${RANK_NAME[rank]}`, `\`${sparkline(vals)}\``,
          `${dayMonth(pts[0].date)} → ${dayMonth(pts.at(-1).date)}`,
          `Мин: **${pct(lo.wr)}** (${dayMonth(lo.date)}) · Макс: **${pct(hi.wr)}** (${dayMonth(hi.date)})`,
          `Сейчас: **${pct(pts.at(-1).wr)}** · За период: **${spct(pts.at(-1).wr - pts[0].wr)}**`);
      }
      embed.setFooter({ text: `Против оппонентов, ${RANK_NAME[rank]}. ${FOOTER}` });
    }
  }
  embed.setDescription(lines.join('\n').slice(0, 4000) || null);
  return { embed, components: heroComponents(hero.id, tab, rank, from) };
}

export async function buildHeroEmbed(query) {
  const heroes = await loadHeroes();
  const hero = findHero(heroes, query);
  if (!hero) throw new MlError(`Герой «${clean(query, 40)}» не найден.`);
  return (await buildHeroView(hero.id)).embed;
}

// ---------- каталог героев ----------

const CAT_PAGE = 20;

async function buildCatalog(role = 0, lane = 0, page = 0) {
  const heroes = await loadHeroes();
  const pool = heroes.list
    .filter((h) => (!role || h.roles.includes(role)) && (!lane || h.lanes.includes(lane)))
    .sort((a, b) => a.name.localeCompare(b.name, 'ru'));
  const totalPages = Math.max(1, Math.ceil(pool.length / CAT_PAGE));
  const p = Math.min(Math.max(0, page), totalPages - 1);
  const rows = pool.slice(p * CAT_PAGE, (p + 1) * CAT_PAGE);
  const id = (act) => `${H1}:${act}:${role}:${lane}:${p}`;
  const info = (h) => [h.roles.map((r) => ROLE_NAMES[r]).filter(Boolean).join('/'), h.lanes.map((r) => LANE_NAMES[r]).filter(Boolean).join('/')].filter(Boolean).join(' · ');
  const embed = new EmbedBuilder().setColor(0x5865f2).setTitle('🦸 Герои MLBB')
    .setDescription([
      `Роль: **${role ? ROLE_NAMES[role] : 'любая'}** · Линия: **${lane ? LANE_NAMES[lane] : 'любая'}** · Найдено: **${pool.length}** · стр. ${p + 1}/${totalPages}`,
      '',
      rows.length ? rows.map((h) => `**${h.name}** — ${info(h) || '—'}`).join('\n') : 'Ничего не найдено.',
    ].join('\n'))
    .setFooter({ text: 'Выбери героя в списке ниже, чтобы открыть карточку.' });
  const roleSel = new StringSelectMenuBuilder().setCustomId(id('lr')).setPlaceholder('Роль')
    .addOptions([{ label: 'Все роли', value: '0', default: !role }, ...Object.entries(ROLE_NAMES).map(([v, label]) => ({ label, value: v, default: Number(v) === role }))]);
  const laneSel = new StringSelectMenuBuilder().setCustomId(id('ll')).setPlaceholder('Линия')
    .addOptions([{ label: 'Все линии', value: '0', default: !lane }, ...Object.entries(LANE_NAMES).map(([v, label]) => ({ label, value: v, default: Number(v) === lane }))]);
  const buttons = new ActionRowBuilder().addComponents(
    new ButtonBuilder().setCustomId(id('lp')).setLabel('◀').setStyle(ButtonStyle.Secondary).setDisabled(p <= 0),
    new ButtonBuilder().setCustomId(id('ln')).setLabel('▶').setStyle(ButtonStyle.Secondary).setDisabled(p >= totalPages - 1),
  );
  const components = [new ActionRowBuilder().addComponents(roleSel), new ActionRowBuilder().addComponents(laneSel), buttons];
  if (rows.length) {
    components.push(new ActionRowBuilder().addComponents(new StringSelectMenuBuilder().setCustomId(id('lo')).setPlaceholder('Открыть героя')
      .addOptions(rows.map((h) => {
        const o = { label: h.name.slice(0, 100), value: String(h.id) };
        const d = info(h).slice(0, 100);
        return d ? { ...o, description: d } : o;
      }))));
  }
  return { embed, components };
}

// ---------- драфт ----------

const MAX_ENEMIES = 5;
const draftCid = (act, enemies, role) => `${H1}:${act}:${enemies.length ? enemies.join('.') : '-'}:${role}`;

async function buildDraftView(enemyIds, roleId = 0) {
  const heroes = await loadHeroes();
  const enemies = [...new Set(enemyIds)].filter((id) => heroes.byId.has(id)).slice(0, MAX_ENEMIES);
  const nameOf = (id) => heroes.byId.get(id)?.name ?? id;
  const embed = new EmbedBuilder().setColor(0x57f287).setTitle('🎯 Драфт').setFooter({ text: FOOTER });
  let found = false;

  if (!enemies.length) {
    embed.setDescription('Добавь героев врага (до 5) в списке ниже — подберу контрпики.');
  } else {
    const statsList = await Promise.all(enemies.map((id) => heroStat(id, 1).catch(() => null)));
    const entries = new Map();
    const touch = (id) => {
      if (enemies.includes(id) || !heroes.byId.has(id)) return null;
      if (!entries.has(id)) entries.set(id, { stat: 0, covered: new Set(), threats: new Set() });
      return entries.get(id);
    };
    enemies.forEach((enemyId, i) => {
      const st = statsList[i];
      const info = heroes.byId.get(enemyId);
      const add = (id, delta, good) => {
        const e = touch(id);
        if (!e) return;
        e.stat += delta;
        (good ? e.covered : e.threats).add(enemyId);
      };
      const advice = (id, good) => {
        const e = touch(id);
        if (e) (good ? e.covered : e.threats).add(enemyId);
      };
      for (const s of st?.losesTo ?? []) add(s.id, -s.delta, true); // потеря врага = плюс кандидату
      for (const s of st?.beats ?? []) add(s.id, -s.delta, false);
      for (const id of info?.weak ?? []) advice(id, true);
      for (const id of info?.strong ?? []) advice(id, false);
    });
    const picks = [...entries.entries()]
      .filter(([, e]) => e.covered.size > 0)
      .filter(([id]) => !roleId || heroes.byId.get(id).roles.includes(roleId))
      .sort((a, b) => b[1].covered.size - a[1].covered.size || b[1].stat - a[1].stat)
      .slice(0, 7);
    const avoid = [...entries.entries()]
      .filter(([, e]) => e.covered.size === 0 && e.threats.size > 0)
      .sort((a, b) => b[1].threats.size - a[1].threats.size || a[1].stat - b[1].stat)
      .slice(0, 6);
    found = picks.length > 0 || avoid.length > 0;
    embed.setDescription(`Враги: ${enemies.map((id) => `**${nameOf(id)}**`).join(', ')}${roleId ? `\nРоль: ${ROLE_NAMES[roleId]}` : ''}`);
    if (!found) embed.addFields({ name: 'Результат', value: 'Для этих врагов у Moonton нет статистики по контрпикам.' });
    if (picks.length) {
      embed.addFields({
        name: 'Рекомендуемые пики',
        value: picks.map(([id, e], i) => {
          const roles = heroes.byId.get(id).roles.map((r) => ROLE_NAMES[r]).filter(Boolean).join('/');
          return `${i + 1}. **${nameOf(id)}** (${roles}) — закрывает ${e.covered.size}/${enemies.length}, ${spct(e.stat)}`;
        }).join('\n').slice(0, 1024),
      });
    } else if (found) {
      embed.addFields({ name: 'Рекомендуемые пики', value: 'С этой ролью подходящих контрпиков не нашлось.' });
    }
    if (!roleId && avoid.length) {
      embed.addFields({
        name: 'Лучше не брать',
        value: avoid.map(([id, e]) => `**${nameOf(id)}** — проигрывает ${e.threats.size}/${enemies.length}, ${spct(e.stat)}`).join('\n').slice(0, 1024),
      });
    }
  }

  if (enemies.length) {
    const hints = draftHints(enemies.map((id) => heroes.byId.get(id)?.nameEn || nameOf(id)));
    if (hints.length) embed.addFields({ name: '💬 Тренер: контрпики', value: trunc(hints.join('\n'), 1024) });
    if (enemies.length <= 3) {
      const g = GENERAL.find((x) => x.text.includes('первые 3 пика'));
      if (g) embed.addFields({ name: '💬 Тренер: первая фаза', value: trunc(g.text, 400) });
    }
  }

  const components = [];
  if (enemies.length < MAX_ENEMIES) {
    const stats = await rankStats(7).catch(() => []);
    const order = new Map(stats.map((s) => [s.id, s.pr]));
    const cand = heroes.list.filter((h) => !enemies.includes(h.id)).sort((a, b) => (order.get(b.id) ?? -1) - (order.get(a.id) ?? -1)).slice(0, 25);
    components.push(new ActionRowBuilder().addComponents(new StringSelectMenuBuilder().setCustomId(draftCid('da', enemies, roleId))
      .setPlaceholder('Добавить врага (топ по пикрейту)').addOptions(cand.map((h) => ({ label: h.name.slice(0, 100), value: String(h.id) })))));
  }
  components.push(new ActionRowBuilder().addComponents(
    new ButtonBuilder().setCustomId(draftCid('du', enemies, roleId)).setLabel('Убрать последнего').setStyle(ButtonStyle.Secondary).setDisabled(!enemies.length),
    new ButtonBuilder().setCustomId(draftCid('dr', enemies, roleId)).setLabel('Сбросить').setStyle(ButtonStyle.Danger).setDisabled(!enemies.length),
  ));
  components.push(new ActionRowBuilder().addComponents(new StringSelectMenuBuilder().setCustomId(draftCid('dl', enemies, roleId)).setPlaceholder('Роль')
    .addOptions([{ label: 'Все роли', value: '0', default: !roleId }, ...Object.entries(ROLE_NAMES).map(([v, label]) => ({ label, value: v, default: Number(v) === roleId }))])));
  return { embed, components, found, enemies };
}

export async function buildDraftEmbed(enemyQueries, roleId) {
  const heroes = await loadHeroes();
  const ids = [];
  for (const q of enemyQueries) {
    const h = findHero(heroes, q);
    if (!h) throw new MlError(`Герой «${clean(q, 40)}» не найден.`);
    ids.push(h.id);
  }
  const v = await buildDraftView(ids, roleId);
  if (!v.found) throw new MlError('Для этих врагов у Moonton нет статистики по контрпикам.');
  return v.embed;
}

const dTxt = (deltas, id) => (deltas?.has(id) ? ` (Δ${spct(deltas.get(id))})` : '');

/** Тиры по доле в отсортированном списке: S 8%, A 25%, B 50%, C 80%, остальные D. */
function tierOf(i, n) {
  const share = i / n;
  return share < 0.08 ? 'S' : share < 0.25 ? 'A' : share < 0.5 ? 'B' : share < 0.8 ? 'C' : 'D';
}

export async function buildTierEmbed(days = 7, roleId = 0) {
  const [heroes, stats, deltas] = await Promise.all([loadHeroes(), rankStats(days), trendDeltas(days).catch(() => null)]);
  const pool = stats
    .filter((s) => s.pr >= MIN_PICK_RATE && heroes.byId.has(s.id))
    .sort((a, b) => b.wr - a.wr);
  if (!pool.length) throw new MlError('Нет героев с достаточным пикрейтом.');
  // Тир считаем по всему пулу, затем фильтруем по роли
  const withTier = pool.map((s, i) => ({ ...s, tier: tierOf(i, pool.length) }));
  const rows = withTier.filter((s) => !roleId || heroes.byId.get(s.id).roles.includes(roleId)).slice(0, 25);
  if (!rows.length) throw new MlError('Для этой роли нет подходящих героев.');

  const lines = rows.map((s, i) => `\`${String(i + 1).padStart(2)}.\` **${s.tier}** ${heroes.byId.get(s.id).name} — ${pct(s.wr)}${dTxt(deltas, s.id)} · пик ${pct(s.pr)} · бан ${pct(s.br)}`);
  return new EmbedBuilder()
    .setColor(0xfee75c)
    .setTitle(`🏆 Тир-лист: ${days} дн.${roleId ? `, ${ROLE_NAMES[roleId]}` : ''}`)
    .setDescription(lines.join('\n'))
    .setFooter({ text: `Пикрейт от ${MIN_PICK_RATE * 100}%, все ранги. Δ — изменение ВР за период. ${FOOTER}` });
}

/** Сводка по ролям: по 4 героя с лучшим винрейтом при достаточном пикрейте. */
export async function buildDailyEmbed() {
  const [heroes, stats] = await Promise.all([loadHeroes(), rankStats(7)]);
  const pool = stats.filter((s) => s.pr >= MIN_PICK_RATE && heroes.byId.has(s.id)).sort((a, b) => b.wr - a.wr);
  const embed = new EmbedBuilder()
    .setColor(0x5865f2)
    .setTitle('📊 Статистика героев (7 дней)')
    .setDescription([
      `Лучшие по **винрейту** в каждой роли среди героев, которых берут хотя бы в ${MIN_PICK_RATE * 100}% матчей (**все ранги**).`,
      '🏆 винрейт · 🎯 как часто берут · 🚫 как часто банят',
      '_Фильтры ниже — ответ увидишь только ты._',
    ].join('\n'))
    .setFooter({ text: FOOTER })
    .setTimestamp();
  for (const [roleId, roleName] of Object.entries(ROLE_NAMES)) {
    const top = pool.filter((s) => heroes.byId.get(s.id).roles.includes(Number(roleId))).slice(0, 4);
    if (!top.length) continue;
    embed.addFields({
      name: roleName,
      value: top.map((s) => `**${heroes.byId.get(s.id).name}** · 🏆 ${pct(s.wr)} · 🎯 ${pct(s.pr)} · 🚫 ${pct(s.br)}`).join('\n'),
    });
  }
  return embed;
}

// ---------- интерактивные фильтры ----------

const PAGE_SIZE = 15;
const PERIODS = [1, 7, 15, 30];
const SORTS = { wr: ['Винрейт', 'wr'], pr: ['Пикрейт', 'pr'], br: ['Банрейт', 'br'], dw: ['Δ ВР', 'dw'] };
const SORT_ORDER = ['wr', 'pr', 'br', 'dw'];
const DEFAULT_VIEW = { rank: '101', days: 7, role: 0, sort: 'wr', page: 0 };
const PREFIX = 'mlstats:v1';

/** customId: mlstats:v1:<rank>:<days>:<role>:<sort>:<page>:<action> (около 40 символов). */
const viewId = (v, action) => `${PREFIX}:${v.rank}:${v.days}:${v.role}:${v.sort}:${v.page}:${action}`;

function parseView(customId) {
  const [, , rank, days, role, sort, page, action] = String(customId).split(':');
  const v = {
    rank: RANK_NAME[rank] ? rank : '101',
    days: PERIODS.includes(Number(days)) ? Number(days) : 7,
    role: ROLE_NAMES[role] ? Number(role) : 0,
    sort: SORTS[sort] ? sort : 'wr',
    page: Math.max(0, parseInt(page, 10) || 0),
  };
  return { view: v, action: String(action ?? '') };
}

function buildFilterComponents(view = DEFAULT_VIEW, totalPages = 1) {
  const page = Math.min(view.page, Math.max(0, totalPages - 1));
  const v = { ...view, page };
  const rank = new StringSelectMenuBuilder().setCustomId(viewId(v, 'rank')).setPlaceholder('Ранг')
    .addOptions(RANKS.map(([value, label]) => ({ label, value, default: value === v.rank })));
  const period = new StringSelectMenuBuilder().setCustomId(viewId(v, 'period')).setPlaceholder('Период')
    .addOptions(PERIODS.map((d) => ({ label: `${d} дн.`, value: String(d), default: d === v.days })));
  const role = new StringSelectMenuBuilder().setCustomId(viewId(v, 'role')).setPlaceholder('Роль')
    .addOptions([{ label: 'Все роли', value: '0', default: v.role === 0 }, ...Object.entries(ROLE_NAMES)
      .map(([value, label]) => ({ label, value, default: Number(value) === v.role }))]);
  const buttons = new ActionRowBuilder().addComponents(
    new ButtonBuilder().setCustomId(viewId(v, 'prev')).setLabel('◀').setStyle(ButtonStyle.Secondary).setDisabled(page <= 0),
    new ButtonBuilder().setCustomId(viewId(v, 'noop')).setLabel(`${page + 1}/${totalPages}`).setStyle(ButtonStyle.Secondary).setDisabled(true),
    new ButtonBuilder().setCustomId(viewId(v, 'next')).setLabel('▶').setStyle(ButtonStyle.Secondary).setDisabled(page >= totalPages - 1),
    new ButtonBuilder().setCustomId(viewId(v, 'sort')).setLabel(`Сортировка: ${SORTS[v.sort][0]}`).setStyle(ButtonStyle.Primary),
  );
  return [rank, period, role].map((m) => new ActionRowBuilder().addComponents(m)).concat(buttons);
}

/** Страница списка героев для выбранных фильтров: { embed, components }. */
async function buildViewPage(view = DEFAULT_VIEW) {
  const [heroes, stats, deltas] = await Promise.all([loadHeroes(), rankStats(view.days, view.rank), trendDeltas(view.days, view.rank).catch(() => null)]);
  const minPr = view.sort === 'wr' || view.sort === 'dw' ? MIN_PICK_RATE : 0;
  const key = SORTS[view.sort][1];
  const val = (s) => (key === 'dw' ? (deltas?.get(s.id) ?? -Infinity) : s[key]);
  const pool = stats
    .filter((s) => heroes.byId.has(s.id) && (minPr ? s.pr >= minPr : s.pr > 0))
    .filter((s) => !view.role || heroes.byId.get(s.id).roles.includes(view.role))
    .sort((a, b) => (val(a) === val(b) ? 0 : val(b) > val(a) ? 1 : -1));
  if (!pool.length) throw new MlError('Для этих фильтров нет героев.');
  const totalPages = Math.max(1, Math.ceil(pool.length / PAGE_SIZE));
  const v = { ...view, page: Math.min(view.page, totalPages - 1) };
  const rows = pool.slice(v.page * PAGE_SIZE, (v.page + 1) * PAGE_SIZE);
  const lines = rows.map((s, i) => `\`${String(v.page * PAGE_SIZE + i + 1).padStart(2)}.\` **${heroes.byId.get(s.id).name}** · 🏆 ${pct(s.wr)}${dTxt(deltas, s.id)} · 🎯 ${pct(s.pr)} · 🚫 ${pct(s.br)}`);
  const head = [
    `**${RANK_NAME[v.rank]}** · ${v.days} дн. · ${v.role ? ROLE_NAMES[v.role] : 'Все роли'} · сортировка: ${v.sort === 'dw' ? 'Δ ВР' : SORTS[v.sort][0].toLowerCase()} · стр. ${v.page + 1}/${totalPages}`,
    minPr ? `Только герои с пикрейтом от ${MIN_PICK_RATE * 100}%.` : 'Все герои с пикрейтом больше 0%.',
  ].join('\n');
  const embed = new EmbedBuilder().setColor(0x5865f2).setTitle('📊 Статистика героев')
    .setDescription(`${head}\n\n${lines.join('\n')}`).setFooter({ text: FOOTER });
  return { embed, components: buildFilterComponents(v, totalPages) };
}

async function handleFilter(interaction) {
  const { view, action } = parseView(interaction.customId);
  if (action === 'noop') return interaction.deferUpdate().catch(() => {});
  const next = { ...view };
  if (action === 'rank' || action === 'period' || action === 'role') {
    const val = interaction.values?.[0];
    if (action === 'rank' && RANK_NAME[val]) next.rank = val;
    if (action === 'period' && PERIODS.includes(Number(val))) next.days = Number(val);
    if (action === 'role' && (val === '0' || ROLE_NAMES[val])) next.role = Number(val);
    next.page = 0;
  } else if (action === 'prev') next.page = Math.max(0, view.page - 1);
  else if (action === 'next') next.page = view.page + 1;
  else if (action === 'sort') {
    next.sort = SORT_ORDER[(SORT_ORDER.indexOf(view.sort) + 1) % SORT_ORDER.length];
    next.page = 0;
  } else return;

  // Из общего сообщения — новый эфемерный ответ; из эфемерного — обновляем его же
  const isEphemeral = interaction.message?.flags?.has(MessageFlags.Ephemeral);
  if (isEphemeral) await interaction.deferUpdate();
  else await interaction.deferReply({ flags: EPHEMERAL });
  try {
    const { embed, components } = await buildViewPage(next);
    await interaction.editReply({ content: '', embeds: [embed], components });
  } catch (err) {
    if (!(err instanceof MlError)) console.error('[mlstats]', err);
    await interaction.editReply({ content: `⚠️ ${err instanceof MlError ? err.message : 'Не удалось получить данные, попробуй позже.'}` }).catch(() => {});
  }
}

// ---------- slash-команды ----------

const enemyOption = (i, required) => (o) => o
  .setName(`enemy${i}`)
  .setNameLocalizations({ ru: `враг${i}` })
  .setDescription(`Герой врага №${i}`)
  .setRequired(required)
  .setAutocomplete(true);

const periodChoices = [1, 7, 15, 30].map((d) => ({ name: `${d} дн.`, value: d }));

const draftBuilder = new SlashCommandBuilder()
  .setName('draft').setNameLocalizations({ ru: 'драфт' })
  .setDescription('Подбор контрпиков против героев врага');
for (let i = 1; i <= 5; i++) draftBuilder.addStringOption(enemyOption(i, i === 1));
draftBuilder.addIntegerOption((o) => o
  .setName('role').setNameLocalizations({ ru: 'роль' })
  .setDescription('Нужна роль').addChoices(...ROLE_CHOICES));

const heroesBuilder = new SlashCommandBuilder()
  .setName('heroes').setNameLocalizations({ ru: 'герои' })
  .setDescription('Каталог героев MLBB с фильтрами по роли и линии')
  .addStringOption((o) => o.setName('name').setNameLocalizations({ ru: 'имя' })
    .setDescription('Сразу открыть героя (RU или EN)').setAutocomplete(true));

export const mlCommands = [
  heroesBuilder.toJSON(),
  new SlashCommandBuilder()
    .setName('hero').setNameLocalizations({ ru: 'герой' })
    .setDescription('Статистика героя MLBB: винрейт, контрпики, союзники')
    .addStringOption((o) => o.setName('name').setNameLocalizations({ ru: 'имя' })
      .setDescription('Имя героя (RU или EN)').setRequired(true).setAutocomplete(true))
    .toJSON(),
  draftBuilder.toJSON(),
  new SlashCommandBuilder()
    .setName('account').setNameLocalizations({ ru: 'аккаунт' })
    .setDescription('Проверить ник аккаунта MLBB по ID')
    .addIntegerOption((o) => o.setName('user_id').setDescription('User ID').setRequired(true).setMinValue(1))
    .addIntegerOption((o) => o.setName('zone_id').setDescription('Zone ID (сервер)').setRequired(true).setMinValue(1))
    .toJSON(),
  new SlashCommandBuilder()
    .setName('stats').setNameLocalizations({ ru: 'статистика' })
    .setDescription('Тир-лист героев по винрейту')
    .addIntegerOption((o) => o.setName('period').setNameLocalizations({ ru: 'период' })
      .setDescription('Период (по умолчанию 7 дней)').addChoices(...periodChoices))
    .addIntegerOption((o) => o.setName('role').setNameLocalizations({ ru: 'роль' })
      .setDescription('Только эта роль').addChoices(...ROLE_CHOICES))
    .toJSON(),
];

const COMMAND_NAMES = new Set(mlCommands.map((c) => c.name));

// ---------- ежедневная сводка ----------

function loadState() {
  try {
    return JSON.parse(fs.readFileSync(FILE, 'utf8'));
  } catch {
    return { guilds: {} };
  }
}

function saveState(state) {
  fs.mkdirSync(path.dirname(FILE), { recursive: true });
  const tmp = `${FILE}.tmp`;
  fs.writeFileSync(tmp, JSON.stringify(state, null, 1));
  fs.renameSync(tmp, FILE);
}

let updating = false;

export async function updateDailyStats(client) {
  if (updating) return;
  updating = true;
  try {
    const targets = [...client.guilds.cache.values()]
      .map((g) => ({ g, ch: g.channels.cache.find((c) => publicationEnabled(c) && c.type === ChannelType.GuildText && c.name.includes('статистика')) }))
      .filter((t) => t.ch);
    if (!targets.length) return; // каналов нет — тихо выходим
    const embed = await buildDailyEmbed();
    const components = buildFilterComponents(DEFAULT_VIEW, 1);
    const state = loadState();
    state.guilds ??= {};
    for (const { g, ch } of targets) {
      try {
        const rec = state.guilds[g.id];
        let msg = null;
        if (rec?.channelId === ch.id && rec.messageId) msg = await ch.messages.fetch(rec.messageId).catch(() => null);
        if (msg) await msg.edit({ embeds: [embed], components });
        else msg = await ch.send({ embeds: [embed], components });
        state.guilds[g.id] = { channelId: ch.id, messageId: msg.id };
      } catch (err) {
        console.error(`[mlstats] ${g.name}:`, err.message);
      }
    }
    saveState(state);
  } catch (err) {
    console.error('[mlstats] daily:', err.message);
  } finally {
    updating = false;
  }
}

// ---------- обработка взаимодействий ----------

async function handleAutocomplete(interaction) {
  const focused = interaction.options.getFocused(true);
  try {
    const heroes = await loadHeroes();
    await interaction.respond(suggestHeroes(heroes, focused.value));
  } catch {
    await interaction.respond([]).catch(() => {});
  }
}

/** Ответ с компонентами: из эфемерного сообщения — правим его, из общего — новый эфемерный ответ. */
async function respondView(interaction, build) {
  if (interaction.message?.flags?.has(MessageFlags.Ephemeral)) await interaction.deferUpdate();
  else await interaction.deferReply({ flags: EPHEMERAL });
  try {
    const { embed, components } = await build();
    await interaction.editReply({ content: '', embeds: [embed], components });
  } catch (err) {
    if (!(err instanceof MlError)) console.error('[mlstats]', err);
    await interaction.editReply({ content: `⚠️ ${err instanceof MlError ? err.message : 'Не удалось получить данные, попробуй позже.'}` }).catch(() => {});
  }
}

const intOr = (v, def = 0) => (Number.isInteger(Number(v)) ? Number(v) : def);

/** Компоненты mlstats:h1:* — каталог, карточка героя, драфт. Всё состояние в customId. */
async function handleH1(interaction) {
  const p = interaction.customId.split(':');
  const act = p[2];
  const val = interaction.values?.[0];
  const rank = (r) => (RANK_NAME[r] ? r : '101');
  const tab = (t) => (TAB_IDS.includes(t) ? t : 'st');
  const from = (x) => (/^\d\.\d\.\d{1,3}$/.test(x) ? x : '-');
  let build;
  if (['lr', 'll', 'lp', 'ln', 'lo'].includes(act)) {
    let role = intOr(p[3]);
    let lane = intOr(p[4]);
    let page = intOr(p[5]);
    if (act === 'lr') { role = ROLE_NAMES[val] ? Number(val) : 0; page = 0; }
    else if (act === 'll') { lane = LANE_NAMES[val] ? Number(val) : 0; page = 0; }
    else if (act === 'lp') page = Math.max(0, page - 1);
    else if (act === 'ln') page += 1;
    else build = () => buildHeroView(intOr(val), 'st', '101', `${role}.${lane}.${page}`);
    build ??= () => buildCatalog(role, lane, page);
  } else if (['t', 'r', 'b'].includes(act)) {
    const id = intOr(p[3]);
    const f = from(p[6]);
    if (act === 'b') {
      const [role, lane, page] = (f === '-' ? '0.0.0' : f).split('.').map(Number);
      build = () => buildCatalog(role, lane, page);
    } else build = () => buildHeroView(id, tab(p[4]), act === 'r' ? rank(val) : rank(p[5]), f);
  } else if (['da', 'du', 'dr', 'dl'].includes(act)) {
    let enemies = p[3] === '-' ? [] : String(p[3]).split('.').map(Number).filter(Boolean);
    let role = ROLE_NAMES[p[4]] ? Number(p[4]) : 0;
    if (act === 'da') { if (enemies.length < MAX_ENEMIES && intOr(val)) enemies.push(Number(val)); }
    else if (act === 'du') enemies = enemies.slice(0, -1);
    else if (act === 'dr') enemies = [];
    else role = ROLE_NAMES[val] ? Number(val) : 0;
    build = () => buildDraftView(enemies, role);
  } else return;
  await respondView(interaction, build);
}

async function handleCommand(interaction) {
  const name = interaction.commandName;
  await interaction.deferReply(name === 'heroes' ? { flags: EPHEMERAL } : undefined);
  try {
    let embed;
    let components;
    if (name === 'hero' || name === 'heroes') {
      const q = interaction.options.getString('name', name === 'hero');
      if (q) {
        const heroes = await loadHeroes();
        const hero = findHero(heroes, q);
        if (!hero) throw new MlError(`Герой «${clean(q, 40)}» не найден.`);
        ({ embed, components } = await buildHeroView(hero.id));
      } else ({ embed, components } = await buildCatalog());
    } else if (name === 'draft') {
      const heroes = await loadHeroes();
      const ids = [];
      for (const q of [1, 2, 3, 4, 5].map((i) => interaction.options.getString(`enemy${i}`)).filter(Boolean)) {
        const h = findHero(heroes, q);
        if (!h) throw new MlError(`Герой «${clean(q, 40)}» не найден.`);
        ids.push(h.id);
      }
      ({ embed, components } = await buildDraftView(ids, interaction.options.getInteger('role') ?? 0));
    } else if (name === 'stats') {
      embed = await buildTierEmbed(interaction.options.getInteger('period') ?? 7, interaction.options.getInteger('role') ?? 0);
    } else {
      const userId = interaction.options.getInteger('user_id', true);
      const zoneId = interaction.options.getInteger('zone_id', true);
      const player = await fetchPlayer(userId, zoneId);
      if (!player) throw new MlError('Аккаунт с таким User ID и Zone ID не найден.');
      embed = new EmbedBuilder().setColor(0x5865f2).setTitle('Аккаунт MLBB')
        .addFields(
          { name: 'Ник', value: player.name, inline: true },
          { name: 'Регион', value: player.region ?? '—', inline: true },
          { name: 'ID', value: `${userId} (${zoneId})`, inline: true },
        );
    }
    await interaction.editReply(components ? { embeds: [embed], components } : { embeds: [embed] });
  } catch (err) {
    if (!(err instanceof MlError)) console.error('[mlstats]', err);
    const text = `⚠️ ${err instanceof MlError ? err.message : 'Не удалось получить данные, попробуй позже.'}`;
    // Ответ уже отложен публично — удаляем его и шлём ошибку эфемерно
    await interaction.deleteReply().catch(() => {});
    await interaction.followUp({ content: text, flags: EPHEMERAL }).catch(() => {});
  }
}

export function registerMlStats(client) {
  client.on(Events.InteractionCreate, async (interaction) => {
    try {
      if (interaction.isAutocomplete() && COMMAND_NAMES.has(interaction.commandName)) await handleAutocomplete(interaction);
      else if ((interaction.isStringSelectMenu() || interaction.isButton()) && interaction.customId.startsWith(`${PREFIX}:`)) await handleFilter(interaction);
      else if ((interaction.isStringSelectMenu() || interaction.isButton()) && interaction.customId.startsWith(`${H1}:`)) await handleH1(interaction);
      else if (interaction.isChatInputCommand() && COMMAND_NAMES.has(interaction.commandName)) await handleCommand(interaction);
    } catch (err) {
      console.error('[mlstats] interaction:', err.message);
    }
  });

  client.once(Events.ClientReady, () => {
    // Прогрев: список героев и статистика за 7 дней — сразу и затем каждые 50 минут.
    const warm = () => Promise.all([loadHeroes(), rankStats(7)]).catch((err) => console.error('[mlstats] прогрев:', err.message));
    warm();
    setInterval(warm, 50 * 60 * 1000);
    setTimeout(() => {
      updateDailyStats(client);
      setInterval(() => updateDailyStats(client), 24 * 60 * 60 * 1000);
    }, 2 * 60 * 1000);
  });
}

export const _internal = { gms, loadHeroes, heroDetail, heroTrend, trendDeltas, sparkline, buildHeroView, buildCatalog, buildDraftView, handleH1, findHero, suggestHeroes, heroStat, heroDelta, rankStats, fetchPlayer, buildHeroEmbed, buildDraftEmbed, buildTierEmbed, buildDailyEmbed, buildViewPage, buildFilterComponents, parseView };
