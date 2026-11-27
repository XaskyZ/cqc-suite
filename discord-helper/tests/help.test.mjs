/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
import test from 'node:test';
import assert from 'node:assert/strict';
import { helpCommands, helpEmbed } from '../src/help.js';

test('help command is /help with ru /помощь', () => {
  const j = helpCommands[0].toJSON();
  assert.equal(j.name, 'help');
  assert.equal(j.name_localizations.ru, 'помощь');
});

test('help embed fits Discord limits; admin section only for admins', () => {
  for (const admin of [false, true]) {
    const j = helpEmbed({ admin }).toJSON();
    const total = (j.title?.length ?? 0) + (j.description?.length ?? 0) + (j.footer?.text.length ?? 0)
      + j.fields.reduce((n, f) => n + f.name.length + f.value.length, 0);
    assert.ok(total <= 6000, `total ${total}`);
    for (const f of j.fields) assert.ok(f.value.length <= 1024, f.name);
    assert.equal(j.fields.some((f) => f.name.includes('Для админов')), admin);
  }
});
