/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
import test from 'node:test';
import assert from 'node:assert/strict';
import { _test, record, signature } from '../src/errorreport.js';

test('same error with different ids/numbers is grouped under one signature', () => {
  assert.equal(
    signature('Верификация: Moonton: код ошибки -20007 у 1245425033115996160'),
    signature('Верификация: Moonton: код ошибки -20008 у 1169261597000000000'),
  );
  assert.notEqual(signature('Верификация: сервер — это число'), signature('Фри агенты: Unknown interaction'));
});

test('repeats are counted, telegram network noise is marked quiet', () => {
  _test.seen.clear(); _test.queue.length = 0;
  record('Объявление: Missing Access');
  const s = record('Объявление: Missing Access');
  assert.equal(s.count, 2);
  assert.equal(_test.queue.length, 1);
  assert.ok(_test.QUIET.some((re) => re.test('[telegram] mlbbesports: TypeError: fetch failed')));
});
