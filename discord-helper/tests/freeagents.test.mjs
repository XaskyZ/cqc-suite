/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
import test from 'node:test';
import assert from 'node:assert/strict';
import { Collection, PermissionsBitField } from 'discord.js';
import { buildFormPanel, buildFreeAgentPanel, buildRatingPanel, FREE_AGENT_ROLE, internals, MANAGER_ROLE } from '../src/freeagents.js';
import { rankName, summarizeCareer } from '../src/mlaccount.js';

const { onButton, onModal, ratingModal, parseScores, summaryText, loadStore, io } = internals;
io.save = () => {}; // тесты не пишут в data/

function fake({ hasRole = false, withRole = true, manager = false } = {}) {
  const role = { id: 'fa', name: FREE_AGENT_ROLE };
  const calls = [];
  const held = [...(hasRole ? [[role.id, role]] : []), ...(manager ? [['mgr', { id: 'mgr', name: MANAGER_ROLE }]] : [])];
  const interaction = {
    user: { id: 'actor', username: 'actor' },
    guild: {
      roles: { cache: new Collection(withRole ? [[role.id, role]] : []) },
      channels: { cache: new Collection() },
    },
    member: {
      displayName: 'Actor',
      permissions: new PermissionsBitField(0n),
      roles: {
        cache: new Collection(held),
        add: async (r) => calls.push(['add', r.id]),
        remove: async (r) => calls.push(['remove', r.id]),
      },
    },
    reply: async (v) => calls.push(['reply', v]),
    showModal: async (v) => calls.push(['modal', v.toJSON()]),
  };
  return { interaction, calls };
}

const fields = (values) => ({
  getSelectedUsers: () => new Collection([[values.player, {}]]),
  getTextInputValue: (id) => values[id] ?? '',
  getStringSelectValues: () => [values.verdict],
});

test('panels serialize with unique button ids and no pings', () => {
  for (const [panel, expected] of [
    [buildFreeAgentPanel(), ['freeagent:form', 'freeagent:leave']],
    [buildRatingPanel(), ['freeagent:rate', 'freeagent:summary']],
  ]) {
    const ids = panel.components.flatMap((r) => r.toJSON().components.map((c) => c.custom_id));
    assert.deepEqual(ids, expected);
    panel.embeds[0].toJSON();
    assert.deepEqual(panel.allowedMentions, { parse: [] });
  }
});

test('join (old panels) never grants the role directly', async () => {
  const fresh = fake();
  await onButton(fresh.interaction, 'join');
  assert.ok(!fresh.calls.some(([kind]) => kind === 'add'));
});

test('leave removes the role only from a free agent', async () => {
  const agent = fake({ hasRole: true });
  await onButton(agent.interaction, 'leave');
  assert.deepEqual(agent.calls[0], ['remove', 'fa']);

  const stranger = fake();
  await onButton(stranger.interaction, 'leave');
  assert.deepEqual(stranger.calls.map(([kind]) => kind), ['reply']);
});

test('missing role is reported instead of silently doing nothing', async () => {
  const { interaction } = fake({ withRole: false });
  await assert.rejects(onButton(interaction, 'leave'), /нет роли/);
});

test('rating modal fits Discord limits and opens only for agent managers', async () => {
  const modal = ratingModal().toJSON();
  assert.equal(modal.custom_id, 'freeagent:m:rate');
  assert.ok(modal.title.length <= 45 && modal.components.length <= 5);
  for (const c of modal.components) assert.ok(c.label.length <= 45, c.label);

  const manager = fake({ manager: true });
  await onButton(manager.interaction, 'rate');
  assert.equal(manager.calls[0][0], 'modal');

  const stranger = fake();
  await onButton(stranger.interaction, 'rate');
  assert.equal(stranger.calls[0][0], 'reply');
  assert.ok(stranger.calls[0][1].flags);
});

const PROFILE = {
  info: { name: 'Tester', avatar: 'https://example.com/a.jpg', level: 80, rank_level: 97, history_rank_level: 386, reg_country: 'KZ' },
  career: {
    matches: 5000, wins: 3000, winrate: 0.6, seasons: 15, heroCount: 100,
    topHeroes: [{ id: 1, name: 'Клауд', matches: 500, wins: 300, winrate: 0.6 }],
    season: {
      id: 42, matches: 200, wins: 120, winrate: 0.6, kills: 3, deaths: 4, assists: 10, kda: 3.2,
      mvp: 30, penta: 1, minutes: 12, damage: 25000, damageTaken: 80000, gold: 6000, participation: 66, heroCount: 20,
      topHeroes: [{ id: 1, name: 'Клауд', role: 4, matches: 50, winrate: 0.6 }, { id: 2, name: '#2', role: null, matches: 10, winrate: 0.4 }],
    },
  },
};

function formFake(values) {
  const sent = [];
  const channel = {
    id: 'forms', name: '🗂️・анкеты-игроков', isTextBased: () => true, isVoiceBased: () => false,
    send: async (v) => { sent.push(v); return { id: `m${sent.length}`, channelId: 'forms', url: 'https://discord.test/m' }; },
  };
  const f = fake();
  f.interaction.guild.channels.cache = new Collection([[channel.id, channel]]);
  f.interaction.channel = channel;
  f.interaction.fields = { getTextInputValue: (id) => values[id] ?? '' };
  f.interaction.deferReply = async () => { f.interaction.deferred = true; };
  f.interaction.editReply = async (v) => f.calls.push(['edit', v]);
  return { ...f, sent };
}

test('form modal fits Discord limits and asks only about the player', () => {
  const panel = buildFormPanel();
  assert.deepEqual(panel.components[0].toJSON().components.map((c) => c.custom_id), ['freeagent:form', 'freeagent:leave']);
  const modal = internals.aboutModal().toJSON();
  assert.equal(modal.custom_id, 'freeagent:m:quick');
  assert.ok(modal.title.length <= 45 && modal.components.length <= 5);
  for (const c of modal.components) assert.ok(c.label.length <= 45, c.label);
  assert.ok(!JSON.stringify(modal).includes('vc'));
});

// Реальная форма GMS: records[0].stHeroStatistic.F_mStatistic["сезон:режим"].F_mHero["id"].
const hero = (id, cnt, win) => ({ F_iHeroId: id, F_iTotalCnt: cnt, F_iWinCnt: win });
const gmsRaw = (slices) => ({ records: [{ stHeroStatistic: { F_mStatistic: slices } }] });

test('career summary is ranked-only: ignores the all-mode total and other modes', () => {
  const raw = gmsRaw({
    '0:0': { F_iBattleType: 0, F_iSeasonId: 0, F_mHero: { 1: hero(1, 80, 48), 2: hero(2, 200, 120) } }, // сумма всех режимов
    '0:1': { F_iBattleType: 1, F_iSeasonId: 0, F_mHero: { 2: hero(2, 80, 48) } }, // классика
    '0:2': { F_iBattleType: 2, F_iSeasonId: 0, F_mHero: { 1: hero(1, 50, 30), 2: hero(2, 120, 72), 3: hero(3, 0, 0) } }, // ранкед
    '30:2': { F_iBattleType: 2, F_iSeasonId: 30, F_mHero: { 2: hero(2, 60, 40) } },
    '31:0': { F_iBattleType: 0, F_iSeasonId: 31, F_mHero: { 1: hero(1, 15, 8) } },
    '31:2': { F_iBattleType: 2, F_iSeasonId: 31, F_mHero: { 1: hero(1, 10, 5) } },
  });
  const c = summarizeCareer(raw, { heroInfo: (id) => ({ 1: { name: 'Клауд', role: 4 }, 2: { name: 'Фанни', role: 3 } }[id]) });
  assert.equal(c.matches, 170); // только ранкед за всё время (0:2)
  assert.equal(c.wins, 102);
  assert.equal(c.winrate, 0.6);
  assert.equal(c.seasons, 2); // ранкед-сезоны 30 и 31
  assert.equal(c.heroCount, 2); // герой без матчей отброшен
  assert.deepEqual(c.topHeroes.map((h) => h.name), ['Фанни', 'Клауд']);
  assert.equal(c.season.id, 31);
  assert.equal(c.season.matches, 10); // только 31:2, без 31:0 — нет двойного счёта
  assert.equal(c.season.topHeroes[0].name, 'Клауд');
  assert.equal(c.season.topHeroes[0].role, 4);
});

test('season block counts only ranked matches with averaged metrics', () => {
  const h = (id, cnt, win, dmg) => ({ F_iHeroId: id, F_iTotalCnt: cnt, F_iWinCnt: win, F_iTotalKillNum: cnt * 2, F_iTotalDeadNum: cnt * 3, F_iTotalAssistNum: cnt * 9, F_iMvpNum: 1, F_iAveHurt: dmg, F_iAveJoin: 600 });
  const raw = gmsRaw({
    '42:0': { F_iBattleType: 0, F_iSeasonId: 42, F_mHero: { 1: h(1, 100, 54, 2600) } },
    '42:1': { F_iBattleType: 1, F_iSeasonId: 42, F_mHero: { 1: h(1, 40, 24, 2000) } },
    '42:2': { F_iBattleType: 2, F_iSeasonId: 42, F_mHero: { 1: h(1, 60, 30, 3000) } },
  });
  const s = summarizeCareer(raw).season;
  assert.equal(s.id, 42);
  assert.equal(s.matches, 60);
  assert.equal(s.wins, 30);
  assert.equal(s.mvp, 1);
  assert.equal(Math.round(s.kda * 100), Math.round(((2 + 9) / 3) * 100)); // (K+A)/D
  assert.equal(s.damage, 30000); // средний урон ранкеда ×10
  assert.equal(Math.round(s.participation), 60); // 600 / 10
});

test('career summary falls back to the richest ranked slice when no all-time total, names default to #id', () => {
  const raw = gmsRaw({ '30:2': { F_iBattleType: 2, F_iSeasonId: 30, F_mHero: { 7: hero(7, 20, 10) } } });
  const c = summarizeCareer(raw);
  assert.equal(c.matches, 20);
  assert.equal(c.topHeroes[0].name, '#7');
});

test('career summary returns null when there is no ranked data', () => {
  assert.equal(summarizeCareer(null), null);
  assert.equal(summarizeCareer({ data: { foo: 1 } }), null);
  assert.equal(summarizeCareer(gmsRaw({ '30:1': { F_iBattleType: 1, F_iSeasonId: 30, F_mHero: { 1: hero(1, 9, 5) } } })), null);
  assert.equal(summarizeCareer(gmsRaw({ '0:2': { F_iBattleType: 2, F_iSeasonId: 0, F_mHero: { 1: hero(1, 0, 0) } } })), null);
});

test('form is built from the verification profile, posted only to managers, grants the role once', async (t) => {
  const { loadProfiles } = await import('../src/verify.js');
  const profiles = loadProfiles(); // кэш в памяти, в файл не пишем
  profiles.actor = { roleId: 123456789, zoneId: 1234, info: PROFILE.info, career: PROFILE.career, statsMode: 'ranked', needsRefresh: false, at: Date.now() };
  t.after(() => delete profiles.actor);
  const store = loadStore();
  store.forms = {};

  const f = formFake({ age: '19', online: 'вечером', exp: '', want: 'турниры' });
  await onModal(f.interaction, 'quick');
  assert.equal(f.sent.length, 1);
  assert.deepEqual(f.sent[0].allowedMentions, { parse: [] });
  const card = JSON.stringify(f.sent[0].embeds[0].toJSON());
  for (const part of ['Tester', '123456789 (1234)', 'Эпик II · 3★', 'Мифический Бессмертный · 250★', 'Сезон 42', 'Матчей: **200**', 'KDA **3.2**', 'урон ~25k', 'Клауд', '50 игр, 60%', '#2', 'вечером', 'турниры']) {
    assert.ok(card.includes(part), part);
  }
  assert.equal(store.forms.actor.messageId, 'm1');
  assert.equal(store.forms.actor.rank, 97);
  assert.match(f.calls.at(-1)[1].content, /только менеджеры/);
  // Анкета = вход в фри агенты: роль выдана один раз.
  assert.deepEqual(f.calls.filter(([k]) => k === 'add'), [['add', 'fa']]);
  assert.match(f.calls.at(-1)[1].content, /Ты фри агент/);

  // Без канала менеджеров анкета не уходит в общий канал.
  const lost = formFake({ age: '19', online: 'вечером' });
  lost.interaction.guild.channels.cache = new Collection();
  await assert.rejects(onModal(lost.interaction, 'quick'), /анкеты-игроков/);
  assert.equal(lost.sent.length, 0);
});

test('without a fresh verification the form sends the player to verification, publishes nothing', async () => {
  const store = loadStore();
  store.forms = {};
  const f = formFake({ age: '19', online: 'вечером' });
  await onModal(f.interaction, 'quick');
  assert.equal(f.sent.length, 0);
  assert.match(f.calls.at(-1)[1].content, /верификацию/);
  assert.deepEqual(store.forms, {});
});

test('rank levels follow the Moonton table', () => {
  assert.equal(rankName(1), 'Воин III · 0★');
  assert.equal(rankName(105), 'Эпик I · 5★');
  assert.equal(rankName(135), 'Легенда I · 5★');
  assert.equal(rankName(136), 'Мифический · 0★');
  assert.equal(rankName(161), 'Мифическая Честь · 25★');
  assert.equal(rankName(186), 'Мифическая Слава · 50★');
  assert.equal(rankName(427), 'Мифический Бессмертный · 291★');
  assert.equal(rankName(0), null);
  assert.equal(rankName(null), null);
});

test('scores must be four numbers from 1 to 10', () => {
  assert.deepEqual(parseScores('8 7 9 6'), [8, 7, 9, 6]);
  assert.deepEqual(parseScores('10/10, 1 - 5'), [10, 10, 1, 5]);
  assert.throws(() => parseScores('8 7 9'), /4 оценки/);
  assert.throws(() => parseScores('8 7 9 11'), /4 оценки/);
  assert.throws(() => parseScores('0 7 9 6'), /4 оценки/);
});

test('submitted rating is stored and posted as a card with history totals', async () => {
  const store = loadStore();
  store.evals = {};
  const submit = async (values, who = { manager: true }) => {
    const f = fake(who);
    f.interaction.fields = fields(values);
    await onModal(f.interaction, 'rate');
    return f.calls;
  };

  await submit({ player: 'p1', prak: 'Team Phoenix · голд', scores: '8 6 8 6', verdict: 'retry', note: '' });
  const calls = await submit({ player: 'p1', prak: 'Reborn · голд', scores: '9 9 9 9', verdict: 'team', note: 'в Reborn' });

  assert.equal(store.evals.p1.length, 2);
  assert.equal(store.evals.p1[1].by, 'actor');
  const reply = calls[0][1];
  assert.equal(reply.flags, undefined);
  assert.deepEqual(reply.allowedMentions, { parse: [] });
  const card = reply.embeds[0].toJSON();
  assert.match(card.description, /<@p1>/);
  assert.match(card.description, /Средний балл:\*\* 9\.0/);
  assert.match(card.description, /В состав/);
  assert.match(card.description, /в Reborn/);
  assert.match(card.footer.text, /Оценок у игрока: 2 · средний по всем: 8\.0/);
  assert.match(summaryText(store), /<@p1> — \*\*8\.0\*\* · оценок: 2 · ✅ В состав/);

  const denied = await submit({ player: 'p2', prak: 'x', scores: '5 5 5 5', verdict: 'reject' }, {});
  assert.ok(denied[0][1].flags);
  assert.equal(store.evals.p2, undefined);
});

test('form button opens the form for a fresh profile, otherwise points to verification', async () => {
  const { loadProfiles } = await import('../src/verify.js');
  const profiles = loadProfiles(); // кэш в памяти, в файл не пишем
  const base = { roleId: 1, zoneId: 2, info: { name: 'Nick' }, career: { matches: 1 }, statsMode: 'ranked', needsRefresh: false };
  profiles.fresh = { ...base, at: Date.now() - 3600_000 };
  profiles.old = { ...base, at: Date.now() - 8 * 24 * 3600_000 };
  profiles.legacy = { ...base, at: Date.now(), statsMode: null, needsRefresh: true };
  try {
    assert.ok(internals.freshProfile('fresh'));
    assert.equal(internals.freshProfile('old'), null); // старше 7 дней
    assert.equal(internals.freshProfile('legacy'), null); // старая удвоенная статистика
    assert.equal(internals.freshProfile('nobody'), null);
    const modalFor = async (userId) => {
      const { interaction, calls } = fake();
      interaction.user.id = userId;
      await onButton(interaction, 'form');
      return calls.find(([k]) => k === 'modal')?.[1] ?? calls.find(([k]) => k === 'reply')[1];
    };
    const quick = await modalFor('fresh');
    assert.equal(quick.custom_id, 'freeagent:m:quick');
    assert.ok(quick.title.length <= 45 && quick.components.length <= 5);
    assert.match((await modalFor('old')).content, /Обновить ранг/); // нет своего кода — отправляем в верификацию
    assert.match((await modalFor('legacy')).content, /Обновить ранг/);
    assert.match((await modalFor('nobody')).content, /пройди верификацию/);
  } finally {
    delete profiles.fresh; delete profiles.old; delete profiles.legacy;
  }
});
