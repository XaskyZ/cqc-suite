/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
import test from 'node:test';
import assert from 'node:assert/strict';
import { PermissionFlagsBits, PermissionsBitField } from 'discord.js';
import { announceCommands, buildAnnouncement, denyReason, internals } from '../src/announce.js';

test('command is staff-only by default and the modal fits Discord limits', () => {
  const json = announceCommands[0].toJSON();
  assert.equal(json.name, 'announce');
  assert.equal(json.default_member_permissions, String(PermissionFlagsBits.ManageMessages));
  const modal = internals.textModal('123').toJSON();
  assert.equal(modal.custom_id, 'announce:m:123');
  assert.ok(modal.title.length <= 45 && modal.components.length <= 5);
});

test('pings are opt-in: only the chosen role/@everyone can be pinged', () => {
  const plain = buildAnnouncement({ title: 'T', body: 'B' });
  assert.equal(plain.content, undefined);
  assert.deepEqual(plain.allowedMentions, { parse: [], roles: [], users: [] });

  const role = buildAnnouncement({ body: 'B', ping: { id: 'r1', role: true } });
  assert.equal(role.content, '<@&r1>');
  assert.deepEqual(role.allowedMentions.roles, ['r1']);

  const all = buildAnnouncement({ body: 'B', everyone: true, imageName: 'a.png' });
  assert.equal(all.content, '@everyone');
  assert.deepEqual(all.allowedMentions.parse, ['everyone']);
  assert.equal(all.embeds[0].toJSON().image.url, 'attachment://a.png');
});

test('posting needs send rights for both the member and the bot, @everyone needs its own right', () => {
  const perms = (...bits) => new PermissionsBitField(bits);
  const base = [PermissionFlagsBits.ViewChannel, PermissionFlagsBits.SendMessages, PermissionFlagsBits.EmbedLinks];
  const channel = (member, bot) => ({ permissionsFor: (who) => (who === 'bot' ? bot : member), toString: () => '#ch' });
  assert.equal(denyReason('m', channel(perms(...base), perms(...base)), { everyone: false, me: 'bot' }), null);
  assert.match(denyReason('m', channel(perms(), perms(...base)), { everyone: false, me: 'bot' }), /нет права писать/);
  assert.match(denyReason('m', channel(perms(...base), perms(...base)), { everyone: true, me: 'bot' }), /@everyone/);
  assert.match(denyReason('m', channel(perms(...base), perms()), { everyone: false, me: 'bot' }), /у бота/);
});

test('styles shape the card: color, emoji title, banner, bullets, progress bar, when, link button', () => {
  const { STYLES, progressBar, parseLink } = internals;
  assert.equal(progressBar(41, 50), '🟩🟩🟩🟩🟩🟩🟩🟩⬛⬛  **41 / 50**');
  assert.equal(progressBar(80, 50).startsWith('🟩'.repeat(10)), true);
  const msg = buildAnnouncement({
    style: 'recruit', title: '', body: 'Ищем игроков\n- голд\n• роум\n{3/5}', when: 'суббота 20:00',
    link: parseLink('https://example.com/form | Анкета'), server: { name: 'LIONES', iconURL: 'https://x/i.png' }, author: { name: 'kiyomi' },
  });
  const e = msg.embeds[0].toJSON();
  assert.equal(e.color, STYLES.recruit.color);
  assert.equal(e.title, '🤝 Открыт набор');
  assert.match(e.description, /^🔥 \*\*НАБОР ОТКРЫТ\*\* 🔥/);
  assert.match(e.description, /✅ голд\n✅ роум/);
  assert.match(e.description, /🟩🟩🟩🟩🟩🟩⬛⬛⬛⬛  \*\*3 \/ 5\*\*/);
  assert.equal(e.fields[0].value, 'суббота 20:00');
  assert.equal(e.footer.text, 'kiyomi • LIONES');
  const button = msg.components[0].toJSON().components[0];
  assert.equal(button.url, 'https://example.com/form');
  assert.equal(button.label, 'Анкета');
  assert.throws(() => parseLink('example.com'), /https/);
  assert.equal(parseLink(''), null);
  assert.equal(parseLink('https://a.b').label, 'Перейти');
  for (const key of Object.keys(STYLES)) assert.ok(internals.textModal('1', key).toJSON().title.length <= 45);
  assert.equal(internals.textModal('1').toJSON().components.length, 4);
});

test('panel: style buttons open a modal with channel, ping and link; only moderators can use it', async () => {
  const { buildAnnouncePanel, pingOptions } = await import('../src/announce.js');
  const panel = buildAnnouncePanel();
  const ids = panel.components.flatMap((r) => r.toJSON().components.map((c) => c.custom_id));
  assert.equal(ids.length, 8);
  assert.ok(ids.every((id) => /^announce:p:\w+$/.test(id)));
  assert.deepEqual(panel.allowedMentions, { parse: [] });

  const roles = new Map([
    ['g', { id: 'g', name: '@everyone', position: 0 }],
    ['bot', { id: 'bot', name: 'Bot', position: 9, managed: true }],
    ['king', { id: 'king', name: 'King', position: 5 }],
  ]);
  const guild = { id: 'g', roles: { cache: roles } };
  const opts = pingOptions(guild).map((o) => o.value);
  assert.deepEqual(opts, ['none', 'everyone', 'here', 'king']);

  const modal = internals.panelModal('giveaway', guild).toJSON();
  assert.equal(modal.custom_id, 'announce:pm:giveaway');
  assert.equal(modal.components.length, 5);
  assert.ok(modal.title.length <= 45);

  const calls = [];
  const base = { guild, reply: async (v) => calls.push(['reply', v]), showModal: async (v) => calls.push(['modal', v]) };
  await internals.onPanelButton({ ...base, member: { permissions: new PermissionsBitField(0n) } }, 'event');
  await internals.onPanelButton({ ...base, member: { permissions: new PermissionsBitField(PermissionFlagsBits.ManageMessages) } }, 'event');
  assert.deepEqual(calls.map(([k]) => k), ['reply', 'modal']);
});

test('@here is pinged like @everyone and needs the same right', () => {
  const msg = buildAnnouncement({ body: 'B', here: true });
  assert.equal(msg.content, '@here');
  assert.deepEqual(msg.allowedMentions.parse, ['everyone']);
  const perms = (...bits) => new PermissionsBitField(bits);
  const base = [PermissionFlagsBits.ViewChannel, PermissionFlagsBits.SendMessages, PermissionFlagsBits.EmbedLinks];
  const channel = { permissionsFor: () => perms(...base), toString: () => '#ch' };
  assert.match(denyReason('m', channel, { role: { name: 'King', mentionable: false }, me: 'bot' }), /King/);
  assert.equal(denyReason('m', channel, { role: { name: 'King', mentionable: true }, me: 'bot' }), null);
});

test('expired modal asks to run the command again', async () => {
  const calls = [];
  await internals.onModal({ reply: async (v) => calls.push(v) }, 'missing');
  assert.match(calls[0].content, /ещё раз/);
});
