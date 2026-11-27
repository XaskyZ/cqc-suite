/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
import test from 'node:test';
import assert from 'node:assert/strict';
import { Collection, PermissionsBitField } from 'discord.js';
import { internals } from '../src/manager.js';
import { isOrgManager, loadRoster, MANAGER_ROLE_ID } from '../src/roster.js';

const { panelPayload, guidePayload, onButton, onSelect, onModal, statsText, absencesText, playerText } = internals;

function seed() {
  const data = loadRoster();
  data.maxAbsences = 5;
  data.teams = {
    alpha: { name: 'Alpha', emoji: '🔥', color: 0xff0000, roleId: '11', captainRoleId: '12', captainId: 'cap', slots: { jungle: 'cap', roam: null, mid: 'mid', exp: null, gold: null }, subs: ['sub'] },
    beta: { name: 'Beta', emoji: '🌟', color: 0x00ff00, roleId: '21', captainRoleId: '22', captainId: null, slots: { jungle: null, roam: null, mid: null, exp: null, gold: null }, subs: [] },
  };
  data.absences = { mid: [{ at: '2026-11-01T10:00:00.000Z', reason: 'проспал', by: 'cap', team: 'alpha' }] };
  return data;
}

function fakeInteraction() {
  const calls = [];
  const roles = new Collection([['1550878281325355048', { id: '1550878281325355048', name: 'Тренер' }], ['1550878259544195162', { id: '1550878259544195162', name: 'Аналитик' }]]);
  return {
    calls, guild: { id: '1536414064270639294', roles: { cache: roles } }, user: { id: 'mgr' },
    reply: async (v) => calls.push(['reply', v]), showModal: async (v) => calls.push(['modal', v.toJSON()]), update: async (v) => calls.push(['update', v]),
  };
}

test('manager role and administrators may use the panel, others may not', () => {
  const member = (perms, roleIds) => ({ permissions: new PermissionsBitField(perms), roles: { cache: new Collection(roleIds.map((id) => [id, { id }])) } });
  assert.ok(isOrgManager(member(0n, [MANAGER_ROLE_ID])));
  assert.ok(isOrgManager(member(PermissionsBitField.Flags.Administrator, [])));
  assert.ok(!isOrgManager(member(PermissionsBitField.Flags.ManageRoles, ['other'])));
});

test('panel serializes with four button rows, unique ids and no pings', () => {
  seed();
  const panel = panelPayload();
  const rows = panel.components.map((r) => r.toJSON().components);
  assert.equal(rows.length, 4);
  const ids = rows.flat().map((c) => c.custom_id);
  assert.equal(new Set(ids).size, ids.length);
  assert.ok(ids.includes('mgr:create') && ids.includes('mgr:guide'));
  assert.match(JSON.stringify(panel.embeds[0].toJSON()), /Панель менеджера организации/);
  assert.deepEqual(panel.allowedMentions, { parse: [] });
});

test('every panel button answers with a valid modal or an ephemeral reply', async () => {
  seed();
  const ids = panelPayload().components.flatMap((r) => r.toJSON().components.map((c) => c.custom_id.split(':')[1]));
  for (const id of ids.filter((x) => !['refresh', 'free'].includes(x))) {
    const i = fakeInteraction();
    await onButton(i, id);
    assert.equal(i.calls.length, 1, id);
    const [kind, value] = i.calls[0];
    if (kind === 'modal') {
      assert.equal(value.custom_id, `mgr:m:${id}`);
      assert.ok(value.components.length >= 1 && value.components.length <= 5, id);
      assert.ok(value.title.length <= 45, id);
    } else {
      assert.ok(value.flags, id);
      for (const row of value.components ?? []) row.toJSON();
      for (const embed of value.embeds ?? []) embed.toJSON();
    }
  }
});

test('team picker offers the roster controls of the chosen team', async () => {
  seed();
  const i = fakeInteraction();
  i.values = ['alpha'];
  await onSelect(i, 'pickteam');
  const ids = i.calls[0][1].components.flatMap((r) => r.toJSON().components.map((c) => c.custom_id));
  assert.deepEqual(ids, ['edit', 'subs', 'captain', 'settings', 'absent', 'undo', 'reset', 'delete'].map((a) => `roster:${a}:alpha`));
});

test('guide has a page for every section', () => {
  const first = guidePayload();
  const options = first.components[0].toJSON().components[0].options;
  assert.ok(options.length >= 5);
  for (const { value } of options) {
    const page = guidePayload(value);
    assert.ok(page.embeds[0].toJSON().description.length > 50);
    assert.ok(page.components[0].toJSON().components[0].options.find((o) => o.value === value).default);
  }
});

test('summaries report vacancies, missing captains and absences', () => {
  const data = seed();
  assert.match(statsText(data), /Alpha.*2\/5/);
  assert.match(statsText(data), /⚠️ нет/);
  assert.match(absencesText(data), /<@mid> — \*\*1\/5\*\*.*проспал/);
  const card = playerText(data, null, 'cap');
  assert.match(card, /Alpha.*Лес, капитан/);
  assert.match(playerText(data, null, 'nobody'), /без состава/);
});

test('forms without a player field are processed instead of failing on it', async () => {
  const replies = [];
  const fields = {
    fields: new Collection([['max', { value: 'abc' }]]),
    getTextInputValue: () => 'abc',
    getSelectedUsers: (id) => { throw new Error(`Required field with custom id "${id}" not found.`); },
  };
  await onModal({
    guild: {}, fields, user: { displayAvatarURL: () => 'https://example.com/a.png' }, member: { displayName: 'Менеджер' },
    deferReply: async () => {}, editReply: async (payload) => replies.push(payload),
  }, 'limit');
  assert.match(replies[0].content, /от 1 до 20/);
});
