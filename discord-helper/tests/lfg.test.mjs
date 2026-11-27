/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
import test from 'node:test';
import assert from 'node:assert/strict';
import { _test, lfgCard, pingWait, PING_COOLDOWN_MS, SEARCH_WORDS } from '../src/lfg.js';

test('search words match Russian and English, not inside other words', () => {
  for (const s of ['@ROAM slot', 'ищу мид', 'го ранкед', 'Нужен танк', 'слот на 3', 'Пыл сыгетын роумермын, мидер или лесник керек', '+2 в фулл', 'lfg mid']) assert.ok(SEARCH_WORDS.test(s), s);
  for (const s of ['Бля не боп кетты', 'гоу', 'привет всем', 'хаха лол', 'говорю же']) assert.ok(!SEARCH_WORDS.test(s), s);
});

test('same role from the same person is pinged at most once per cooldown', () => {
  _test.lastPing.clear();
  const t = 1_000_000;
  assert.equal(pingWait('u', ['roam'], t), 0);
  assert.ok(pingWait('u', ['roam'], t + 60_000) > 0);
  assert.equal(pingWait('u', ['mid'], t + 60_000), 0); // другая роль — можно
  assert.equal(pingWait('u', ['roam'], t + PING_COOLDOWN_MS + 1), 0);
});

test('card shows rank, lanes, voice with join link and a «found» button, without pings', () => {
  const member = { id: 'u1', displayName: 'Raylan', displayAvatarURL: () => null };
  const voice = { id: 'v1', name: '🔊┃5 FULL #1', userLimit: 5, members: { size: 3 } };
  const card = lfgCard({ member, roles: [{ name: 'ROAM' }], text: '<@&123> slot ранкед', profile: { rank: 186, lanes: ['mid', 'gold'] }, voice, guildId: 'g' });
  const e = card.embeds[0].toJSON();
  assert.match(e.description, /Ищет: \*\*ROAM\*\*/);
  assert.match(e.description, /Мифическая Слава/);
  assert.match(e.description, /Мид, Голд/);
  assert.match(e.description, /3\/5/);
  assert.ok(!e.description.includes('ранкед')); // текст поиска не дублируется
  const buttons = card.components[0].toJSON().components;
  assert.equal(buttons[0].custom_id, 'lfg:done:u1');
  assert.equal(buttons[1].url, 'https://discord.com/channels/g/v1');
  assert.deepEqual(card.allowedMentions, { parse: [] });
});
