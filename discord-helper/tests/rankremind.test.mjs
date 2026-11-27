/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
import test from 'node:test';
import assert from 'node:assert/strict';
import { pickTargets, shouldRun, isoWeekKey, buildMessage } from '../src/rankremind.js';

const DAY = 86400000;
const now = Date.parse('2026-11-22T13:30:00Z'); // воскресенье 18:30 Алматы

test('rankremind: stale vs fresh', () => {
  const profiles = {
    a: { nick: 'A', at: now - 10 * DAY },
    b: { nick: 'B', at: now - 1 * DAY },
    c: { nick: 'C', at: now - 1 * DAY, needsRefresh: true },
  };
  const users = { a: { lastActive: now - DAY }, b: { lastActive: now - DAY }, c: { lastActive: now - DAY } };
  const ids = pickTargets(profiles, users, { lastSent: {} }, now).map((t) => t.userId);
  assert.deepEqual(ids, ['a', 'c']);
});

test('rankremind: inactive skipped', () => {
  const profiles = { a: { at: now - 10 * DAY }, b: { at: now - 10 * DAY } };
  const users = { a: { lastActive: now - 8 * DAY } };
  assert.deepEqual(pickTargets(profiles, users, { lastSent: {} }, now), []);
});

test('rankremind: 14-day per-user cooldown', () => {
  const profiles = { a: { at: now - 10 * DAY } };
  const users = { a: { lastActive: now } };
  assert.equal(pickTargets(profiles, users, { lastSent: { a: now - 13 * DAY } }, now).length, 0);
  assert.equal(pickTargets(profiles, users, { lastSent: { a: now - 15 * DAY } }, now).length, 1);
});

test('rankremind: once-per-week guard and schedule', () => {
  const week = isoWeekKey(now);
  assert.equal(shouldRun({ lastWeek: null }, now), true);
  assert.equal(shouldRun({ lastWeek: week }, now), false);
  assert.equal(shouldRun({ lastWeek: null }, Date.parse('2026-11-22T12:30:00Z')), false); // 17:30
  assert.equal(shouldRun({ lastWeek: null }, Date.parse('2026-11-23T13:30:00Z')), false); // понедельник
});

test('rankremind: message has channel and no pings', () => {
  const m = buildMessage({ nick: 'Zed', rank: 140 }, 9);
  assert.match(m.content, /<#1572334360378740751>/);
  assert.match(m.content, /9 дн/);
  assert.deepEqual(m.allowedMentions, { parse: [] });
});
