/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
import test from 'node:test';
import assert from 'node:assert/strict';
import { onProfileCommand, profileCommands, renderProfileCard } from '../src/profilecard.js';

test('profile command is /profile with ru localization /профиль', () => {
  const json = profileCommands[0].toJSON();
  assert.equal(json.name, 'profile');
  assert.equal(json.name_localizations.ru, 'профиль');
});

test('card renders a PNG even without stats or avatar (legacy profile)', async () => {
  const png = await renderProfileCard({ nick: 'Test', rank: 312, peak: 358, info: null, career: null, statsMode: null, at: Date.now() });
  assert.deepEqual([...png.subarray(0, 4)], [0x89, 0x50, 0x4e, 0x47]); // сигнатура PNG
});

test('command answers privately when the player has no profile', async () => {
  const replies = [];
  const user = { id: 'nobody-here', username: 'x' };
  await onProfileCommand({ options: { getUser: () => null }, user, reply: async (v) => replies.push(v) });
  assert.match(replies[0].content, /ещё нет профиля/);
  assert.ok(replies[0].flags);
});

test('text fallback recognises /profile and /профиль typed as a message', async () => {
  const { TEXT_PROFILE } = await import('../src/profilecard.js');
  const { TEXT_HEROES } = await import('../src/heroescard.js');
  for (const s of ['/profile @x', '/профиль <@1>', '!profile', '/Профиль']) assert.ok(TEXT_PROFILE.test(s), s);
  for (const s of ['/profiles', 'profile', 'мой /profile']) assert.ok(!TEXT_PROFILE.test(s), s);
  for (const s of ['/мои-герои @x', '!my-heroes', '/герои-игрока <@1> все']) assert.ok(TEXT_HEROES.test(s), s);
});

test('decorative nicknames are normalised and country codes spelled out', async () => {
  const { cleanName, countryName } = await import('../src/cardfonts.js');
  assert.equal(cleanName('ＨＵＭＡＮ'), 'HUMAN');
  assert.equal(cleanName('𝐔𝐌𝐁𝐑𝐄𝐋𝐋𝐀'), 'UMBRELLA');
  assert.equal(cleanName('花吹雪'), '花吹雪'); // иероглифы не трогаем — их рисует CJK-шрифт
  assert.equal(countryName('ID'), 'Индонезия');
  assert.equal(countryName('kz'), 'Казахстан');
  assert.equal(countryName('ZZ'), 'ZZ');
  assert.equal(countryName(null), null);
});

test('stale profile gets a visible refresh hint, a fresh one does not', async () => {
  const { refreshHint, needsRefresh } = await import('../src/profilecard.js');
  const stale = { statsMode: null, career: null };
  const fresh = { statsMode: 'ranked', career: { matches: 1 } };
  assert.ok(needsRefresh(stale));
  assert.ok(!needsRefresh(fresh));
  assert.match(refreshHint(stale, true), /Нажми \*\*🔄 Обновить ранг\*\* в <#1572334360378740751>/);
  assert.match(refreshHint(stale, false), /Пусть нажмёт/);
  assert.equal(refreshHint(fresh, true), undefined);
});

test('server place by current stars: only mythic members, ties share the place', async () => {
  const { serverPlace } = await import('../src/profilecard.js');
  const profiles = { a: { rank: 600 }, b: { rank: 500 }, c: { rank: 500 }, d: { rank: 300 }, gone: { rank: 900 }, low: { rank: 100 } };
  const here = (id) => id !== 'gone';
  assert.deepEqual(serverPlace('b', profiles, here), { place: 2, total: 4 });
  assert.deepEqual(serverPlace('c', profiles, here), { place: 2, total: 4 });
  assert.deepEqual(serverPlace('d', profiles, here), { place: 4, total: 4 });
  assert.equal(serverPlace('low', profiles, here), null);
});
