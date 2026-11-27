/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
import test from 'node:test';
import assert from 'node:assert/strict';
import { _test } from '../src/invites.js';

const { usedInvite, inviteStats } = _test;

test('used invite = the one whose counter grew; ambiguous → null; vanished one-use link counts', () => {
  assert.equal(usedInvite(new Map([['a', 1], ['b', 5]]), new Map([['a', 1], ['b', 6]])), 'b');
  assert.equal(usedInvite(new Map([['a', 1], ['b', 5]]), new Map([['a', 2], ['b', 6]])), null);
  assert.equal(usedInvite(new Map([['a', 1], ['once', 0]]), new Map([['a', 1]])), 'once');
  assert.equal(usedInvite(new Map([['vanity', 10]]), new Map([['vanity', 11]])), 'vanity');
});

test('stats: top inviters with who stayed, period filter, best links', () => {
  const now = Date.now();
  const joins = [
    { userId: 'u1', code: 'X', inviterId: 'dima', at: now },
    { userId: 'u2', code: 'X', inviterId: 'dima', at: now },
    { userId: 'u3', code: 'vanity', inviterId: null, at: now },
    { userId: 'u4', code: 'Y', inviterId: 'arcane', at: now - 40 * 86_400_000 },
  ];
  const st = inviteStats(joins, { since: now - 7 * 86_400_000, stillHere: (id) => id !== 'u2' });
  assert.equal(st.total, 3);
  assert.deepEqual(st.inviters[0], ['dima', { joined: 2, stayed: 1 }]);
  assert.equal(st.inviters[1][0], 'vanity');
  assert.deepEqual(st.codes[0], ['X', 2]);
  assert.equal(inviteStats(joins).total, 4);
});
