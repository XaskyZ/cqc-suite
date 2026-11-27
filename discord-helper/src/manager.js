/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
// Панель менеджера организации: канал в штабе с кнопками — составы, игроки, дисциплина, объявления, праки, должности.
// Прав Discord у роли менеджера нет: всё выполняет бот, каждое действие пишется в #логи и в журнал панели.
import fs from 'node:fs';
import path from 'node:path';
import { freePlayersText } from './freeplayers.js';
import {
  ActionRowBuilder,
  ButtonBuilder,
  ButtonStyle,
  ChannelType,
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
import {
  JOURNAL_FILE,
  MANAGER_ROLE_ID,
  SLOTS,
  createTeam,
  ensureMembers,
  isOrgManager,
  loadRoster,
  movePlayer,
  removePlayer,
  renderStaff,
  rerenderAll,
  rosterLog,
  saveRoster,
  setRosterChangeHook,
  teamChat,
} from './roster.js';

const GUILD_ID = '1555337196691652669';
const STAFF_CHAT_ID = '1567309872767172680'; // по нему находим категорию штаба
const CHANNEL_NAME = '🎛・панель-менеджера';
const STATE_FILE = path.join(ROOT, 'data', 'manager-panel.json');
const EPHEMERAL = MessageFlags.Ephemeral;
const NO_PINGS = { parse: [] };
const COLOR = 0xff5a1f;
// Должности, которые менеджер выдаёт сам (без прав администратора)
const POSITIONS = ['1570483389918879855', '1572168903826612245']; // Тренер, Аналитик
const TIMEOUTS = [['10 минут', 10], ['1 час', 60], ['6 часов', 360], ['1 день', 1440], ['3 дня', 4320], ['7 дней', 10080]];

// ---------- вспомогательное ----------

const teamMembers = (team) => [...new Set([...Object.values(team.slots).filter(Boolean), ...team.subs, team.captainId].filter(Boolean))];
const mention = (id) => `<@${id}>`;
const clip = (text, max = 1900) => (text.length > max ? `${text.slice(0, max - 1)}…` : text);
// Поля может не быть в форме вовсе (например, «who» есть не у всех) — тогда просто пусто.
const selectedUsers = (fields, id) => (fields.fields.has(id) ? [...(fields.getSelectedUsers(id)?.keys() ?? [])] : []);
const text = (fields, id) => fields.getTextInputValue(id).trim();

const input = (id, label, { value, max = 100, required = true, long = false, placeholder } = {}) => {
  const field = new TextInputBuilder().setCustomId(id).setStyle(long ? TextInputStyle.Paragraph : TextInputStyle.Short).setRequired(required).setMaxLength(max);
  if (value) field.setValue(value);
  if (placeholder) field.setPlaceholder(placeholder);
  return new LabelBuilder().setLabel(label).setTextInputComponent(field);
};
const userField = (id, label, required = true) => new LabelBuilder().setLabel(label).setUserSelectMenuComponent(
  new UserSelectMenuBuilder().setCustomId(id).setRequired(required).setMinValues(required ? 1 : 0).setMaxValues(1),
);
const choice = (id, label, options, { max = 1, required = true } = {}) => new LabelBuilder().setLabel(label).setStringSelectMenuComponent(
  new StringSelectMenuBuilder().setCustomId(id).setRequired(required).setMinValues(required ? 1 : 0).setMaxValues(Math.min(max, options.length))
    .addOptions(options.slice(0, 25)),
);
const teamOptions = (data, extra = []) => [
  ...extra,
  ...Object.entries(data.teams).map(([key, t]) => ({ label: `${t.emoji} ${t.name}`.slice(0, 100), value: key })),
].slice(0, 25);
const modal = (id, title, ...fields) => new ModalBuilder().setCustomId(`mgr:m:${id}`).setTitle(title.slice(0, 45)).addLabelComponents(...fields);

// Менеджер не трогает админов, владельца, ботов и других менеджеров
function protectedTarget(guild, member) {
  if (member.user.bot) return 'Это бот.';
  if (member.id === guild.ownerId || member.permissions.has(PermissionFlagsBits.Administrator)) return 'Этот участник — администратор, его не трогаем.';
  if (member.roles.cache.has(MANAGER_ROLE_ID)) return 'Это менеджер организации.';
  return null;
}

// ---------- панель ----------

function stats(data) {
  const teams = Object.values(data.teams);
  const players = new Set(teams.flatMap(teamMembers));
  const vacancies = teams.reduce((n, t) => n + SLOTS.filter(([s]) => !t.slots[s]).length, 0);
  const noCaptain = teams.filter((t) => !t.captainId).length;
  const absences = Object.values(data.absences).reduce((n, list) => n + list.length, 0);
  const atLimit = Object.values(data.absences).filter((list) => list.length >= data.maxAbsences).length;
  return { teams: teams.length, players: players.size, vacancies, noCaptain, absences, atLimit };
}

function panelPayload() {
  const data = loadRoster();
  const s = stats(data);
  const embed = new EmbedBuilder().setColor(COLOR).setTitle('🎛 Панель менеджера организации')
    .setDescription([
      'Здесь менеджер управляет организацией кнопками. Ответы приходят только тебе, остальные их не видят.',
      'Не знаешь, что делает кнопка, — нажми **📖 Гайд**.',
    ].join('\n'))
    .addFields(
      { name: '🛡 Составы', value: `**${s.teams}** · без капитана: **${s.noCaptain}**`, inline: true },
      { name: '👥 Игроки', value: `**${s.players}** в составах · вакансий: **${s.vacancies}**`, inline: true },
      { name: '📋 Пропуски', value: `**${s.absences}** · на лимите (${data.maxAbsences}): **${s.atLimit}**`, inline: true },
      { name: '1️⃣ Составы', value: 'Создать состав, управлять любым составом, перевести или убрать игрока, обновить ростер.' },
      { name: '2️⃣ Игроки и дисциплина', value: 'Карточка игрока, сводка пропусков, лимит пропусков, новый сезон, тайм-аут.' },
      { name: '3️⃣ Организация', value: 'Объявление, назначить прак, рассылка командам, должности штаба, свободные игроки.' },
      { name: '4️⃣ Обзор', value: 'Сводка по организации, журнал действий, гайд.' },
    )
    .setFooter({ text: 'Доступ: Менеджер организации и админы · каждое действие пишется в #логи' })
    .setTimestamp();
  const btn = (id, label, emoji, style = ButtonStyle.Secondary) => new ButtonBuilder().setCustomId(`mgr:${id}`).setLabel(label).setEmoji(emoji).setStyle(style);
  const row = (...buttons) => new ActionRowBuilder().addComponents(...buttons);
  return {
    embeds: [embed],
    components: [
      row(btn('create', 'Создать состав', '➕', ButtonStyle.Success), btn('team', 'Управление составом', '⚙️', ButtonStyle.Primary),
        btn('move', 'Перевод игрока', '🔀', ButtonStyle.Primary), btn('kick', 'Убрать из состава', '🚪'), btn('refresh', 'Обновить ростер', '🔄')),
      row(btn('player', 'Игрок', '🔎', ButtonStyle.Primary), btn('abs', 'Пропуски', '📋'), btn('limit', 'Лимит пропусков', '🎯'),
        btn('season', 'Новый сезон', '🧹', ButtonStyle.Danger), btn('timeout', 'Тайм-аут', '🔇', ButtonStyle.Danger)),
      row(btn('prak', 'Назначить прак', '⚔️', ButtonStyle.Primary),
        btn('cast', 'Рассылка командам', '✉️'), btn('staff', 'Должности', '🏛'), btn('free', 'Свободные игроки', '🆓')),
      row(btn('stats', 'Сводка', '📊'), btn('log', 'Журнал', '🧾'), btn('guide', 'Гайд', '📖', ButtonStyle.Success)),
    ],
    allowedMentions: NO_PINGS,
  };
}

function readState() {
  try {
    return JSON.parse(fs.readFileSync(STATE_FILE, 'utf8'));
  } catch {
    return {};
  }
}

async function panelChannel(guild, state) {
  await guild.channels.fetch();
  const found = (state.channelId && guild.channels.cache.get(state.channelId))
    ?? guild.channels.cache.find((c) => c.type === ChannelType.GuildText && c.name.includes('панель-менеджера'));
  if (found) return found;
  const parent = guild.channels.cache.get(STAFF_CHAT_ID)?.parent;
  if (!parent) throw new Error('Категория штаба не найдена');
  // Права как у штаба, но писать нельзя никому: в канале только панель
  const silent = PermissionFlagsBits.SendMessages | PermissionFlagsBits.CreatePublicThreads | PermissionFlagsBits.CreatePrivateThreads;
  const overwrites = parent.permissionOverwrites.cache.filter((o) => o.id !== MANAGER_ROLE_ID)
    .map((o) => ({ id: o.id, type: o.type, allow: o.allow.bitfield & ~silent, deny: o.deny.bitfield | silent }));
  overwrites.push({ id: MANAGER_ROLE_ID, type: 0, allow: PermissionFlagsBits.ViewChannel | PermissionFlagsBits.ReadMessageHistory, deny: silent });
  return guild.channels.create({
    name: CHANNEL_NAME, type: ChannelType.GuildText, parent: parent.id, permissionOverwrites: overwrites,
    topic: 'Панель управления организацией для менеджера: составы, игроки, праки, объявления. Гайд — по кнопке.',
    reason: 'Панель менеджера организации',
  });
}

let queue = Promise.resolve();
/** Создаёт канал и сообщение панели, если их нет; иначе обновляет сводку. */
export function refreshManagerPanel(guild) {
  queue = queue.catch(() => {}).then(async () => {
    if (guild.id !== GUILD_ID) return;
    const state = readState();
    const channel = await panelChannel(guild, state);
    let message = state.messageId ? await channel.messages.fetch(state.messageId).catch(() => null) : null;
    if (message) await message.edit(panelPayload());
    else message = await channel.send(panelPayload());
    if (state.channelId !== channel.id || state.messageId !== message.id) {
      fs.mkdirSync(path.dirname(STATE_FILE), { recursive: true });
      fs.writeFileSync(STATE_FILE, JSON.stringify({ channelId: channel.id, messageId: message.id }));
    }
  });
  return queue;
}

// ---------- гайд ----------

const GUIDE = {
  start: ['👋 С чего начать', [
    '**Менеджер организации** отвечает за составы, игроков и порядок в расписании. Ты управляешь всем кнопками в этом канале.',
    '',
    '• Ответы бота видишь только ты.',
    '• Каждое действие записывается в #логи с твоим именем и попадает в **🧾 Журнал**.',
    '• Кнопки на карточках в #ростеры тебе тоже доступны — как капитану любого состава.',
    '• Ошибся — почти всё правится той же кнопкой. Необратимы только «Удалить состав» и «Новый сезон»: бот переспросит.',
  ]],
  teams: ['🛡 Составы', [
    '**➕ Создать состав** — название, эмодзи, цвет карточки и капитан. Бот сам создаст роль состава, роль капитана, закрытую категорию с чатом, войсом и каналом драфтов и карточку в #ростеры.',
    '**⚙️ Управление составом** — выбери состав и получи его кнопки:',
    '• ✏️ Состав — пять позиций; 🔁 Замены — до пяти игроков;',
    '• 👑 Сменить капитана; 🎨 Название, эмодзи, цвет (роль и категория переименуются сами);',
    '• 📋 Пропуск, ↩️ Снять пропуск, 🧹 Обнулить пропуски;',
    '• 🗑️ Удалить состав — вместе с ролями и категорией, игроки остаются на сервере.',
    '**🔄 Обновить ростер** — перерисовать все карточки и сверить роли, если что-то разъехалось.',
  ]],
  players: ['👥 Игроки', [
    '**🔀 Перевод игрока** — кого, в какой состав и на какую позицию. Режим «Перевести» убирает его из прежних составов, «Добавить» — оставляет и там. Если позиция занята, прежний игрок уходит в замены.',
    '**🚪 Убрать из состава** — из одного состава или из всех сразу. Роль состава снимется сама, человек станет гостем.',
    '**🔎 Игрок** — карточка: составы, позиция, капитанство, пропуски с датами и причинами.',
    '**🆓 Свободные игроки** — кто на сервере без состава. Отсюда берём людей на вакансии.',
  ]],
  discipline: ['📋 Дисциплина', [
    '**📋 Пропуски** — список всех, у кого есть пропуски праков, от большего к меньшему.',
    '**🎯 Лимит пропусков** — сколько пропусков допустимо. При достижении лимита бот пишет в штаб.',
    '**🧹 Новый сезон** — обнуляет пропуски всем. Только в начале сезона.',
    '**🔇 Тайм-аут** — запрет писать и говорить на срок от 10 минут до 7 дней, с причиной. Там же снимается. Админов и других менеджеров трогать нельзя.',
  ]],
  org: ['📣 Объявления и праки', [
    '**📣 Объявление** — заголовок и текст уходят в #анонсы от имени организации. Можно пинговать всех или один состав.',
    '**⚔️ Назначить прак** — выбери составы, соперника и время. Каждый состав получит сообщение с пингом в свой чат.',
    '**✉️ Рассылка командам** — любой текст в чаты выбранных составов, с пингом или без.',
    '**🏛 Должности** — назначить или снять Тренера и Аналитика. Остальные должности меняет глава.',
  ]],
  rules: ['⚖️ Правила менеджера', [
    '• Все составы равны: переводы — по уровню игры и тир-листу, а не по дружбе.',
    '• Перед переводом игрока предупреди обоих капитанов.',
    '• Пропуск ставь в день прака и всегда с причиной.',
    '• @everyone — только для важного: турнир, общий сбор, изменения в организации.',
    '• Удаление состава и новый сезон согласуй с главой.',
    '• Сомневаешься — спроси в чате штаба, прежде чем нажать.',
  ]],
};

function guidePayload(key = 'start') {
  const [title, lines] = GUIDE[key] ?? GUIDE.start;
  const embed = new EmbedBuilder().setColor(COLOR).setTitle(`📖 Гайд менеджера · ${title}`).setDescription(lines.join('\n'))
    .setFooter({ text: 'Выбери раздел в меню ниже' });
  const menu = new StringSelectMenuBuilder().setCustomId('mgr:guidesel').setPlaceholder('Раздел гайда')
    .addOptions(Object.entries(GUIDE).map(([value, [label]]) => ({ label, value, default: value === key })));
  return { embeds: [embed], components: [new ActionRowBuilder().addComponents(menu)] };
}

// ---------- тексты сводок ----------

function statsText(data) {
  const lines = Object.values(data.teams).map((t) => {
    const empty = SLOTS.filter(([s]) => !t.slots[s]).map(([, title]) => title);
    const abs = teamMembers(t).reduce((n, id) => n + (data.absences[id]?.length ?? 0), 0);
    return [
      `${t.emoji} **${t.name}** — ${5 - empty.length}/5, замен: ${t.subs.length}, пропусков: ${abs}`,
      `-# капитан: ${t.captainId ? mention(t.captainId) : '⚠️ нет'}${empty.length ? ` · вакансии: ${empty.join(', ')}` : ''}`,
    ].join('\n');
  });
  const s = stats(data);
  return clip([`📊 **Сводка организации** — составов: ${s.teams}, игроков: ${s.players}, вакансий: ${s.vacancies}`, '', ...lines].join('\n'));
}

function absencesText(data) {
  const rows = Object.entries(data.absences).filter(([, list]) => list.length).sort((a, b) => b[1].length - a[1].length);
  if (!rows.length) return '📋 Пропусков нет ни у кого.';
  const max = data.maxAbsences;
  return clip([`📋 **Пропуски праков** (лимит ${max})`, ...rows.map(([id, list]) => {
    const last = list.at(-1);
    return `${mention(id)} — **${list.length}/${max}**${list.length >= max ? ' ⚠️' : ''} · последний <t:${Math.floor(Date.parse(last.at) / 1000)}:d>${last.reason ? ` (${last.reason})` : ''}`;
  })].join('\n'));
}

function playerText(data, member, userId) {
  const max = data.maxAbsences;
  const places = Object.values(data.teams).flatMap((t) => {
    const slot = SLOTS.find(([s]) => t.slots[s] === userId)?.[1] ?? (t.subs.includes(userId) ? 'замена' : null);
    const cap = t.captainId === userId;
    if (!slot && !cap) return [];
    return [`${t.emoji} **${t.name}** — ${[slot, cap && 'капитан 👑'].filter(Boolean).join(', ')}`];
  });
  const list = data.absences[userId] ?? [];
  const lines = [
    `🔎 **Игрок** ${mention(userId)}${member ? ` · на сервере с <t:${Math.floor(member.joinedTimestamp / 1000)}:d>` : ' · уже не на сервере'}`,
    '',
    '**Составы:**', ...(places.length ? places : ['— без состава']),
    '',
    `**Пропуски: ${list.length}/${max}**`,
    ...list.slice(-5).map((a) => `• <t:${Math.floor(Date.parse(a.at) / 1000)}:d> — ${a.reason ?? 'без причины'} (отметил ${mention(a.by)})`),
  ];
  if (member) {
    const roles = member.roles.cache.filter((r) => r.id !== member.guild.id).sort((a, b) => b.position - a.position).map((r) => r.name);
    lines.push('', `**Роли:** ${roles.join(', ') || '—'}`);
    if (member.communicationDisabledUntilTimestamp > Date.now()) lines.push(`🔇 Тайм-аут до <t:${Math.floor(member.communicationDisabledUntilTimestamp / 1000)}:f>`);
  }
  return clip(lines.join('\n'));
}

function journalText() {
  let rows = [];
  try {
    rows = fs.readFileSync(JOURNAL_FILE, 'utf8').trim().split('\n').slice(-15).map((line) => JSON.parse(line));
  } catch {}
  if (!rows.length) return '🧾 Журнал пока пуст.';
  return clip(['🧾 **Последние действия**', ...rows.reverse().map((r) => `<t:${Math.floor(r.at / 1000)}:R> ${r.text.split('\n')[0]}`)].join('\n'));
}

// ---------- кнопки ----------

async function onButton(interaction, action) {
  const { guild } = interaction;
  const data = loadRoster();
  const reply = (content, extra = {}) => interaction.reply({ content, flags: EPHEMERAL, allowedMentions: NO_PINGS, ...extra });
  const needTeams = () => (Object.keys(data.teams).length ? null : reply('Составов пока нет — сначала создай состав.'));
  const slotOptions = [...SLOTS.map(([value, label]) => ({ label, value })), { label: 'Замена', value: 'sub' }];

  if (action === 'create') {
    return interaction.showModal(modal('create', 'Новый состав',
      input('name', 'Название', { max: 40 }),
      input('emoji', 'Эмодзи', { max: 16, placeholder: '🔥' }),
      input('color', 'Цвет карточки (#hex)', { max: 7, value: '#ff5a1f' }),
      userField('captain', 'Капитан (можно назначить позже)', false),
    ));
  }
  if (action === 'team') {
    if (needTeams()) return undefined;
    const menu = new StringSelectMenuBuilder().setCustomId('mgr:pickteam').setPlaceholder('Выбери состав').addOptions(teamOptions(data));
    return reply('⚙️ Каким составом управляем?', { components: [new ActionRowBuilder().addComponents(menu)] });
  }
  if (action === 'move') {
    if (needTeams()) return undefined;
    return interaction.showModal(modal('move', 'Перевод игрока',
      userField('who', 'Игрок'),
      choice('team', 'В какой состав', teamOptions(data)),
      choice('slot', 'Позиция', slotOptions),
      choice('mode', 'Прежние составы', [
        { label: 'Перевести — убрать из прежних составов', value: 'move' },
        { label: 'Добавить — оставить и в прежних', value: 'add' },
      ]),
    ));
  }
  if (action === 'kick') {
    if (needTeams()) return undefined;
    return interaction.showModal(modal('kick', 'Убрать из состава',
      userField('who', 'Игрок'),
      choice('team', 'Откуда', teamOptions(data, [{ label: 'Из всех составов', value: 'all' }])),
    ));
  }
  if (action === 'refresh') {
    await interaction.deferReply({ flags: EPHEMERAL });
    await rerenderAll(guild);
    await refreshManagerPanel(guild);
    return interaction.editReply('✅ Ростер перерисован, роли составов сверены.');
  }
  if (action === 'player') return interaction.showModal(modal('player', 'Карточка игрока', userField('who', 'Игрок')));
  if (action === 'abs') return reply(absencesText(data));
  if (action === 'limit') {
    return interaction.showModal(modal('limit', 'Лимит пропусков',
      input('max', 'Сколько пропусков допустимо (1–20)', { max: 2, value: String(data.maxAbsences) })));
  }
  if (action === 'season') {
    const row = new ActionRowBuilder().addComponents(
      new ButtonBuilder().setCustomId('mgr:seasonyes').setLabel('Да, обнулить пропуски всем').setStyle(ButtonStyle.Danger),
    );
    return reply(`🧹 Новый сезон: обнулить **все** пропуски (${stats(data).absences}) у всех составов? Вернуть их будет нельзя.`, { components: [row] });
  }
  if (action === 'seasonyes') {
    await interaction.update({ content: '⏳ Обнуляю…', components: [] });
    const total = stats(data).absences;
    data.absences = {};
    saveRoster();
    await rerenderAll(guild);
    rosterLog(guild, `🧹 ${interaction.user} начал новый сезон: обнулены все пропуски (${total})`);
    return interaction.editReply('✅ Новый сезон: пропуски обнулены у всех.');
  }
  if (action === 'timeout') {
    return interaction.showModal(modal('timeout', 'Тайм-аут',
      userField('who', 'Участник'),
      choice('time', 'Срок', [...TIMEOUTS.map(([label, min]) => ({ label, value: String(min) })), { label: 'Снять тайм-аут', value: '0' }]),
      input('reason', 'Причина', { max: 200, required: false }),
    ));
  }
  if (action === 'cast') {
    if (needTeams()) return undefined;
    return interaction.showModal(modal('cast', 'Рассылка командам',
      choice('teams', 'Каким составам', teamOptions(data), { max: 25 }),
      input('body', 'Текст', { max: 1800, long: true }),
      choice('ping', 'Пинговать состав', [{ label: 'Да, с пингом роли', value: 'yes' }, { label: 'Нет, тихо', value: 'no' }]),
    ));
  }
  if (action === 'staff') {
    const roles = POSITIONS.map((id) => guild.roles.cache.get(id)).filter(Boolean);
    if (!roles.length) return reply('Роли должностей не найдены.');
    return interaction.showModal(modal('staff', 'Должности штаба',
      userField('who', 'Участник'),
      choice('role', 'Должность', roles.map((r) => ({ label: r.name, value: r.id }))),
      choice('act', 'Действие', [{ label: 'Назначить', value: 'add' }, { label: 'Снять', value: 'remove' }]),
    ));
  }
  if (action === 'free') {
    await interaction.deferReply({ flags: EPHEMERAL });
    await ensureMembers(guild);
    const taken = new Set(Object.values(data.teams).flatMap(teamMembers));
    return interaction.editReply({ content: clip(freePlayersText(guild.members.cache, taken)), allowedMentions: NO_PINGS });
  }
  if (action === 'stats') return reply(statsText(data));
  if (action === 'log') return reply(journalText());
  if (action === 'guide') return interaction.reply({ ...guidePayload(), flags: EPHEMERAL });
  return reply('Неизвестная кнопка.');
}

async function onSelect(interaction, action) {
  if (action === 'guidesel') return interaction.update(guidePayload(interaction.values[0]));
  if (action !== 'pickteam') return undefined;
  const key = interaction.values[0];
  const team = loadRoster().teams[key];
  if (!team) return interaction.update({ content: 'Состав не найден.', components: [] });
  const btn = (id, label, emoji, style = ButtonStyle.Secondary) => new ButtonBuilder().setCustomId(`roster:${id}:${key}`).setLabel(label).setEmoji(emoji).setStyle(style);
  return interaction.update({
    content: `⚙️ **${team.emoji} ${team.name}** — капитан: ${team.captainId ? mention(team.captainId) : 'не назначен'}`,
    components: [
      new ActionRowBuilder().addComponents(btn('edit', 'Состав', '✏️', ButtonStyle.Primary), btn('subs', 'Замены', '🔁'),
        btn('captain', 'Сменить капитана', '👑', ButtonStyle.Primary), btn('settings', 'Название, эмодзи, цвет', '🎨')),
      new ActionRowBuilder().addComponents(btn('absent', 'Пропуск', '📋'), btn('undo', 'Снять пропуск', '↩️'),
        btn('reset', 'Обнулить пропуски', '🧹', ButtonStyle.Danger), btn('delete', 'Удалить состав', '🗑️', ButtonStyle.Danger)),
    ],
    allowedMentions: NO_PINGS,
  });
}

// ---------- формы ----------

async function onModal(interaction, action) {
  const { guild, user, fields } = interaction;
  const data = loadRoster();
  await interaction.deferReply({ flags: EPHEMERAL });
  const done = (content) => interaction.editReply({ content: clip(content), allowedMentions: NO_PINGS });
  const pick = (id) => fields.getStringSelectValues(id);
  const who = selectedUsers(fields, 'who')[0];
  const author = { name: `${interaction.member.displayName} · менеджмент Phoenix`, iconURL: user.displayAvatarURL() };

  if (action === 'create') {
    const hex = (text(fields, 'color') || 'ff5a1f').replace(/^#/, '');
    if (!/^[0-9a-f]{6}$/i.test(hex)) return done('Цвет — шесть hex-цифр, например #ff5a1f.');
    const captainId = selectedUsers(fields, 'captain')[0] ?? null;
    const team = await createTeam(guild, { name: text(fields, 'name'), emoji: text(fields, 'emoji'), color: parseInt(hex, 16), captainId });
    rosterLog(guild, `➕ ${user} создал состав **${team.name}**${captainId ? `, капитан ${mention(captainId)}` : ''}`);
    return done(`✅ Состав **${team.emoji} ${team.name}** создан: роль <@&${team.roleId}>, роль капитана, категория с каналами и карточка в ростере.\nДальше: «⚙️ Управление составом» → «✏️ Состав».`);
  }

  if (action === 'move') {
    const [toKey] = pick('team');
    const lines = await movePlayer(guild, who, toKey, pick('slot')[0], { keepOthers: pick('mode')[0] === 'add' });
    rosterLog(guild, `🔀 ${user} перевёл ${mention(who)}: ${lines.join('; ')}`);
    return done(`✅ ${mention(who)}: ${lines.join('; ')}.`);
  }

  if (action === 'kick') {
    const names = await removePlayer(guild, who, pick('team')[0]);
    if (!names.length) return done('Этого игрока там и не было.');
    rosterLog(guild, `🚪 ${user} убрал ${mention(who)} из: ${names.join(', ')}`);
    return done(`✅ ${mention(who)} убран из: ${names.join(', ')}. Роли сняты.`);
  }

  if (action === 'player') {
    const member = await guild.members.fetch({ user: who, force: true }).catch(() => null);
    return done(playerText(data, member, who));
  }

  if (action === 'limit') {
    const max = Number(text(fields, 'max'));
    if (!Number.isInteger(max) || max < 1 || max > 20) return done('Нужно целое число от 1 до 20.');
    const before = data.maxAbsences;
    data.maxAbsences = max;
    saveRoster();
    await rerenderAll(guild);
    rosterLog(guild, `🎯 ${user} изменил лимит пропусков: ${before} → ${max}`);
    return done(`✅ Лимит пропусков: ${before} → ${max}.`);
  }

  if (action === 'timeout') {
    const member = await guild.members.fetch({ user: who, force: true }).catch(() => null);
    if (!member) return done('Участника нет на сервере.');
    const stop = protectedTarget(guild, member);
    if (stop) return done(`❌ ${stop}`);
    if (!member.moderatable) return done('❌ Бот не может выдать тайм-аут этому участнику (его роль выше роли бота).');
    const minutes = Number(pick('time')[0]);
    const reason = text(fields, 'reason') || 'без причины';
    await member.timeout(minutes ? minutes * 60_000 : null, `${user.username}: ${reason}`.slice(0, 500));
    const label = TIMEOUTS.find(([, min]) => min === minutes)?.[0];
    rosterLog(guild, minutes ? `🔇 ${user} выдал тайм-аут ${mention(who)} на ${label}: ${reason}` : `🔊 ${user} снял тайм-аут с ${mention(who)}`);
    return done(minutes ? `✅ Тайм-аут ${mention(who)} на ${label}.` : `✅ Тайм-аут с ${mention(who)} снят.`);
  }

  if (action === 'prak' || action === 'cast') {
    const keys = pick('teams').filter((k) => data.teams[k]);
    const ping = action === 'prak' || pick('ping')[0] === 'yes';
    const embed = new EmbedBuilder().setColor(COLOR).setAuthor(author).setTimestamp();
    if (action === 'prak') {
      const note = text(fields, 'note');
      embed.setTitle('⚔️ Назначен прак').addFields(
        { name: 'Соперник', value: text(fields, 'rival'), inline: true },
        { name: 'Когда', value: text(fields, 'when'), inline: true },
        ...(note ? [{ name: 'Комментарий', value: note }] : []),
      ).setFooter({ text: 'Не можешь быть — сразу напиши капитану' });
    } else {
      embed.setTitle('✉️ Сообщение от менеджмента').setDescription(text(fields, 'body'));
    }
    const sent = [];
    const failed = [];
    for (const key of keys) {
      const team = data.teams[key];
      const chat = await teamChat(guild, team);
      const ok = chat && await chat.send({
        ...(ping ? { content: `<@&${team.roleId}>` } : {}), embeds: [embed], allowedMentions: ping ? { roles: [team.roleId] } : NO_PINGS,
      }).catch(() => null);
      (ok ? sent : failed).push(team.name);
    }
    const what = action === 'prak' ? `назначил прак (${text(fields, 'rival')}, ${text(fields, 'when')})` : 'сделал рассылку';
    rosterLog(guild, `${action === 'prak' ? '⚔️' : '✉️'} ${user} ${what}: ${sent.join(', ') || '—'}`);
    return done(`✅ Отправлено: ${sent.join(', ') || '—'}${failed.length ? `\n⚠️ Не нашёл чат у: ${failed.join(', ')}` : ''}`);
  }

  if (action === 'staff') {
    const [roleId] = pick('role');
    const add = pick('act')[0] === 'add';
    if (!POSITIONS.includes(roleId)) return done('Этой должностью менеджер не управляет.');
    const member = await guild.members.fetch({ user: who, force: true }).catch(() => null);
    if (!member || member.user.bot) return done('Выбери участника сервера, не бота.');
    const role = guild.roles.cache.get(roleId);
    if (member.roles.cache.has(roleId) === add) return done(add ? 'Эта должность уже назначена.' : 'У участника нет этой должности.');
    const reason = `Панель менеджера: ${user.username}`;
    if (add) await member.roles.add(roleId, reason);
    else await member.roles.remove(roleId, reason);
    rosterLog(guild, `🏛 ${user} ${add ? 'назначил' : 'снял'} должность **${role.name}** ${add ? 'участнику' : 'у'} ${mention(who)}`);
    return done(`✅ Должность **${role.name}** ${add ? 'назначена' : 'снята'}: ${mention(who)}.`);
  }
  return done('Неизвестная форма.');
}

// ---------- регистрация ----------

export function registerManager(client) {
  client.on(Events.InteractionCreate, async (interaction) => {
    const id = interaction.customId ?? '';
    if (!interaction.inGuild() || !id.startsWith('mgr:')) return;
    try {
      if (interaction.guildId !== GUILD_ID || !isOrgManager(interaction.member)) {
        await interaction.reply({ content: 'Панель — только для менеджера организации и админов.', flags: EPHEMERAL });
        return;
      }
      const [, action, sub] = id.split(':');
      if (interaction.isButton()) await onButton(interaction, action);
      else if (interaction.isStringSelectMenu()) await onSelect(interaction, action);
      else if (interaction.isModalSubmit()) await onModal(interaction, sub);
    } catch (err) {
      console.error('Менеджер:', err);
      const reply = { content: `❌ Не получилось: ${err.message}`, flags: EPHEMERAL };
      if (interaction.deferred || interaction.replied) await interaction.editReply(reply).catch(() => {});
      else await interaction.reply(reply).catch(() => {});
    }
  });

  const refresh = (guild) => refreshManagerPanel(guild).catch((err) => console.error('Панель менеджера:', err.message));
  let timer = null;
  // Любая правка ростера (и с карточек тоже) обновляет сводку на панели
  setRosterChangeHook((guild) => {
    clearTimeout(timer);
    timer = setTimeout(() => refresh(guild), 2000);
  });
  client.once(Events.ClientReady, () => {
    const guild = client.guilds.cache.get(GUILD_ID);
    if (!guild) return;
    refresh(guild);
    renderStaff(guild).catch(() => {});
  });
}

// Для тестов: сборка панели, гайда и обработчики без клиента Discord
export const internals = { panelPayload, guidePayload, onButton, onSelect, onModal, statsText, absencesText, playerText };
