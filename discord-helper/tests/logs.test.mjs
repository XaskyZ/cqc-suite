/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
import test from 'node:test';
import assert from 'node:assert/strict';
import { duration, voiceEntry } from '../src/logs.js';

const member = { id: '1', user: { username: 'nazar', bot: false }, toString: () => '<@1>' };
const state = (channelId) => ({ channelId, channel: channelId && { toString: () => `<#${channelId}>` }, member, guild: { id: 'g' } });

test('voice log reports join, move and leave with time spent', () => {
  const joined = voiceEntry(state(null), state('10'), 0);
  assert.equal(joined.kind, 'voiceIn');
  assert.match(joined.text, /зашёл в войс <#10>/);
  assert.match(voiceEntry(state('10'), state('20'), 60_000).text, /<#10> → <#20>/);
  const left = voiceEntry(state('20'), state(null), 3_900_000);
  assert.equal(left.kind, 'voiceOut');
  assert.match(left.text, /вышел из войса <#20> · был в войсе 1 ч 5 мин/);
});

test('voice log ignores mute/stream updates and bots', () => {
  assert.equal(voiceEntry(state('10'), state('10')), null);
  const bot = { ...state('10'), member: { ...member, user: { bot: true } } };
  assert.equal(voiceEntry({ ...bot, channelId: null }, bot), null);
  assert.equal(duration(40_000), '40 сек');
});
