/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
import test from 'node:test';
import assert from 'node:assert/strict';
import { Collection } from 'discord.js';
import { rankRoleName, syncRankRole, RANK_ROLES } from '../src/ranks.js';

test('rank level maps to the right rank role, including prestige tiers', () => {
  assert.equal(rankRoleName(1), 'Воин');
  assert.equal(rankRoleName(105), 'Эпик');
  assert.equal(rankRoleName(106), 'Легенда');
  assert.equal(rankRoleName(136), 'Мифический'); // 0★
  assert.equal(rankRoleName(160), 'Мифический'); // 24★
  assert.equal(rankRoleName(161), 'Мифическая Честь'); // 25★
  assert.equal(rankRoleName(186), 'Мифическая Слава'); // 50★
  assert.equal(rankRoleName(236), 'Мифический Бессмертный'); // 100★
  assert.equal(rankRoleName(425), 'Мифический Божественный'); // 289★
  assert.equal(rankRoleName(436), 'Мифический Небожитель'); // 300★
  assert.equal(rankRoleName(636), 'Мифический Запредельный'); // 500★
  assert.equal(rankRoleName(1135), 'Мифический Запредельный'); // 999★
  assert.equal(rankRoleName(1136), 'Мифический Абсолютный'); // 1000★
  assert.equal(rankRoleName(0), null);
  assert.equal(rankRoleName(null), null);
  assert.equal(RANK_ROLES.length, 15);
});

test('sync keeps exactly one rank role: removes the old one, adds the new one', async () => {
  const roles = new Collection(RANK_ROLES.map(([name], i) => [`r${i}`, { id: `r${i}`, name }]));
  const old = roles.find((r) => r.name === 'Мифическая Слава');
  const team = { id: 'team', name: 'NEMRAX' };
  const calls = [];
  const member = {
    id: 'm1',
    guild: { roles: { cache: roles } },
    roles: {
      cache: new Collection([[old.id, old], [team.id, team]]),
      add: async (r) => calls.push(['add', r.name]),
      remove: async (rs) => calls.push(['remove', rs.map((r) => r.name)]),
    },
  };
  assert.equal(await syncRankRole(member, 425), 'Мифический Божественный');
  assert.deepEqual(calls, [['remove', ['Мифическая Слава']], ['add', 'Мифический Божественный']]); // командную роль не трогает
});

test('sync swallows Discord errors and reports nothing granted', async () => {
  const roles = new Collection([['a', { id: 'a', name: 'Легенда' }]]);
  const member = {
    id: 'm2',
    guild: { roles: { cache: roles } },
    roles: { cache: new Collection(), add: async () => { throw Object.assign(new Error('Missing Permissions'), { code: 50013 }); }, remove: async () => {} },
  };
  const err = console.error; console.error = () => {};
  try { assert.equal(await syncRankRole(member, 110), null); } finally { console.error = err; }
});
