/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
import test from 'node:test';
import assert from 'node:assert/strict';
import { PermissionsBitField } from 'discord.js';
import { buildVerifyPanel, internals } from '../src/verify.js';

test('verify panel has confirm, refresh and help buttons', () => {
  const ids = buildVerifyPanel().components[0].toJSON().components.map((c) => c.custom_id);
  assert.deepEqual(ids, ['verify:start', 'verify:refresh', 'verify:help']);
});

test('help modal fits Discord limits', () => {
  const m = internals.helpModal().toJSON();
  assert.equal(m.custom_id, 'verify:m:help');
  assert.ok(m.title.length <= 45 && m.components.length <= 5);
  for (const c of m.components) assert.ok(c.label.length <= 45, c.label);
});

test('only staff can let a member in manually', async () => {
  const replies = [];
  const interaction = {
    member: { permissions: new PermissionsBitField(0n) },
    reply: async (v) => replies.push(v),
  };
  await internals.onButton(interaction, 'manual', ['123']);
  assert.match(replies[0].content, /только штаб/);
});

test('help button respects cooldown', async () => {
  internals.lastHelp.set('u1', Date.now());
  const replies = [];
  await internals.onButton({ user: { id: 'u1' }, reply: async (v) => replies.push(v) }, 'help', []);
  assert.match(replies[0].content, /уже отправлено/);
  internals.lastHelp.clear();
});

test('«Обновить ранг» sends the code to the saved account without asking for the ID', async () => {
  const { loadProfiles } = await import('../src/verify.js');
  const profiles = loadProfiles();
  profiles.u9 = { roleId: 907935784, zoneId: 12593, nick: 'Arcane' };
  const sent = [];
  const realSend = internals.api.sendCode;
  internals.api.sendCode = async (r, z) => { sent.push([r, z]); };
  internals.lastCode.clear();
  const calls = [];
  const log = console.log; console.log = () => {};
  try {
    await internals.onButton({ user: { id: 'u9', username: 'arc' }, deferReply: async () => {}, editReply: async (v) => calls.push(v), showModal: async (m) => calls.push(['modal', m]) }, 'refresh', []);
  } finally {
    console.log = log; internals.api.sendCode = realSend; delete profiles.u9; internals.lastCode.clear();
  }
  assert.deepEqual(sent, [[907935784, 12593]]);
  assert.match(calls[0].content, /907935784 \(12593\)/);
});

test('account parsing forgives ID and server pasted together, explains a missing server', async () => {
  const { parseAccount } = await import('../src/verify.js');
  assert.deepEqual(parseAccount('1769267400', '18531'), { roleId: 1769267400, zoneId: 18531 });
  assert.deepEqual(parseAccount('1769267400 (18531)', 'asia'), { roleId: 1769267400, zoneId: 18531 });
  assert.deepEqual(parseAccount('ID: 1769267400', '(18531)'), { roleId: 1769267400, zoneId: 18531 });
  assert.throws(() => parseAccount('1769267400', 'Азия'), /в скобках/);
  assert.throws(() => parseAccount('ник', '1234'), /игровой ID/);
});
