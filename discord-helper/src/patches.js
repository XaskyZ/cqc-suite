/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
// Автопубликация патчноутов Mobile Legends (Liquipedia) в канал «патчи».
// Состояние — data/patches.json { lastPublished }. Выжимку (JSON) на русском делает Claude,
// дальше она раскладывается по embed'ам: шапка, реворки по героям, баффы/нерфы/изменения, прочее.
import fs from 'node:fs';
import path from 'node:path';
import { ChannelType, EmbedBuilder, Events } from 'discord.js';
import { ROOT, config } from './config.js';
import { publicationChannels } from './publication-channels.js';
import { callClaude } from './claude.js';

const FILE = path.join(ROOT, 'data', 'patches.json');
const API = 'https://liquipedia.net/mobilelegends/api.php';
const WIKI = 'https://liquipedia.net/mobilelegends/';
const HUB_URL = 'https://mlbbhub.com/patch-notes';
const HEADERS = { 'User-Agent': 'PhoenixHelperBot/1.0 (https://github.com/XaskyZ)', 'Accept-Encoding': 'gzip' };
const FIRST_DELAY = 60_000;
const INTERVAL = 3 * 60 * 60_000;
const MIN_GAP = 2_000; // не чаще 1 запроса в 2 с
const PARSE_GAP = 30_000; // action=parse не чаще раза в 30 с
const MAX_TEXT = 80_000;
const PATCH_RE = /^Patch_\d+\.\d+\.\d+[a-z]?$/;

const SYSTEM = `Ты делаешь для игроков Mobile Legends: Bang Bang структурированную выжимку патчноутов на русском языке.
На входе — викитекст страницы патча. Верни СТРОГО один JSON-объект, без markdown и пояснений:
{ "designerNote": string (RU, 1-3 предложения — слово разработчиков, если есть в тексте, иначе кратко суть патча),
  "highlights": string[] (RU, главное в патче, до 6 пунктов),
  "heroes": [{ "name": имя героя на английском как в игре, "type": "revamp"|"buff"|"nerf"|"adjust", "summary": RU одна строка, "details": string[] (RU, ключевые изменения с цифрами «было → стало», не более 6 пунктов, коротко) }],
  "battlefield": string[], "system": string[], "modes": string[] (RU, по пункту на изменение) }
type: revamp — реворк героя, buff — усиление, nerf — ослабление, adjust — смешанные/нейтральные изменения.
Имена героев, навыков и предметов внутри русского текста пиши целиком на английском, как в игре (Paquito, Primal Pact) — никогда не смешивай латиницу и кириллицу в одном слове.
Ничего не выдумывай: только то, что есть в тексте. Пустые разделы — пустые массивы. Пиши компактно: ответ должен уместиться в ~6000 токенов.`;

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// ---------- хранение ----------

function loadState() {
  try {
    return { lastPublished: null, ...JSON.parse(fs.readFileSync(FILE, 'utf8')) };
  } catch {
    return { lastPublished: null };
  }
}

function saveState(state) {
  fs.mkdirSync(path.dirname(FILE), { recursive: true });
  const tmp = `${FILE}.tmp`;
  fs.writeFileSync(tmp, JSON.stringify(state, null, 1));
  fs.renameSync(tmp, FILE);
}

// ---------- версии ----------

// '2.2.16a' → [2, 2, 16, 'a']
export function parseVersion(v) {
  const m = String(v).match(/^(?:Patch_)?(\d+)\.(\d+)\.(\d+)([a-z]?)$/);
  return m ? [+m[1], +m[2], +m[3], m[4]] : null;
}

// <0, 0, >0 как у sort-компаратора; (2,2,16,'') < (2,2,16,'a')
export function compareVersions(a, b) {
  const x = parseVersion(a);
  const y = parseVersion(b);
  for (let i = 0; i < 3; i++) if (x[i] !== y[i]) return x[i] - y[i];
  return x[3] < y[3] ? -1 : x[3] > y[3] ? 1 : 0;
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

// Версии патчей с Liquipedia по возрастанию, например ['2.2.15', '2.2.16'].
export async function fetchPatchList() {
  const json = await wikiGet({ action: 'query', list: 'allpages', apprefix: 'Patch_', aplimit: '500' });
  return json.query.allpages
    .map((p) => p.title.replace(/ /g, '_'))
    .filter((t) => PATCH_RE.test(t))
    .map((t) => t.slice('Patch_'.length))
    .sort(compareVersions);
}

// Викитекст страницы патча.
export async function fetchPatchText(version) {
  const json = await wikiGet({ action: 'parse', page: `Patch_${version}`, prop: 'wikitext' }, { parse: true });
  return json.parse?.wikitext ?? '';
}

// Номер из «Latest Patch» на mlbbhub; null — недоступен/не распознан.
export async function fetchHubLatest() {
  try {
    const res = await fetch(HUB_URL, { headers: HEADERS, signal: AbortSignal.timeout(15_000) });
    if (!res.ok) return null;
    const text = (await res.text()).replace(/<script[\s\S]*?<\/script>|<style[\s\S]*?<\/style>/gi, ' ').replace(/<[^>]+>/g, ' ');
    return text.match(/Latest\s+Patch[\s\S]{0,300}?(\d+\.\d+\.\d+[a-z]?)/i)?.[1] ?? null;
  } catch {
    return null;
  }
}

// Дата релиза из инфобокса, если есть.
function findReleaseDate(wikitext) {
  const m = wikitext.match(/\|\s*(?:release[_ ]?date|release|date)\s*=\s*([^\n|}]+)/i);
  const s = m?.[1]?.replace(/<[^>]*>|\[\[|\]\]|'''?/g, '').trim();
  return s || null;
}

// ---------- выжимка ----------

const TYPES = ['revamp', 'buff', 'nerf', 'adjust'];

// Достаёт JSON из ответа модели (с ```json-обёрткой или без).
function extractJson(text) {
  const t = text.replace(/```(?:json)?/gi, '');
  const i = t.indexOf('{');
  const j = t.lastIndexOf('}');
  if (i < 0 || j <= i) throw new Error('нет JSON');
  return JSON.parse(t.slice(i, j + 1));
}

const strs = (a, max = 20) => (Array.isArray(a) ? a : []).map((x) => String(x ?? '').trim()).filter(Boolean).slice(0, max);

function normalizeSummary(o) {
  return {
    designerNote: String(o.designerNote ?? '').trim(),
    highlights: strs(o.highlights, 8),
    heroes: (Array.isArray(o.heroes) ? o.heroes : [])
      .filter((h) => h?.name)
      .map((h) => ({
        name: String(h.name).trim(),
        type: TYPES.includes(h.type) ? h.type : 'adjust',
        summary: String(h.summary ?? '').trim(),
        details: strs(h.details, 6),
      })),
    battlefield: strs(o.battlefield),
    system: strs(o.system),
    modes: strs(o.modes),
  };
}

// Структурированная выжимка патча (JSON). Один повтор при невалидном ответе.
export async function summarizePatch(version, wikitext) {
  const text = wikitext.slice(0, MAX_TEXT);
  let lastErr;
  for (let attempt = 0; attempt < 2; attempt++) {
    const hint = attempt ? '\n\nПредыдущий ответ не удалось разобрать как JSON (возможно, был слишком длинным). Верни ТОЛЬКО валидный JSON, короче.' : '';
    const res = await callClaude({
      system: [SYSTEM],
      messages: [{ role: 'user', content: `Патч ${version}. Викитекст:\n\n${text}${hint}` }],
    });
    const body = (res.content ?? []).filter((b) => b.type === 'text').map((b) => b.text).join('');
    try {
      return normalizeSummary(extractJson(body));
    } catch (err) {
      lastErr = err;
    }
  }
  throw new Error(`Claude вернул невалидный JSON: ${lastErr.message}`);
}

// ---------- картинки ----------

// Баннер патча: файл из |image= инфобокса → URL через imageinfo.
async function fetchBanner(wikitext) {
  const file = wikitext.match(/\|\s*image\s*=\s*([^\n|}]+)/i)?.[1]?.trim();
  if (!file) return null;
  try {
    const json = await wikiGet({ action: 'query', titles: `File:${file.replace(/^(?:File|Image):/i, '')}`, prop: 'imageinfo', iiprop: 'url' });
    return json.query?.pages?.[0]?.imageinfo?.[0]?.url ?? null;
  } catch {
    return null;
  }
}

const normName = (s) => String(s ?? '').toLowerCase().replace(/[^\p{L}\p{N}]+/gu, '');

// Портреты героев из ml-stats: Map нормализованное имя (EN/RU) → URL.
async function loadPortraits() {
  try {
    const { loadHeroes } = await import('./mlstats.js');
    // API Moonton с сервера нестабилен — до 3 попыток.
    let list;
    for (let attempt = 1; !list; attempt++) {
      try {
        ({ list } = await loadHeroes());
      } catch (err) {
        if (attempt >= 3) throw err;
        await sleep(5000);
      }
    }
    const map = new Map();
    for (const h of list) {
      if (!h.icon) continue;
      for (const n of [h.nameEn, h.nameRu]) if (n) map.set(normName(n), h.icon);
    }
    return map;
  } catch (err) {
    console.error('[patches] портреты недоступны:', err.message);
    return new Map();
  }
}

// ---------- оформление ----------

const FOOTER = 'По данным Liquipedia (CC BY-SA 3.0) · автоперевод — возможны неточности';
const COLORS = { head: 0xff5a1f, revamp: 0x3498db, buff: 0x2ecc71, nerf: 0xe74c3c, adjust: 0xf5c518, misc: 0x95a5a6 };
const clip = (s, n) => (s.length > n ? `${s.slice(0, n - 1)}…` : s);
const bullets = (a) => a.map((x) => `• ${x}`).join('\n');

// Embed'ы патча в порядке публикации; footer — только на последнем.
export function buildPatchEmbeds(version, sum, { date, banner, portraits = new Map() } = {}) {
  const embeds = [];
  const head = new EmbedBuilder().setColor(COLORS.head).setTitle(`🆕 Патч ${version}`).setURL(`${WIKI}Patch_${version}`);
  if (sum.designerNote) {
    const quote = sum.designerNote.split(/\r?\n/).map((l) => `> ${l}`).join('\n');
    head.setDescription(clip(`**📝 Слово разработчиков**\n${quote}`, 4096));
  }
  if (date) head.addFields({ name: '📅 Дата выхода', value: clip(date, 1024) });
  if (sum.highlights.length) head.addFields({ name: '⭐ Главное', value: clip(bullets(sum.highlights), 1024) });
  if (banner) head.setImage(banner);
  embeds.push(head);

  for (const h of sum.heroes.filter((x) => x.type === 'revamp')) {
    const e = new EmbedBuilder().setColor(COLORS.revamp).setTitle(clip(`🔄 ${h.name} — реворк`, 256))
      .setDescription(clip([h.summary, bullets(h.details)].filter(Boolean).join('\n\n') || '—', 4096));
    const pic = portraits.get(normName(h.name));
    if (pic) e.setThumbnail(pic);
    embeds.push(e);
  }

  const groups = [['buff', '🔺 Усиления'], ['nerf', '🔻 Ослабления'], ['adjust', '⚖️ Изменения']];
  for (const [type, title] of groups) {
    const fields = sum.heroes.filter((x) => x.type === type).map((h) => ({
      name: clip(h.name, 256),
      value: clip([h.summary, bullets(h.details)].filter(Boolean).join('\n') || '—', 1024),
    }));
    for (let i = 0; i < fields.length; i += 25) {
      embeds.push(new EmbedBuilder().setColor(COLORS[type]).setTitle(i ? `${title} (продолжение)` : title).addFields(fields.slice(i, i + 25)));
    }
  }

  const misc = [['🗺️ Поле боя', sum.battlefield], ['⚙️ Система', sum.system], ['🎮 Режимы', sum.modes]]
    .filter(([, a]) => a.length).map(([name, a]) => ({ name, value: clip(bullets(a), 1024) }));
  if (misc.length) embeds.push(new EmbedBuilder().setColor(COLORS.misc).addFields(misc));

  embeds.at(-1).setFooter({ text: FOOTER });
  return embeds;
}

const embedSize = (e) => {
  const j = e.toJSON();
  return (j.title?.length ?? 0) + (j.description?.length ?? 0) + (j.footer?.text.length ?? 0)
    + (j.fields ?? []).reduce((n, f) => n + f.name.length + f.value.length, 0);
};

// Раскладка по сообщениям: ≤10 embed и ≤6000 символов на сообщение.
export function chunkEmbeds(embeds) {
  const msgs = [];
  let cur = [];
  let size = 0;
  for (const e of embeds) {
    const n = embedSize(e);
    if (cur.length && (cur.length >= 10 || size + n > 6000)) { msgs.push(cur); cur = []; size = 0; }
    cur.push(e);
    size += n;
  }
  if (cur.length) msgs.push(cur);
  return msgs;
}

// Всё для публикации патча: выжимка, embed'ы и их раскладка по сообщениям.
export async function preparePatch(version) {
  const wikitext = await fetchPatchText(version);
  const summary = await summarizePatch(version, wikitext);
  const [banner, portraits] = await Promise.all([fetchBanner(wikitext), loadPortraits()]);
  const embeds = buildPatchEmbeds(version, summary, { date: findReleaseDate(wikitext), banner, portraits });
  return { summary, embeds, messages: chunkEmbeds(embeds) };
}

function patchChannels(client) {
  return publicationChannels(client, config.patchChannelIds, (c) =>
    (c.type === ChannelType.GuildText || c.type === ChannelType.GuildAnnouncement)
    && (config.patchChannelIds.length > 0 || c.name.toLowerCase().includes('патчи')));
}

let lastHeroes = null;

/** Публикует патч во все каналы «патчи»; возвращает число каналов, куда ушло. replaceChannelMessages — сначала удалить сообщения бота за 14 дней. */
/**
 * Публикует патч во все каналы «патчи».
 * editExisting — исправить уже опубликованный патч на месте (правка сообщений бота, без новых уведомлений):
 * последние N сообщений бота в канале заменяются новым содержимым, лишние удаляются, недостающие досылаются.
 */
export async function publishPatch(client, version, { replaceChannelMessages = false, editExisting = false } = {}) {
  const channels = patchChannels(client);
  if (!channels.length) throw new Error('не найден канал с «патчи» в названии');
  const { messages, summary } = await preparePatch(version);
  lastHeroes = summary.heroes.map(({ name, type }) => ({ name, type })); // для меты (meta.js)
  // Сразу на диск: ручная перепубликация тоже должна обновлять метки патча в мете.
  saveState({ ...loadState(), lastHeroes, lastHeroesVersion: version });
  let sent = 0;
  for (const ch of channels) {
    try {
      if (editExisting) {
        const own = [...(await ch.messages.fetch({ limit: 30 })).filter((m) => m.author.id === client.user.id).values()]
          .sort((a, b) => a.createdTimestamp - b.createdTimestamp)
          .slice(-messages.length);
        for (const [i, embeds] of messages.entries()) {
          if (own[i]) await own[i].edit({ embeds, allowedMentions: { parse: [] } });
          else await ch.send({ embeds, allowedMentions: { parse: [] } });
        }
        sent++;
        continue;
      }
      if (replaceChannelMessages) {
        const since = Date.now() - 14 * 24 * 60 * 60_000;
        const old = (await ch.messages.fetch({ limit: 100 })).filter((m) => m.author.id === client.user.id && m.createdTimestamp > since);
        for (const m of old.values()) await m.delete().catch((err) => console.error('[patches] delete:', err.message));
      }
      for (const embeds of messages) await ch.send({ embeds, allowedMentions: { parse: [] } });
      sent++;
    } catch (err) {
      console.error(`[patches] не отправлено в #${ch.name}:`, err);
    }
  }
  return sent;
}

// ---------- проверка ----------

let running = false;

/**
 * @param {import('discord.js').Client | null} client
 * @param {{ dryRun?: boolean }} [opts]
 */
export async function checkPatches(client, { dryRun = false } = {}) {
  if (running) return { skipped: true };
  running = true;
  try {
    const list = await fetchPatchList();
    const latest = list.at(-1) ?? null;
    const state = loadState();
    const { lastPublished } = state;
    const result = { latest, lastPublished, wouldPublish: [] };
    if (!latest) return result;

    const hub = await fetchHubLatest();
    if (hub && compareVersions(hub, latest) > 0) {
      console.log(`[patches] mlbbhub знает ${hub}, Liquipedia пока ${latest} — жду`);
      return result;
    }

    result.wouldPublish = lastPublished
      ? list.filter((v) => compareVersions(v, lastPublished) > 0)
      : [latest]; // первый запуск — только самый свежий
    if (!result.wouldPublish.length) return result;

    if (dryRun) {
      const { summary, embeds, messages } = await preparePatch(result.wouldPublish[0]);
      Object.assign(result, { summary, embeds, messages });
      return result;
    }

    for (const v of result.wouldPublish) {
      let sent = 0;
      try {
        sent = await publishPatch(client, v);
      } catch (err) {
        console.error('[patches]', err);
      }
      if (!sent) break; // не двигаем состояние, повторим в следующий раз
      state.lastPublished = v;
      if (lastHeroes) { state.lastHeroes = lastHeroes; state.lastHeroesVersion = v; }
      saveState(state);
      result.lastPublished = v;
      console.log(`[patches] опубликован патч ${v}`);
    }
    return result;
  } finally {
    running = false;
  }
}

export function registerPatches(client) {
  const run = () => checkPatches(client).catch((err) => console.error('[patches]', err));
  client.once(Events.ClientReady, () => {
    setTimeout(() => {
      run();
      setInterval(run, INTERVAL);
    }, FIRST_DELAY);
  });
}
