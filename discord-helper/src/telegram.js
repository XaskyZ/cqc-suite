/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
// Трансляция постов публичных Telegram-каналов (t.me/s/<канал>) в канал «новости-mlbb» через webhook.
// Раз в 3 минуты бот разбирает веб-превью канала и публикует новые посты (id > lastId из data/telegram.json).
import { callClaude } from './claude.js';
import fs from 'node:fs';
import path from 'node:path';
import { ChannelType, EmbedBuilder, Events } from 'discord.js';
import { ROOT } from './config.js';
import { publicationEnabled } from './publication-channels.js';

const FILE = path.join(ROOT, 'data', 'telegram.json');
const INTERVAL = 3 * 60_000;
const FIRST_DELAY = 45_000;
const MAX_PER_PASS = 10;
const PLACEHOLDER_WAIT = 20 * 60_000;
const HOOK_NAME = 'Telegram relay';
const MAX_AGE = 48 * 60 * 60_000; // старше двух суток — не публикуем

// ---------- даты и патчи ----------

// Даты релизов патчей — из кэша модуля меты (data/meta-patches.json).
function patchTimeline() {
  try {
    const d = JSON.parse(fs.readFileSync(path.join(ROOT, 'data', 'meta-patches.json'), 'utf8'));
    return d.list.map((v) => ({ v, t: d.patches[v] })).filter((x) => x.t).sort((a, b) => a.t - b.t);
  } catch {
    return [];
  }
}

const patchAt = (ts) => patchTimeline().filter((x) => x.t <= ts).at(-1) ?? null;
const postTime = (post) => (post.date && !Number.isNaN(Date.parse(post.date)) ? Date.parse(post.date) : null);
const msk = (ts) => new Date(ts).toLocaleString('ru-RU', { timeZone: 'Europe/Moscow', day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' });

/** «📅 02.10, 15:40 МСК · патч 2.2.16» (+ пометка, если пост вышел до текущего патча). */
function dateLine(post) {
  const ts = postTime(post);
  if (!ts) return null;
  const at = patchAt(ts);
  const current = patchAt(Date.now());
  let line = `📅 ${msk(ts)} МСК${at ? ` · патч ${at.v}` : ''}`;
  if (at && current && at.v !== current.v) line += `
⏳ до патча ${current.v} — может быть неактуально`;
  return line;
}
const COLOR = 0x229ed9;
const UA =
  'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36';

// filter — регэксп по тексту поста (если задан, остальные посты пропускаются); tag — пометка в title.
export const SOURCES = [
  { source: 'mlbbesports', title: 'Киберспорт | Mobile Legends: Bang Bang' },
  { source: 'warbarbie_mlbb', title: 'WD Team | MLBB eSports' },
  {
    source: 'cybersport_kz',
    title: 'PINGER',
    filter: /mobile\s*legends|mlbb|млбб|мобайл\s*легенд/i,
    tag: '🇰🇿 Турнир/КЗ',
  },
  {
    // Действующие чемпионы мира: берём только полезное для игроков, новости самой команды отсеивает Claude.
    source: 'TSpiritMLBB',
    title: 'Team Spirit MLBB',
    aiFilter: 'Пропускай ТОЛЬКО полезное любому игроку MLBB: советы, разборы, мнения о мете и героях, тир-листы, гайды, драфт-идеи, сборки. Отсеивай всё про саму команду Team Spirit: составы, трансферы, анонсы и результаты их матчей, расписание, поздравления, мерч, розыгрыши, реклама (BetBoom и т.п.), стримы.',
    tag: '🏆 Чемпионы мира',
  },
];

// ИИ-фильтр поста: true — публиковать. При ошибке модели — не публикуем (лучше пропустить, чем засорить канал).
async function aiAccepts(src, post) {
  try {
    const res = await callClaude({
      system: ['Ты фильтр новостей для Discord-сервера киберспортивной организации по Mobile Legends. Ответь строго JSON: {"publish": true|false}.'],
      messages: [{ role: 'user', content: `Правило: ${src.aiFilter}
Учитывай дату: ${dateLine(post) ?? 'дата неизвестна'}. Сегодня ${msk(Date.now())} МСК, текущий патч ${patchAt(Date.now())?.v ?? 'неизвестен'}. Мнения о мете, тир-листы и советы, вышедшие ДО текущего патча, — не публиковать.

Пост канала «${src.title}»:
${(post.text || '').slice(0, 3000)}` }],
    });
    const text = res.content.filter((b) => b.type === 'text').map((b) => b.text).join('');
    return /"publish"\s*:\s*true/.test(text);
  } catch (err) {
    console.error(`[telegram] ИИ-фильтр ${src.source}:`, err.message);
    return false;
  }
}

function loadState() {
  try {
    return JSON.parse(fs.readFileSync(FILE, 'utf8'));
  } catch {
    return {};
  }
}

function saveState(state) {
  fs.mkdirSync(path.dirname(FILE), { recursive: true });
  fs.writeFileSync(`${FILE}.tmp`, JSON.stringify(state, null, 1));
  fs.renameSync(`${FILE}.tmp`, FILE);
}

const ENTITIES = { amp: '&', lt: '<', gt: '>', quot: '"', apos: "'", nbsp: ' ' };
function decode(s) {
  return s.replace(/&(#x[0-9a-f]+|#\d+|[a-z]+);/gi, (m, e) => {
    if (e[0] === '#') {
      const code = e[1].toLowerCase() === 'x' ? parseInt(e.slice(2), 16) : parseInt(e.slice(1), 10);
      try {
        return String.fromCodePoint(code);
      } catch {
        return m;
      }
    }
    return ENTITIES[e.toLowerCase()] ?? m;
  });
}

// Маркеры разметки должны прилегать к тексту: пробелы выносим наружу.
function wrap(t, m) {
  const core = t.trim();
  if (!core) return t;
  const lead = t.match(/^\s*/)[0];
  const tail = t.match(/\s*$/)[0];
  return `${lead}${m}${core}${m}${tail}`;
}

// HTML текста поста → Discord-markdown.
export function htmlToMarkdown(html) {
  let s = html
    // кастомные эмодзи: берём вложенный юникод-символ из <b>
    .replace(/<tg-emoji[^>]*>([\s\S]*?)<\/tg-emoji>/gi, (_, inner) => inner.replace(/<[^>]+>/g, ''))
    .replace(/<br\s*\/?>/gi, '\n')
    .replace(/<a\s[^>]*href="([^"]*)"[^>]*>([\s\S]*?)<\/a>/gi, (_, href, text) => {
      const url = decode(href);
      const t = text.replace(/<[^>]+>/g, '').trim();
      if (!t || t === url || /^https?:\/\//i.test(t) && t.replace(/…$/, '') === url.slice(0, t.length - 1)) return url;
      if (t.startsWith('#') || t.startsWith('@')) return t;
      return `[${t}](${url})`;
    })
    .replace(/<(b|strong)>([\s\S]*?)<\/\1>/gi, (_, __, t) => wrap(t, '**'))
    .replace(/<(i|em)>([\s\S]*?)<\/\1>/gi, (_, __, t) => wrap(t, '*'))
    .replace(/<(code|pre)>([\s\S]*?)<\/\1>/gi, (_, __, t) => `\`${t.replace(/<[^>]+>/g, '')}\``)
    .replace(/<\/?(blockquote)[^>]*>/gi, '\n')
    .replace(/<[^>]+>/g, '');
  s = decode(s);
  // вложенные ****, пустые маркеры
  s = s.replace(/\*{4,}/g, '').replace(/\n{3,}/g, '\n\n');
  return s.trim();
}

const bgUrl = (tag) => {
  const m = tag.match(/background-image:\s*url\((['"]?)(.*?)\1\)/i);
  return m ? decode(m[2]) : null;
};

// Разбор страницы t.me/s/<канал>: { title, avatar, posts: [...] }.
export function parsePage(html, source) {
  const meta = (prop) => {
    const m = html.match(new RegExp(`<meta property="${prop}" content="([^"]*)"`, 'i'));
    return m ? decode(m[1]) : null;
  };
  const posts = [];
  const chunks = html.split('tgme_widget_message_wrap').slice(1);
  for (const chunk of chunks) {
    const idm = chunk.match(/data-post="([^"\/]+)\/(\d+)"/);
    if (!idm || idm[1].toLowerCase() !== source.toLowerCase()) continue;
    const id = Number(idm[2]);
    const date = chunk.match(/<time[^>]*datetime="([^"]+)"/)?.[1] ?? null;

    const strip = (h) => decode(h.replace(/<br\s*\/?>/gi, '\n').replace(/<[^>]+>/g, '')).trim();
    const cls = (c) => new RegExp(`<[a-z]+[^>]*class="[^"]*${c}[^"]*"[^>]*>([\\s\\S]*?)</(?:div|a|span)>`, 'i');

    // текст/подпись: основной блок message_text (не превью ответа), в любой обёртке
    let text = '';
    for (const m of chunk.matchAll(/<div[^>]*class="[^"]*tgme_widget_message_text[^"]*"[^>]*>([\s\S]*?)<\/div>/g)) {
      if (/reply/.test(m[0].slice(0, m[0].indexOf('>')))) continue;
      text = htmlToMarkdown(m[1]);
      break;
    }

    const photos = [];
    const addPhoto = (u) => u && !photos.includes(u) && photos.push(u);
    for (const m of chunk.matchAll(/<a[^>]*class="tgme_widget_message_photo_wrap[^>]*>/g)) addPhoto(bgUrl(m[0]));
    let video = false;
    for (const m of chunk.matchAll(/<[a-z]+[^>]*class="tgme_widget_message_(?:video|roundvideo)_thumb[^>]*>/g)) {
      video = true;
      addPhoto(bgUrl(m[0]));
    }
    if (!video && /tgme_widget_message_video_player|tgme_widget_message_roundvideo|<video\b/.test(chunk)) video = true;

    // превью ссылки
    let link = null;
    const lp = chunk.match(/<a[^>]*class="tgme_widget_message_link_preview[^>]*>([\s\S]*?)<\/a>/);
    if (lp) {
      const g = (c) => {
        const m = lp[1].match(cls(c));
        return m ? strip(m[1]) : '';
      };
      link = { site: g('link_preview_site_name'), title: g('link_preview_title'), description: g('link_preview_description') };
      const im = lp[1].match(/<[a-z]+[^>]*class="[^"]*link_preview_(?:image|right_image)[^>]*>/);
      if (im) addPhoto(bgUrl(im[0]));
      if (!link.title && !link.description && !link.site) link = null;
    }

    // опрос
    let poll = null;
    const pq = chunk.match(cls('tgme_widget_message_poll_question'));
    if (pq) {
      const options = [...chunk.matchAll(/<div[^>]*class="[^"]*tgme_widget_message_poll_option_text[^"]*"[^>]*>([\s\S]*?)<\/div>/g)].map((m) => strip(m[1]));
      poll = { question: strip(pq[1]), options };
    }

    // стикер / документ / голосовое — короткая пометка
    let note = null;
    if (/tgme_widget_message_sticker/.test(chunk)) note = '🖼 стикер';
    else if (/tgme_widget_message_voice/.test(chunk)) note = '🎙 голосовое сообщение';
    else if (/tgme_widget_message_document_wrap|tgme_widget_message_document\b/.test(chunk)) {
      const dt = chunk.match(cls('tgme_widget_message_document_title'));
      note = `📎 файл${dt && strip(dt[1]) ? `: ${strip(dt[1])}` : ''}`;
    }

    // заглушка «Please open Telegram to view this post»: контент недоступен в веб-превью
    const placeholder = /message_media_not_supported_label/.test(chunk) && !text && !photos.length && !video && !link && !poll && !note;

    const fm = chunk.match(/tgme_widget_message_forwarded_from_name[^>]*>([\s\S]*?)<\/(?:a|span)>/);
    const forwardedFrom = fm ? decode(fm[1].replace(/<[^>]+>/g, '')).trim() : null;

    posts.push({ id, date, text, photos, video, link, poll, note, placeholder, forwardedFrom });
  }
  posts.sort((a, b) => a.id - b.id);
  return { title: meta('og:title'), avatar: meta('og:image'), posts };
}

async function fetchSource(src) {
  const res = await fetch(`https://t.me/s/${src.source}`, {
    headers: { 'User-Agent': UA, 'Accept-Language': 'ru,en;q=0.8' },
    signal: AbortSignal.timeout(20_000),
  });
  if (!res.ok) throw new Error(`t.me/s/${src.source}: HTTP ${res.status}`);
  const page = parsePage(await res.text(), src.source);
  page.maxId = page.posts.at(-1)?.id ?? 0;
  if (src.filter) page.posts = page.posts.filter((p) => src.filter.test(p.text));
  return page;
}

const clip = (s, n) => (s.length > n ? `${s.slice(0, n - 1)}…` : s);

// Embed'ы одного поста: первый с текстом и фото, ещё до 3 с тем же url (галерея).
// Есть ли у поста что публиковать (текст или медиа).
export const hasContent = (p) => !!(p.text || p.photos.length || p.video || p.link || p.poll || p.note);

export function buildEmbeds(src, post) {
  const url = `https://t.me/${src.source}/${post.id}`;
  let desc = post.text;
  if (post.forwardedFrom) desc = `*Переслано из ${post.forwardedFrom}*\n\n${desc}`.trim();
  if (post.link) {
    const l = post.link;
    const lines = [l.site && `**${l.site}**`, l.title && `**${l.title}**`, l.description].filter(Boolean);
    desc = `${desc}\n\n> ${lines.join('\n> ')}`.trim();
  }
  if (post.poll) {
    const opts = post.poll.options.map((o) => `▫️ ${o}`).join('\n');
    desc = `${desc}\n\n📊 **${post.poll.question}**${opts ? `\n${opts}` : ''}`.trim();
  }
  if (post.note) desc = `${desc}\n\n${post.note}`.trim();
  if (post.video) desc =`${desc}\n\n🎬 видео — смотреть в Telegram`.trim();
  const footer = `[Открыть пост в Telegram](${url})`;
  desc = `${clip(desc, 4000 - footer.length - 2)}\n\n${footer}`.trim();

  const first = new EmbedBuilder().setColor(COLOR).setURL(url).setDescription(desc);
  if (src.tag) first.setTitle(src.tag);
  if (post.date && !Number.isNaN(Date.parse(post.date))) first.setTimestamp(new Date(post.date));
  const when = dateLine(post);
  if (when) first.setFooter({ text: when });
  const photos = post.photos.slice(0, 4);
  if (photos[0]) first.setImage(photos[0]);
  const embeds = [first];
  for (const p of photos.slice(1)) embeds.push(new EmbedBuilder().setURL(url).setImage(p));
  // для галереи у всех embed должен быть title? Discord объединяет по url; заголовок только у первого.
  return embeds;
}

// Канал «новости-mlbb» в каждом guild.
async function findChannels(client) {
  const out = [];
  for (const guild of client.guilds.cache.values()) {
    const channels = await guild.channels.fetch().catch(() => null);
    const ch = channels?.find((c) => publicationEnabled(c) && c.type === ChannelType.GuildText && c.name.includes('новости-mlbb'));
    if (ch) out.push(ch);
  }
  return out;
}

const hooks = new Map(); // channelId → webhook
async function getWebhook(client, channel) {
  const cached = hooks.get(channel.id);
  if (cached) return cached;
  const list = await channel.fetchWebhooks();
  let hook = list.find((h) => h.name === HOOK_NAME && h.owner?.id === client.user.id && h.token);
  hook ??= await channel.createWebhook({ name: HOOK_NAME });
  hooks.set(channel.id, hook);
  return hook;
}

async function publish(client, channels, src, page, post) {
  const embeds = buildEmbeds(src, post).map((e) => e.toJSON());
  for (const channel of channels) {
    try {
      const hook = await getWebhook(client, channel);
      await hook.send({
        username: clip(page.title || src.title, 80),
        avatarURL: page.avatar || undefined,
        embeds,
        allowedMentions: { parse: [] },
      });
    } catch (err) {
      hooks.delete(channel.id);
      throw err;
    }
  }
}

let running = false;

export async function pollTelegram(client, { dryRun = false } = {}) {
  const result = {};
  if (running && !dryRun) return result;
  running = true;
  try {
    const state = loadState();
    const channels = dryRun ? [] : await findChannels(client);
    for (const src of SOURCES) {
      try {
        const page = await fetchSource(src);
        result[src.source] = page;
        if (dryRun) continue;
        if (!channels.length) continue;
        const last = state[src.source];
        if (last == null) {
          // первый запуск: историю не льём, публикуем только 1 последний подходящий пост
          const newest = page.posts.at(-1);
          // lastId — по последнему посту страницы (без фильтра он мог бы быть отфильтрован)
          const fresh = newest && (!postTime(newest) || Date.now() - postTime(newest) <= MAX_AGE);
          if (fresh && hasContent(newest) && (!src.aiFilter || await aiAccepts(src, newest))) await publish(client, channels, src, page, newest);
          state[src.source] = page.maxId || newest?.id || 0;
          saveState(state);
          continue;
        }
        const fresh = page.posts.filter((p) => p.id > last).slice(0, MAX_PER_PASS);
        for (const post of fresh) {
          // заглушка «open Telegram»: у свежего поста веб-превью ещё может не отдать контент — ждём следующий проход
          if (post.placeholder && post.date && Date.now() - Date.parse(post.date) < PLACEHOLDER_WAIT) break;
          const tooOld = postTime(post) && Date.now() - postTime(post) > MAX_AGE;
          if (!tooOld && hasContent(post) && (!src.aiFilter || await aiAccepts(src, post))) await publish(client, channels, src, page, post);
          state[src.source] = post.id;
          saveState(state);
        }
      } catch (err) {
        // сетевые сбои t.me (таймауты) — одной строкой, без простыни стека; остальное — целиком
        const net = err?.cause?.code ?? err?.code;
        if (/fetch failed/i.test(err?.message) || /ETIMEDOUT|ECONNRESET|ENOTFOUND|EAI_AGAIN/.test(net ?? '')) console.warn(`[telegram] ${src.source}: сеть недоступна (${net ?? err.message}), попробую позже`);
        else console.error(`[telegram] ${src.source}:`, err);
      }
    }
    return result;
  } finally {
    running = false;
  }
}

export function registerTelegram(client) {
  client.once(Events.ClientReady, () => {
    setTimeout(() => {
      pollTelegram(client).catch((e) => console.error('[telegram]', e));
      setInterval(() => pollTelegram(client).catch((e) => console.error('[telegram]', e)), INTERVAL).unref?.();
    }, FIRST_DELAY).unref?.();
  });
}

export const _internal = { hasContent, parsePage, htmlToMarkdown, buildEmbeds, fetchSource, SOURCES };
