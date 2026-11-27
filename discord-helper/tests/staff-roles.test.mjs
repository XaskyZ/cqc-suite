/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
import test from 'node:test';
import assert from 'node:assert/strict';
import { Collection, PermissionsBitField, PermissionFlagsBits } from 'discord.js';
import {
  STAFF_GUILD_ID, STAFF_CHANNEL_ID, STAFF_ROLE_IDS,
  buildStaffPanel, buildStaffModal, changeStaffRole, handleStaffInteraction,
} from '../src/staff-roles.js';

function fixture() {
  const operations = [];
  const rank = position => ({ position, comparePositionTo: other => position - other.position });
  const role = { id: STAFF_ROLE_IDS[3], name: 'Тренер', ...rank(50), managed: false, permissions: new PermissionsBitField(0n), members: new Collection() };
  const makeMember = (id, position, permissions = 0n) => ({
    id, user: { id, username: id, bot: false }, permissions: new PermissionsBitField(permissions),
    roles: {
      highest: rank(position), cache: new Collection([['unrelated', { id: 'unrelated' }]]),
      add: async function (id) { operations.push(['add', id]); this.cache.set(id, role); },
      remove: async function (id) { operations.push(['remove', id]); this.cache.delete(id); },
    },
  });
  const actor = makeMember('manager', 80, PermissionFlagsBits.ManageRoles);
  const target = makeMember('player', 20);
  const bot = makeMember('bot', 100, PermissionFlagsBits.ManageRoles);
  const guild = {
    id: STAFF_GUILD_ID, ownerId: 'owner', roles: { cache: new Collection([[role.id, role]]), fetch: async () => {} },
    members: {
      me: bot,
      fetch: async ({ user }) => { if (user === actor.id) return actor; if (user === target.id) return target; throw new Error('Unknown Member'); },
      fetchMe: async () => bot,
    },
  };
  return { guild, actor, target, bot, role, operations };
}

test('staff assignments add/remove exactly one role, preserve other roles, and are idempotent', async () => {
  const ctx = fixture();
  assert.deepEqual(await changeStaffRole({ ...ctx, action: 'add' }), { changed: true });
  assert.ok(ctx.target.roles.cache.has('unrelated'));
  assert.deepEqual(await changeStaffRole({ ...ctx, action: 'add' }), { changed: false });
  assert.deepEqual(await changeStaffRole({ ...ctx, action: 'remove' }), { changed: true });
  assert.ok(ctx.target.roles.cache.has('unrelated'));
  assert.deepEqual(await changeStaffRole({ ...ctx, action: 'remove' }), { changed: false });
  assert.deepEqual(ctx.operations, [['add', ctx.role.id], ['remove', ctx.role.id]]);
});

test('staff role changes reject unauthorized actors, arbitrary roles, bots, and other guilds', async () => {
  for (const mutate of [
    c => { c.actor.permissions = new PermissionsBitField(0n); },
    c => { c.role.id = 'unlisted-admin-role'; },
    c => { c.role.managed = true; },
    c => { c.target.user.bot = true; },
    c => { c.guild.id = 'cqc'; },
    c => { c.bot.permissions = new PermissionsBitField(0n); },
    c => { c.role.position = 101; },
    c => { c.role.position = 81; },
    c => { c.target.roles.highest.position = 80; },
    c => { c.target.id = c.guild.ownerId; },
  ]) {
    const ctx = fixture();
    mutate(ctx);
    await assert.rejects(changeStaffRole({ ...ctx, action: 'add' }));
    assert.equal(ctx.operations.length, 0);
  }
});

test('privileged staff roles require owner even when actor is an administrator', async () => {
  const ctx = fixture();
  ctx.actor.permissions = new PermissionsBitField(PermissionFlagsBits.Administrator);
  ctx.role.permissions = new PermissionsBitField(PermissionFlagsBits.Administrator);
  await assert.rejects(changeStaffRole({ ...ctx, action: 'add' }), /владелец/);
  ctx.actor.id = ctx.guild.ownerId;
  assert.deepEqual(await changeStaffRole({ ...ctx, action: 'add' }), { changed: true });
});

test('Discord API failure propagates without reporting success', async () => {
  const ctx = fixture();
  ctx.target.roles.add = async () => { throw new Error('Missing Permissions'); };
  await assert.rejects(changeStaffRole({ ...ctx, action: 'add' }), /Missing Permissions/);
  assert.ok(!ctx.target.roles.cache.has(ctx.role.id));
});

test('panel and modal serialize with Russian labels, selected roles and no pings', () => {
  const ctx = fixture();
  ctx.role.members.set(ctx.target.id, ctx.target);
  const panel = buildStaffPanel(ctx.guild);
  assert.match(panel.embeds[0].toJSON().description, /Тренер.*<@player>/);
  assert.deepEqual(panel.allowedMentions, { parse: [] });
  assert.deepEqual(panel.components[0].toJSON().components.map(c => c.custom_id), ['staffroles:add', 'staffroles:remove']);
  for (const action of ['add', 'remove']) {
    const modal = buildStaffModal(action, [ctx.role]).toJSON();
    assert.equal(modal.custom_id, `staffroles:save:${action}`);
    assert.equal(modal.components.length, 2);
    assert.equal(modal.components[1].component.options[0].value, ctx.role.id);
  }
});

function interaction(ctx) {
  const replies = [];
  return {
    guild: ctx.guild, guildId: STAFF_GUILD_ID, channelId: STAFF_CHANNEL_ID,
    member: ctx.actor, user: ctx.actor.user, customId: 'staffroles:save:add',
    inGuild: () => true, isButton: () => false, isModalSubmit: () => true,
    fields: { getSelectedUsers: () => new Collection([[ctx.target.id, ctx.target.user]]), getStringSelectValues: () => [ctx.role.id] },
    deferReply: async function () { this.deferred = true; },
    reply: async value => replies.push(value), editReply: async value => replies.push(value), replies,
  };
}

test('submission refreshes actor permissions and rejects access revoked since opening modal', async () => {
  const ctx = fixture();
  const i = interaction(ctx);
  ctx.guild.members.fetch = async ({ user }) => user === ctx.actor.id
    ? { ...ctx.actor, permissions: new PermissionsBitField(0n) } : ctx.target;
  await handleStaffInteraction(i);
  assert.equal(ctx.operations.length, 0);
  assert.match(i.replies[0].content, /Управлять ролями/);
});

test('successful submission audits the exact role and refreshes the staff panel', async () => {
  const ctx = fixture();
  const i = interaction(ctx);
  const audited = [];
  let refreshed = 0;
  await handleStaffInteraction(i, {
    audit: async (...args) => audited.push(args), refresh: async () => { refreshed++; },
  });
  assert.equal(audited.length, 1);
  assert.equal(audited[0][2].id, ctx.target.id);
  assert.equal(audited[0][3].id, ctx.role.id);
  assert.equal(refreshed, 1);
  assert.match(i.replies[0].content, /✅.*Тренер.*назначена/);
  assert.deepEqual(i.replies[0].allowedMentions, { parse: [] });
});

test('audit/refresh errors report that role changed and explain secondary failures', async () => {
  const ctx = fixture();
  const i = interaction(ctx);
  await handleStaffInteraction(i, {
    audit: async () => { throw new Error('Audit unavailable'); },
    refresh: async () => { throw new Error('Refresh unavailable'); },
  });
  assert.ok(ctx.target.roles.cache.has(ctx.role.id));
  assert.match(i.replies[0].content, /✅/);
  assert.match(i.replies[0].content, /журнал/);
  assert.match(i.replies[0].content, /карточку/);
});

test('panel cannot be used from another channel or guild', async () => {
  for (const field of ['guildId', 'channelId']) {
    const ctx = fixture();
    const i = interaction(ctx);
    i[field] = 'elsewhere';
    await handleStaffInteraction(i);
    assert.equal(ctx.operations.length, 0);
    assert.match(i.replies[0].content, /только в штабе/);
  }
});
