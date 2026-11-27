/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
import test from 'node:test';
import assert from 'node:assert/strict';
import { channelNumber, planGroup } from '../src/autovoice.js';

test('channel numbers are read only from the group name', () => {
  assert.equal(channelNumber('🔊┃2 DUO #3', '🔊┃2 DUO'), 3);
  assert.equal(channelNumber('🔊┃2 DUO', '🔊┃2 DUO'), null);
  assert.equal(channelNumber('🔊┃5 FULL #1', '🔊┃2 DUO'), null);
  assert.equal(channelNumber('🔊┃2 DUO #x', '🔊┃2 DUO'), null);
});

test('exactly one empty channel stays: extra empties removed, lowest number kept', () => {
  const plan = planGroup([
    { id: 'a', number: 1, empty: true },
    { id: 'b', number: 2, empty: false },
    { id: 'c', number: 3, empty: true },
    { id: 'd', number: 4, empty: true },
  ]);
  assert.deepEqual(plan, { create: null, remove: ['c', 'd'] });
});

test('all busy → create the smallest free number', () => {
  assert.deepEqual(planGroup([{ id: 'a', number: 1, empty: false }, { id: 'c', number: 3, empty: false }]), { create: 2, remove: [] });
  assert.deepEqual(planGroup([]), { create: 1, remove: [] });
});

test('one empty, others busy → nothing to do', () => {
  assert.deepEqual(planGroup([{ id: 'a', number: 1, empty: false }, { id: 'b', number: 2, empty: true }]), { create: null, remove: [] });
});
