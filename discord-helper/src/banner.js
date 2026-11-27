/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
// Живой анимированный баннер сервера CQC. Бот перерисовывает GIF с актуальными данными и заливает его
// раз в BANNER_EVERY_MS (чаще менять настройки сервера Discord не даёт). Режимы:
//   «Дедлайн»       — до закрытия доступа неверифицированным: прогресс верификации + обратный отсчёт;
//   «Живой сервер»  — после дедлайна: онлайн / войс / участники + топ-3 по звёздам.
// Безопасная зона по высоте ~165–455 из 540: на ПК верх закрыт шапкой (название + кнопка приглашения),
// на телефоне баннер обрезается сверху и снизу.
import path from 'node:path';
import { createCanvas, loadImage } from '@napi-rs/canvas';
import { cleanName, FB, FR } from './cardfonts.js';
import gifenc from 'gifenc';
import { Events } from 'discord.js';
import { ROOT } from './config.js';
import { loadProfiles } from './verify.js';
import { rankRoleName } from './ranks.js';

const { GIFEncoder, quantize, applyPalette } = gifenc;

export const BANNER_GUILD = '1555337196691652669';
export const DEADLINE = Date.parse('2026-11-25T20:00:00+05:00'); // как в scripts/strip-unverified.mjs
const BANNER_EVERY_MS = 20 * 60_000;
const MYTHIC = 136;

const ASSETS = path.join(ROOT, 'assets');

const W = 960, H = 540, FRAMES = 30, FPS = 15; // 2 с цикл, ~4.5 МБ
const INK = '#EEF2F6', MUTED = '#A3AFBD', GOLD = '#E8B341', LIME = '#A6EC3A', LINE = 'rgba(255,255,255,0.10)';
const RANK_ICON = {
  'Мифический': 'mythic', 'Мифическая Честь': 'honor', 'Мифическая Слава': 'glory', 'Мифический Бессмертный': 'immortal',
  'Мифический Божественный': 'divine', 'Мифический Небожитель': 'celestial', 'Мифический Вечный': 'eternal',
  'Мифический Запредельный': 'transcendent', 'Мифический Абсолютный': 'absolute', 'Легенда': 'legend', 'Эпик': 'epic',
};

const imgs = new Map();
const img = (rel) => { if (!imgs.has(rel)) imgs.set(rel, loadImage(path.join(ASSETS, rel))); return imgs.get(rel); };

/** «6 д 14 ч» / «14 ч 05 мин» / «12 мин». */
export function leftText(ms) {
  const m = Math.max(0, Math.floor(ms / 60_000));
  const d = Math.floor(m / 1440), h = Math.floor((m % 1440) / 60), mm = m % 60;
  if (d) return `${d} д ${h} ч`;
  if (h) return `${h} ч ${String(mm).padStart(2, '0')} мин`;
  return `${mm} мин`;
}

/** Данные баннера из гильдии (участники должны быть в кэше). */
export async function bannerState(guild, now = Date.now()) {
  const profiles = loadProfiles();
  const humans = guild.members.cache.filter((m) => !m.user.bot);
  const verified = humans.filter((m) => profiles[m.id]).size;
  const fresh = await guild.client.guilds.fetch({ guild: guild.id, withCounts: true, force: true }).catch(() => null);
  const inVoice = guild.voiceStates.cache.filter((v) => v.channelId && !v.member?.user.bot).size;
  const top = humans
    .map((m) => ({ nick: profiles[m.id]?.nick ?? null, level: profiles[m.id]?.info?.rank_level ?? profiles[m.id]?.rank ?? 0 }))
    .filter((p) => p.nick && p.level >= MYTHIC)
    .sort((a, b) => b.level - a.level)
    .slice(0, 3)
    .map((p) => ({ nick: p.nick, stars: p.level - MYTHIC, rank: rankRoleName(p.level) }));
  return {
    mode: now < DEADLINE ? 'deadline' : 'live',
    members: humans.size,
    verified,
    online: fresh?.approximatePresenceCount ?? null,
    inVoice,
    top,
    left: DEADLINE - now,
  };
}

// Логотип CQC кодом (та же сетка, что у анимированной аватарки: верх — три отдельных кубика).
const LOGO_GREEN = [[4, 1], [3, 0], [2, 0], [2, 1], [0, 1, 2], [0, 2], [0, 3, 2], [2, 3], [2, 4], [3, 4], [4, 3]];
const LOGO_GREY = [[3, 1], [1, 0], [1, 2], [1, 4], [3, 3]];
export function drawLogo(c, cx, cy, size, glow) {
  const P = size / 5, S = P * 0.8, M = P * 0.17, R = P * 0.14;
  const box = ([col, row, w = 1]) => ({ x: cx - size / 2 + col * P, y: cy - size / 2 + row * P, w: (w - 1) * P + S, h: S });
  const rr = (b, m, r) => { c.beginPath(); c.roundRect(b.x - m, b.y - m, b.w + 2 * m, b.h + 2 * m, r); };
  c.save(); c.shadowColor = 'rgba(166,236,58,0.75)'; c.shadowBlur = glow;
  c.fillStyle = '#060706';
  for (const cell of [...LOGO_GREEN, ...LOGO_GREY]) { rr(box(cell), M, R + M * 0.6); c.fill(); }
  c.restore();
  for (const cell of LOGO_GREY) { rr(box(cell), 0, R); c.fillStyle = '#2B2D2A'; c.fill(); }
  for (const cell of LOGO_GREEN) {
    const b = box(cell);
    const g = c.createLinearGradient(0, b.y, 0, b.y + b.h); g.addColorStop(0, '#B4F03E'); g.addColorStop(1, '#8EDA26');
    rr(b, 0, R); c.fillStyle = g; c.fill();
  }
}

// Упорядоченный дизеринг 4×4 перед палитрой: убирает «кольца» на градиентах (GIF = 256 цветов).
const BAYER4 = [0, 8, 2, 10, 12, 4, 14, 6, 3, 11, 1, 9, 15, 7, 13, 5];
function dither(rgba) {
  for (let y = 0, i = 0; y < H; y++) {
    for (let x = 0; x < W; x++, i += 4) {
      const d = (BAYER4[((y & 3) << 2) | (x & 3)] - 7.5) * 1.1;
      rgba[i] = Math.max(0, Math.min(255, rgba[i] + d));
      rgba[i + 1] = Math.max(0, Math.min(255, rgba[i + 1] + d));
      rgba[i + 2] = Math.max(0, Math.min(255, rgba[i + 2] + d));
    }
  }
  return rgba;
}

// детерминированные «искры» фона: колеблются и мерцают по фазе — цикл бесшовный
const SPARKS = Array.from({ length: 46 }, (_, i) => {
  const r = (n) => { const x = Math.sin(i * 127.1 + n * 311.7) * 43758.5453; return x - Math.floor(x); };
  return { x: r(1) * W, y: r(2) * H, a: 4 + r(3) * 14, ph: r(4), s: 1.5 + r(5) * 2.5, lime: r(6) > 0.45 };
});

async function drawFrame(c, s, t) {
  const TAU = Math.PI * 2;
  // фон
  const bg = c.createLinearGradient(0, 0, W, H); bg.addColorStop(0, '#141B26'); bg.addColorStop(0.55, '#0C1016'); bg.addColorStop(1, '#090B0F');
  c.fillStyle = bg; c.fillRect(0, 0, W, H);
  const pulse = 0.5 + 0.5 * Math.sin(TAU * t);
  const glow = c.createRadialGradient(250, 210, 10, 250, 210, 330);
  glow.addColorStop(0, `rgba(166,236,58,${0.16 + 0.10 * pulse})`); glow.addColorStop(1, 'rgba(166,236,58,0)');
  c.fillStyle = glow; c.fillRect(0, 0, W, H);
  const gold = c.createRadialGradient(W, 0, 10, W, 0, 520);
  gold.addColorStop(0, 'rgba(232,179,65,0.16)'); gold.addColorStop(1, 'rgba(232,179,65,0)');
  c.fillStyle = gold; c.fillRect(0, 0, W, H);
  // сетка-пиксели
  c.strokeStyle = 'rgba(255,255,255,0.025)'; c.lineWidth = 1;
  for (let x = 0; x < W; x += 40) { c.beginPath(); c.moveTo(x + 0.5, 0); c.lineTo(x + 0.5, H); c.stroke(); }
  for (let y = 0; y < H; y += 40) { c.beginPath(); c.moveTo(0, y + 0.5); c.lineTo(W, y + 0.5); c.stroke(); }
  // искры
  for (const p of SPARKS) {
    const k = Math.sin(TAU * (t + p.ph));
    const a = 0.25 + 0.55 * (0.5 + 0.5 * k);
    c.fillStyle = p.lime ? `rgba(166,236,58,${a})` : `rgba(232,179,65,${a})`;
    c.fillRect(p.x + p.a * Math.cos(TAU * (t + p.ph)), p.y + p.a * k, p.s, p.s);
  }
  // логотип с «дыханием»
  // Безопасная зона y≈165–455: на ПК верх закрывает шапка (название + кнопка приглашения),
  // на телефоне баннер режется по центру по высоте (теряются верх и низ).
  drawLogo(c, 250, 310, 250 * (1 + 0.025 * Math.sin(TAU * t)), 22 + 16 * pulse);

  const T = (txt, x, y, size, color, font = FB, align = 'left') => { c.font = `${size}px ${font}`; c.fillStyle = color; c.textAlign = align; c.fillText(txt, x, y); };
  const X = 470;
  if (s.mode === 'deadline') {
    T('ВЕРИФИКАЦИЯ', X, 218, 46, INK);
    // прогресс
    const pct = s.members ? s.verified / s.members : 0;
    const bx = X, by = 240, bw = 440, bh = 30;
    const rr = (x, y, w, h, r) => { c.beginPath(); c.roundRect(x, y, w, h, r); };
    rr(bx, by, bw, bh, 17); c.fillStyle = 'rgba(255,255,255,0.08)'; c.fill();
    const fw = Math.max(bh, bw * pct);
    const fill = c.createLinearGradient(bx, 0, bx + fw, 0); fill.addColorStop(0, '#7FCB1F'); fill.addColorStop(1, LIME);
    rr(bx, by, fw, bh, 17); c.fillStyle = fill; c.fill();
    c.save(); rr(bx, by, fw, bh, 17); c.clip();
    const sx = bx - 120 + (fw + 240) * t;
    const sh = c.createLinearGradient(sx - 60, 0, sx + 60, 0); sh.addColorStop(0, 'rgba(255,255,255,0)'); sh.addColorStop(0.5, 'rgba(255,255,255,0.55)'); sh.addColorStop(1, 'rgba(255,255,255,0)');
    c.fillStyle = sh; c.fillRect(bx, by, fw, bh); c.restore();
    T(`${s.verified} / ${s.members}`, X, 336, 54, LIME);
    T(`${Math.round(pct * 100)}% уже прошли`, X + 12 + c.measureText(`${s.verified} / ${s.members}`).width, 336, 24, MUTED, FR);
    T('до закрытия доступа', X, 376, 24, MUTED, FR);
    T(leftText(s.left), X, 428, 50, GOLD);
  } else {
    // название сервера и так в шапке Discord — сразу цифры
    const stat = (label, value, x) => { T(value, x, 214, 44, LIME); T(label, x, 242, 20, MUTED, FR); };
    stat('в сети', s.online != null ? String(s.online) : '—', X);
    stat('в войсе', String(s.inVoice), X + 150);
    stat('участников', String(s.members), X + 290);
    c.fillStyle = LINE; c.fillRect(X, 260, 440, 2);
    T('ТОП СЕРВЕРА', X, 292, 20, GOLD);
    let y = 330;
    for (const [i, p] of s.top.entries()) {
      const icon = RANK_ICON[p.rank] ? await img(`ranks/${RANK_ICON[p.rank]}.png`) : null;
      if (icon) c.drawImage(icon, X, y - 28, 36, 36);
      const clean = cleanName(p.nick);
      const nick = [...clean].length > 16 ? `${[...clean].slice(0, 15).join('')}…` : clean;
      T(`${i + 1}. ${nick}`, X + 46, y, 28, INK);
      T(`${p.stars}★`, X + 440, y, 28, GOLD, FB, 'right');
      y += 40;
    }
  }
  // диагональный блик по всему баннеру — раз за цикл, на краях цикла за кадром
  const d = -400 + (W + 800) * t;
  c.save(); c.globalCompositeOperation = 'lighter';
  const band = c.createLinearGradient(d - 120, 0, d + 120, H * 0.4);
  band.addColorStop(0, 'rgba(255,255,255,0)'); band.addColorStop(0.5, 'rgba(255,255,255,0.05)'); band.addColorStop(1, 'rgba(255,255,255,0)');
  c.fillStyle = band; c.fillRect(0, 0, W, H); c.restore();
}

/** Состояние → анимированный GIF (Buffer). */
export async function renderBanner(s) {
  const cv = createCanvas(W, H);
  const c = cv.getContext('2d');
  const frames = [];
  // Рендер тяжёлый (секунды) — отдаём цикл событий между кадрами, иначе кнопки/окна пользователей
  // за это время протухают (Discord даёт 3 с на ответ, ошибка 10062 Unknown interaction).
  const breathe = () => new Promise((r) => setImmediate(r));
  for (let f = 0; f < FRAMES; f++) {
    await drawFrame(c, s, f / FRAMES);
    frames.push(dither(new Uint8Array(c.getImageData(0, 0, W, H).data)));
    await breathe();
  }
  // общая палитра из нескольких кадров — без мерцания цветов между кадрами
  const sample = new Uint8Array(W * H * 4 * 4);
  [0, 7, 15, 22].forEach((f, i) => sample.set(frames[f], i * W * H * 4));
  const palette = quantize(sample, 256, { format: 'rgb565' });
  const gif = GIFEncoder();
  for (const rgba of frames) {
    gif.writeFrame(applyPalette(rgba, palette, 'rgb565'), W, H, { palette, delay: Math.round(1000 / FPS) });
    await breathe();
  }
  gif.finish();
  return Buffer.from(gif.bytes());
}

let busy = false;
let lastKey = null;

/** Перерисовать и залить баннер, если данные на нём поменялись. */
export async function updateBanner(client, { force = false } = {}) {
  if (busy) return null;
  busy = true;
  try {
    const guild = client.guilds.cache.get(BANNER_GUILD);
    if (!guild || !guild.features.includes('ANIMATED_BANNER')) return null;
    if (guild.members.cache.size < guild.memberCount * 0.9) await guild.members.fetch();
    const s = await bannerState(guild);
    const key = JSON.stringify({ ...s, left: s.mode === 'deadline' ? leftText(s.left) : null });
    if (!force && key === lastKey) return 'unchanged';
    const gif = await renderBanner(s);
    await guild.setBanner(gif, 'Живой баннер CQC');
    lastKey = key;
    return `${s.mode} ${(gif.length / 1048576).toFixed(2)} MB`;
  } finally {
    busy = false;
  }
}

export function registerBanner(client) {
  client.once(Events.ClientReady, () => {
    const run = () => updateBanner(client)
      .then((r) => { if (r && r !== 'unchanged') console.log('[banner] обновлён:', r); })
      .catch((err) => console.error('[banner]', err.code ?? '', err.message));
    setTimeout(run, 60_000);
    setInterval(run, BANNER_EVERY_MS);
  });
}
