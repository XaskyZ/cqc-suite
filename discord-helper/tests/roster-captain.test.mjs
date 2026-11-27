/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
import test from 'node:test';
import assert from 'node:assert/strict';
import { teamRoleMemberIds } from '../src/roster.js';

test('captain keeps team access when another player takes their starting slot', () => {
  const team = { captainId: 'captain', slots: { jungle: 'new-jungler', roam: 'roamer', mid: null }, subs: ['reserve'] };
  assert.deepEqual([...teamRoleMemberIds(team)], ['new-jungler', 'roamer', 'reserve', 'captain']);
  team.slots.jungle = 'captain';
  assert.equal([...teamRoleMemberIds(team)].filter(id => id === 'captain').length, 1);
  team.captainId = null;
  assert.ok(!teamRoleMemberIds(team).has(null));
});
