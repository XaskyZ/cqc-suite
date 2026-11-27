/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
// Картинки системы активности: карточка участника, топ, итоги недели, графики штаба.
// Стиль — как у карточки профиля: тёмный фон, лайм CQC для данных, золото для наград.
import path from 'node:path';
import { createCanvas, loadImage } from '@napi-rs/canvas';
import { ROOT } from './config.js';
import { FB, FR, cleanName } from './cardfonts.js';
import { ACHIEVEMENTS, dayKey, favoriteChannel, nextTitle, peakHour, shiftDay, titleFor, topBuddies, userDays, weekStart } from './activity.js';
import { CATEGORIES, PERIODS, fmt, hoursText, progress } from './levels.js';
import { rankName } from './mlaccount.js';

const C = {
  bg0: '#10141B', bg1: '#0A0D12', panel: 'rgba(255,255,255,0.04)', line: 'rgba(255,255,255,0.08)',
  ink: '#EDEFF2', ink2: '#B7BFCA', muted: '#7D8794', lime: '#A6EC3A', gold: '#E8B341', fire: '#FF8A2A',
};
// Последовательная шкала одного оттенка (лайм) для хитмапа: пусто → максимум.
const HEAT = ['rgba(255,255,255,0.06)', '#2F4A1A', '#4E7A22', '#76B12B', '#A6EC3A'];

async function remoteImage(url) {
  if (!url) return null;
  try {
    const res = await fetch(url, { signal: AbortSignal.timeout(6000) });
    return res.ok ? await loadImage(Buffer.from(await res.arrayBuffer())) : null;
  } catch {
    return null;
  }
}

const logoCache = { img: undefined };
async function logo() {
  if (logoCache.img === undefined) logoCache.img = await loadImage(path.join(ROOT, 'assets', 'branding', 'invite-splash.png')).catch(() => null);
  return logoCache.img;
}

function background(c, W, H) {
  const bg = c.createLinearGradient(0, 0, W, H);
  bg.addColorStop(0, C.bg0); bg.addColorStop(1, C.bg1);
  c.fillStyle = bg; c.fillRect(0, 0, W, H);
  const glow = c.createRadialGradient(W * 0.85, 0, 10, W * 0.85, 0, W * 0.6);
  glow.addColorStop(0, 'rgba(166,236,58,0.10)'); glow.addColorStop(1, 'rgba(166,236,58,0)');
  c.fillStyle = glow; c.fillRect(0, 0, W, H);
}

const text = (c, s, x, y, size, color, { font = FR, align = 'left', max } = {}) => {
  c.font = `${size}px ${font}`; c.fillStyle = color; c.textAlign = align;
  let out = String(s);
  if (max) while (out.length > 1 && c.measureText(out).width > max) out = `${out.slice(0, -2)}…`;
  c.fillText(out, x, y);
  return c.measureText(out).width;
};

const rrect = (c, x, y, w, h, r) => { c.beginPath(); c.roundRect(x, y, w, h, r); };

function avatarCircle(c, img, x, y, d, ring) {
  c.save();
  c.beginPath(); c.arc(x + d / 2, y + d / 2, d / 2, 0, Math.PI * 2); c.closePath(); c.clip();
  if (img) c.drawImage(img, x, y, d, d); else { c.fillStyle = '#2A313B'; c.fillRect(x, y, d, d); }
  c.restore();
  if (ring) { c.beginPath(); c.arc(x + d / 2, y + d / 2, d / 2 + 2, 0, Math.PI * 2); c.strokeStyle = ring; c.lineWidth = 3; c.stroke(); }
}

function progressBar(c, x, y, w, h, frac, color = C.lime) {
  rrect(c, x, y, w, h, h / 2); c.fillStyle = 'rgba(255,255,255,0.08)'; c.fill();
  const fw = Math.max(h, w * Math.max(0, Math.min(1, frac)));
  rrect(c, x, y, fw, h, h / 2);
  const g = c.createLinearGradient(x, 0, x + fw, 0); g.addColorStop(0, '#6FB21F'); g.addColorStop(1, color);
  c.fillStyle = g; c.fill();
}

/** «💬┃общий-чат» → «общий-чат»: эмодзи и разделители в названии не рисуются шрифтом. */
export const channelLabel = (name) => cleanName(String(name).split(/[┃・|]/).pop()).replace(/^[^\p{L}\p{N}]+/u, '') || name;

const hex = (n) => `#${n.toString(16).padStart(6, '0')}`;

/** Уровень значения в шкале хитмапа 0..4 (по квартилям ненулевых значений). */
export function heatLevel(v, max) {
  if (!v) return 0;
  return Math.min(4, 1 + Math.floor((v / Math.max(1, max)) * 3.999));
}

// ---------- карточка участника ----------

export async function renderActivityCard(guild, member, d) {
  const W = 960, H = 640;
  const cv = createCanvas(W, H);
  const c = cv.getContext('2d');
  background(c, W, H);
  const { u } = d;
  const { level, into, need } = progress(u.xp);
  const title = titleFor(level);
  const next = nextTitle(level);

  // шапка
  avatarCircle(c, await remoteImage(member.displayAvatarURL({ extension: 'png', size: 256 })), 40, 36, 112, hex(title.color));
  text(c, cleanName(member.displayName), 176, 82, 36, C.ink, { font: FB, max: 470 });
  c.font = `18px ${FB}`;
  const tw = c.measureText(title.name).width + 28;
  rrect(c, 176, 98, tw, 32, 16); c.fillStyle = `${hex(title.color)}33`; c.fill();
  c.strokeStyle = hex(title.color); c.lineWidth = 1.5; c.stroke();
  text(c, title.name, 190, 120, 18, C.ink, { font: FB });
  if (d.gameRank) text(c, `MLBB: ${rankName(d.gameRank) ?? ''}`, 176 + tw + 14, 120, 16, C.ink2, { max: 300 });

  // уровень и место
  text(c, 'УРОВЕНЬ', W - 40, 58, 15, C.muted, { font: FB, align: 'right' });
  text(c, String(level), W - 40, 118, 60, C.lime, { font: FB, align: 'right' });
  text(c, d.place ? `#${d.place} из ${d.total} на сервере` : 'ещё нет в топе', W - 40, 146, 16, C.ink2, { align: 'right' });

  // прогресс
  progressBar(c, 40, 176, W - 80, 16, into / need);
  text(c, `${fmt(into)} / ${fmt(need)} XP до ${level + 1} уровня`, 40, 216, 16, C.ink2);
  text(c, next ? `до титула «${next[1]}» — ${next[0] - level} ур.` : 'высший титул', W - 40, 216, 16, C.muted, { align: 'right' });

  // плитки
  const tiles = [
    ['НЕДЕЛЯ', d.weekXp ? `${fmt(d.weekXp)} XP` : '—', d.weekPlace ? `#${d.weekPlace} за неделю` : 'пока без места'],
    ['СТРИК', d.streak ? `🔥 ${d.streak} дн.` : '0 дн.', `лучший: ${u.streak?.best ?? 0} дн.`],
    ['В ВОЙСЕ', hoursText(u.voiceMinutes), `с пати 5+: ${hoursText(u.fullMin ?? 0)}`],
    ['СООБЩЕНИЙ', fmt(u.msgCount), (() => { const h = peakHour(u); return h == null ? 'пик-час: —' : `пик-час: ${String(h).padStart(2, '0')}:00`; })()],
  ];
  const tw4 = (W - 80 - 3 * 14) / 4;
  tiles.forEach(([label, value, sub], i) => {
    const x = 40 + i * (tw4 + 14), y = 240;
    rrect(c, x, y, tw4, 96, 14); c.fillStyle = C.panel; c.fill(); c.strokeStyle = C.line; c.lineWidth = 1; c.stroke();
    text(c, label, x + 16, y + 26, 13, C.muted, { font: FB });
    text(c, value.replace('🔥 ', ''), x + 16, y + 60, 26, i === 1 && d.streak ? C.fire : C.ink, { font: FB, max: tw4 - 32 });
    text(c, sub, x + 16, y + 84, 13, C.ink2, { max: tw4 - 32 });
  });

  // хитмап 12 недель
  const days = userDays(guild.id, member.id);
  const end = weekStart(d.today);
  const start = shiftDay(end, -77);
  const vals = Array.from({ length: 84 }, (_, i) => days[shiftDay(start, i)]?.x ?? 0);
  const max = Math.max(1, ...vals);
  const hx = 40, hy = 386, cell = 17, gap = 4;
  text(c, 'АКТИВНОСТЬ ЗА 12 НЕДЕЛЬ', hx, 372, 13, C.muted, { font: FB });
  ['пн', 'ср', 'пт', 'вс'].forEach((lbl, k) => text(c, lbl, hx, hy + [0, 2, 4, 6][k] * (cell + gap) + 13, 11, C.muted));
  for (let i = 0; i < 84; i++) {
    const day = shiftDay(start, i);
    if (day > d.today) continue;
    const col = Math.floor(i / 7), row = i % 7;
    rrect(c, hx + 26 + col * (cell + gap), hy + row * (cell + gap), cell, cell, 4);
    c.fillStyle = HEAT[heatLevel(vals[i], max)]; c.fill();
  }
  const legendX = hx + 26;
  text(c, 'меньше', legendX, hy + 7 * (cell + gap) + 18, 11, C.muted);
  HEAT.forEach((col, k) => { rrect(c, legendX + 50 + k * 16, hy + 7 * (cell + gap) + 7, 12, 12, 3); c.fillStyle = col; c.fill(); });
  text(c, 'больше', legendX + 50 + 5 * 16 + 4, hy + 7 * (cell + gap) + 18, 11, C.muted);

  // тиммейты и любимый канал
  const buddies = topBuddies(u, 3).map(([id, min]) => {
    const m = guild.members.cache.get(id);
    return m ? `${cleanName(m.displayName)} (${hoursText(min)})` : null;
  }).filter(Boolean);
  const fav = favoriteChannel(u);
  const favName = fav ? guild.channels.cache.get(fav)?.name : null;
  let ly = 386;
  const info = (label, value) => {
    text(c, label, 340, ly + 2, 13, C.muted, { font: FB });
    text(c, value, 340, ly + 24, 16, C.ink, { max: 250 });
    ly += 58;
  };
  info('ЧАЩЕ ВСЕГО В ВОЙСЕ С', buddies[0] ?? '—');
  if (buddies[1]) { text(c, buddies.slice(1).join(' · '), 340, ly - 14, 13, C.ink2, { max: 250 }); ly += 12; }
  info('ЛЮБИМЫЙ КАНАЛ', favName ? `#${channelLabel(favName)}` : '—');
  info('НА СЕРВЕРЕ', member.joinedTimestamp ? `${Math.floor((Date.now() - member.joinedTimestamp) / 86_400_000)} дн.` : '—');

  // достижения
  const ax = 616, ay = 372;
  const got = ACHIEVEMENTS.filter((a) => u.achievements?.[a.id]).length;
  text(c, `ДОСТИЖЕНИЯ ${got}/${ACHIEVEMENTS.length}`, ax, ay, 13, C.muted, { font: FB });
  ACHIEVEMENTS.forEach((a, i) => {
    const col = i % 5, row = Math.floor(i / 5);
    const x = ax + col * 62, y = ay + 14 + row * 66;
    const on = Boolean(u.achievements?.[a.id]);
    c.beginPath(); c.arc(x + 26, y + 26, 25, 0, Math.PI * 2);
    c.fillStyle = on ? 'rgba(232,179,65,0.18)' : 'rgba(255,255,255,0.03)'; c.fill();
    c.strokeStyle = on ? C.gold : 'rgba(255,255,255,0.12)'; c.lineWidth = on ? 2 : 1; c.stroke();
    const size = a.glyph.length > 2 ? 15 : a.glyph.length > 1 ? 18 : 24;
    text(c, a.glyph, x + 26, y + 26 + size * 0.36, size, on ? C.gold : 'rgba(255,255,255,0.18)', { font: FB, align: 'center' });
  });

  text(c, `CQC · ${dayKey()}`, W - 40, H - 18, 12, C.muted, { align: 'right' });
  return cv.toBuffer('image/png');
}

// ---------- топ ----------

const unit = (category, v) => ({ xp: `${fmt(v)} XP`, voice: hoursText(v), messages: fmt(v), streak: `${v} дн.` }[category]);

export async function renderTopCard({ rows, period, category, me, myPlace }) {
  const W = 820, rowH = 62, top = 104;
  const H = top + Math.max(1, rows.length) * rowH + 56;
  const cv = createCanvas(W, H);
  const c = cv.getContext('2d');
  background(c, W, H);
  text(c, `ТОП · ${CATEGORIES[category].toUpperCase()}`, 36, 56, 30, C.ink, { font: FB });
  text(c, category === 'streak' ? 'текущие стрики' : `за ${PERIODS[period]}`, 36, 84, 17, C.ink2);
  if (!rows.length) text(c, 'Пока пусто — самое время попасть в топ!', 36, top + 40, 20, C.ink2);
  const max = Math.max(1, ...rows.map((r) => r.value));
  const avatars = await Promise.all(rows.map((r) => remoteImage(r.avatar)));
  rows.forEach((r, i) => {
    const y = top + i * rowH;
    const mine = r.id === me;
    rrect(c, 28, y + 4, W - 56, rowH - 8, 14);
    c.fillStyle = mine ? 'rgba(166,236,58,0.10)' : C.panel; c.fill();
    if (mine) { c.strokeStyle = 'rgba(166,236,58,0.5)'; c.lineWidth = 1.5; c.stroke(); }
    // доля от лидера — тонкая полоса внизу строки
    rrect(c, 140, y + rowH - 12, (W - 340) * (r.value / max), 3, 1.5); c.fillStyle = i < 3 ? C.gold : C.lime; c.fill();
    const placeColor = [C.gold, '#C9D1DA', '#D08A4B'][i] ?? C.muted;
    text(c, String(i + 1), 62, y + 40, 24, placeColor, { font: FB, align: 'center' });
    avatarCircle(c, avatars[i], 90, y + 13, 36, i < 3 ? placeColor : null);
    text(c, cleanName(r.name), 140, y + 28, 19, C.ink, { font: FB, max: 360 });
    text(c, `ур. ${r.level} · ${titleFor(r.level).name}`, 140, y + 45, 13, C.muted, { max: 360 });
    text(c, unit(category, r.value), W - 48, y + 38, 20, C.ink, { font: FB, align: 'right' });
  });
  text(c, myPlace ? `Ты на #${myPlace} месте` : 'Тебя пока нет в этом рейтинге', 36, H - 22, 15, myPlace ? C.lime : C.muted, { font: FB });
  text(c, 'CQC', W - 36, H - 22, 13, C.muted, { align: 'right' });
  return cv.toBuffer('image/png');
}

// ---------- итоги недели ----------

export async function renderWeeklyCard({ label, top, voiceKing, chatKing, streakKing, starKing, totals }) {
  const W = 960, H = 540;
  const cv = createCanvas(W, H);
  const c = cv.getContext('2d');
  background(c, W, H);
  text(c, 'ИТОГИ НЕДЕЛИ', 40, 64, 36, C.ink, { font: FB });
  text(c, label, 40, 96, 18, C.ink2);

  // пьедестал: 2 — 1 — 3
  const order = [[1, 130, 92], [0, 290, 116], [2, 450, 92]];
  const colors = [C.gold, '#C9D1DA', '#D08A4B'];
  const imgs = await Promise.all(top.map((r) => remoteImage(r.avatar)));
  for (const [idx, cx, d] of order) {
    const r = top[idx];
    if (!r) continue;
    const baseY = idx === 0 ? 150 : 178;
    avatarCircle(c, imgs[idx], cx - d / 2, baseY, d, colors[idx]);
    if (idx === 0) text(c, '♛', cx, baseY - 6, 34, C.gold, { font: FB, align: 'center' });
    text(c, cleanName(r.name), cx, baseY + d + 32, 19, C.ink, { font: FB, align: 'center', max: 150 });
    text(c, `${fmt(r.value)} XP`, cx, baseY + d + 56, 16, C.ink2, { align: 'center' });
    const ph = [96, 66, 46][idx];
    rrect(c, cx - 62, H - 70 - ph, 124, ph, 10);
    c.fillStyle = idx === 0 ? 'rgba(232,179,65,0.22)' : 'rgba(255,255,255,0.06)'; c.fill();
    text(c, String(idx + 1), cx, H - 70 - ph / 2 + 12, 30, colors[idx], { font: FB, align: 'center' });
  }
  if (!top.length) text(c, 'На этой неделе было тихо…', 290, 260, 20, C.ink2, { align: 'center' });

  // номинации
  const noms = [
    ['ВОЙС', 'Король войса', voiceKing && `${cleanName(voiceKing.name)} · ${hoursText(voiceKing.value)}`],
    ['ЧАТ', 'Главный болтун', chatKing && `${cleanName(chatKing.name)} · ${fmt(chatKing.value)} сообщ.`],
    ['СТРИК', 'Самый стойкий', streakKing && `${cleanName(streakKing.name)} · ${streakKing.value} дн.`],
    ['MLBB', 'Рост в ранге', starKing && `${cleanName(starKing.name)} · +${starKing.value}★`],
  ];
  noms.forEach(([tag, title, value], i) => {
    const x = 580, y = 120 + i * 82;
    rrect(c, x, y, 340, 70, 14); c.fillStyle = C.panel; c.fill(); c.strokeStyle = C.line; c.lineWidth = 1; c.stroke();
    text(c, tag, x + 18, y + 26, 12, C.lime, { font: FB });
    text(c, title, x + 18 + c.measureText(tag).width + 12, y + 26, 14, C.muted, { font: FB });
    text(c, value || '—', x + 18, y + 54, 19, value ? C.ink : C.muted, { font: FB, max: 304 });
  });

  // итоги сервера
  text(c, `${fmt(totals.m)} сообщений  ·  ${hoursText(totals.v)} в войсе  ·  ${totals.active} активных`, W - 40, H - 28, 16, C.ink2, { align: 'right' });
  return cv.toBuffer('image/png');
}

// ---------- статистика штаба: KPI + три графика (отдельные оси, без двойной шкалы) ----------

function barChart(c, { x, y, w, h, title, values, labels, fmtValue }) {
  text(c, title, x, y, 14, C.ink2, { font: FB });
  const top = y + 14, plotH = h - 44;
  const max = Math.max(1, ...values);
  // ориентир — максимум ряда
  c.strokeStyle = C.line; c.lineWidth = 1;
  c.beginPath(); c.moveTo(x, top + 0.5); c.lineTo(x + w, top + 0.5); c.stroke();
  c.beginPath(); c.moveTo(x, top + plotH + 0.5); c.lineTo(x + w, top + plotH + 0.5); c.stroke();
  text(c, fmtValue(max), x + w, top - 4, 12, C.muted, { align: 'right' });
  const n = values.length, gap = 2, bw = (w - gap * (n - 1)) / n;
  values.forEach((v, i) => {
    const bh = Math.max(v ? 2 : 0, (v / max) * plotH);
    if (!bh) return;
    const bx = x + i * (bw + gap);
    c.beginPath(); c.roundRect(bx, top + plotH - bh, bw, bh, [Math.min(3, bw / 2), Math.min(3, bw / 2), 0, 0]);
    c.fillStyle = i === n - 1 ? C.gold : C.lime; c.fill();
  });
  labels.forEach((lbl, i) => {
    if (i % 7 !== (n - 1) % 7) return;
    text(c, lbl, x + i * (bw + gap) + bw / 2, top + plotH + 18, 11, C.muted, { align: 'center' });
  });
}

export async function renderStatsChart({ series, kpis }) {
  const W = 960, H = 700;
  const cv = createCanvas(W, H);
  const c = cv.getContext('2d');
  background(c, W, H);
  text(c, 'СТАТИСТИКА СЕРВЕРА', 40, 58, 30, C.ink, { font: FB });
  text(c, `последние ${series.length} дней · сегодня выделено золотым`, 40, 86, 15, C.ink2);
  const kw = (W - 80 - 3 * 14) / 4;
  kpis.forEach(([label, value, delta], i) => {
    const x = 40 + i * (kw + 14), y = 106;
    rrect(c, x, y, kw, 92, 14); c.fillStyle = C.panel; c.fill(); c.strokeStyle = C.line; c.lineWidth = 1; c.stroke();
    text(c, label.toUpperCase(), x + 16, y + 26, 12, C.muted, { font: FB, max: kw - 32 });
    text(c, value, x + 16, y + 62, 28, C.ink, { font: FB });
    if (delta != null && delta !== 0) {
      const up = delta > 0;
      text(c, `${up ? '▲' : '▼'} ${fmt(Math.abs(delta))} к прошлой неделе`, x + 16, y + 82, 12, up ? C.lime : '#E07A6A', { max: kw - 32 });
    }
  });
  const labels = series.map((s) => `${s.day.slice(8, 10)}.${s.day.slice(5, 7)}`);
  const charts = [
    ['Активных людей в день', series.map((s) => s.active), (v) => fmt(v)],
    ['Сообщений в день', series.map((s) => s.m), (v) => fmt(v)],
    ['Часов в войсе в день', series.map((s) => Math.round(s.v / 6) / 10), (v) => `${Math.round(v * 10) / 10} ч`],
  ];
  charts.forEach(([title, values, f], i) => barChart(c, { x: 40, y: 236 + i * 152, w: W - 80, h: 140, title, values, labels, fmtValue: f }));
  return cv.toBuffer('image/png');
}

export const _test = { heatLevel, unit };
export { C as COLORS, background, text, rrect, avatarCircle, remoteImage, logo };
