/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
import test from 'node:test';
import assert from 'node:assert/strict';
import {
  _test, checkAchievements, creditDay, dayKey, ensureUser, liveStreak, periodStats, recordMessage, recordVoiceMinute,
  serverSeries, shiftDay, streakMult, titleFor, topBuddies, weekStart,
} from '../src/activity.js';
import { _internal, levelFromXp } from '../src/levels.js';
import { _test as jobs } from '../src/activityjobs.js';
import { _test as card } from '../src/activitycard.js';

const DAY = 86_400_000;
const user = () => ensureUser({ xp: 0, msgCount: 0, voiceMinutes: 0 });

test('calendar helpers: week starts on Monday, day shifts across months', () => {
  assert.equal(weekStart('2026-11-19'), '2026-11-16'); // чт → пн
  assert.equal(weekStart('2026-11-16'), '2026-11-16');
  assert.equal(weekStart('2026-11-22'), '2026-11-16'); // вс → пн той же недели
  assert.equal(shiftDay('2026-12-01', -1), '2026-11-30');
});

test('streak grows on consecutive days, resets after a gap, bonus capped at +20%', () => {
  const u = user();
  assert.equal(creditDay(u, '2026-11-01'), 1);
  assert.equal(creditDay(u, '2026-11-01'), null); // тот же день — без изменений
  for (let d = 2; d <= 15; d++) creditDay(u, `2026-11-${String(d).padStart(2, '0')}`);
  assert.equal(u.streak.count, 15);
  assert.equal(liveStreak(u, '2026-11-16'), 15); // вчера был активен — стрик жив
  assert.equal(liveStreak(u, '2026-11-17'), 0); // пропуск — сгорел
  assert.equal(Math.round(streakMult(u, '2026-11-15') * 100), 120);
  assert.equal(creditDay(u, '2026-11-20'), 1);
  assert.equal(u.streak.best, 15);
});

test('messages and voice minutes go to daily buckets; voice counts the day after 10 minutes', () => {
  _test.reset();
  const u = user();
  const now = Date.parse('2026-11-19T10:00:00+05:00');
  const ev = recordMessage('g', 'a', u, { channelId: 'c', xp: 20, now });
  assert.equal(ev.streak, 1);
  const v = user();
  let last;
  for (let i = 0; i < 10; i++) last = recordVoiceMinute('g', 'b', v, { xp: 5, partners: ['b', 'c', 'd', 'e', 'f'], partySize: 5, now });
  assert.equal(last.streak, 1);
  assert.equal(last.todayVoice, 10);
  assert.equal(v.fullMin, 10);
  assert.deepEqual(topBuddies(v, 1), [['c', 10]]);
  const s = periodStats('g', '2026-11-16', '2026-11-22');
  assert.deepEqual(s.get('a'), { m: 1, v: 0, x: 20, days: 1 });
  assert.equal(s.get('b').v, 10);
  const series = serverSeries('g', 3, '2026-11-20');
  assert.deepEqual(series.map((d) => d.active), [0, 2, 0]);
});

test('achievements unlock once with context', () => {
  const u = user();
  u.msgCount = 12;
  u.streak = { count: 7, best: 7, last: '' };
  const now = Date.now();
  const got = checkAchievements(u, { now, todayVoice: 301, joinedAt: now - 100 * DAY, gameRank: 140 }).map((a) => a.id);
  for (const id of ['first_steps', 'marathon', 'streak_7', 'veteran', 'mythic']) assert.ok(got.includes(id), id);
  assert.equal(checkAchievements(u, { now }).length, 0);
  assert.ok(!got.includes('top_week')); // только итогами недели
});

test('titles and level-up announcements: only every 5 levels or on a new title', () => {
  assert.equal(titleFor(0).name, 'Гость');
  assert.equal(titleFor(17).name, 'Активист');
  assert.equal(titleFor(100).name, 'Абсолют');
  const { shouldAnnounce } = _internal;
  assert.ok(!shouldAnnounce(6, 7));
  assert.ok(shouldAnnounce(9, 10));
  assert.ok(shouldAnnounce(4, 5));
  assert.ok(!shouldAnnounce(11, 11));
  assert.equal(levelFromXp(0), 0);
});

test('xp details: sources split into voice / messages / admin / before tracking', async () => {
  const { detailsEmbed } = await import('../src/levels.js');
  const u = _internal.udata('gx', 'p');
  u.xp = 1000; u.voiceMinutes = 120; u.msgCount = 3;
  u.src = { voice: 300, msg: 60, admin: 40, base: 600, since: Date.now() };
  u.buddies = { alt: 90 };
  const member = { id: 'p', displayName: 'P', displayAvatarURL: () => null, roles: { cache: new Map() } };
  const e = detailsEmbed({ id: 'gx', roles: { premiumSubscriberRole: null } }, member).toJSON();
  const src = e.fields.find((f) => f.name.includes('Источники')).value;
  assert.match(src, /войс: \*\*300\*\* \(30%\)/);
  assert.match(src, /до запуска учёта/);
  assert.match(src, /\*\*600\*\*/);
  assert.match(e.fields.find((f) => f.name.includes('С кем')).value, /<@alt> — 1 ч 30 мин/);
});

test('weekly jobs: star gains vs snapshot, inactive list, heat levels', () => {
  const gains = jobs.starGains({ a: 150, b: 200, c: 100 }, { a: { rank: 170 }, b: { rank: 190 }, d: { rank: 300 } });
  assert.deepEqual(gains.map((g) => [g.id, g.gain]), [['a', 20]]);
  assert.equal(card.heatLevel(0, 10), 0);
  assert.equal(card.heatLevel(10, 10), 4);
  assert.equal(card.heatLevel(1, 10), 1);
  assert.equal(dayKey(Date.parse('2026-11-19T20:30:00Z')), '2026-11-20'); // Алматы UTC+5
});
