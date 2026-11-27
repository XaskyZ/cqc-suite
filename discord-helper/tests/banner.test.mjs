/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
import test from 'node:test';
import assert from 'node:assert/strict';
import { DEADLINE, leftText, renderBanner } from '../src/banner.js';

test('countdown text', () => {
  assert.equal(leftText((6 * 24 + 16) * 3600_000 + 5 * 60_000), '6 д 16 ч');
  assert.equal(leftText(14 * 3600_000 + 5 * 60_000), '14 ч 05 мин');
  assert.equal(leftText(12 * 60_000), '12 мин');
  assert.equal(leftText(-5), '0 мин');
});

test('deadline matches the strip-unverified cron deadline (25.11 20:00 +05)', () => {
  assert.equal(new Date(DEADLINE).toISOString(), '2026-11-25T15:00:00.000Z');
});

test('banner renders an animated GIF under 7 MB in both modes', async () => {
  const top = [{ nick: 'A', stars: 401, rank: 'Мифический Вечный' }];
  for (const mode of ['deadline', 'live']) {
    const gif = await renderBanner({ mode, members: 186, verified: 62, online: 54, inVoice: 7, top, left: 3600_000 });
    assert.equal(gif.subarray(0, 6).toString(), 'GIF89a');
    assert.ok(gif.length < 7 * 1048576, `${mode}: ${gif.length}`);
  }
});
