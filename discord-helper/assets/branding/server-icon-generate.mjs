/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
// CQC icon animation generator: "Charge & Strike".
// Usage: node generate.mjs  ->  cqc-icon-anim.gif, preview-frames.png, frames/*.png
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { createCanvas, ImageData, Path2D } from '@napi-rs/canvas';
import gifenc from 'gifenc';

const { GIFEncoder, quantize } = gifenc;
const DIR = path.dirname(fileURLToPath(import.meta.url));

// ---------- timing ----------
const SIZE = 512;
const FPS = 25;
const DURATION = 3.0;
const FRAMES = Math.round(FPS * DURATION);
const T_CHARGE = 0.12; // charge wave starts
const CHARGE_LEN = 1.0; // time for the wave to travel around the C
const T_STRIKE = 1.28; // full-power snap

// ---------- geometry ----------
const S = 52; // cell size
const GAP = 13;
const P = S + GAP; // pitch
const M = 13; // plate margin around cells
const R = 9; // cell corner radius
const CH = 10; // plate chamfer
const GRID = 4 * P + S;
const OX = (SIZE - GRID) / 2;
const OY = (SIZE - GRID) / 2;
const CX = SIZE / 2;
const CY = SIZE / 2;

const BG = '#1f1f1f';
const PLATE = '#070807';
const GREEN_TOP = [176, 240, 62];
const GREEN_BOT = [142, 218, 38];
const HOT = [240, 255, 196];
const GREY = [43, 45, 42];

const cell = (c, r, w = 1, h = 1) => ({ x: OX + c * P, y: OY + r * P, w: (w - 1) * P + S, h: (h - 1) * P + S });

// angle around the C, 0 at the top-right tip, 1 at the bottom-right tip
function pathPos(cxCell, cyCell) {
  let a = (Math.atan2(-(cyCell - 2), cxCell - 2) * 180) / Math.PI;
  if (a < 0) a += 360;
  return (a - 26.57) / (333.43 - 26.57);
}

const greens = [
  { kind: 'rect', ...cell(4, 1), u: pathPos(4, 1) },
  // верх — три отдельных кубика (раньше были слиты в одну «r»-фигуру)
  { kind: 'rect', ...cell(3, 0), u: pathPos(3, 0) },
  { kind: 'rect', ...cell(2, 0), u: pathPos(2, 0) },
  { kind: 'rect', ...cell(2, 1), u: pathPos(2, 1) },
  { kind: 'rect', ...cell(0, 1, 2, 1), u: pathPos(0.5, 1) },
  { kind: 'rect', ...cell(0, 2), u: pathPos(0, 2) },
  { kind: 'rect', ...cell(0, 3, 2, 1), u: pathPos(0.5, 3) },
  { kind: 'rect', ...cell(2, 3), u: pathPos(2, 3) - 0.015 },
  { kind: 'rect', ...cell(2, 4), u: pathPos(2, 4) + 0.03 },
  { kind: 'rect', ...cell(3, 4), u: pathPos(3, 4) },
  { kind: 'rect', ...cell(4, 3), u: pathPos(4, 3) },
];
const greys = [
  { ...cell(3, 1), u: pathPos(3, 1) },
  { ...cell(1, 0), u: pathPos(1, 0) },
  { ...cell(1, 2), u: pathPos(1, 2) + 0.03 },
  { ...cell(1, 4), u: pathPos(1, 4) },
  { ...cell(3, 3), u: pathPos(3, 3) },
];

function roundPolyPath(pts, radius) {
  const p = new Path2D();
  const n = pts.length;
  const mid = (a, b) => [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];
  const start = mid(pts[n - 1], pts[0]);
  p.moveTo(start[0], start[1]);
  for (let i = 0; i < n; i++) {
    const a = pts[i];
    const b = pts[(i + 1) % n];
    const m = mid(a, b);
    p.arcTo(a[0], a[1], m[0], m[1], radius);
  }
  p.closePath();
  return p;
}
const rectPath = (b, r = R) =>
  roundPolyPath([[b.x, b.y], [b.x + b.w, b.y], [b.x + b.w, b.y + b.h], [b.x, b.y + b.h]], r);

// L-shaped block (cols 2-3 of row 0 + col 2 of row 1)
const Lb = { x: OX + 2 * P, y: OY, w: P + S, h: P + S };
const L_PATH = roundPolyPath(
  [[Lb.x, Lb.y], [Lb.x + P + S, Lb.y], [Lb.x + P + S, Lb.y + S], [Lb.x + S, Lb.y + S], [Lb.x + S, Lb.y + P + S], [Lb.x, Lb.y + P + S]],
  R,
);
for (const g of greens) {
  if (g.kind === 'L') Object.assign(g, Lb, { path: L_PATH, cx: Lb.x + S * 0.8, cy: Lb.y + S * 0.8 });
  else Object.assign(g, { path: rectPath(g), cx: g.x + g.w / 2, cy: g.y + g.h / 2 });
}
for (const g of greys) Object.assign(g, { path: rectPath(g), cx: g.x + g.w / 2, cy: g.y + g.h / 2 });

const ALL_GREEN = new Path2D();
for (const g of greens) ALL_GREEN.addPath(g.path);

// plate: rectilinear outline with chamfered convex corners
function platePath(chamfer) {
  const xl = (i) => OX + i * P - M;
  const xr = (i) => OX + i * P + S + M;
  const yt = xl2y(xl);
  const yb = xl2y(xr);
  function xl2y(f) { return (i) => f(i) - OX + OY; }
  const pts = [
    [xl(1), yt(0)], [xr(3), yt(0)], [xr(3), yt(1)], [xr(4), yt(1)], [xr(4), yb(1)], [xr(1), yb(1)],
    [xr(1), yt(3)], [xr(4), yt(3)], [xr(4), yb(3)], [xr(3), yb(3)], [xr(3), yb(4)], [xl(1), yb(4)],
    [xl(1), yb(3)], [xl(0), yb(3)], [xl(0), yt(1)], [xl(1), yt(1)],
  ];
  const n = pts.length;
  const p = new Path2D();
  let first = true;
  for (let i = 0; i < n; i++) {
    const a = pts[(i + n - 1) % n];
    const b = pts[i];
    const c = pts[(i + 1) % n];
    const d1 = [Math.sign(b[0] - a[0]), Math.sign(b[1] - a[1])];
    const d2 = [Math.sign(c[0] - b[0]), Math.sign(c[1] - b[1])];
    const convex = d1[0] * d2[1] - d1[1] * d2[0] > 0;
    const k = convex ? chamfer : 0;
    const p1 = [b[0] - d1[0] * k, b[1] - d1[1] * k];
    const p2 = [b[0] + d2[0] * k, b[1] + d2[1] * k];
    if (first) { p.moveTo(p1[0], p1[1]); first = false; } else p.lineTo(p1[0], p1[1]);
    if (k) p.lineTo(p2[0], p2[1]);
  }
  p.closePath();
  return p;
}
const PLATE_PATH = platePath(CH);

// ---------- helpers ----------
const clamp = (v, a = 0, b = 1) => Math.min(b, Math.max(a, v));
const lerp = (a, b, t) => a + (b - a) * t;
const mix = (c1, c2, t) => c1.map((v, i) => Math.round(lerp(v, c2[i], t)));
const rgb = (c, a = 1) => `rgba(${c[0]},${c[1]},${c[2]},${a})`;
const easeOut = (x) => 1 - Math.pow(1 - clamp(x), 3);
const easeInOut = (x) => { x = clamp(x); return x < 0.5 ? 4 * x * x * x : 1 - Math.pow(-2 * x + 2, 3) / 2; };
// attack/decay envelope
const env = (x, attack, decay) => (x <= 0 ? 0 : x < attack ? x / attack : Math.exp(-(x - attack) / decay));
// smooth window: rises over [a,b], holds, falls over [c,d]
const win = (t, a, b, c, d) => clamp((t - a) / (b - a)) * (1 - clamp((t - c) / (d - c)));

let seed = 20261119;
const rnd = () => { seed = (seed * 1664525 + 1013904223) >>> 0; return seed / 4294967296; };
const sparks = Array.from({ length: 22 }, (_, i) => {
  const ang = (i / 22) * Math.PI * 2 + (rnd() - 0.5) * 0.25;
  return {
    ang,
    r0: 150 + rnd() * 34,
    travel: 34 + rnd() * 34,
    size: 4 + Math.round(rnd() * 4),
    delay: rnd() * 0.12,
    life: 0.7 + rnd() * 0.45,
    hot: rnd() < 0.35,
  };
});

// ---------- frame ----------
function drawFrame(ctx, t) {
  const breath = Math.sin((2 * Math.PI * t) / DURATION - Math.PI / 2) * 0.5 + 0.5; // 0 at t=0
  const strike = env(t - T_STRIKE, 0.1, 0.22);
  const afterglow = env(t - T_STRIKE, 0.12, 0.55) * clamp((DURATION - 0.1 - t) / 0.8); // fully gone before the loop point
  const chargeProgress = clamp((t - T_CHARGE) / CHARGE_LEN);

  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.globalAlpha = 1;
  ctx.globalCompositeOperation = 'source-over';
  ctx.shadowBlur = 0;
  ctx.fillStyle = BG;
  ctx.fillRect(0, 0, SIZE, SIZE);

  // ambient glow
  const amb = 0.1 + 0.05 * breath + 0.1 * chargeProgress * (t < T_STRIKE ? 1 : 0) * (1 - strike) + 0.3 * afterglow;
  const rg = ctx.createRadialGradient(CX, CY, 70, CX, CY, 256);
  rg.addColorStop(0, `rgba(150,235,45,${amb})`);
  rg.addColorStop(0.55, `rgba(150,235,45,${amb * 0.45})`);
  rg.addColorStop(1, 'rgba(150,235,45,0)');
  ctx.fillStyle = rg;
  ctx.fillRect(0, 0, SIZE, SIZE);

  // shock ring in the plate's shape
  const ringT = (t - T_STRIKE) / 0.75;
  if (ringT > 0 && ringT < 1) {
    const sc = 1.02 + 0.24 * easeOut(ringT);
    ctx.save();
    ctx.translate(CX, CY); ctx.scale(sc, sc); ctx.translate(-CX, -CY);
    ctx.globalAlpha = Math.pow(1 - ringT, 1.6) * 0.8;
    ctx.strokeStyle = rgb([178, 245, 70]);
    ctx.lineWidth = lerp(5, 1.5, ringT) / sc;
    ctx.stroke(PLATE_PATH);
    ctx.restore();
  }

  // pixel sparks
  for (const s of sparks) {
    const k = (t - T_STRIKE - s.delay) / s.life;
    if (k <= 0 || k >= 1) continue;
    const rr = s.r0 + s.travel * easeOut(k);
    const x = CX + Math.cos(s.ang) * rr;
    const y = CY + Math.sin(s.ang) * rr;
    const sz = s.size * (1 - 0.35 * k);
    ctx.globalAlpha = Math.pow(1 - k, 1.4);
    ctx.fillStyle = rgb(s.hot ? HOT : [170, 240, 60]);
    ctx.fillRect(Math.round(x - sz / 2), Math.round(y - sz / 2), Math.round(sz), Math.round(sz));
  }
  ctx.globalAlpha = 1;

  // logo group: gentle breathing + snap on strike
  const scale = 1 + 0.012 * breath + 0.035 * strike;
  ctx.save();
  ctx.translate(CX, CY); ctx.scale(scale, scale); ctx.translate(-CX, -CY);

  // plate with neon rim glow
  ctx.save();
  ctx.shadowColor = `rgba(150,235,45,${clamp(0.3 + 0.12 * breath + 0.55 * afterglow)})`;
  ctx.shadowBlur = 26 + 8 * breath + 26 * afterglow;
  ctx.fillStyle = PLATE;
  ctx.fill(PLATE_PATH);
  ctx.restore();
  ctx.fillStyle = PLATE;
  ctx.fill(PLATE_PATH);

  // empty cells: charge up in sequence, hold, flash on strike, fade back
  for (const g of greys) {
    const ti = T_CHARGE + g.u * CHARGE_LEN;
    const charge = win(t, ti, ti + 0.16, T_STRIKE + 0.35, T_STRIKE + 1.0);
    const flash = 0.6 * env(t - T_STRIKE, 0.1, 0.3);
    ctx.fillStyle = rgb(mix(GREY, [40, 62, 18], charge));
    ctx.fill(g.path);
    ctx.strokeStyle = 'rgba(0,0,0,0.35)';
    ctx.lineWidth = 2;
    ctx.stroke(g.path);
    if (charge > 0.01) {
      // inner charge pip
      const pop = 1 + 0.25 * env(t - ti, 0.07, 0.14);
      const half = S * 0.21 * pop * (0.6 + 0.4 * charge);
      ctx.save();
      ctx.globalAlpha = charge;
      ctx.shadowColor = 'rgba(170,245,60,0.9)';
      ctx.shadowBlur = 12;
      ctx.fillStyle = rgb(mix(GREEN_TOP, HOT, 0.25 + 0.5 * env(t - ti, 0.07, 0.2)));
      ctx.fill(rectPath({ x: g.cx - half, y: g.cy - half, w: half * 2, h: half * 2 }, 4));
      ctx.restore();
      ctx.save();
      ctx.globalAlpha = charge * 0.55;
      ctx.strokeStyle = rgb([150, 228, 50]);
      ctx.lineWidth = 2;
      ctx.stroke(rectPath({ x: g.x + 3, y: g.y + 3, w: g.w - 6, h: g.h - 6 }, R - 3));
      ctx.restore();
    }
    if (flash > 0.01) {
      ctx.save();
      ctx.globalAlpha = clamp(flash);
      ctx.shadowColor = 'rgba(190,255,90,0.9)';
      ctx.shadowBlur = 16;
      ctx.fillStyle = rgb(mix(GREEN_TOP, HOT, 0.1));
      ctx.fill(g.path);
      ctx.restore();
    }
  }

  // green blocks
  for (const g of greens) {
    const ti = T_CHARGE + g.u * CHARGE_LEN;
    const a = clamp(env(t - ti, 0.07, 0.17) + 0.6 * env(t - T_STRIKE, 0.1, 0.25));
    const pop = 1 + 0.075 * env(t - ti, 0.07, 0.12);
    ctx.save();
    ctx.translate(g.cx, g.cy); ctx.scale(pop, pop); ctx.translate(-g.cx, -g.cy);
    if (a > 0.02) {
      ctx.save();
      ctx.shadowColor = `rgba(185,255,80,${clamp(a * 1.1)})`;
      ctx.shadowBlur = 22 * a;
      ctx.fillStyle = rgb(GREEN_TOP);
      ctx.fill(g.path);
      ctx.restore();
    }
    const lg = ctx.createLinearGradient(0, g.y, 0, g.y + g.h);
    lg.addColorStop(0, rgb(mix(GREEN_TOP, HOT, a * 0.9)));
    lg.addColorStop(1, rgb(mix(GREEN_BOT, HOT, a * 0.75)));
    ctx.fillStyle = lg;
    ctx.fill(g.path);
    // top bevel highlight + bottom shade, clipped to the block
    ctx.save();
    ctx.clip(g.path);
    ctx.strokeStyle = 'rgba(235,255,170,0.55)';
    ctx.lineWidth = 3;
    ctx.translate(0, 2.5);
    ctx.stroke(g.path);
    ctx.restore();
    ctx.save();
    ctx.clip(g.path);
    ctx.strokeStyle = 'rgba(60,110,0,0.38)';
    ctx.lineWidth = 3;
    ctx.translate(0, -2.5);
    ctx.stroke(g.path);
    ctx.restore();
    if (g.kind === 'L') {
      // signature notch on the top edge of the L block
      ctx.fillStyle = PLATE;
      ctx.beginPath();
      ctx.arc(g.x + S + GAP / 2, g.y - 1, 5.5, 0, Math.PI * 2);
      ctx.fill();
    }
    ctx.restore();
  }

  // diagonal shine sweep across the lit blocks
  const sw = (t - (T_STRIKE + 0.04)) / 0.62;
  if (sw > 0 && sw < 1) {
    const d = lerp(-150, GRID + 150, easeInOut(sw));
    ctx.save();
    ctx.clip(ALL_GREEN);
    const bandFade = Math.sin(Math.PI * sw);
    const band = (offset, width, alpha) => {
      const c = d + offset;
      const gr = ctx.createLinearGradient(OX + c - width, OY, OX + c + width, OY + width * 2 * 0.55);
      gr.addColorStop(0, 'rgba(255,255,235,0)');
      gr.addColorStop(0.5, `rgba(255,255,235,${alpha * bandFade})`);
      gr.addColorStop(1, 'rgba(255,255,235,0)');
      ctx.fillStyle = gr;
      ctx.fillRect(0, 0, SIZE, SIZE);
    };
    band(0, 46, 0.85);
    band(-70, 14, 0.5);
    ctx.restore();
  }
  ctx.restore();
}

// ---------- render ----------
const canvas = createCanvas(SIZE, SIZE);
const ctx = canvas.getContext('2d');
const frames = [];
for (let i = 0; i < FRAMES; i++) {
  drawFrame(ctx, i / FPS);
  frames.push(ctx.getImageData(0, 0, SIZE, SIZE).data.slice());
}

// global palette from a subsample of all frames (255 colours + 1 transparent slot)
const N = SIZE * SIZE;
const step = 7;
const sample = new Uint8Array(Math.ceil(N / step) * 4 * FRAMES);
let so = 0;
for (let f = 0; f < FRAMES; f++) {
  const d = frames[f];
  for (let p = (f * 3) % step; p < N; p += step) {
    sample[so++] = d[p * 4]; sample[so++] = d[p * 4 + 1]; sample[so++] = d[p * 4 + 2]; sample[so++] = 255;
  }
}
const palette = quantize(sample.subarray(0, so), 255, { format: 'rgb444' }).slice(0, 255);
while (palette.length < 255) palette.push([0, 0, 0]);
const TRANSPARENT = 255;
palette.push([0, 0, 0]);

const cache = new Int16Array(1 << 18).fill(-1);
function nearest(r, g, b) {
  const key = ((r >> 2) << 12) | ((g >> 2) << 6) | (b >> 2);
  let best = cache[key];
  if (best >= 0) return best;
  let bd = Infinity;
  for (let i = 0; i < 255; i++) {
    const c = palette[i];
    const dr = c[0] - r, dg = c[1] - g, db = c[2] - b;
    const dist = dr * dr * 2 + dg * dg * 4 + db * db;
    if (dist < bd) { bd = dist; best = i; }
  }
  cache[key] = best;
  return best;
}
// light ordered dither to hide banding in the glows
const BAYER = [0, 48, 12, 60, 3, 51, 15, 63, 32, 16, 44, 28, 35, 19, 47, 31, 8, 56, 4, 52, 11, 59, 7, 55, 40, 24, 36, 20, 43, 27, 39, 23,
  2, 50, 14, 62, 1, 49, 13, 61, 34, 18, 46, 30, 33, 17, 45, 29, 10, 58, 6, 54, 9, 57, 5, 53, 42, 26, 38, 22, 41, 25, 37, 21];
const DITHER = 5;
function toIndexed(d) {
  const out = new Uint8Array(N);
  for (let p = 0; p < N; p++) {
    const o = ((BAYER[((p / SIZE | 0) & 7) * 8 + (p % SIZE & 7)] + 0.5) / 64 - 0.5) * DITHER;
    out[p] = nearest(clamp(d[p * 4] + o, 0, 255) | 0, clamp(d[p * 4 + 1] + o, 0, 255) | 0, clamp(d[p * 4 + 2] + o, 0, 255) | 0);
  }
  return out;
}
const indexed = frames.map(toIndexed);

const gif = GIFEncoder();
for (let i = 0; i < FRAMES; i++) {
  let data = indexed[i];
  const opts = { delay: 1000 / FPS, dispose: 1 };
  if (i === 0) Object.assign(opts, { palette, repeat: 0 });
  else {
    // unchanged pixels become transparent -> much smaller file
    const prev = indexed[i - 1];
    data = new Uint8Array(N);
    for (let p = 0; p < N; p++) data[p] = indexed[i][p] === prev[p] ? TRANSPARENT : indexed[i][p];
    Object.assign(opts, { transparent: true, transparentIndex: TRANSPARENT });
  }
  gif.writeFrame(data, SIZE, SIZE, opts);
}
gif.finish();
const outName = process.argv[2] || 'cqc-icon-anim.gif';
fs.writeFileSync(path.join(DIR, outName), gif.bytes());

// ---------- previews (from the quantized frames, i.e. what the GIF really shows) ----------
function frameCanvas(i) {
  const rgba = new Uint8ClampedArray(N * 4);
  const ix = indexed[i];
  for (let p = 0; p < N; p++) {
    const c = palette[ix[p]];
    rgba[p * 4] = c[0]; rgba[p * 4 + 1] = c[1]; rgba[p * 4 + 2] = c[2]; rgba[p * 4 + 3] = 255;
  }
  const c = createCanvas(SIZE, SIZE);
  c.getContext('2d').putImageData(new ImageData(rgba, SIZE, SIZE), 0, 0);
  return c;
}
const picks = [0, 9, 18, 27, 33, 37, 44, 58];
const TILE = 280, PAD = 24, SMALL = [80, 32];
const sheetW = PAD + 4 * (TILE + PAD);
const rowH = TILE + 30 + PAD;
const sheetH = PAD + 2 * rowH + 130;
const sheet = createCanvas(sheetW, sheetH);
const sx = sheet.getContext('2d');
sx.fillStyle = '#313338';
sx.fillRect(0, 0, sheetW, sheetH);
sx.imageSmoothingQuality = 'high';
const circle = (img, x, y, d) => {
  sx.save();
  sx.beginPath(); sx.arc(x + d / 2, y + d / 2, d / 2, 0, Math.PI * 2); sx.clip();
  sx.drawImage(img, x, y, d, d);
  sx.restore();
};
sx.font = '16px sans-serif';
sx.fillStyle = '#b5bac1';
fs.mkdirSync(path.join(DIR, 'frames'), { recursive: true });
picks.forEach((f, k) => {
  const img = frameCanvas(f);
  fs.writeFileSync(path.join(DIR, 'frames', `f${String(f).padStart(2, '0')}.png`), img.toBuffer('image/png'));
  const x = PAD + (k % 4) * (TILE + PAD);
  const y = PAD + Math.floor(k / 4) * rowH;
  circle(img, x, y, TILE);
  sx.fillText(`frame ${f} · ${(f / FPS).toFixed(2)} s`, x + 4, y + TILE + 22);
  // small sizes strip
  let xx = PAD + k * ((sheetW - 2 * PAD) / 8);
  const yy = PAD + 2 * rowH + 10;
  for (const d of SMALL) { circle(img, xx, yy + (80 - d) / 2, d); xx += d + 8; }
});
fs.writeFileSync(path.join(DIR, 'preview-frames.png'), sheet.toBuffer('image/png'));

// seam report: mean abs diff between consecutive frames, including last -> first
const diffs = [];
for (let i = 0; i < FRAMES; i++) {
  const a = frames[i], b = frames[(i + 1) % FRAMES];
  let s = 0;
  for (let p = 0; p < N * 4; p += 4) s += Math.abs(a[p + 1] - b[p + 1]);
  diffs.push((s / N).toFixed(2));
}
console.log(`${outName}: ${(gif.bytes().length / 1048576).toFixed(2)} MB, ${SIZE}x${SIZE}, ${FRAMES} frames @ ${FPS} fps = ${DURATION}s`);
console.log('frame-to-frame diff (last value = seam):', diffs.join(' '));
