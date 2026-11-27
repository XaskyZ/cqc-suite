/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
import test from 'node:test';
import assert from 'node:assert/strict';
import { Collection, PermissionsBitField } from 'discord.js';
import { internals } from '../src/captain.js';
import { loadRoster, MANAGER_ROLE_ID } from '../src/roster.js';

const { panelPayload, guidePayload, absencesText, canUse, onButton } = internals;

function seed() {
  const data = loadRoster();
  data.maxAbsences = 5;
  data.teams = {
    alpha: { name: 'Alpha', emoji: '🔥', color: 0xff0000, roleId: '11', captainRoleId: '12', captainId: 'cap', slots: { jungle: 'cap', roam: null, mid: 'mid', exp: null, gold: null }, subs: ['sub'] },
  };
  data.absences = { mid: [{ at: '2026-11-01T10:00:00.000Z', reason: 'проспал', by: 'cap', team: 'alpha' }] };
  return data;
}

const member = (id, perms = 0n, roleIds = []) => ({ id, permissions: new PermissionsBitField(perms), roles: { cache: new Collection(roleIds.map((r) => [r, { id: r }])) } });

test('captain panel is for the team captain, the manager and admins only', () => {
  const { alpha } = seed().teams;
  assert.ok(canUse(member('cap'), alpha));
  assert.ok(canUse(member('x', 0n, [MANAGER_ROLE_ID]), alpha));
  assert.ok(canUse(member('x', PermissionsBitField.Flags.Administrator), alpha));
  assert.ok(!canUse(member('mid'), alpha));
});

test('captain panel serializes with the roster, unique button ids and no pings', () => {
  const panel = panelPayload(seed(), 'alpha');
  const ids = panel.components.flatMap((r) => r.toJSON().components.map((c) => c.custom_id));
  assert.equal(new Set(ids).size, ids.length);
  assert.ok(ids.includes('roster:edit:alpha') && ids.includes('cap:prak:alpha') && ids.includes('cap:guide:alpha'));
  const embed = JSON.stringify(panel.embeds[0].toJSON());
  assert.match(embed, /Панель капитана/);
  assert.match(embed, /вакансий: 3/);
  assert.match(embed, /пропуски 1\/5/);
  assert.deepEqual(panel.allowedMentions, { parse: [] });
});

test('captain buttons answer with a valid modal or an ephemeral reply', async () => {
  const data = seed();
  for (const action of ['prak', 'announce', 'ask', 'abs', 'guide']) {
    const calls = [];
    await onButton({ reply: async (v) => calls.push(['reply', v]), showModal: async (v) => calls.push(['modal', v.toJSON()]) }, action, 'alpha');
    assert.equal(calls.length, 1, action);
    const [kind, value] = calls[0];
    if (kind === 'modal') {
      assert.equal(value.custom_id, `cap:m:${action}:alpha`);
      assert.ok(value.title.length <= 45 && value.components.length <= 5, action);
    } else {
      assert.ok(value.flags, action);
      for (const embed of value.embeds ?? []) embed.toJSON();
    }
  }
  assert.match(absencesText(data, data.teams.alpha), /1\/5.*проспал/);
  guidePayload(data.teams.alpha).embeds[0].toJSON();
});

test('prak modal offers the other CQC teams (not your own) plus «another team»', async () => {
  const data = seed();
  data.teams.beta = { name: 'Beta', emoji: '⚡', color: 0x00ff00, roleId: '21', captainRoleId: '22', captainId: 'capb', slots: { jungle: 'capb', roam: null, mid: null, exp: null, gold: null }, subs: [] };
  const calls = [];
  await onButton({ reply: async (v) => calls.push(v), showModal: async (v) => calls.push(v.toJSON()) }, 'prak', 'alpha');
  const select = calls[0].components.map((c) => c.component).find((c) => c.custom_id === 'rival_team');
  assert.deepEqual(select.options.map((o) => o.value), ['beta', '__other']);
  assert.equal(calls[0].components.find((c) => c.component.custom_id === 'rival').component.required, false);
});

test('only the invited team captain (or management) may answer a prak invite', () => {
  const data = seed();
  data.teams.beta = { name: 'Beta', captainId: 'capb', slots: {}, subs: [] };
  // кнопки приглашения: cap:prakok:<команда соперника>:<пригласившая> — права проверяются по команде соперника
  assert.ok(canUse(member('capb'), data.teams.beta));
  assert.ok(!canUse(member('cap'), data.teams.beta)); // капитан пригласившей команды не может принять за соперника
  assert.ok(canUse(member('x', PermissionsBitField.Flags.Administrator), data.teams.beta));
});
