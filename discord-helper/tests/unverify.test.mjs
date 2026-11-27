/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
import test from 'node:test';
import assert from 'node:assert/strict';
import { Collection, PermissionsBitField, PermissionFlagsBits } from 'discord.js';
import { internals, loadProfiles, verifyCommands } from '../src/verify.js';

function fakeUnverify({ staff = true, roles = [] } = {}) {
  const calls = [];
  const cache = new Collection(roles.map((name, i) => [`r${i}`, { id: `r${i}`, name }]));
  const member = {
    nickname: 'Nick',
    roles: { cache, remove: async (ids) => calls.push(['remove', ids]) },
    setNickname: async (v) => calls.push(['nick', v]),
  };
  const interaction = {
    user: { id: 'staff', username: 'staff', toString: () => '<@staff>' },
    memberPermissions: new PermissionsBitField(staff ? PermissionFlagsBits.ManageRoles : 0n),
    options: { getUser: () => ({ id: 'target', toString: () => '<@target>' }), getString: () => 'аккаунт передан' },
    guild: { members: { fetch: async () => member }, channels: { cache: new Collection() } },
    reply: async (v) => calls.push(['reply', v]),
    deferReply: async () => { interaction.deferred = true; },
    editReply: async (v) => calls.push(['edit', v]),
  };
  return { interaction, calls };
}

test('unverify command is staff-only by default', () => {
  const json = verifyCommands[0].toJSON();
  assert.equal(json.name, 'unverify');
  assert.equal(json.default_member_permissions, String(PermissionFlagsBits.ManageRoles));
});

test('unverify drops account roles, nick and profile, keeps other roles', async (t) => {
  const profiles = loadProfiles();
  profiles.target = { roleId: 111, zoneId: 22, nick: 'Nick' };
  t.after(() => delete profiles.target);
  const save = await import('node:fs');
  t.mock.method(save.default, 'writeFileSync', () => {});
  t.mock.method(save.default, 'renameSync', () => {});
  const { interaction, calls } = fakeUnverify({ roles: ['✅ Проверен', 'Мифическая Слава', 'Тир A', 'MID', 'NEMRAX'] });
  await internals.onUnverify(interaction);
  assert.deepEqual(calls.find(([k]) => k === 'remove')[1], ['r0', 'r1', 'r2']);
  assert.deepEqual(calls.find(([k]) => k === 'nick'), ['nick', null]);
  assert.equal(profiles.target, undefined);
  assert.match(calls.at(-1)[1].content, /111 \(22\)/);
});

test('exempt player keeps «✅ Проверен» on unverify; exemption add/remove/list works', async (t) => {
  const { loadExempt } = await import('../src/verify.js');
  const fsMod = await import('node:fs');
  t.mock.method(fsMod.default, 'writeFileSync', () => {});
  t.mock.method(fsMod.default, 'renameSync', () => {});
  const exempt = loadExempt();
  t.after(() => { delete exempt.target; delete loadProfiles().target; });

  // add: исключение + роль возвращается
  const calls = [];
  const role = { id: 'v', name: '✅ Проверен' };
  const member = { roles: { cache: new Collection(), add: async (r) => calls.push(['add', r.id]) } };
  const sub = (name) => ({
    user: { id: 'staff', username: 'staff', toString: () => '<@staff>' },
    memberPermissions: new PermissionsBitField(PermissionFlagsBits.ManageRoles),
    options: { getSubcommand: () => name, getUser: () => ({ id: 'target', toString: () => '<@target>' }), getString: () => 'играет на чужом акке' },
    guild: { members: { fetch: async () => member }, roles: { cache: new Collection([['v', role]]) }, channels: { cache: new Collection() } },
    reply: async (v) => calls.push(['reply', v]),
  });
  await internals.onExempt(sub('add'));
  assert.equal(exempt.target.reason, 'играет на чужом акке');
  assert.deepEqual(calls[0], ['add', 'v']);

  // unverify не снимает «✅ Проверен» у исключения
  loadProfiles().target = { roleId: 1, zoneId: 2, nick: 'N' };
  const u = fakeUnverify({ roles: ['✅ Проверен', 'Мифическая Слава'] });
  await internals.onUnverify(u.interaction);
  assert.deepEqual(u.calls.find(([k]) => k === 'remove')[1], ['r1']);
  assert.match(u.calls.at(-1)[1].content, /оставлен/);

  await internals.onExempt(sub('list'));
  assert.match(calls.at(-1)[1].content, /<@target>/);
  await internals.onExempt(sub('remove'));
  assert.equal(exempt.target, undefined);
});

test('unverify archives the profile and reverify restores it; a taken account blocks the restore', async (t) => {
  const { removeProfile, restoreProfile } = await import('../src/verify.js');
  const fsMod = await import('node:fs');
  t.mock.method(fsMod.default, 'writeFileSync', () => {});
  t.mock.method(fsMod.default, 'renameSync', () => {});
  const profiles = loadProfiles();
  t.after(() => { delete profiles.a; delete profiles.b; restoreProfile('a'); delete profiles.a; });

  profiles.a = { roleId: 7, zoneId: 8, nick: 'A', rank: 200 };
  assert.equal(removeProfile('a', { by: 'staff' }).nick, 'A');
  assert.equal(profiles.a, undefined);

  profiles.b = { roleId: 7, zoneId: 8, nick: 'B' }; // аккаунт занял другой
  assert.throws(() => restoreProfile('a'), /<@b>/);
  delete profiles.b;

  assert.equal(restoreProfile('a').nick, 'A');
  assert.equal(profiles.a.rank, 200);
  assert.equal(restoreProfile('a'), null); // архив пуст
});

test('non-staff cannot unverify', async () => {
  const { interaction, calls } = fakeUnverify({ staff: false });
  await internals.onUnverify(interaction);
  assert.deepEqual(calls.map(([k]) => k), ['reply']);
});
