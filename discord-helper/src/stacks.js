/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
// Тестовые стаки из свободных агентов — для праков/просмотра. Это НЕ составы команд: ролей и ростера не трогают.
// Хранение — data/stacks.json: [{ id, slots: {jungle,roam,mid,exp,gold} }].
import fs from 'node:fs';
import path from 'node:path';
import { ROOT } from './config.js';

export const LANES = [['jungle', 'Лес', '🌲'], ['roam', 'Роум', '🛡️'], ['mid', 'Мид', '🔮'], ['exp', 'Экспа', '⚔️'], ['gold', 'Голд', '🪙']];
const FILE = path.join(ROOT, 'data', 'stacks.json');

let stacks = null;
export function loadStacks() {
  if (stacks) return stacks;
  try { stacks = JSON.parse(fs.readFileSync(FILE, 'utf8')); } catch { stacks = []; }
  return stacks;
}
export const io = {
  save() {
    fs.mkdirSync(path.dirname(FILE), { recursive: true });
    fs.writeFileSync(`${FILE}.tmp`, JSON.stringify(stacks));
    fs.renameSync(`${FILE}.tmp`, FILE);
  },
};

const emptySlots = () => Object.fromEntries(LANES.map(([s]) => [s, null]));
const nextId = () => Math.max(0, ...loadStacks().map((s) => s.id)) + 1;

/** Где стоит игрок: { stack, lane } или null. */
export function findPlayer(userId) {
  for (const st of loadStacks()) for (const [lane, id] of Object.entries(st.slots)) if (id === userId) return { stack: st, lane };
  return null;
}

export function createStack() {
  const st = { id: nextId(), slots: emptySlots() };
  loadStacks().push(st);
  io.save();
  return st;
}

/** Поставить игрока в стак на линию. Возвращает { replaced } — кого вытеснили (уходит в пул). */
export function placePlayer(stackId, lane, userId) {
  const st = loadStacks().find((s) => s.id === stackId);
  if (!st) throw new Error('стак не найден');
  const was = findPlayer(userId);
  if (was) was.stack.slots[was.lane] = null;
  const replaced = st.slots[lane] && st.slots[lane] !== userId ? st.slots[lane] : null;
  st.slots[lane] = userId;
  io.save();
  return { replaced, from: was ? { id: was.stack.id, lane: was.lane } : null };
}

export function removeFromStacks(userId) {
  const was = findPlayer(userId);
  if (!was) return false;
  was.stack.slots[was.lane] = null;
  io.save();
  return true;
}

export function disbandStack(stackId) {
  const list = loadStacks();
  const n = list.findIndex((s) => s.id === stackId);
  if (n < 0) return false;
  list.splice(n, 1);
  io.save();
  return true;
}

/**
 * Автосборка из свободных (не стоящих в стаках) игроков: по линиям из верификации, сильные — в первые стаки.
 * players: [{ id, rank, lanes[] }]. Добивает пустые линии игроками без своей линии. Возвращает созданные стаки.
 */
export function autoBuild(players) {
  const inStack = new Set(loadStacks().flatMap((s) => Object.values(s.slots)).filter(Boolean));
  const pool = players.filter((p) => !inStack.has(p.id)).sort((a, b) => (b.rank ?? 0) - (a.rank ?? 0));
  const made = [];
  while (pool.length >= 5) {
    const st = { id: nextId() + made.length, slots: emptySlots() };
    for (const [lane] of LANES) { // сначала — игроки своей линии
      const k = pool.findIndex((p) => p.lanes?.includes(lane));
      if (k >= 0) st.slots[lane] = pool.splice(k, 1)[0].id;
    }
    for (const [lane] of LANES) if (!st.slots[lane] && pool.length) st.slots[lane] = pool.shift().id; // добить
    made.push(st);
  }
  loadStacks().push(...made);
  if (made.length) io.save();
  return made;
}

export const _test = { reset: () => { stacks = []; } };
