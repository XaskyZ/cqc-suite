/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
// Фри агенты: кнопки в публичном канале выдают и снимают роль, открывающую пространство фри агентов;
// менеджеры агентов оценивают игроков после праков через модальное окно (оценки — data/freeagents.json).
// Роли ищутся по имени, поэтому пересоздание роли не ломает панели.
import fs from 'node:fs';
import path from 'node:path';
import {
  ActionRowBuilder,
  ButtonBuilder,
  ButtonStyle,
  EmbedBuilder,
  Events,
  LabelBuilder,
  MessageFlags,
  ModalBuilder,
  PermissionFlagsBits,
  StringSelectMenuBuilder,
  TextInputBuilder,
  TextInputStyle,
  UserSelectMenuBuilder,
} from 'discord.js';
import { ROOT } from './config.js';
import { rankName, ROLE_LABELS } from './mlaccount.js';
import { loadProfiles, VERIFY_CHANNEL } from './verify.js';
import { syncRankRole } from './ranks.js';

export const FREE_AGENT_ROLE = 'Фри агент';
export const MANAGER_ROLE = 'Менеджер агентов';
const FILE = path.join(ROOT, 'data', 'freeagents.json');
const EPHEMERAL = MessageFlags.Ephemeral;
const NO_PINGS = { parse: [] };
const CARDS_CHANNEL = 'анкеты-игроков'; // карточки анкет, только менеджеры

const CRITERIA = [['Механика', '🎯'], ['Макро и ротации', '🗺️'], ['Коммуникация', '🎙️'], ['Дисциплина', '⏱️']];
const VERDICTS = {
  team: { label: 'В состав', emoji: '✅', color: 0x2ecc71 },
  retry: { label: 'Ещё прак', emoji: '🔁', color: 0xf1c40f },
  reject: { label: 'Отказ', emoji: '🚫', color: 0xe74c3c },
};

// ---------- хранение ----------

let cache = null;

function loadStore() {
  if (cache) return cache;
  try {
    cache = JSON.parse(fs.readFileSync(FILE, 'utf8'));
  } catch {
    cache = {};
  }
  cache.evals ??= {};
  cache.forms ??= {};
  return cache;
}

const io = {
  save() {
    fs.mkdirSync(path.dirname(FILE), { recursive: true });
    const tmp = `${FILE}.tmp`;
    fs.writeFileSync(tmp, JSON.stringify(cache, null, 1));
    fs.renameSync(tmp, FILE);
  },
};

// ---------- панели ----------

// Одна панель: вход в фри агенты = анкета. Роль выдаётся, когда анкета ушла менеджерам.
export function buildFreeAgentPanel() {
  const embed = new EmbedBuilder()
    .setColor(0x2ecc71)
    .setTitle('🧲 Стать фри агентом')
    .setDescription([
      'Хочешь попасть в состав организации? Заполни анкету — и ты фри агент.',
      '',
      '**Как это работает**',
      '1. Нажми **«Стать фри агентом»** и ответь на пару вопросов о себе. Ник, ранг, статистику и пул героев бот возьмёт из твоей верификации.',
      '   • Данные старше 7 дней — сначала нажми **«Обновить ранг»** в канале верификации.',
      '2. После отправки анкеты получишь роль «Фри агент» и доступ к пространству фри агентов.',
      '3. Менеджеры агентов зовут на праки с командами организации и по итогам определяют в состав.',
      '',
      'Анкету видят только менеджеры агентов. Нажмёшь ещё раз — она обновится.',
      'Передумал или уже нашёл команду — **«Снять роль»**.',
    ].join('\n'));
  const row = new ActionRowBuilder().addComponents(
    new ButtonBuilder().setCustomId('freeagent:form').setLabel('Стать фри агентом').setEmoji('🧲').setStyle(ButtonStyle.Success),
    new ButtonBuilder().setCustomId('freeagent:leave').setLabel('Снять роль').setEmoji('🚪').setStyle(ButtonStyle.Secondary),
  );
  return { embeds: [embed], components: [row], allowedMentions: NO_PINGS };
}

export function buildRatingPanel() {
  const embed = new EmbedBuilder()
    .setColor(0xe67e22)
    .setTitle('📊 Оценки фри агентов')
    .setDescription([
      'Рабочий канал менеджеров агентов: сюда бот пишет о новых фри агентах и складывает карточки оценок.',
      '',
      '**После прака** нажми **«Оценить игрока»**: выбери игрока, укажи прак и четыре оценки от 1 до 10 —',
      CRITERIA.map(([name, emoji]) => `${emoji} ${name}`).join(' · '),
      'и вывод: в состав, ещё прак или отказ. Карточка появится в этом канале.',
      '',
      '**«Сводка»** — все оценённые игроки со средним баллом и последним выводом.',
    ].join('\n'));
  const row = new ActionRowBuilder().addComponents(
    new ButtonBuilder().setCustomId('freeagent:rate').setLabel('Оценить игрока').setEmoji('📝').setStyle(ButtonStyle.Primary),
    new ButtonBuilder().setCustomId('freeagent:summary').setLabel('Сводка').setEmoji('📋').setStyle(ButtonStyle.Secondary),
  );
  return { embeds: [embed], components: [row], allowedMentions: NO_PINGS };
}

/** Отдельной панели анкеты больше нет — она объединена с «Стать фри агентом». */
export const buildFormPanel = buildFreeAgentPanel;

const textInput = (id, style, placeholder, { required = true, max = 200, min } = {}) => {
  const field = new TextInputBuilder().setCustomId(id).setStyle(style).setPlaceholder(placeholder).setRequired(required).setMaxLength(max);
  return min ? field.setMinLength(min) : field;
};

// Вопросы анкеты: всё остальное (ник, ранг, статы, герои) — из профиля верификации.
const aboutLabels = () => [
  new LabelBuilder().setLabel('Возраст')
    .setTextInputComponent(textInput('age', TextInputStyle.Short, '18', { max: 3 })),
  new LabelBuilder().setLabel('Онлайн: дни и время')
    .setTextInputComponent(textInput('online', TextInputStyle.Short, 'Будни с 19:00, выходные весь день', { max: 100 })),
  new LabelBuilder().setLabel('Опыт в командах и турнирах')
    .setTextInputComponent(textInput('exp', TextInputStyle.Paragraph, 'Необязательно', { required: false, max: 400 })),
  new LabelBuilder().setLabel('Что ждёшь от состава')
    .setTextInputComponent(textInput('want', TextInputStyle.Paragraph, 'Необязательно', { required: false, max: 400 })),
];

function aboutModal() {
  return new ModalBuilder().setCustomId('freeagent:m:quick').setTitle('Пара слов о себе').addLabelComponents(...aboutLabels());
}

const wr = (v) => `${Math.round(v * 100)}%`;
const k = (n) => (n >= 1000 ? `${(n / 1000).toFixed(n >= 10000 ? 0 : 1)}k` : String(n));

/** Карточка анкеты: данные аккаунта от Moonton + то, что игрок написал сам. */
function formCard(userId, { roleId, zoneId }, profile, about) {
  const { info, career } = profile;
  const embed = new EmbedBuilder()
    .setColor(0x2ecc71)
    .setTitle(`📝 Анкета · ${info.name ?? 'без ника'}`)
    .setDescription(`<@${userId}> · ID \`${roleId} (${zoneId})\`${info.reg_country ? ` · ${info.reg_country}` : ''}${info.level ? ` · уровень ${info.level}` : ''}`)
    .setFooter({ text: 'Аккаунт подтверждён кодом из игры · данные Moonton' })
    .setTimestamp();
  if (/^https?:\/\//.test(info.avatar ?? '')) embed.setThumbnail(info.avatar);
  if (info.rank_level != null) {
    const rank = (level) => rankName(level) ?? `уровень ${level}`;
    embed.addFields({ name: '🏅 Ранг', value: `Сейчас: **${rank(info.rank_level)}**${info.history_rank_level != null ? `\nПик: **${rank(info.history_rank_level)}**` : ''}` });
  }
  if (career) {
    embed.addFields({ name: '📈 Ранкед · всё время', value: `Матчей: **${career.matches}** · винрейт **${wr(career.winrate)}** · сезонов: ${career.seasons ?? '—'} · героев: ${career.heroCount}` });
    const s = career.season;
    if (s) {
      const k1 = Number.isFinite(s.kda) ? `KDA **${s.kda.toFixed(1)}** (${s.kills.toFixed(1)}/${s.deaths.toFixed(1)}/${s.assists.toFixed(1)})` : null;
      const l1 = [`Матчей: **${s.matches}** · винрейт **${wr(s.winrate)}**`, k1].filter(Boolean).join(' · ');
      const l2 = [
        s.participation ? `участие ${Math.round(s.participation)}%` : null,
        s.damage ? `урон ~${k(s.damage)}` : null,
        s.damageTaken ? `получено ~${k(s.damageTaken)}` : null,
        s.gold ? `золото ~${k(s.gold)}` : null,
        s.mvp ? `MVP ${s.mvp}` : null,
      ].filter(Boolean).join(' · ');
      embed.addFields({ name: `🗓️ Сезон ${s.id} · ранкед`, value: `${l1}\n${l2}\n-# урон/золото/участие — средние Moonton, ориентир` });
      if (s.topHeroes.length) {
        embed.addFields({
          name: '🦸 Герои сезона · ранкед',
          value: s.topHeroes.map((h) => `${h.role && ROLE_LABELS[h.role] ? ROLE_LABELS[h.role][1] : '•'} **${h.name}** — ${h.matches} игр${h.winrate != null ? `, ${wr(h.winrate)}` : ''}`).join('\n').slice(0, 1024),
        });
      }
    } else if (career.topHeroes.length) {
      embed.addFields({ name: `🦸 Топ героев · ранкед · всего ${career.heroCount}`, value: career.topHeroes.map((h) => `**${h.name}** — ${h.matches} игр${h.winrate != null ? `, ${wr(h.winrate)}` : ''}`).join('\n').slice(0, 1024) });
    }
  } else {
    embed.addFields({ name: '📈 Карьера', value: '—\n-# Статистику достать не удалось: Moonton ограничил выдачу. Ранг и ник подтверждены.' });
  }
  embed.addFields(
    { name: '🎂 Возраст', value: about.age, inline: true },
    { name: '🕒 Онлайн', value: about.online, inline: true },
  );
  if (about.exp) embed.addFields({ name: '🏆 Опыт', value: about.exp });
  if (about.want) embed.addFields({ name: '🎯 Ждёт от состава', value: about.want });
  return embed;
}

function ratingModal() {
  const input = textInput;
  return new ModalBuilder().setCustomId('freeagent:m:rate').setTitle('Оценка игрока после прака').addLabelComponents(
    new LabelBuilder().setLabel('Игрок').setUserSelectMenuComponent(
      new UserSelectMenuBuilder().setCustomId('player').setRequired(true).setMinValues(1).setMaxValues(1),
    ),
    new LabelBuilder().setLabel('Прак: команда, линия, герои')
      .setTextInputComponent(input('prak', TextInputStyle.Short, 'Team Phoenix · голд · Клауд, Беатрис')),
    new LabelBuilder().setLabel('Оценки 1–10 через пробел')
      .setDescription('Механика, макро и ротации, коммуникация, дисциплина')
      .setTextInputComponent(input('scores', TextInputStyle.Short, '8 7 9 6', { max: 20 })),
    new LabelBuilder().setLabel('Вывод').setStringSelectMenuComponent(
      new StringSelectMenuBuilder().setCustomId('verdict').setRequired(true)
        .addOptions(Object.entries(VERDICTS).map(([value, v]) => ({ value, label: v.label, emoji: v.emoji }))),
    ),
    new LabelBuilder().setLabel('Комментарий: в какой состав, что подтянуть')
      .setTextInputComponent(input('note', TextInputStyle.Paragraph, 'Необязательно', { required: false, max: 600 })),
  );
}

// ---------- оценки ----------

const canRate = (member) => member.permissions.has(PermissionFlagsBits.Administrator)
  || member.roles.cache.some((r) => r.name === MANAGER_ROLE);

function parseScores(raw) {
  const scores = raw.split(/[^\d]+/).filter(Boolean).map(Number);
  if (scores.length !== CRITERIA.length || scores.some((n) => n < 1 || n > 10)) {
    throw new Error(`нужно ${CRITERIA.length} оценки от 1 до 10 через пробел, например «8 7 9 6»`);
  }
  return scores;
}

const avg = (nums) => nums.reduce((a, b) => a + b, 0) / nums.length;
const bar = (n) => `${'▰'.repeat(n)}${'▱'.repeat(10 - n)}`;
const overall = (evals) => avg(evals.map((e) => avg(e.scores)));

function ratingCard(userId, entry, history) {
  const verdict = VERDICTS[entry.verdict];
  const lines = [
    `**Игрок:** <@${userId}>`,
    `**Прак:** ${entry.prak}`,
    '',
    ...CRITERIA.map(([name, emoji], i) => `${emoji} \`${bar(entry.scores[i])}\` **${entry.scores[i]}** · ${name}`),
    '',
    `**Средний балл:** ${avg(entry.scores).toFixed(1)} из 10`,
    `**Вывод:** ${verdict.emoji} ${verdict.label}`,
  ];
  if (entry.note) lines.push('', `💬 ${entry.note}`);
  return new EmbedBuilder()
    .setColor(verdict.color)
    .setTitle('📊 Оценка после прака')
    .setDescription(lines.join('\n'))
    .setFooter({ text: `Оценок у игрока: ${history.length} · средний по всем: ${overall(history).toFixed(1)}` })
    .setTimestamp(entry.at);
}

function summaryText(store) {
  const rows = Object.entries(store.evals).filter(([, list]) => list.length)
    .sort(([, a], [, b]) => overall(b) - overall(a));
  if (!rows.length) return 'Пока никто не оценён.';
  return rows.map(([userId, list], i) => {
    const last = VERDICTS[list.at(-1).verdict];
    return `${i + 1}. <@${userId}> — **${overall(list).toFixed(1)}** · оценок: ${list.length} · ${last.emoji} ${last.label}`;
  }).join('\n').slice(0, 3900);
}

// ---------- обработчики ----------

const findText = (guild, part) => guild.channels.cache.find((c) => c.isTextBased?.() && !c.isVoiceBased?.() && c.name.includes(part));
const ephemeral = (content) => ({ content, flags: EPHEMERAL, allowedMentions: NO_PINGS });

const freeAgentRole = (guild) => {
  const role = guild.roles.cache.find((r) => r.name === FREE_AGENT_ROLE);
  if (!role) throw new Error(`на сервере нет роли «${FREE_AGENT_ROLE}»`);
  return role;
};

async function leaveRole(interaction) {
  const role = freeAgentRole(interaction.guild);
  if (!interaction.member.roles.cache.has(role.id)) return interaction.reply(ephemeral('У тебя нет роли фри агента.'));
  await interaction.member.roles.remove(role, 'Фри агент: кнопка');
  return interaction.reply(ephemeral('✅ Роль снята, пространство фри агентов скрыто.'));
}

/** Анкета отправлена → выдать роль (если ещё нет) и сообщить менеджерам. Возвращает true, если роль выдана сейчас. */
async function grantFreeAgent(guild, member) {
  const role = freeAgentRole(guild);
  if (member.roles.cache.has(role.id)) return false;
  await member.roles.add(role, 'Фри агент: анкета');
  findText(guild, 'оценки')
    ?.send({ content: `🆕 ${member} стал фри агентом — анкета в ${findText(guild, CARDS_CHANNEL) ?? 'анкетах'}`, allowedMentions: NO_PINGS })
    .catch(() => {});
  return true;
}

// Данные аккаунта анкета берёт только из верификации — своего кода и запросов к Moonton у неё нет.
// Старше недели — ранг/статы могли устареть, игрока отправляем «Обновить ранг».
const PROFILE_FRESH_MS = 7 * 24 * 3600_000;

/** Что ответить, если готового профиля верификации нет или он устарел. */
export function staleProfileText(userId, guild) {
  const p = loadProfiles()[userId];
  const verify = findText(guild, VERIFY_CHANNEL) ?? 'канале верификации';
  if (!p?.roleId) return `🔒 Сначала пройди верификацию в ${verify} — анкета соберётся из твоего подтверждённого аккаунта.`;
  return `🔄 Данные аккаунта устарели (анкете нужны свежие, не старше 7 дней). Нажми **«Обновить ранг»** в ${verify}, потом снова **«Стать фри агентом»**.`;
}

const readAbout = (fields) => ({
  age: fields.getTextInputValue('age').trim() || '—',
  online: fields.getTextInputValue('online').trim() || '—',
  exp: fields.getTextInputValue('exp').trim() || null,
  want: fields.getTextInputValue('want').trim() || null,
});

/** Верифицированный профиль, из которого можно собрать анкету без кода (ранкед, не помечен к пересчёту, свежий). */
export function freshProfile(userId, now = Date.now()) {
  const p = loadProfiles()[userId];
  if (!p || p.statsMode !== 'ranked' || !p.career || !p.info?.name || p.needsRefresh) return null;
  if (!p.roleId || !p.zoneId || !(now - (p.at ?? 0) < PROFILE_FRESH_MS)) return null;
  return p;
}

/** Анкета: данные из профиля верификации, игрок отвечает только на вопросы о себе. */
async function onQuickModal(interaction) {
  const p = freshProfile(interaction.user.id);
  if (!p) return interaction.reply(ephemeral(staleProfileText(interaction.user.id, interaction.guild)));
  const about = readAbout(interaction.fields);
  await interaction.deferReply({ flags: EPHEMERAL });
  return publishForm(interaction, { roleId: p.roleId, zoneId: p.zoneId, profile: { info: p.info, career: p.career }, about, dataAt: p.at });
}

async function publishForm(interaction, { roleId, zoneId, profile, about, dataAt }) {
  const { guild, user } = interaction;
  const card = formCard(user.id, { roleId, zoneId }, profile, about);
  if (dataAt) card.setFooter({ text: `Аккаунт подтверждён кодом из игры · данные Moonton от ${new Date(dataAt).toLocaleDateString('ru-RU')}` });
  const payload = { embeds: [card], allowedMentions: NO_PINGS };

  const store = loadStore();
  const prev = store.forms[user.id];
  // Анкеты видят только менеджеры: без их канала карточку не публикуем вовсе, а не шлём в общий.
  const channel = findText(guild, CARDS_CHANNEL);
  if (!channel) throw new Error(`нет канала «${CARDS_CHANNEL}» для анкет — сообщи менеджеру агентов`);
  const old = prev ? await guild.channels.cache.get(prev.channelId)?.messages.fetch(prev.messageId).catch(() => null) : null;
  const message = old ? await old.edit(payload) : await channel.send(payload);
  store.forms[user.id] = {
    channelId: message.channelId ?? channel.id,
    messageId: message.id,
    roleId,
    zoneId,
    name: profile.info.name ?? null,
    rank: profile.info.rank_level ?? null,
    peak: profile.info.history_rank_level ?? null,
    at: Date.now(),
  };
  io.save();
  await syncRankRole(interaction.member, profile.info?.rank_level);
  const joined = await grantFreeAgent(guild, interaction.member);
  const chat = findText(guild, 'чат-агентов');
  const info = findText(guild, 'праки-инфо');
  const lines = [`✅ Анкета ${old ? 'обновлена' : 'отправлена'}. Её видят только менеджеры агентов.`];
  if (joined) lines.push(`🧲 Ты фри агент!${chat ? ` Общение — ${chat}` : ''}${info ? `, расписание праков — ${info}` : ''}.`);
  return interaction.editReply({ content: lines.join('\n'), allowedMentions: NO_PINGS });
}

async function onButton(interaction, action, args = []) {
  if (action === 'leave') return leaveRole(interaction);
  // join — кнопка со старых панелей: теперь вход только через анкету.
  // join и code — кнопки со старых панелей/сообщений: всё ведёт в одну анкету из профиля верификации.
  if (action === 'form' || action === 'join' || action === 'code') {
    if (!freshProfile(interaction.user.id)) return interaction.reply(ephemeral(staleProfileText(interaction.user.id, interaction.guild)));
    return interaction.showModal(aboutModal());
  }
  if (action !== 'rate' && action !== 'summary') return interaction.reply(ephemeral('Неизвестное действие.'));
  if (!canRate(interaction.member)) return interaction.reply(ephemeral(`Оценки ведут только участники с ролью «${MANAGER_ROLE}».`));
  if (action === 'rate') return interaction.showModal(ratingModal());
  const embed = new EmbedBuilder().setColor(0xe67e22).setTitle('📋 Сводка по фри агентам').setDescription(summaryText(loadStore()));
  return interaction.reply({ embeds: [embed], flags: EPHEMERAL, allowedMentions: NO_PINGS });
}

async function onModal(interaction, action, args = []) {
  if (action === 'quick') return onQuickModal(interaction);
  if (action !== 'rate') return interaction.reply(ephemeral('Неизвестное действие.'));
  // Права проверяются заново: роль могли снять, пока окно было открыто.
  if (!canRate(interaction.member)) return interaction.reply(ephemeral(`Оценки ведут только участники с ролью «${MANAGER_ROLE}».`));
  const { fields } = interaction;
  const userId = [...(fields.getSelectedUsers('player')?.keys() ?? [])][0];
  if (!userId) throw new Error('не выбран игрок');
  const entry = {
    at: Date.now(),
    by: interaction.user.id,
    prak: fields.getTextInputValue('prak').trim(),
    scores: parseScores(fields.getTextInputValue('scores')),
    verdict: fields.getStringSelectValues('verdict')[0],
    note: fields.getTextInputValue('note').trim() || null,
  };
  if (!VERDICTS[entry.verdict]) throw new Error('не выбран вывод');
  const store = loadStore();
  const history = (store.evals[userId] ??= []);
  history.push(entry);
  io.save();
  const card = ratingCard(userId, entry, history).setAuthor({ name: `Оценил: ${interaction.member.displayName ?? interaction.user.username}` });
  return interaction.reply({ embeds: [card], allowedMentions: NO_PINGS });
}

export function registerFreeAgents(client) {
  client.on(Events.InteractionCreate, async (interaction) => {
    const id = interaction.customId ?? '';
    if (!interaction.inGuild() || !id.startsWith('freeagent:')) return;
    const parts = id.split(':');
    try {
      if (interaction.isButton()) await onButton(interaction, parts[1], parts.slice(2));
      else if (interaction.isModalSubmit()) await onModal(interaction, parts[2], parts.slice(3));
    } catch (err) {
      console.error('Фри агенты:', err.message);
      const reply = ephemeral(`❌ Не получилось: ${err.message}`);
      if (interaction.deferred) await interaction.editReply({ content: reply.content, components: [] }).catch(() => {});
      else if (interaction.replied) await interaction.followUp(reply).catch(() => {});
      else await interaction.reply(reply).catch(() => {});
    }
  });
}

export const internals = { onButton, onModal, ratingModal, aboutModal, freshProfile, staleProfileText, formCard, ratingCard, parseScores, summaryText, canRate, loadStore, io };
