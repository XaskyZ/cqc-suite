/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
// Панель капитана: в категории каждого состава — закрытый канал «капитан» с кнопками управления своей командой.
// Канал видят капитан состава, менеджер организации и админы. Действия пишутся в #логи.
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
} from 'discord.js';
import { ROOT } from './config.js';
import {
  MANAGER_ROLE_ID,
  SLOTS,
  ensureMembers,
  isOrgManager,
  loadRoster,
  rosterLog,
  saveRoster,
  setRosterChangeHook,
  teamCategory,
  teamChat,
} from './roster.js';

const GUILD_ID = '1555337196691652669';
const STAFF_CHAT_ID = '1567309872767172680';
const MANAGER_STATE = path.join(ROOT, 'data', 'manager-panel.json');
const CHANNEL_NAME = '👑・капитан';
const EPHEMERAL = MessageFlags.Ephemeral;
const NO_PINGS = { parse: [] };

const mention = (id) => `<@${id}>`;
const clip = (text, max = 1900) => (text.length > max ? `${text.slice(0, max - 1)}…` : text);
const players = (team) => [...new Set([...Object.values(team.slots).filter(Boolean), ...team.subs])];
const canUse = (member, team) => isOrgManager(member) || member.id === team.captainId;
const text = (fields, id) => (fields.getTextInputValue(id) ?? '').trim();
const OTHER_RIVAL = '__other';

const input = (id, label, { max = 100, required = true, long = false, placeholder } = {}) => {
  const field = new TextInputBuilder().setCustomId(id).setStyle(long ? TextInputStyle.Paragraph : TextInputStyle.Short).setRequired(required).setMaxLength(max);
  if (placeholder) field.setPlaceholder(placeholder);
  return new LabelBuilder().setLabel(label).setTextInputComponent(field);
};
const modal = (action, key, title, ...fields) => new ModalBuilder().setCustomId(`cap:m:${action}:${key}`).setTitle(title.slice(0, 45)).addLabelComponents(...fields);

// ---------- панель ----------

function panelPayload(data, key) {
  const team = data.teams[key];
  const max = data.maxAbsences;
  const who = (id) => {
    if (!id) return '— *вакансия*';
    const n = (data.absences[id] ?? []).length;
    return `${mention(id)}${id === team.captainId ? ' 👑' : ''}${n ? ` · пропуски ${n}/${max}${n >= max ? ' ⚠️' : ''}` : ''}`;
  };
  const vacancies = SLOTS.filter(([s]) => !team.slots[s]).length;
  const embed = new EmbedBuilder().setColor(team.color).setTitle(`👑 Панель капитана · ${team.emoji} ${team.name}`)
    .setDescription([
      `Капитан: ${team.captainId ? mention(team.captainId) : '**не назначен**'}`,
      'Здесь ты управляешь своей командой кнопками. Ответы бота видишь только ты. Что делает каждая кнопка — в **📖 Гайде**.',
    ].join('\n'))
    .addFields(
      { name: `Основа${vacancies ? ` · вакансий: ${vacancies}` : ''}`, value: SLOTS.map(([s, title, emoji]) => `${emoji} **${title}:** ${who(team.slots[s])}`).join('\n') },
      { name: 'Замены', value: team.subs.length ? team.subs.map(who).join('\n') : '—' },
      { name: '1️⃣ Состав', value: 'Расставить игроков по позициям, обновить замены, отметить пропуск прака.' },
      { name: '2️⃣ Команда', value: 'Назначить прак, написать объявление в чат команды, посмотреть пропуски.' },
      { name: '3️⃣ Организация', value: 'Свободные игроки для набора, запрос менеджеру, гайд.' },
    )
    .setFooter({ text: `Доступ: капитан ${team.name}, менеджер организации и админы · действия пишутся в логи` });
  const btn = (id, label, emoji, style = ButtonStyle.Secondary) => new ButtonBuilder().setCustomId(id).setLabel(label).setEmoji(emoji).setStyle(style);
  const row = (...buttons) => new ActionRowBuilder().addComponents(...buttons);
  return {
    embeds: [embed],
    components: [
      row(btn(`roster:edit:${key}`, 'Состав', '✏️', ButtonStyle.Primary), btn(`roster:subs:${key}`, 'Замены', '🔁'), btn(`roster:absent:${key}`, 'Пропуск', '📋', ButtonStyle.Danger)),
      row(btn(`cap:prak:${key}`, 'Назначить прак', '⚔️', ButtonStyle.Primary), btn(`cap:announce:${key}`, 'Объявление команде', '📣', ButtonStyle.Primary), btn(`cap:abs:${key}`, 'Пропуски команды', '📊')),
      row(btn(`cap:free:${key}`, 'Свободные игроки', '🆓'), btn(`cap:ask:${key}`, 'Запрос менеджеру', '📨'), btn(`cap:guide:${key}`, 'Гайд', '📖', ButtonStyle.Success)),
    ],
    allowedMentions: NO_PINGS,
  };
}

function guidePayload(team) {
  const embed = new EmbedBuilder().setColor(team.color).setTitle(`📖 Гайд капитана · ${team.name}`).setDescription([
    '**Капитан** отвечает за состав, явку на праки и связь команды с менеджментом. Всё делается кнопками в этом канале.',
    '',
    '**✏️ Состав** — кто на какой позиции. Убрал игрока с позиции — бот снимет с него роль команды, поставил — выдаст.',
    '**🔁 Замены** — список запасных (до пяти). Игрок на основной позиции в замены не попадёт.',
    '**📋 Пропуск** — отметить, кто не пришёл на прак, с причиной. Счётчик виден на карточке в ростере; на лимите штаб получает уведомление.',
    '',
    '**⚔️ Назначить прак** — соперник, время и комментарий уходят в чат команды с пингом состава.',
    '**📣 Объявление команде** — сообщение в чат команды от твоего имени, с пингом или без.',
    '**📊 Пропуски команды** — у кого сколько пропусков и когда был последний.',
    '',
    '**🆓 Свободные игроки** — участники сервера без состава, кого можно позвать.',
    '**📨 Запрос менеджеру** — просьба менеджменту: перевод игрока, снятие пропуска, смена названия, спорная ситуация.',
    '',
    '**Чего капитан не может:** менять капитана, снимать пропуски, переименовывать и удалять состав — это делает менеджер организации. Напиши ему через «📨 Запрос менеджеру».',
    'В этом канале можно писать: он виден только тебе и менеджменту.',
  ].join('\n'));
  return { embeds: [embed] };
}

function absencesText(data, team) {
  const max = data.maxAbsences;
  const rows = players(team).map((id) => [id, data.absences[id] ?? []]).filter(([, list]) => list.length).sort((a, b) => b[1].length - a[1].length);
  if (!rows.length) return `📊 В **${team.name}** пропусков нет.`;
  return clip([`📊 **Пропуски ${team.name}** (лимит ${max})`, ...rows.map(([id, list]) => {
    const last = list.at(-1);
    return `${mention(id)} — **${list.length}/${max}**${list.length >= max ? ' ⚠️' : ''} · последний <t:${Math.floor(Date.parse(last.at) / 1000)}:d>${last.reason ? ` (${last.reason})` : ''}`;
  })].join('\n'));
}

// ---------- канал и сообщение ----------

async function panelChannel(guild, team) {
  const category = await teamCategory(guild, team);
  if (!category) return null;
  const found = (team.captainChannelId && guild.channels.cache.get(team.captainChannelId))
    ?? guild.channels.cache.find((c) => c.parentId === category.id && c.type === ChannelType.GuildText && c.name.includes('капитан'));
  if (found) return found;
  const open = PermissionFlagsBits.ViewChannel | PermissionFlagsBits.SendMessages | PermissionFlagsBits.ReadMessageHistory;
  const permissionOverwrites = [{ id: guild.id, type: 0, deny: PermissionFlagsBits.ViewChannel }];
  for (const id of [team.captainRoleId, MANAGER_ROLE_ID]) if (id && guild.roles.cache.has(id)) permissionOverwrites.push({ id, type: 0, allow: open });
  return guild.channels.create({
    name: CHANNEL_NAME, type: ChannelType.GuildText, parent: category.id, permissionOverwrites,
    topic: `Панель капитана ${team.name}: состав, замены, пропуски, праки. Видят капитан и менеджмент.`,
    reason: `Канал капитана ${team.name}`,
  });
}

const lastPayload = new Map();
let queue = Promise.resolve();

/** Создаёт недостающие каналы капитанов и обновляет панели во всех составах. */
export function refreshCaptainPanels(guild) {
  queue = queue.catch(() => {}).then(async () => {
    if (guild.id !== GUILD_ID) return;
    const data = loadRoster();
    for (const [key, team] of Object.entries(data.teams)) {
      try {
        const channel = await panelChannel(guild, team);
        if (!channel) continue;
        const payload = panelPayload(data, key);
        const json = JSON.stringify(payload);
        let message = team.captainMessageId ? await channel.messages.fetch(team.captainMessageId).catch(() => null) : null;
        if (message && lastPayload.get(key) !== json) await message.edit(payload);
        if (!message) message = await channel.send(payload);
        lastPayload.set(key, json);
        if (team.captainChannelId !== channel.id || team.captainMessageId !== message.id) {
          Object.assign(team, { captainChannelId: channel.id, captainMessageId: message.id });
          saveRoster();
        }
      } catch (err) {
        console.error(`Панель капитана ${team.name}:`, err.message);
      }
    }
  });
  return queue;
}

// ---------- кнопки и формы ----------

async function onButton(interaction, action, key, extra) {
  if (action === 'prakok' || action === 'prakno') return onPrakAnswer(interaction, action === 'prakok', key, extra);
  const data = loadRoster();
  const team = data.teams[key];
  const reply = (content) => interaction.reply({ content: clip(content), flags: EPHEMERAL, allowedMentions: NO_PINGS });

  if (action === 'prak') {
    // Соперник — команда организации из списка (прак придёт и в её чат) или своя, вписанная ниже.
    const rivals = Object.entries(data.teams).filter(([k]) => k !== key).slice(0, 24)
      .map(([k, t]) => ({ label: t.name.slice(0, 100), value: k }));
    return interaction.showModal(modal('prak', key, `Прак ${team.name}`,
      new LabelBuilder().setLabel('Соперник').setDescription('Команда CQC или «Другая команда»').setStringSelectMenuComponent(
        new StringSelectMenuBuilder().setCustomId('rival_team').setRequired(true).setMinValues(1).setMaxValues(1)
          .addOptions(...rivals, { label: 'Другая команда (впишу ниже)', value: OTHER_RIVAL, emoji: '✏️' }),
      ),
      input('rival', 'Другая команда — название', { max: 80, required: false, placeholder: 'Только если выбрал «Другая команда»' }),
      input('when', 'Когда', { max: 80, placeholder: 'Сегодня 21:00 по Астане' }),
      input('note', 'Комментарий (необязательно)', { max: 500, required: false, long: true }),
    ));
  }
  if (action === 'announce') {
    return interaction.showModal(modal('announce', key, `Объявление ${team.name}`,
      input('body', 'Текст', { max: 1500, long: true }),
      new LabelBuilder().setLabel('Пинг состава').setStringSelectMenuComponent(
        new StringSelectMenuBuilder().setCustomId('ping').setRequired(true).addOptions(
          { label: 'С пингом состава', value: 'yes', default: true },
          { label: 'Без пинга', value: 'no' },
        ),
      ),
    ));
  }
  if (action === 'ask') {
    return interaction.showModal(modal('ask', key, 'Запрос менеджеру',
      input('body', 'Что нужно', { max: 1500, long: true, placeholder: 'Например: перевести игрока, снять пропуск, сменить название' }),
    ));
  }
  if (action === 'abs') return reply(absencesText(data, team));
  if (action === 'guide') return interaction.reply({ ...guidePayload(team), flags: EPHEMERAL });
  if (action === 'free') {
    await interaction.deferReply({ flags: EPHEMERAL });
    await ensureMembers(interaction.guild);
    const taken = new Set(Object.values(data.teams).flatMap((t) => [...players(t), t.captainId].filter(Boolean)));
    return interaction.editReply({ content: clip(freePlayersText(interaction.guild.members.cache, taken)), allowedMentions: NO_PINGS });
  }
  return reply('Неизвестная кнопка.');
}

// ---------- праки между командами CQC ----------

/** Канал «капитан» состава (создаётся панелью; если ещё нет — создаём). */
async function captainChannelOf(guild, team) {
  return guild.channels.cache.get(team.captainChannelId) ?? await panelChannel(guild, team).catch(() => null);
}

/** «⚔️ Назначен прак» в чат команды с пингом состава. */
async function postPrak(guild, team, rivalLabel, when, note, author) {
  const chat = await teamChat(guild, team).catch(() => null);
  if (!chat) return null;
  const embed = new EmbedBuilder().setColor(team.color).setTitle('⚔️ Назначен прак').setTimestamp()
    .addFields(
      { name: 'Соперник', value: rivalLabel, inline: true },
      { name: 'Когда', value: when, inline: true },
      ...(note ? [{ name: 'Комментарий', value: note }] : []),
    )
    .setFooter({ text: 'Не можешь быть — сразу напиши капитану' });
  if (author) embed.setAuthor(author);
  return chat.send({ content: `<@&${team.roleId}>`, embeds: [embed], allowedMentions: { roles: [team.roleId] } });
}

/** Ответ капитана соперника на приглашение: key — его команда, fromKey — пригласившая. */
async function onPrakAnswer(interaction, accept, key, fromKey) {
  const { guild, user } = interaction;
  const data = loadRoster();
  const rival = data.teams[key];
  const from = data.teams[fromKey];
  if (!from) return interaction.reply({ content: 'Пригласившей команды уже нет.', flags: EPHEMERAL });
  const old = interaction.message.embeds[0];
  const field = (name) => old?.fields.find((f) => f.name === name)?.value ?? null;
  const when = field('Когда') ?? '—';
  const note = field('Комментарий');
  await interaction.deferUpdate();

  let links = '';
  if (accept) {
    const inviter = old?.author ? { name: old.author.name, iconURL: old.author.iconURL } : null;
    const acceptor = { name: `${interaction.member.displayName} · ${rival.name}`, iconURL: user.displayAvatarURL() };
    const [a, b] = await Promise.all([
      postPrak(guild, from, `**${rival.name}** (CQC)`, when, note, inviter),
      postPrak(guild, rival, `**${from.name}** (CQC)`, when, note, acceptor),
    ]);
    links = [a && `${from.name}: ${a.url}`, b && `${rival.name}: ${b.url}`].filter(Boolean).join('\n');
  }
  const embed = EmbedBuilder.from(old).setColor(accept ? 0x3ba55d : 0xed4245)
    .addFields({ name: 'Ответ', value: `${accept ? '✅ Принято' : '❌ Отклонено'} — ${user}` });
  await interaction.message.edit({ embeds: [embed], components: [], allowedMentions: NO_PINGS });

  const back = await captainChannelOf(guild, from);
  await back?.send({
    content: `${from.captainId ? `${mention(from.captainId)} ` : ''}${accept
      ? `✅ **${rival.name}** приняли прак на **${when}** — он отправлен в чаты обеих команд.`
      : `❌ **${rival.name}** отклонили прак на **${when}**.`}`,
    allowedMentions: { users: from.captainId ? [from.captainId] : [] },
  }).catch(() => {});
  rosterLog(guild, `${accept ? '✅' : '❌'} ${user} ${accept ? 'принял' : 'отклонил'} прак **${rival.name}** vs **${from.name}** (${when})`);
  return interaction.followUp({ content: accept ? `✅ Принято. Прак отправлен в чаты команд.${links ? `\n${links}` : ''}` : '❌ Отклонено, капитан пригласившей команды получил ответ.', flags: EPHEMERAL, allowedMentions: NO_PINGS });
}

async function onModal(interaction, action, key) {
  const { guild, user, fields } = interaction;
  const team = loadRoster().teams[key];
  await interaction.deferReply({ flags: EPHEMERAL });
  const done = (content) => interaction.editReply({ content: clip(content), allowedMentions: NO_PINGS });
  const author = { name: `${interaction.member.displayName} · ${team.name}`, iconURL: user.displayAvatarURL() };

  if (action === 'prak') {
    const data = loadRoster();
    const pick = fields.getStringSelectValues('rival_team')[0];
    const rivalKey = pick && pick !== OTHER_RIVAL && data.teams[pick] ? pick : null;
    const rivalName = rivalKey ? data.teams[rivalKey].name : text(fields, 'rival');
    if (!rivalName) return done('Выбрал «Другая команда» — впиши её название в поле ниже.');
    const when = text(fields, 'when');
    const note = text(fields, 'note');

    if (!rivalKey) { // соперник не из CQC — прак сразу в чат своей команды
      const msg = await postPrak(guild, team, rivalName, when, note, author);
      if (!msg) return done('Не нашёл чат команды.');
      rosterLog(guild, `⚔️ ${user} назначил прак **${team.name}** (${rivalName}, ${when})`);
      return done(`✅ Отправлено в чат команды: ${msg.url}`);
    }

    // соперник — команда CQC: приглашение её капитану с кнопками «Принять / Отклонить»
    const rival = data.teams[rivalKey];
    const target = await captainChannelOf(guild, rival);
    if (!target) return done(`Не нашёл канал капитана **${rival.name}** — договорись с ним напрямую.`);
    const invite = new EmbedBuilder().setColor(team.color).setAuthor(author).setTitle(`⚔️ ${team.name} зовёт вас на прак`)
      .addFields(
        { name: 'Команда', value: `**${team.name}**`, inline: true },
        { name: 'Когда', value: when, inline: true },
        ...(note ? [{ name: 'Комментарий', value: note }] : []),
      )
      .setFooter({ text: 'Примешь — прак появится в чатах обеих команд с пингом составов' })
      .setTimestamp();
    const row = new ActionRowBuilder().addComponents(
      // key = команда соперника: кнопки сможет нажать только её капитан (или менеджмент) — см. canUse
      new ButtonBuilder().setCustomId(`cap:prakok:${rivalKey}:${key}`).setLabel('Принять').setEmoji('✅').setStyle(ButtonStyle.Success),
      new ButtonBuilder().setCustomId(`cap:prakno:${rivalKey}:${key}`).setLabel('Отклонить').setEmoji('❌').setStyle(ButtonStyle.Danger),
    );
    const sent = await target.send({ content: rival.captainId ? mention(rival.captainId) : undefined, embeds: [invite], components: [row], allowedMentions: { users: rival.captainId ? [rival.captainId] : [] } });
    rosterLog(guild, `📨 ${user} пригласил **${rival.name}** на прак с **${team.name}** (${when})`);
    return done(`📨 Приглашение отправлено капитану **${rival.name}**: ${sent.url}\nКак только ответит — напишу сюда, а при согласии прак появится в чатах обеих команд.`);
  }

  if (action === 'announce') {
    const chat = await teamChat(guild, team);
    if (!chat) return done('Не нашёл чат команды.');
    const ping = fields.getStringSelectValues('ping')[0] === 'yes';
    const embed = new EmbedBuilder().setColor(team.color).setAuthor(author).setTimestamp()
      .setTitle('📣 Объявление капитана').setDescription(text(fields, 'body'));
    const msg = await chat.send({ ...(ping ? { content: `<@&${team.roleId}>` } : {}), embeds: [embed], allowedMentions: ping ? { roles: [team.roleId] } : NO_PINGS });
    rosterLog(guild, `📣 ${user} написал объявление команде **${team.name}** → ${msg.url}`);
    return done(`✅ Отправлено в чат команды: ${msg.url}`);
  }

  if (action === 'ask') {
    let state = {};
    try {
      state = JSON.parse(fs.readFileSync(MANAGER_STATE, 'utf8'));
    } catch {}
    const target = guild.channels.cache.get(state.channelId) ?? guild.channels.cache.get(STAFF_CHAT_ID);
    if (!target) return done('Не нашёл канал менеджмента.');
    const embed = new EmbedBuilder().setColor(team.color).setAuthor(author).setTitle(`📨 Запрос от капитана ${team.name}`)
      .setDescription(text(fields, 'body')).addFields({ name: 'Ответить', value: `${mention(user.id)} · <#${interaction.channelId}>` }).setTimestamp();
    await target.send({ content: `<@&${MANAGER_ROLE_ID}>`, embeds: [embed], allowedMentions: { roles: [MANAGER_ROLE_ID] } });
    rosterLog(guild, `📨 ${user} (капитан **${team.name}**) отправил запрос менеджеру`);
    return done('✅ Запрос отправлен менеджеру организации. Ответ придёт в этот канал или в личные сообщения.');
  }
  return done('Неизвестная форма.');
}

// ---------- регистрация ----------

export function registerCaptain(client) {
  client.on(Events.InteractionCreate, async (interaction) => {
    const id = interaction.customId ?? '';
    if (!interaction.inGuild() || !id.startsWith('cap:')) return;
    try {
      const parts = id.split(':');
      const isModal = interaction.isModalSubmit();
      const [action, key, extra] = isModal ? parts.slice(2) : parts.slice(1);
      const team = loadRoster().teams[key];
      if (!team) return void await interaction.reply({ content: 'Состав не найден.', flags: EPHEMERAL });
      if (!canUse(interaction.member, team)) {
        return void await interaction.reply({ content: `Эта панель — для капитана ${team.name}, менеджера организации и админов.`, flags: EPHEMERAL });
      }
      if (interaction.isButton()) await onButton(interaction, action, key, extra);
      else if (isModal) await onModal(interaction, action, key);
    } catch (err) {
      console.error('Капитан:', err);
      const reply = { content: `❌ Не получилось: ${err.message}`, flags: EPHEMERAL };
      if (interaction.deferred || interaction.replied) await interaction.editReply(reply).catch(() => {});
      else await interaction.reply(reply).catch(() => {});
    }
  });

  let timer = null;
  const refresh = (guild) => refreshCaptainPanels(guild).catch((err) => console.error('Панели капитанов:', err.message));
  setRosterChangeHook((guild) => {
    clearTimeout(timer);
    timer = setTimeout(() => refresh(guild), 3000);
  });
  client.once(Events.ClientReady, () => {
    const guild = client.guilds.cache.get(GUILD_ID);
    if (guild) refresh(guild);
  });
}

// Для тестов: сборка панели и обработчики без клиента Discord
export const internals = { panelPayload, guidePayload, absencesText, canUse, onButton, onModal };
