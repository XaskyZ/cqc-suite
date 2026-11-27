/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
import test from 'node:test';
import assert from 'node:assert/strict';
import { Collection } from 'discord.js';
import { freePlayersText } from '../src/freeplayers.js';

const member = (id, name, { bot = false, agent = false, joined = 0 } = {}) => ({
  id, displayName: name, joinedTimestamp: joined, user: { bot },
  roles: { cache: new Collection(agent ? [['fa', { name: 'Фри агент' }]] : []) },
});

test('free list shows only free agents without a team, as plain text sorted by rank', () => {
  const members = new Collection([
    ['a', member('a', 'Новичок', { joined: 1 })], // не фри агент — не показываем
    ['b', member('b', 'Kaelix (KaelixML)', { agent: true, joined: 2 })],
    ['c', member('c', 'Агент', { agent: true, joined: 3 })],
    ['d', member('d', 'InTeam', { agent: true })], // уже в составе
    ['x', member('x', 'Bot', { bot: true, agent: true })],
  ]);
  const profiles = { b: { nick: 'KaelixML', rank: 186, lanes: ['mid'] }, c: { nick: 'Агент', rank: 140, lanes: ['roam', 'exp'] } };
  const lines = freePlayersText(members, new Set(['d']), profiles).split('\n');
  assert.match(lines[0], /Фри агенты без состава: 2/);
  assert.match(lines[1], /\*\*KaelixML\*\* \(Kaelix\) · Мифическая Слава 50★ · мид/);
  assert.match(lines[2], /\*\*Агент\*\* · Мифический/);
  assert.equal(lines.length, 3);
  assert.ok(!lines.join('\n').includes('<@'));
});

test('no free agents → clear hint', () => {
  assert.match(freePlayersText(new Collection([['a', member('a', 'X')]]), new Set(), {}), /нет/);
});
