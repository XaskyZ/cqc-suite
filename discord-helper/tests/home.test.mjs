/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
import test from 'node:test';
import assert from 'node:assert/strict';
import { EventEmitter } from 'node:events';
import { Collection } from 'discord.js';
import { homeScoped } from '../src/home.js';

function fakeClient() {
  const client = new EventEmitter();
  client.guilds = { cache: new Collection([['home', { id: 'home' }], ['other', { id: 'other' }]]), fetch: () => 'fetched' };
  client.user = { id: 'bot' };
  return client;
}

test('home-scoped modules ignore events from other servers', () => {
  const client = fakeClient();
  const seen = [];
  homeScoped(client, 'home').on('interactionCreate', (i) => seen.push(i.guildId));
  client.emit('interactionCreate', { guildId: 'home' });
  client.emit('interactionCreate', { guildId: 'other' });
  client.emit('voiceStateUpdate', { guild: { id: 'other' } });
  client.emit('interactionCreate', { guildId: null }); // ЛС — не серверное событие
  assert.deepEqual(seen, ['home', null]);
});

test('home-scoped modules see only the home server in guilds.cache', () => {
  const client = fakeClient();
  const scoped = homeScoped(client, 'home');
  assert.deepEqual([...scoped.guilds.cache.keys()], ['home']);
  assert.equal(scoped.guilds.fetch(), 'fetched');
  assert.equal(scoped.user.id, 'bot');
  assert.equal(client.guilds.cache.size, 2); // настоящий клиент не тронут
});
