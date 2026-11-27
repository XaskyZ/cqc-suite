/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
import test from 'node:test';
import assert from 'node:assert/strict';
import { Collection } from 'discord.js';
import { _test } from '../src/rosterboard.js';

const member = (id, name, agent = false) => ({ id, displayName: name, user: { bot: false }, roles: { cache: new Collection(agent ? [['fa', { name: 'Фри агент' }]] : []) } });

test('team card: 5 lane selects with current players as defaults, labels from verification', () => {
  const members = new Collection([['a', member('a', 'Raylan (RaylanML)')], ['b', member('b', 'Soni')]]);
  const profiles = { a: { nick: 'RaylanML', rank: 186 } };
  const team = { name: 'Rize', emoji: '😠', color: 1, captainId: 'a', slots: { jungle: null, roam: 'a', mid: 'b', exp: null, gold: null }, subs: [] };
  const p = _test.teamPayload(team, 'rise', members, profiles);
  const e = p.embeds[0].toJSON();
  assert.match(e.title, /Rize · 2\/5/);
  assert.match(e.description, /Роум: \*\*RaylanML\*\* · Мифическая Слава 50★/);
  assert.match(e.description, /Мид: \*\*Soni\*\*/);
  const rows = p.components.map((r) => r.toJSON().components[0]);
  assert.equal(rows.length, 5); // 4 линии + ряд кнопок
  assert.equal(rows[1].custom_id, 'board:slot:rise:roam');
  assert.deepEqual(rows[1].default_values, [{ id: 'a', type: 'user' }]);
  assert.equal(rows[0].min_values, 0);
  assert.equal(rows[4].custom_id, 'board:nav:rise:more');
});

test('team card page 2: gold, subs (max 5), captain, nav; fit warning and note', () => {
  const members = new Collection([['a', member('a', 'A')], ['b', member('b', 'B')]]);
  const profiles = { a: { nick: 'A', rank: 100, lanes: ['gold'] } };
  const team = { name: 'Rize', slots: { roam: 'a', gold: 'b' }, captainId: 'a', subs: ['b'] };
  const p = _test.teamPayload(team, 'rise', members, profiles, { page: 'more', note: '✅ готово' });
  const e = p.embeds[0].toJSON();
  assert.match(e.description, /^✅ готово/);
  assert.match(e.description, /Роум: \*\*A\*\* .*не его линия/);
  assert.doesNotMatch(e.description, /Голд: .*не его линия/); // у B нет профиля
  const rows = p.components.map((r) => r.toJSON().components);
  assert.ok(rows.length <= 5);
  assert.deepEqual(rows.map((r) => r[0].custom_id), ['board:slot:rise:gold', 'board:subs:rise', 'board:cap:rise', 'board:nav:rise:main']);
  assert.equal(rows[1][0].max_values, 5);
  assert.deepEqual(rows[2][0].default_values, [{ id: 'a', type: 'user' }]);
  assert.deepEqual(p.allowedMentions, { parse: [] });
});

test('pool: only players without a team, free agents first, then by rank', () => {
  const members = new Collection([['a', member('a', 'InTeam')], ['b', member('b', 'Agent', true)], ['c', member('c', 'Strong')], ['d', member('d', 'NoProfile')]]);
  const data = { teams: { x: { slots: { mid: 'a' }, subs: [] } } };
  const profiles = { a: { rank: 300 }, c: { nick: 'Strong', rank: 250 }, b: { nick: 'Agent', rank: 140 } };
  const d = _test.poolPayload(members, data, profiles).embeds[0].toJSON().description;
  const lines = d.split('\n').filter((l) => /^(🧲|•)/.test(l));
  assert.match(lines[0], /^🧲 \*\*Agent\*\*/);
  assert.match(lines[1], /^• \*\*Strong\*\*/);
  assert.match(d, /По линиям: лес 0/);
  assert.equal(lines.length, 2); // InTeam в команде, NoProfile без ранга и не агент
});

test('overview: one compact line per team + a team picker', () => {
  const members = new Collection([['a', member('a', 'Raylan (RaylanML)')]]);
  const data = { teams: { rise: { name: 'Rize', emoji: '😠', slots: { roam: 'a' }, subs: ['x'] }, nova: { name: 'Nova', slots: {}, subs: [] } } };
  const { embed, row } = _test.overviewPayload(data, members, { a: { nick: 'RaylanML' } });
  const d = embed.toJSON().description;
  assert.match(d, /\*\*Rize\*\* 1\/5 ⚠️/);
  assert.match(d, /роу RaylanML/);
  const opts = row.toJSON().components[0].options;
  assert.deepEqual(opts.map((o) => o.value), ['rise', 'nova']);
});

test('agents list: every free agent with game nick and game ID, stack tag, stacks embed and controls', async () => {
  const { _test: st, placePlayer, createStack, io } = await import('../src/stacks.js');
  st.reset(); io.save = () => {};
  const m = (id, name, agent) => ({ id, displayName: name, user: { bot: false, username: name }, roles: { cache: new Collection(agent ? [['fa', { name: 'Фри агент' }]] : []) } });
  const members = new Collection([['a', m('a', 'Soni', true)], ['b', m('b', 'Raven (polk)', true)], ['c', m('c', 'NotAgent', false)]]);
  const profiles = { a: { nick: 'Soni', roleId: 111, zoneId: 22, rank: 260, lanes: ['mid'] }, b: { nick: 'polkovnik', roleId: 333, zoneId: 44, rank: 200 } };
  const s1 = createStack(); placePlayer(s1.id, 'mid', 'a');
  const p = _test.agentsPayload(members, { teams: {} }, profiles);
  const [list, stacks] = p.embeds.map((e) => e.toJSON());
  assert.match(list.title, /Свободные агенты · 2/);
  const d = list.description.split('\n');
  assert.ok(d[0].startsWith('1. **Soni** · `111 (22)`') && d[0].includes('мид') && d[0].endsWith('🧩 стак 1'), d[0]);
  assert.ok(d[1].startsWith('2. **polkovnik** · `333 (44)`'), d[1]);
  assert.ok(stacks.description.includes('Стак 1** 1/5'), stacks.description);
  const ids = p.components.flatMap((r) => r.toJSON().components.map((c) => c.custom_id));
  assert.deepEqual(ids, ['board:agent', 'board:st:auto', 'board:st:call', 'board:st:kick', 'board:st:drop']);
});

test('stacks: placing moves a player out of the old slot, replaced goes back to pool; auto-build by lanes', async () => {
  const { _test: st, io, createStack, placePlayer, findPlayer, autoBuild, loadStacks } = await import('../src/stacks.js');
  st.reset(); io.save = () => {};
  const a = createStack(); const b = createStack();
  placePlayer(a.id, 'mid', 'x');
  const r = placePlayer(a.id, 'mid', 'y');
  assert.equal(r.replaced, 'x');
  placePlayer(b.id, 'gold', 'y');
  assert.equal(loadStacks()[0].slots.mid, null);
  assert.deepEqual(findPlayer('y').stack.id, b.id);
  st.reset();
  const players = ['jungle', 'roam', 'mid', 'exp', 'gold', 'mid'].map((l, n) => ({ id: 'p' + n, rank: 100 - n, lanes: [l] }));
  const made = autoBuild(players);
  assert.equal(made.length, 1);
  assert.deepEqual(made[0].slots, { jungle: 'p0', roam: 'p1', mid: 'p2', exp: 'p3', gold: 'p4' });
});
