/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
// Тикеты: панель с кнопками → форма (modal) → приватный канал «автор + админы» → закрытие с расшифровкой в #логи.
// Анонимный репорт не создаёт канал: уходит в #штаб без имени автора.
// Состояние хранится в самих каналах (topic = ticket:<тип>:<id автора>), поэтому переживает перезапуск бота.
import {
  ActionRowBuilder,
  AttachmentBuilder,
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
import { config } from './config.js';

const CATEGORY_NAME = '🎫 Тикеты';
const NO_PINGS = { parse: [] };

const POSITIONS = ['Модератор', 'Администратор', 'Тренер', 'Аналитик', 'Менеджер', 'Другое'];

const text = (id, label, style, { required = true, placeholder, max = 1000 } = {}) => {
  const input = new TextInputBuilder().setCustomId(id).setStyle(style).setRequired(required).setMaxLength(max);
  if (placeholder) input.setPlaceholder(placeholder);
  return new LabelBuilder().setLabel(label).setTextInputComponent(input);
};

export const TICKET_TYPES = {
  suggestion: {
    button: ['Предложить идею', '💡', ButtonStyle.Success],
    title: 'Предложение',
    prefix: 'идея',
    color: 0x57f287,
    fields: () => [
      text('topic', 'Название идеи', TextInputStyle.Short, { max: 100 }),
      text('details', 'Что предлагаешь и зачем?', TextInputStyle.Paragraph, { placeholder: 'Опиши идею и какую задачу она решает' }),
      text('example', 'Примеры или ссылки', TextInputStyle.Paragraph, { required: false, placeholder: 'Необязательно. Скриншоты можно прикрепить в тикете' }),
    ],
    read: (f) => [
      ['Идея', f.getTextInputValue('topic')],
      ['Описание', f.getTextInputValue('details')],
      ['Примеры', f.getTextInputValue('example') || '—'],
    ],
  },
  apply: {
    button: ['Заявка в штаб', '📝', ButtonStyle.Primary],
    title: 'Заявка в штаб',
    prefix: 'заявка',
    color: 0x3b6cff,
    fields: () => [
      new LabelBuilder().setLabel('На какую роль').setStringSelectMenuComponent(
        new StringSelectMenuBuilder().setCustomId('position').setRequired(true)
          .addOptions(POSITIONS.map((p) => ({ label: p, value: p }))),
      ),
      text('age', 'Возраст', TextInputStyle.Short, { max: 3 }),
      text('why', 'Почему именно ты?', TextInputStyle.Paragraph, { placeholder: 'Опыт, что умеешь, чем полезен' }),
      text('time', 'Сколько времени готов уделять?', TextInputStyle.Short, { max: 100 }),
    ],
    read: (f) => [
      ['Роль', f.getStringSelectValues('position')[0]],
      ['Возраст', f.getTextInputValue('age')],
      ['Почему именно ты', f.getTextInputValue('why')],
      ['Время', f.getTextInputValue('time')],
    ],
  },
  report: {
    button: ['Репорт', '🚨', ButtonStyle.Danger],
    title: 'Репорт на участника',
    prefix: 'репорт',
    color: 0xed4245,
    fields: reportFields,
    read: readReport,
  },
  anon: {
    button: ['Анонимный репорт', '🕵️', ButtonStyle.Secondary],
    title: 'Анонимный репорт',
    color: 0x4f545c,
    anonymous: true,
    fields: reportFields,
    read: readReport,
  },
  question: {
    button: ['Вопрос штабу', '❓', ButtonStyle.Secondary],
    title: 'Вопрос штабу',
    prefix: 'вопрос',
    color: 0xf5c518,
    fields: () => [
      text('topic', 'Тема', TextInputStyle.Short, { max: 100 }),
      text('details', 'Подробно', TextInputStyle.Paragraph),
    ],
    read: (f) => [['Тема', f.getTextInputValue('topic')], ['Подробно', f.getTextInputValue('details')]],
  },
};

function reportFields() {
  return [
    new LabelBuilder().setLabel('На кого').setUserSelectMenuComponent(
      new UserSelectMenuBuilder().setCustomId('target').setRequired(true).setMaxValues(1),
    ),
    text('what', 'Что случилось?', TextInputStyle.Paragraph),
    text('proof', 'Доказательства', TextInputStyle.Paragraph, { required: false, placeholder: 'Ссылки на сообщения/скрины. Скрины можно скинуть потом в тикет' }),
  ];
}

function readReport(f) {
  const target = f.getSelectedUsers('target')?.first();
  return [
    ['На кого', target ? `${target} (${target.username})` : '—'],
    ['Что случилось', f.getTextInputValue('what')],
    ['Доказательства', f.getTextInputValue('proof') || '—'],
  ];
}

const clip = (s, max = 1024) => (s.length > max ? `${s.slice(0, max - 1)}…` : s);

/** Сообщение-панель с кнопками (публикуется инструментом post_ticket_panel). */
export function buildTicketPanel() {
  const embed = new EmbedBuilder()
    .setColor(0xff5a1f)
    .setTitle('🎫 Обращения в штаб')
    .setDescription([
      '**💡 Предложить идею** — улучшение сервера, тренировок или работы команды.',
      '**📝 Заявка в штаб** — хочешь стать модератором, тренером, аналитиком?',
      '**🚨 Репорт** — пожаловаться на участника. Откроется приватный канал с тобой и штабом.',
      '**🕵️ Анонимный репорт** — штаб получит жалобу без твоего имени.',
      '**❓ Вопрос штабу** — всё остальное.',
    ].join('\n\n'))
    .setFooter({ text: 'Тикет видят только ты и администрация' });
  const row = new ActionRowBuilder().addComponents(
    Object.entries(TICKET_TYPES).map(([type, t]) => new ButtonBuilder()
      .setCustomId(`ticket:open:${type}`).setLabel(t.button[0]).setEmoji(t.button[1]).setStyle(t.button[2])),
  );
  return { embeds: [embed], components: [row] };
}

const configuredChannel = (guild, ids) => ids.map(id => guild.channels.cache.get(id)).find(c => c?.type === ChannelType.GuildText);
const staffChannel = (guild) => configuredChannel(guild, config.ticketStaffChannelIds)
  ?? guild.channels.cache.find((c) => c.type === ChannelType.GuildText && c.name.includes('штаб'));
const logChannel = (guild) => configuredChannel(guild, config.ticketLogChannelIds)
  ?? guild.channels.cache.find((c) => c.type === ChannelType.GuildText && c.name.includes('логи'));

async function ticketCategory(guild) {
  const existing = guild.channels.cache.find((c) => c.type === ChannelType.GuildCategory && c.name === CATEGORY_NAME);
  if (existing) return existing;
  return guild.channels.create({
    name: CATEGORY_NAME,
    type: ChannelType.GuildCategory,
    permissionOverwrites: [{ id: guild.id, deny: [PermissionFlagsBits.ViewChannel] }],
  });
}

function answersEmbed(t, answers, author) {
  const embed = new EmbedBuilder().setColor(t.color).setTitle(`${t.button[1]} ${t.title}`).setTimestamp()
    .addFields(answers.map(([name, value]) => ({ name, value: clip(value || '—') })));
  if (author) embed.setAuthor({ name: author.username, iconURL: author.displayAvatarURL() });
  return embed;
}

async function openModal(interaction, type) {
  const t = TICKET_TYPES[type];
  if (!t.anonymous) {
    const open = interaction.guild.channels.cache.find((c) => c.topic === `ticket:${type}:${interaction.user.id}`);
    if (open) {
      await interaction.reply({ content: `У тебя уже открыт тикет: ${open}`, flags: MessageFlags.Ephemeral });
      return;
    }
  }
  const modal = new ModalBuilder().setCustomId(`ticket:submit:${type}`).setTitle(t.title).addLabelComponents(...t.fields());
  await interaction.showModal(modal);
}

async function submit(interaction, type) {
  const t = TICKET_TYPES[type];
  const { guild, user } = interaction;
  const answers = t.read(interaction.fields);
  await interaction.deferReply({ flags: MessageFlags.Ephemeral });

  if (t.anonymous) {
    const staff = staffChannel(guild);
    if (!staff) throw new Error('Нет канала штаба');
    await staff.send({ embeds: [answersEmbed(t, answers, null).setFooter({ text: 'Автор скрыт' })], allowedMentions: NO_PINGS });
    await interaction.editReply('✅ Жалоба анонимно отправлена штабу. Спасибо!');
    return;
  }

  const category = await ticketCategory(guild);
  const channel = await guild.channels.create({
    name: `${t.prefix}-${user.username}`.slice(0, 90),
    type: ChannelType.GuildText,
    parent: category.id,
    topic: `ticket:${type}:${user.id}`,
    permissionOverwrites: [
      { id: guild.id, deny: [PermissionFlagsBits.ViewChannel] },
      {
        id: user.id,
        allow: [PermissionFlagsBits.ViewChannel, PermissionFlagsBits.SendMessages, PermissionFlagsBits.ReadMessageHistory,
          PermissionFlagsBits.AttachFiles, PermissionFlagsBits.EmbedLinks],
      },
    ],
  });
  const close = new ActionRowBuilder().addComponents(
    new ButtonBuilder().setCustomId('ticket:close').setLabel('Закрыть тикет').setEmoji('🔒').setStyle(ButtonStyle.Secondary),
  );
  await channel.send({
    content: `${user}, тикет открыт — штаб ответит здесь. Можешь дописать подробности и скинуть скрины.`,
    embeds: [answersEmbed(t, answers, user)],
    components: [close],
    allowedMentions: { users: [user.id] },
  });
  await staffChannel(guild)?.send({ content: `${t.button[1]} Новый тикет «${t.title}» от ${user}: ${channel}`, allowedMentions: NO_PINGS });
  await interaction.editReply(`✅ Тикет создан: ${channel}`);
}

async function closeTicket(interaction) {
  const { channel, member, guild } = interaction;
  const [, type, authorId] = (channel.topic ?? '').split(':');
  if (!type) return interaction.reply({ content: 'Это не тикет.', flags: MessageFlags.Ephemeral });
  if (member.id !== authorId && !member.permissions.has(PermissionFlagsBits.Administrator)) {
    return interaction.reply({ content: 'Закрыть может автор или администратор.', flags: MessageFlags.Ephemeral });
  }
  await interaction.reply(`🔒 Тикет закрывает ${member}. Канал удалится через 5 секунд.`);

  const messages = [...(await channel.messages.fetch({ limit: 100 })).values()].reverse();
  const transcript = messages.map((m) => {
    const time = new Date(m.createdTimestamp).toLocaleString('ru-RU');
    const embeds = m.embeds.map((e) => [e.title, ...e.fields.map((f) => `${f.name}: ${f.value}`)].filter(Boolean).join(' | ')).join(' ');
    const files = m.attachments.map((a) => a.url).join(' ');
    return `[${time}] ${m.author.username}: ${[m.content, embeds, files].filter(Boolean).join(' ')}`;
  }).join('\n');
  await logChannel(guild)?.send({
    content: `🎫 Закрыт тикет **${channel.name}** (автор <@${authorId}>, закрыл ${member})`,
    // Discord can misdetect short Cyrillic UTF-8 files as TIS-620. A BOM makes
    // the attachment's encoding explicit for both its preview and downloads.
    files: [new AttachmentBuilder(Buffer.from(`\uFEFF${transcript}`, 'utf8'), { name: `${channel.name}.txt` })],
    allowedMentions: NO_PINGS,
  });
  setTimeout(() => channel.delete().catch(() => {}), 5000);
}

export function registerTickets(client) {
  client.on(Events.InteractionCreate, async (interaction) => {
    const id = interaction.customId ?? '';
    if (!interaction.inGuild() || !id.startsWith('ticket:')) return;
    const [, action, type] = id.split(':');
    try {
      if (action === 'open' && interaction.isButton() && TICKET_TYPES[type]) await openModal(interaction, type);
      else if (action === 'submit' && interaction.isModalSubmit() && TICKET_TYPES[type]) await submit(interaction, type);
      else if (action === 'close' && interaction.isButton()) await closeTicket(interaction);
    } catch (err) {
      console.error('Тикеты:', err);
      const reply = { content: `❌ Не получилось: ${err.message}`, flags: MessageFlags.Ephemeral };
      if (interaction.deferred || interaction.replied) await interaction.editReply(reply).catch(() => {});
      else await interaction.reply(reply).catch(() => {});
    }
  });
}
