/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
import test from 'node:test';
import assert from 'node:assert/strict';
import { heroBreakdown } from '../src/mlaccount.js';
import { heroesCommands, sortHeroes } from '../src/heroescard.js';

const h = (id, cnt, win, k, d, a, extra = {}) => ({ F_iHeroId: id, F_iTotalCnt: cnt, F_iWinCnt: win, F_iTotalKillNum: k, F_iTotalDeadNum: d, F_iTotalAssistNum: a, F_iMvpNum: 2, F_iAveHurt: 2500, F_iAveMoney: 600, F_iAveJoin: 650, ...extra });
const raw = { records: [{ stHeroStatistic: { F_mStatistic: {
  '0:2': { F_iBattleType: 2, F_iSeasonId: 0, F_mHero: { 1: h(1, 100, 60, 300, 200, 700), 2: h(2, 40, 18, 80, 90, 200) } },
  '42:0': { F_iBattleType: 0, F_iSeasonId: 42, F_mHero: { 1: h(1, 999, 500, 1, 1, 1) } }, // сумма режимов — игнор
  '42:1': { F_iBattleType: 1, F_iSeasonId: 42, F_mHero: { 3: h(3, 50, 25, 1, 1, 1) } }, // классика — игнор
  '42:2': { F_iBattleType: 2, F_iSeasonId: 42, F_mHero: { 1: h(1, 20, 14, 60, 30, 150), 2: h(2, 3, 3, 9, 0, 6), 9: h(9, 0, 0, 0, 0, 0) } },
} } }] };

test('hero breakdown is ranked-only, per season or all-time', () => {
  const s = heroBreakdown(raw);
  assert.equal(s.seasonId, 42);
  assert.deepEqual(s.heroes.map((x) => x.id).sort(), [1, 2]); // классика и 0 матчей отброшены
  const a = s.heroes.find((x) => x.id === 1);
  assert.equal(a.matches, 20);
  assert.equal(a.winrate, 0.7);
  assert.equal(a.kda, (60 + 150) / 30);
  assert.equal(a.damage, 25000);
  assert.equal(s.heroes.find((x) => x.id === 2).kda, 15); // без смертей — K+A
  const all = heroBreakdown(raw, { period: 'all' });
  assert.equal(all.heroes.find((x) => x.id === 1).matches, 100);
  assert.equal(heroBreakdown({ records: [] }), null);
});

test('sorting by winrate/KDA ignores heroes with too few matches', () => {
  const list = [{ id: 1, matches: 20, winrate: 0.7, kda: 7 }, { id: 2, matches: 3, winrate: 1, kda: 15 }, { id: 3, matches: 30, winrate: 0.5, kda: 3 }];
  assert.deepEqual(sortHeroes(list, 'matches').map((x) => x.id), [3, 1, 2]);
  assert.deepEqual(sortHeroes(list, 'winrate').map((x) => x.id), [1, 3]); // 3 матча — не в рейтинге
  assert.deepEqual(sortHeroes(list, 'kda').map((x) => x.id), [1, 3]);
});

test('command is /my-heroes with ru /мои-герои', () => {
  const j = heroesCommands[0].toJSON();
  assert.equal(j.name, 'my-heroes');
  assert.equal(j.name_localizations.ru, 'мои-герои');
});
