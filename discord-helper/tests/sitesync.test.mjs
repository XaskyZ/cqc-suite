/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
import test from 'node:test';
import assert from 'node:assert/strict';
import { Collection } from 'discord.js';
import { _test } from '../src/sitesync.js';

const member = (id, name, agent = false, bot = false) => ({ id, displayName: name, user: { bot, username: name }, roles: { cache: new Collection(agent ? [['fa', { name: 'Фри агент' }]] : []) } });

test('players for the site: verified members + unverified free agents, lanes filtered', () => {
  const members = new Collection([
    ['a', member('a', 'Soni (Soni)')], ['b', member('b', 'Agent', true)], ['c', member('c', 'Nobody')], ['x', member('x', 'Bot', false, true)],
  ]);
  const profiles = { a: { nick: 'Soni', rank: 260, peak: 280, lanes: ['mid', 'bad'] } };
  const out = _test.playersPayload(members, profiles);
  assert.deepEqual(out.map((p) => p.discord_id), ['a', 'b']);
  assert.deepEqual(out[0], { discord_id: 'a', nick: 'Soni', rank: 260, peak: 280, lanes: ['mid'], free_agent: false });
  assert.equal(out[1].nick, 'Agent');
  assert.equal(out[1].free_agent, true);
});

test('site team ↔ local roster: diff ignores subs order, detects slot/captain changes', () => {
  const local = { captainId: 'c', slots: { jungle: 'j', roam: null, mid: 'm', exp: null, gold: null }, subs: ['s1', 's2'] };
  const same = { captain_discord_id: 'c', slots: { jungle: 'j', mid: 'm' }, subs: ['s2', 's1'] };
  assert.equal(_test.differs(local, same), false);
  assert.equal(_test.differs(local, { ...same, slots: { jungle: 'j', mid: 'other' } }), true);
  assert.equal(_test.differs(local, { ...same, captain_discord_id: null }), true);
  assert.deepEqual(_test.fromSite({ slots: { gold: 'g' }, subs: [null, 'x'], captain_discord_id: null }).subs, ['x']);
});

test('players in team rosters are sent even without verification', () => {
  const members = new Collection([['r', member('r', 'RosterGuy')], ['n', member('n', 'Nobody')]]);
  const out = _test.playersPayload(members, {}, new Set(['r']));
  assert.deepEqual(out, [{ discord_id: 'r', nick: 'RosterGuy', rank: null, peak: null, lanes: [], free_agent: false }]);
});
