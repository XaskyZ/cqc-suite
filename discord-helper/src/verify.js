/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
// Верификация игрового аккаунта и единый профиль игрока.
// Игрок подтверждает аккаунт кодом из игровой почты (как в анкете фри агента),
// бот тянет весь профиль Moonton, кладёт СЫРОЙ ответ в data/profiles.json (ключ — Discord id),
// ставит серверный ник = игровой ник и выдаёт роль «✅ Проверен», открывающую сервер.
// Профиль — единый источник игровых ников для ростеров и свободных агентов.
import fs from 'node:fs';
import path from 'node:path';
import zlib from 'node:zlib';
import {
  ActionRowBuilder,
  ButtonBuilder,
  ButtonStyle,
  ChannelType,
  EmbedBuilder,
  PermissionFlagsBits,
  Events,
  LabelBuilder,
  MessageFlags,
  ModalBuilder,
  SlashCommandBuilder,
  StringSelectMenuBuilder,
  TextInputBuilder,
  TextInputStyle,
} from 'discord.js';
import { config, ROOT } from './config.js';
import { fetchProfile, login, rankName, sendCode } from './mlaccount.js';
import { logEvent } from './logs.js';
import { syncRankRole } from './ranks.js';

export const VERIFIED_ROLE = '✅ Проверен';
export const VERIFY_CHANNEL = 'верификация';
const FILE = path.join(ROOT, 'data', 'profiles.json');
const EPHEMERAL = MessageFlags.Ephemeral;
const NO_PINGS = { parse: [] };
const CODE_COOLDOWN_MS = 60_000;

// Линии MLBB — единственное, чего нет в ответе API; спрашиваем отдельно (теперь обязательно).
const LANES = [
  ['jungle', 'Лес', '🌲'], ['roam', 'Роум', '🛡️'], ['mid', 'Мид', '🔮'], ['exp', 'Экспа', '⚔️'], ['gold', 'Голд', '🪙'],
];
// Значение линии → имя дискорд-роли на сервере (роли названы по-английски).
const LANE_ROLE = { jungle: 'JUNGLE', roam: 'ROAM', mid: 'MID', exp: 'EXP', gold: 'GOLD' };

// ---------- хранение ----------

let cache = null;

function load() {
  if (cache) return cache;
  try {
    cache = JSON.parse(fs.readFileSync(FILE, 'utf8'));
  } catch {
    cache = {};
  }
  cache.profiles ??= {};
  cache.exempt ??= {}; // userId -> { by, at, reason } — «✅ Проверен» не снимается по дедлайну
  return cache;
}

/** Исключения из дедлайна верификации: у этих людей «✅ Проверен» остаётся без профиля. */
export function loadExempt() {
  return load().exempt;
}

function save() {
  fs.mkdirSync(path.dirname(FILE), { recursive: true });
  const tmp = `${FILE}.tmp`;
  fs.writeFileSync(tmp, JSON.stringify(cache, null, 1));
  fs.renameSync(tmp, FILE);
}

export function loadProfiles() {
  return load().profiles;
}

/** Игровой ник игрока по Discord id, либо null. */
export function getNick(discordId) {
  return load().profiles[discordId]?.nick ?? null;
}

/**
 * Записывает/обновляет профиль. Кладёт удобные поля (nick/rank/peak/lanes) + СЫРЫЕ info и career
 * про запас. Вызывается и из верификации, и из анкеты фри агента, чтобы источник был один.
 */
// Сырой ответ GMS по статистике (~250 КБ) — не в profiles.json, а сжатым файлом на игрока.
const RAW_DIR = path.join(ROOT, 'data', 'career-raw');
const rawFile = (discordId) => path.join(RAW_DIR, `${discordId}.json.gz`);

export function saveCareerRaw(discordId, raw) {
  if (!raw) return false;
  fs.mkdirSync(RAW_DIR, { recursive: true });
  fs.writeFileSync(rawFile(discordId), zlib.gzipSync(JSON.stringify({ at: Date.now(), data: raw })));
  return true;
}

/** { at, data } — сохранённый сырой ответ GMS, либо null. */
export function loadCareerRaw(discordId) {
  try {
    return JSON.parse(zlib.gunzipSync(fs.readFileSync(rawFile(discordId))).toString('utf8'));
  } catch {
    return null;
  }
}

export function upsertProfile(discordId, { roleId, zoneId, profile, lanes, source }) {
  const store = load();
  if (profile?.careerRaw) saveCareerRaw(discordId, profile.careerRaw);
  const info = profile?.info ?? {};
  store.profiles[discordId] = {
    ...store.profiles[discordId],
    roleId,
    zoneId,
    nick: info.name ?? store.profiles[discordId]?.nick ?? null,
    rank: info.rank_level ?? null,
    peak: info.history_rank_level ?? null,
    ...(lanes ? { lanes } : {}),
    info,                 // сырой /user/info
    career: profile?.career ?? null, // сводка карьеры (только ранкед)
    // Пометка «посчитано по ранкеду» — профили без неё хранят старую удвоенную статистику по всем режимам.
    statsMode: profile?.career ? 'ranked' : null,
    needsRefresh: false,
    source: source ?? store.profiles[discordId]?.source ?? 'verify',
    at: Date.now(),
  };
  save();
  return store.profiles[discordId];
}

const api = { sendCode, login, fetchProfile };
const lastCode = new Map();

// ---------- панель ----------

export function buildVerifyPanel() {
  const embed = new EmbedBuilder()
    .setColor(0x5865f2)
    .setTitle('✅ Верификация игрового аккаунта')
    .setDescription([
      'Подтверди игровой аккаунт — и получишь доступ к серверу и роль своего ранга.',
      '',
      '**Как это работает**',
      '1. Нажми **«Подтвердить аккаунт»** и укажи игровой ID и сервер.',
      '2. В игровую почту придёт код (действует 5 минут).',
      '3. Нажми **«Ввести код»**, впиши код и выбери свою линию.',
      '',
      'После проверки бот поставит твой **игровой ник**, выдаст **роль ранга** и откроет каналы сервера.',
      '',
      '**Апнул ранг?** Нажми **«Обновить ранг»** — тот же код из игры, и роль ранга со статистикой обновятся.',
      '**Не получается?** Нажми **«Не получается»** — опиши проблему, и штаб пустит тебя вручную.',
      '-# Код нужен только чтобы подтвердить, что аккаунт твой. Доступ к аккаунту бот не хранит.',
    ].join('\n'));
  const row = new ActionRowBuilder().addComponents(
    new ButtonBuilder().setCustomId('verify:start').setLabel('Подтвердить аккаунт').setEmoji('✅').setStyle(ButtonStyle.Success),
    new ButtonBuilder().setCustomId('verify:refresh').setLabel('Обновить ранг').setEmoji('🔄').setStyle(ButtonStyle.Secondary),
    new ButtonBuilder().setCustomId('verify:help').setLabel('Не получается').setEmoji('🆘').setStyle(ButtonStyle.Danger),
  );
  return { embeds: [embed], components: [row], allowedMentions: NO_PINGS };
}

const textInput = (id, style, placeholder, { required = true, max = 200, min } = {}) => {
  const f = new TextInputBuilder().setCustomId(id).setStyle(style).setPlaceholder(placeholder).setRequired(required).setMaxLength(max);
  return min ? f.setMinLength(min) : f;
};

function idModal() {
  return new ModalBuilder().setCustomId('verify:m:id').setTitle('Игровой аккаунт').addLabelComponents(
    new LabelBuilder().setLabel('Игровой ID').setDescription('Длинное число в профиле игры')
      .setTextInputComponent(textInput('role', TextInputStyle.Short, '123456789', { max: 12, min: 5 })),
    new LabelBuilder().setLabel('Сервер').setDescription('Цифры в скобках после ID: 1769267400 (18531) → 18531')
      .setTextInputComponent(textInput('zone', TextInputStyle.Short, '18531', { max: 12, min: 1 })),
  );
}

function codeModal(roleId, zoneId) {
  return new ModalBuilder().setCustomId(`verify:m:code:${roleId}:${zoneId}`).setTitle('Код подтверждения').addLabelComponents(
    new LabelBuilder().setLabel('Код из игровой почты')
      .setTextInputComponent(textInput('vc', TextInputStyle.Short, '1234', { max: 8, min: 4 })),
    new LabelBuilder().setLabel('Основная линия').setDescription('Обязательно — выбери одну или две')
      .setStringSelectMenuComponent(
        new StringSelectMenuBuilder().setCustomId('lanes').setRequired(true).setMinValues(1).setMaxValues(2)
          .addOptions(LANES.map(([value, label, emoji]) => ({ value, label, emoji }))),
      ),
  );
}

// ---------- обработчики ----------

const ephemeral = (content) => ({ content, flags: EPHEMERAL, allowedMentions: NO_PINGS });
const digits = (raw, what) => {
  const v = raw.replace(/\D/g, '');
  if (!v) throw new Error(`${what} — это число`);
  return Number(v);
};

/**
 * ID и сервер из полей окна. Прощает частые ошибки: «1769267400 (18531)» целиком в поле ID,
 * сервер в скобках, буквы/пробелы вокруг. Бросает понятную ошибку, если сервера нет нигде.
 */
export function parseAccount(rawRole, rawZone) {
  const groups = (s) => String(s ?? '').match(/\d+/g) ?? [];
  const roleGroups = groups(rawRole);
  const zoneGroups = groups(rawZone);
  const roleId = roleGroups.find((g) => g.length >= 5) ?? roleGroups[0];
  if (!roleId) throw new Error('игровой ID — это длинное число в профиле игры, например 1769267400');
  const zone = zoneGroups.join('') || roleGroups.filter((g) => g !== roleId).find((g) => g.length >= 3 && g.length <= 6);
  if (!zone) throw new Error('не указан сервер — это 4–5 цифр в скобках после ID в профиле игры: например, в «1769267400 (18531)» сервер — 18531. Название региона не подходит');
  return { roleId: Number(roleId), zoneId: Number(zone) };
}

async function onIdModal(interaction) {
  const rawRole = interaction.fields.getTextInputValue('role');
  const rawZone = interaction.fields.getTextInputValue('zone');
  let roleId, zoneId;
  try {
    ({ roleId, zoneId } = parseAccount(rawRole, rawZone));
  } catch (err) {
    console.log(`[verify] не разобран ID: ${interaction.user.username} ввёл «${rawRole.slice(0, 30)}» / «${rawZone.slice(0, 30)}»`);
    throw err;
  }
  const saved = loadProfiles()[interaction.user.id];
  const differs = saved?.roleId && (saved.roleId !== roleId || saved.zoneId !== zoneId);
  const warn = differs
    ? `\n⚠️ В прошлый раз ты подтверждал другой аккаунт: \`${saved.roleId} (${saved.zoneId})\`. Если ошибся в цифре — код ушёл не туда, нажми «Обновить ранг»: он отправит код на сохранённый аккаунт.`
    : '';
  return sendCodeAndPrompt(interaction, roleId, zoneId, { warn });
}

/** Отправка кода + кнопка «Ввести код». Общая для ввода ID и для «Обновить ранг» (по сохранённому аккаунту). */
async function sendCodeAndPrompt(interaction, roleId, zoneId, { warn = '' } = {}) {
  const wait = CODE_COOLDOWN_MS - (Date.now() - (lastCode.get(interaction.user.id) ?? 0));
  if (wait > 0) return interaction.reply(ephemeral(`Код уже отправлен. Новый можно запросить через ${Math.ceil(wait / 1000)} с.`));
  await interaction.deferReply({ flags: EPHEMERAL });
  await api.sendCode(roleId, zoneId);
  lastCode.set(interaction.user.id, Date.now());
  console.log(`[verify] код отправлен: ${interaction.user.username} → ${roleId} (${zoneId})`);
  const row = new ActionRowBuilder().addComponents(
    new ButtonBuilder().setCustomId(`verify:code:${roleId}:${zoneId}`).setLabel('Ввести код').setEmoji('🔑').setStyle(ButtonStyle.Primary),
  );
  return interaction.editReply({
    content: `📬 Код отправлен в игровую почту аккаунта \`${roleId} (${zoneId})\`. Он действует 5 минут — открой почту в игре и нажми кнопку.${warn}`,
    components: [row],
    allowedMentions: NO_PINGS,
  });
}

/** Собирает ник вида «Дискорд-ник (Игровой)» в пределах лимита Discord (32 символа). */
export function formatNick(base, game) {
  const name = (base ?? '').trim() || 'user';
  const suffix = ` (${game})`;
  if (suffix.length >= 32) return game.slice(0, 32); // игровой ник сам длиннее лимита
  const room = 32 - suffix.length;
  return `${name.length > room ? name.slice(0, room) : name}${suffix}`;
}

/** Дописывает игровой ник в скобках к дискорд-нику (не критично при отказе прав). */
async function applyNickname(member, nick) {
  if (!nick) return false;
  // База — текущий отображаемый ник без ранее добавленного «(…)», иначе глобальное имя/логин.
  const current = (member.nickname ?? '').replace(/\s*\([^()]*\)\s*$/, '').trim();
  const base = current || member.user.globalName || member.user.username;
  try {
    await member.setNickname(formatNick(base, nick), 'Верификация: игровой ник');
    return true;
  } catch {
    return false;
  }
}

async function grantVerified(member) {
  const role = member.guild.roles.cache.find((r) => r.name === VERIFIED_ROLE);
  if (role && !member.roles.cache.has(role.id)) await member.roles.add(role, 'Верификация пройдена').catch(() => {});
  return !!role;
}

/** Авто-выдача дискорд-ролей выбранных линий (роли на сервере: JUNGLE/ROAM/MID/EXP/GOLD). */
async function grantLanes(member, lanes) {
  const roleNames = lanes.map((l) => LANE_ROLE[l]).filter(Boolean);
  const roles = roleNames.map((n) => member.guild.roles.cache.find((r) => r.name === n)).filter(Boolean);
  const add = roles.filter((r) => !member.roles.cache.has(r.id));
  if (add.length) await member.roles.add(add, 'Верификация: линия').catch(() => {});
  return roles.map((r) => r.name);
}

async function onCodeModal(interaction, roleId, zoneId) {
  const { fields, member, user } = interaction;
  const vc = digits(fields.getTextInputValue('vc'), 'код');
  const lanes = fields.getStringSelectValues?.('lanes') ?? [];
  // Линия строго обязательна: без неё не продолжаем (страховка на случай обхода required в модалке).
  if (!lanes.length) return interaction.reply(ephemeral('⚠️ Выбери основную линию — без неё верификация не завершится. Нажми «Ввести код» ещё раз и выбери линию.'));
  await interaction.deferReply({ flags: EPHEMERAL });
  const profile = await api.fetchProfile(await api.login(roleId, zoneId, vc));
  const saved = upsertProfile(user.id, { roleId, zoneId, profile, lanes, source: 'verify' });
  const renamed = await applyNickname(member, saved.nick);
  const hasRole = await grantVerified(member);
  const laneRoles = await grantLanes(member, lanes);
  const rankRole = await syncRankRole(member, saved.rank);
  const rank = saved.rank != null ? (rankName(saved.rank) ?? `уровень ${saved.rank}`) : null;
  const laneNames = lanes.map((l) => LANES.find(([v]) => v === l)?.[1]).filter(Boolean);
  const laneText = laneNames.length ? ` · линия: ${laneNames.join(', ')}` : '';
  // Лог в канал «логи».
  logEvent(member.guild, `✅ ${member} прошёл верификацию · игровой ник **${saved.nick ?? '—'}**${rank ? ` · ${rank}` : ''}${laneText} · ID \`${roleId} (${zoneId})\``);
  return interaction.editReply(ephemeral(
    `✅ Аккаунт подтверждён: **${saved.nick ?? 'без ника'}**${rank ? ` · ${rank}` : ''}${laneText}.\n`
    + `${renamed ? 'Ник на сервере обновлён. ' : ''}${rankRole ? `Роль ранга: ${rankRole}. ` : ''}${laneRoles.length ? `Роль линии выдана: ${laneRoles.join(', ')}. ` : ''}${hasRole ? 'Доступ к серверу открыт.' : ''}`.trim(),
  ));
}

// ---------- обращение «не получается» + ручной пропуск штабом ----------

const HELP_COOLDOWN_MS = 10 * 60_000;
const lastHelp = new Map();

const staffChannel = (guild) => config.ticketStaffChannelIds.map((id) => guild.channels.cache.get(id)).find((c) => c?.isTextBased?.())
  ?? guild.channels.cache.find((c) => c.type === ChannelType.GuildText && c.name.includes('логи'));

function helpModal() {
  return new ModalBuilder().setCustomId('verify:m:help').setTitle('Не получается пройти верификацию').addLabelComponents(
    new LabelBuilder().setLabel('Игровой ID и сервер').setDescription('Если знаешь — например 123456789 (1234)')
      .setTextInputComponent(textInput('account', TextInputStyle.Short, '123456789 (1234)', { required: false, max: 40 })),
    new LabelBuilder().setLabel('Что пошло не так?').setDescription('Какая ошибка, на каком шаге')
      .setTextInputComponent(textInput('problem', TextInputStyle.Paragraph, 'Код не приходит / пишет ошибку …', { max: 500 })),
  );
}

async function onHelpModal(interaction) {
  const { guild, user } = interaction;
  const account = interaction.fields.getTextInputValue('account').trim();
  const problem = interaction.fields.getTextInputValue('problem').trim();
  const channel = staffChannel(guild);
  if (!channel) throw new Error('не найден канал штаба — напиши любому админу в ЛС');
  const embed = new EmbedBuilder().setColor(0xed4245).setTitle('🆘 Не получается пройти верификацию')
    .setDescription(`${user} · **${user.username}** · на сервере <t:${Math.floor((interaction.member.joinedTimestamp ?? Date.now()) / 1000)}:R>`)
    .addFields(
      { name: 'Игровой ID', value: account || '—' },
      { name: 'Проблема', value: problem.slice(0, 1000) || '—' },
    )
    .setTimestamp();
  const row = new ActionRowBuilder().addComponents(
    new ButtonBuilder().setCustomId(`verify:manual:${user.id}`).setLabel('Пустить вручную').setEmoji('✅').setStyle(ButtonStyle.Success),
  );
  await channel.send({ embeds: [embed], components: [row], allowedMentions: NO_PINGS });
  lastHelp.set(user.id, Date.now());
  return interaction.reply(ephemeral('📨 Обращение отправлено штабу. Как только его посмотрят — тебя пустят на сервер вручную. Можешь пока ещё раз попробовать «Подтвердить аккаунт».'));
}

/** Штаб пускает игрока без кода: роль «Проверен» + запись в профили (иначе дедлайн её снимет). */
async function onManual(interaction, userId) {
  if (!interaction.member.permissions.has(PermissionFlagsBits.ManageRoles)) {
    return interaction.reply(ephemeral('Пускать вручную может только штаб (право «Управлять ролями»).'));
  }
  // Сначала подтверждаем нажатие (у Discord 3 с), потом медленные запросы — иначе «Unknown interaction».
  await interaction.deferUpdate();
  const target = await interaction.guild.members.fetch(userId).catch(() => null);
  if (!target) return interaction.followUp(ephemeral('Этого участника уже нет на сервере.'));
  await grantVerified(target);
  if (!loadProfiles()[userId]) upsertProfile(userId, { roleId: null, zoneId: null, profile: null, source: 'manual' });
  logEvent(interaction.guild, `✅ ${interaction.user} пустил вручную ${target} (без кода из игры)`);
  target.send(`✅ Тебя пустили на сервер **${interaction.guild.name}** вручную. Когда будет время — пройди верификацию в канале верификации, чтобы получить игровой ник и роль ранга.`).catch(() => {});
  const old = interaction.message.embeds[0];
  const embed = EmbedBuilder.from(old).setColor(0x3ba55d).addFields({ name: 'Решение', value: `✅ Пущен вручную — ${interaction.user}` });
  return interaction.editReply({ embeds: [embed], components: [] });
}

async function onButton(interaction, action, args) {
  if (action === 'refresh') {
    // Обновление ранга — сразу на сохранённый аккаунт: без повторного ввода ID (и без опечаток в нём).
    const saved = loadProfiles()[interaction.user.id];
    if (saved?.roleId && saved?.zoneId) return sendCodeAndPrompt(interaction, saved.roleId, saved.zoneId);
    return interaction.showModal(idModal());
  }
  if (action === 'start') return interaction.showModal(idModal());
  if (action === 'help') {
    const wait = HELP_COOLDOWN_MS - (Date.now() - (lastHelp.get(interaction.user.id) ?? 0));
    if (wait > 0) return interaction.reply(ephemeral(`Обращение уже отправлено — штаб скоро посмотрит. Повторно можно через ${Math.ceil(wait / 60_000)} мин.`));
    return interaction.showModal(helpModal());
  }
  if (action === 'manual') return onManual(interaction, args[0]);
  if (action === 'code') return interaction.showModal(codeModal(...args));
  return interaction.reply(ephemeral('Неизвестное действие.'));
}

async function onModal(interaction, action, args) {
  if (action === 'id') return onIdModal(interaction);
  if (action === 'help') return onHelpModal(interaction);
  if (action === 'code') return onCodeModal(interaction, Number(args[0]), Number(args[1]));
  return interaction.reply(ephemeral('Неизвестное действие.'));
}

// ---------- снятие верификации (штаб) ----------

// Роли, привязанные к игровому аккаунту: проверка, ранг, тир. Линии и прочее — остаются за человеком.
const ACCOUNT_ROLE = /^(✅ Проверен|Тир |Воин|Элита|Мастер|Грандмастер|Эпик|Легенда|Мифич)/;

export const verifyCommands = [
  new SlashCommandBuilder()
    .setName('unverify').setNameLocalizations({ ru: 'снять-верификацию' })
    .setDescription('Снять верификацию игрока: роли проверки/ранга/тира, ник и привязку аккаунта')
    .setDescriptionLocalizations({ ru: 'Снять верификацию игрока: роли проверки/ранга/тира, ник и привязку аккаунта' })
    .setDefaultMemberPermissions(PermissionFlagsBits.ManageRoles)
    .addUserOption((o) => o.setName('player').setNameLocalizations({ ru: 'игрок' }).setDescription('Кого').setRequired(true))
    .addStringOption((o) => o.setName('reason').setNameLocalizations({ ru: 'причина' }).setDescription('Причина (видна в логах)').setMaxLength(200)),
  new SlashCommandBuilder()
    .setName('reverify').setNameLocalizations({ ru: 'вернуть-верификацию' })
    .setDescription('Вернуть снятую верификацию: профиль, ник, ранг и «✅ Проверен»')
    .setDescriptionLocalizations({ ru: 'Вернуть снятую верификацию: профиль, ник, ранг и «✅ Проверен»' })
    .setDefaultMemberPermissions(PermissionFlagsBits.ManageRoles)
    .addUserOption((o) => o.setName('player').setNameLocalizations({ ru: 'игрок' }).setDescription('Кому').setRequired(true)),
  new SlashCommandBuilder()
    .setName('verify-exempt').setNameLocalizations({ ru: 'исключение-верификации' })
    .setDescription('Кому не снимать «✅ Проверен» по дедлайну, даже без верификации')
    .setDescriptionLocalizations({ ru: 'Кому не снимать «✅ Проверен» по дедлайну, даже без верификации' })
    .setDefaultMemberPermissions(PermissionFlagsBits.ManageRoles)
    .addSubcommand((s) => s.setName('add').setNameLocalizations({ ru: 'добавить' }).setDescription('Добавить исключение (и вернуть «✅ Проверен»)')
      .addUserOption((o) => o.setName('player').setNameLocalizations({ ru: 'игрок' }).setDescription('Кого').setRequired(true))
      .addStringOption((o) => o.setName('reason').setNameLocalizations({ ru: 'причина' }).setDescription('Почему').setMaxLength(200)))
    .addSubcommand((s) => s.setName('remove').setNameLocalizations({ ru: 'убрать' }).setDescription('Убрать исключение')
      .addUserOption((o) => o.setName('player').setNameLocalizations({ ru: 'игрок' }).setDescription('Кого').setRequired(true)))
    .addSubcommand((s) => s.setName('list').setNameLocalizations({ ru: 'список' }).setDescription('Все исключения')),
];

async function onExempt(interaction) {
  if (!interaction.memberPermissions?.has(PermissionFlagsBits.ManageRoles)) {
    return interaction.reply(ephemeral('Исключения ведёт только штаб (право «Управлять ролями»).'));
  }
  const sub = interaction.options.getSubcommand();
  const store = load();
  if (sub === 'list') {
    const rows = Object.entries(store.exempt).map(([id, e]) => `• <@${id}> — ${e.reason ?? 'без причины'} · добавил <@${e.by}> <t:${Math.floor(e.at / 1000)}:d>`);
    return interaction.reply(ephemeral(rows.length ? `🛡️ **Исключения из дедлайна (${rows.length}):**\n${rows.join('\n')}`.slice(0, 1900) : 'Исключений нет.'));
  }
  const user = interaction.options.getUser('player', true);
  if (sub === 'remove') {
    if (!store.exempt[user.id]) return interaction.reply(ephemeral(`У ${user} нет исключения.`));
    delete store.exempt[user.id];
    save();
    logEvent(interaction.guild, `🛡️ ${interaction.user} убрал исключение из дедлайна верификации у ${user}`);
    const note = store.profiles[user.id] ? '' : ' Верификации у него нет — после дедлайна «✅ Проверен» снимется при ближайшей проверке.';
    return interaction.reply(ephemeral(`✅ Исключение у ${user} убрано.${note}`));
  }
  const reason = interaction.options.getString('reason')?.trim() || null;
  store.exempt[user.id] = { by: interaction.user.id, at: Date.now(), reason };
  save();
  // Роль возвращаем сразу — исключение и означает «остаётся проверенным».
  const member = await interaction.guild.members.fetch(user.id).catch(() => null);
  const role = interaction.guild.roles.cache.find((r) => r.name === VERIFIED_ROLE);
  let granted = '';
  if (member && role && !member.roles.cache.has(role.id)) {
    granted = await member.roles.add(role, `Исключение из дедлайна: ${interaction.user.username}`)
      .then(() => ' «✅ Проверен» выдан.', (e) => ` ⚠️ Роль выдать не получилось: ${e.message}`);
  }
  logEvent(interaction.guild, `🛡️ ${interaction.user} добавил исключение из дедлайна верификации: ${user}${reason ? ` · ${reason}` : ''}`);
  return interaction.reply(ephemeral(`✅ ${user} в исключениях: «✅ Проверен» не снимется по дедлайну, даже без верификации.${granted}`));
}

const archivedRawFile = (discordId) => path.join(RAW_DIR, `${discordId}.removed.json.gz`);

/** Снимает профиль: переносит его в архив (для /вернуть-верификацию); возвращает снятый профиль или null. */
export function removeProfile(discordId, { by = null } = {}) {
  const store = load();
  const prev = store.profiles[discordId] ?? null;
  if (prev) {
    store.removed ??= {};
    store.removed[discordId] = { profile: prev, by, at: Date.now() };
    delete store.profiles[discordId];
    save();
  }
  try { fs.renameSync(rawFile(discordId), archivedRawFile(discordId)); } catch { /* сырых данных нет */ }
  return prev;
}

/** Возвращает профиль из архива; null — если архива нет. Бросает ошибку, если аккаунт уже занят другим. */
export function restoreProfile(discordId) {
  const store = load();
  const entry = store.removed?.[discordId];
  if (!entry) return null;
  const taken = Object.entries(store.profiles)
    .find(([id, p]) => id !== discordId && p.roleId === entry.profile.roleId && p.zoneId === entry.profile.zoneId);
  if (taken) throw new Error(`аккаунт \`${entry.profile.roleId} (${entry.profile.zoneId})\` уже верифицирован у <@${taken[0]}> — сначала сними верификацию там`);
  store.profiles[discordId] = entry.profile;
  delete store.removed[discordId];
  save();
  try { fs.renameSync(archivedRawFile(discordId), rawFile(discordId)); } catch { /* не было */ }
  return entry.profile;
}

async function onReverify(interaction) {
  if (!interaction.memberPermissions?.has(PermissionFlagsBits.ManageRoles)) {
    return interaction.reply(ephemeral('Возвращать верификацию может только штаб (право «Управлять ролями»).'));
  }
  const user = interaction.options.getUser('player', true);
  await interaction.deferReply({ flags: EPHEMERAL });
  if (load().profiles[user.id]) return interaction.editReply(ephemeral(`У ${user} верификация и так есть.`));
  const member = await interaction.guild.members.fetch(user.id).catch(() => null);
  if (!member) return interaction.editReply(ephemeral(`${user} нет на сервере.`));
  const profile = restoreProfile(user.id);
  await grantVerified(member);
  if (!profile) {
    logEvent(interaction.guild, `↩️ ${interaction.user} вернул «✅ Проверен» ${user} (сохранённого профиля нет)`);
    const exempt = load().exempt[user.id];
    return interaction.editReply(ephemeral([
      `✅ ${user} снова «✅ Проверен», но сохранённого игрового профиля нет — ник и ранг не вернуть.`,
      exempt ? '🛡️ Он в исключениях — роль не снимется по дедлайну.' : '⚠️ После дедлайна роль снимется, если он не пройдёт верификацию. Чтобы оставить — `/исключение-верификации добавить`.',
    ].join('\n')));
  }
  const rankRole = await syncRankRole(member, profile.rank);
  if (profile.lanes?.length) await grantLanes(member, profile.lanes);
  const nickOk = await applyNickname(member, profile.nick);
  const acc = profile.roleId ? ` · аккаунт \`${profile.roleId} (${profile.zoneId})\`` : '';
  logEvent(interaction.guild, `↩️ ${interaction.user} вернул верификацию ${user}${profile.nick ? ` (**${profile.nick}**)` : ''}${acc}`);
  return interaction.editReply(ephemeral([
    `✅ Верификация ${user} возвращена${acc}.`,
    `Роли: ✅ Проверен${rankRole ? `, ${rankRole}` : ''}.${nickOk ? ` Ник: ${profile.nick}.` : ''}`,
  ].join('\n')));
}

async function onUnverify(interaction) {
  if (!interaction.memberPermissions?.has(PermissionFlagsBits.ManageRoles)) {
    return interaction.reply(ephemeral('Снимать верификацию может только штаб (право «Управлять ролями»).'));
  }
  const user = interaction.options.getUser('player', true);
  const reason = interaction.options.getString('reason')?.trim() || null;
  await interaction.deferReply({ flags: EPHEMERAL });
  const member = await interaction.guild.members.fetch(user.id).catch(() => null);
  const prev = removeProfile(user.id, { by: interaction.user.id });
  const removed = [];
  const notes = [];
  if (member) {
    // У человека из исключений «✅ Проверен» остаётся — снимаем только ранг/тир.
    const keepVerified = Boolean(load().exempt[user.id]);
    const drop = member.roles.cache.filter((r) => ACCOUNT_ROLE.test(r.name) && !(keepVerified && r.name === VERIFIED_ROLE));
    if (drop.size) {
      await member.roles.remove([...drop.keys()], `Снятие верификации: ${interaction.user.username}`)
        .then(() => removed.push(...drop.map((r) => r.name)))
        .catch((e) => notes.push(`роли не сняты: ${e.message}`));
    }
    if (member.nickname) await member.setNickname(null, 'Снятие верификации').catch((e) => notes.push(`ник не сброшен: ${e.message}`));
  }
  if (!prev && !removed.length) return interaction.editReply(ephemeral(`У ${user} нет верификации — снимать нечего.`));
  const acc = prev?.roleId ? ` · аккаунт \`${prev.roleId} (${prev.zoneId})\` освобождён (вернуть — /вернуть-верификацию)` : '';
  logEvent(interaction.guild, `🚫 ${interaction.user} снял верификацию с ${user}${prev?.nick ? ` (**${prev.nick}**)` : ''}${acc}${reason ? ` · ${reason}` : ''}`);
  return interaction.editReply(ephemeral([
    `✅ Верификация ${user} снята${acc}.`,
    removed.length ? `Сняты роли: ${removed.join(', ')}.` : null,
    !member ? 'Игрока нет на сервере — удалён только профиль.'
      : load().exempt[user.id] ? '🛡️ Игрок в исключениях — «✅ Проверен» оставлен.' : 'Сервер для игрока закрыт до новой верификации.',
    ...notes.map((n) => `⚠️ ${n}`),
  ].filter(Boolean).join('\n')));
}

export function registerVerify(client) {
  client.on(Events.InteractionCreate, async (interaction) => {
    const name = interaction.isChatInputCommand?.() ? interaction.commandName : null;
    const handler = { unverify: onUnverify, reverify: onReverify, 'verify-exempt': onExempt }[name];
    if (!handler) return;
    try {
      await handler(interaction);
    } catch (err) {
      console.error('Снятие верификации:', err.message);
      const content = `❌ Не получилось: ${err.message}`;
      if (interaction.deferred) await interaction.editReply({ content }).catch(() => {});
      else await interaction.reply(ephemeral(content)).catch(() => {});
    }
  });
  client.on(Events.InteractionCreate, async (interaction) => {
    const id = interaction.customId ?? '';
    if (!interaction.inGuild() || !id.startsWith('verify:')) return;
    const parts = id.split(':');
    try {
      if (interaction.isButton()) await onButton(interaction, parts[1], parts.slice(2));
      else if (interaction.isModalSubmit()) await onModal(interaction, parts[2], parts.slice(3));
    } catch (err) {
      // ошибки ввода игрока (неверный/старый код, не тот ID, кулдаун) — не баг бота: предупреждение, без отчёта штабу
      const userMistake = /^Moonton: (код |Moonton отклонил)|^не указан сервер|^игровой ID|^код уже отправлен/.test(err.message);
      (userMistake ? console.warn : console.error)('Верификация:', err.message, `[${id.split(':').slice(0, 3).join(':')}]`);
      const reply = ephemeral(`❌ Не получилось: ${err.message}`);
      if (interaction.deferred) await interaction.editReply({ content: reply.content, components: [] }).catch(() => {});
      else if (interaction.replied) await interaction.followUp(reply).catch(() => {});
      else await interaction.reply(reply).catch(() => {});
    }
  });
}

export const internals = { onButton, onModal, onUnverify, onReverify, onExempt, idModal, codeModal, helpModal, buildVerifyPanel, upsertProfile, getNick, api, lastCode, lastHelp, LANES };
