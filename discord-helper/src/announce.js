/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
// /объявление (/announce) — штаб сам публикует объявления от имени бота в любой канал.
// Слэш-команда задаёт канал, пинг и картинку, текст пишется в модальном окне.
import {
  ActionRowBuilder,
  AttachmentBuilder,
  ButtonBuilder,
  ButtonStyle,
  ChannelSelectMenuBuilder,
  ChannelType,
  StringSelectMenuBuilder,
  EmbedBuilder,
  Events,
  LabelBuilder,
  MessageFlags,
  ModalBuilder,
  PermissionFlagsBits,
  SlashCommandBuilder,
  TextInputBuilder,
  TextInputStyle,
} from 'discord.js';
import { logEvent } from './logs.js';

const EPHEMERAL = MessageFlags.Ephemeral;
const NO_PINGS = { parse: [] };
const PENDING_TTL_MS = 15 * 60_000;

// Шаблоны оформления: цвет карточки, эмодзи заголовка и пунктов, заголовок по умолчанию, плашка сверху.
export const STYLES = {
  plain: { name: 'Обычное', color: 0xe8b341, emoji: '📢', bullet: '▸', title: 'Объявление' },
  important: { name: 'Важное', color: 0xed4245, emoji: '⚠️', bullet: '❗', title: 'Важное объявление', banner: '‼️ **ВАЖНО** ‼️' },
  tournament: { name: 'Турнир', color: 0xf1c40f, emoji: '🏆', bullet: '⚔️', title: 'Турнир', banner: '🏆 **ТУРНИР** 🏆' },
  recruit: { name: 'Набор', color: 0x2ecc71, emoji: '🤝', bullet: '✅', title: 'Открыт набор', banner: '🔥 **НАБОР ОТКРЫТ** 🔥' },
  event: { name: 'Ивент', color: 0xe91e63, emoji: '🎉', bullet: '✨', title: 'Ивент', banner: '🎉 **ИВЕНТ** 🎉' },
  giveaway: { name: 'Розыгрыш', color: 0x9b59b6, emoji: '🎁', bullet: '🎁', title: 'Розыгрыш', banner: '🎁 **РОЗЫГРЫШ** 🎁' },
  stream: { name: 'Стрим', color: 0xff0050, emoji: '📺', bullet: '🎬', title: 'Стрим', banner: '🔴 **LIVE** 🔴' },
  news: { name: 'Новость', color: 0x3498db, emoji: '📰', bullet: '🔹', title: 'Новости' },
};

const BAR_CELLS = 10;
/** {41/50} → 🟩🟩🟩🟩🟩🟩🟩🟩⬛⬛  **41 / 50** */
export function progressBar(done, total) {
  const ratio = total > 0 ? Math.min(1, Math.max(0, done / total)) : 0;
  const full = Math.round(ratio * BAR_CELLS);
  return `${'🟩'.repeat(full)}${'⬛'.repeat(BAR_CELLS - full)}  **${done} / ${total}**`;
}

/** Текст под стиль: пункты «- …» получают эмодзи стиля, {a/b} — полоску прогресса. */
export function styleBody(body, style) {
  return body
    .replace(/\{\s*(\d+)\s*\/\s*(\d+)\s*\}/g, (_, a, b) => progressBar(Number(a), Number(b)))
    .split('\n')
    .map((line) => line.replace(/^\s*[-•*]\s+/, `${style.bullet} `))
    .join('\n');
}

/** «https://… | Текст кнопки» → { url, label } или null; кривая ссылка — ошибка. */
export function parseLink(raw) {
  const value = raw?.trim();
  if (!value) return null;
  const [url, ...rest] = value.split('|');
  const clean = url.trim();
  if (!/^https?:\/\/\S+$/i.test(clean)) throw new Error('ссылка должна начинаться с https://');
  return { url: clean, label: (rest.join('|').trim() || 'Перейти').slice(0, 80) };
}
const MAX_IMAGE_BYTES = 10 * 1024 * 1024;
const ephemeral = (content) => ({ content, flags: EPHEMERAL, allowedMentions: NO_PINGS });

export const announceCommands = [
  new SlashCommandBuilder()
    .setName('announce').setNameLocalizations({ ru: 'объявление' })
    .setDescription('Опубликовать объявление от имени бота')
    .setDescriptionLocalizations({ ru: 'Опубликовать объявление от имени бота' })
    .setDefaultMemberPermissions(PermissionFlagsBits.ManageMessages)
    .addChannelOption((o) => o.setName('channel').setNameLocalizations({ ru: 'канал' }).setDescription('Куда публиковать')
      .addChannelTypes(ChannelType.GuildText, ChannelType.GuildAnnouncement).setRequired(true))
    .addStringOption((o) => o.setName('style').setNameLocalizations({ ru: 'стиль' }).setDescription('Оформление: цвет, эмодзи, плашка')
      .addChoices(...Object.entries(STYLES).map(([value, s]) => ({ name: `${s.emoji} ${s.name}`, value }))))
    .addMentionableOption((o) => o.setName('ping').setNameLocalizations({ ru: 'пинг' }).setDescription('Кого упомянуть: роль или участника'))
    .addBooleanOption((o) => o.setName('everyone').setNameLocalizations({ ru: 'всем' }).setDescription('Пинг @everyone'))
    .addAttachmentOption((o) => o.setName('image').setNameLocalizations({ ru: 'картинка' }).setDescription('Картинка под текстом')),
];

// Параметры команды ждут, пока человек заполнит окно (ключ — id взаимодействия).
const pending = new Map();

function remember(id, data) {
  const now = Date.now();
  for (const [k, v] of pending) if (now - v.at > PENDING_TTL_MS) pending.delete(k);
  pending.set(id, { ...data, at: now });
}

function textModal(id, styleKey = 'plain') {
  const style = STYLES[styleKey] ?? STYLES.plain;
  const field = (cid, label, inputStyle, { required = true, max, placeholder }) => new LabelBuilder().setLabel(label).setTextInputComponent(
    new TextInputBuilder().setCustomId(cid).setStyle(inputStyle).setRequired(required).setMaxLength(max).setPlaceholder(placeholder),
  );
  return new ModalBuilder().setCustomId(`announce:m:${id}`).setTitle(`${style.emoji} ${style.name}`.slice(0, 45)).addLabelComponents(
    field('title', 'Заголовок', TextInputStyle.Short, { required: false, max: 240, placeholder: `Пусто — «${style.title}»` }),
    field('body', 'Текст', TextInputStyle.Paragraph, { max: 3800, placeholder: '**жирный**, строки с «- » станут пунктами, {41/50} — полоска прогресса' }),
    field('when', 'Когда (необязательно)', TextInputStyle.Short, { required: false, max: 100, placeholder: 'суббота 20:00 по Астане' }),
    field('link', 'Кнопка-ссылка (необязательно)', TextInputStyle.Short, { required: false, max: 300, placeholder: 'https://… | Регистрация' }),
  );
}

/** Почему человек не может публиковать в этот канал (или null, если может). */
export function denyReason(member, channel, { everyone, role, me }) {
  const perms = channel.permissionsFor(member);
  if (!perms?.has([PermissionFlagsBits.ViewChannel, PermissionFlagsBits.SendMessages])) return `у тебя нет права писать в ${channel}`;
  if (everyone && !perms.has(PermissionFlagsBits.MentionEveryone)) return 'пинговать @everyone/@here можно только с правом «Упоминать @everyone»';
  if (role && !role.mentionable && !perms.has(PermissionFlagsBits.MentionEveryone)) return `роль @${role.name} нельзя упоминать без права «Упоминать @everyone»`;
  const mine = channel.permissionsFor(me);
  if (!mine?.has([PermissionFlagsBits.ViewChannel, PermissionFlagsBits.SendMessages, PermissionFlagsBits.EmbedLinks])) return `у бота нет права писать в ${channel}`;
  return null;
}

async function onCommand(interaction) {
  const channel = interaction.options.getChannel('channel', true);
  const everyone = interaction.options.getBoolean('everyone') ?? false;
  const deny = denyReason(interaction.member, channel, { everyone, me: interaction.guild.members.me });
  if (deny) return interaction.reply(ephemeral(`❌ Нельзя: ${deny}.`));
  const image = interaction.options.getAttachment('image');
  if (image && !image.contentType?.startsWith('image/')) return interaction.reply(ephemeral('❌ Картинка должна быть изображением (png, jpg, gif, webp).'));
  if (image && image.size > MAX_IMAGE_BYTES) return interaction.reply(ephemeral('❌ Картинка больше 10 МБ.'));
  const opt = interaction.options.get('ping');
  const ping = opt?.role ? { id: opt.role.id, role: true } : opt?.user ? { id: opt.user.id, role: false } : null;
  if (ping?.role && ping.id === interaction.guild.id) return interaction.reply(ephemeral('❌ Для @everyone включи опцию «всем».'));
  const style = STYLES[interaction.options.getString('style')] ? interaction.options.getString('style') : 'plain';
  remember(interaction.id, {
    channelId: channel.id,
    style,
    everyone,
    ping,
    image: image ? { url: image.url, name: image.name } : null,
  });
  return interaction.showModal(textModal(interaction.id, style));
}

/** Сообщение-объявление по шаблону: пинг текстом над карточкой, картинка — вложением (ссылки на вложения команд протухают). */
export function buildAnnouncement({ style: styleKey = 'plain', title, body, when, link, author, server, everyone, here, ping, imageName }) {
  const style = STYLES[styleKey] ?? STYLES.plain;
  const text = [style.banner, styleBody(body, style)].filter(Boolean).join('\n\n');
  const embed = new EmbedBuilder()
    .setColor(style.color)
    .setTitle(`${style.emoji} ${title || style.title}`.slice(0, 256))
    .setDescription(text.slice(0, 4096))
    .setTimestamp();
  if (when) embed.addFields({ name: '🗓️ Когда', value: when.slice(0, 1024) });
  if (server?.iconURL) embed.setThumbnail(server.iconURL);
  if (author) embed.setFooter({ text: [author.name, server?.name].filter(Boolean).join(' • ').slice(0, 2048), iconURL: author.iconURL ?? undefined });
  if (imageName) embed.setImage(`attachment://${imageName}`);
  const components = link ? [new ActionRowBuilder().addComponents(
    new ButtonBuilder().setStyle(ButtonStyle.Link).setURL(link.url).setLabel(link.label).setEmoji('🔗'),
  )] : [];
  const mentions = [everyone ? '@everyone' : null, here ? '@here' : null, ping ? (ping.role ? `<@&${ping.id}>` : `<@${ping.id}>`) : null].filter(Boolean);
  const allowedMentions = { parse: everyone || here ? ['everyone'] : [], roles: ping?.role ? [ping.id] : [], users: ping && !ping.role ? [ping.id] : [] };
  return { ...(mentions.length ? { content: mentions.join(' ') } : {}), embeds: [embed], components, allowedMentions };
}

async function onModal(interaction, id) {
  const job = pending.get(id);
  if (!job) return interaction.reply(ephemeral('⌛ Окно устарело — вызови `/объявление` ещё раз.'));
  pending.delete(id);
  return publish(interaction, job);
}

// ---------- панель объявлений (канал с кнопками стилей) ----------

const PANEL_ROWS = [['plain', 'important', 'tournament', 'recruit'], ['event', 'giveaway', 'stream', 'news']];
const canAnnounce = (member) => member?.permissions?.has(PermissionFlagsBits.ManageMessages) ?? false;

export function buildAnnouncePanel() {
  const embed = new EmbedBuilder()
    .setColor(0xe8b341)
    .setTitle('📣 Панель объявлений')
    .setDescription([
      'Выбери **стиль** — откроется окно: канал, заголовок, текст, кого пинговать и кнопка-ссылка.',
      'Бот оформит карточку в цвете стиля и опубликует от своего имени.',
      '',
      '**Подсказки к тексту**',
      '▸ строки с `- ` станут пунктами с эмодзи стиля',
      '▸ `{3/5}` — полоска прогресса 🟩🟩🟩🟩🟩🟩⬛⬛⬛⬛',
      '▸ **жирный**, *курсив*, ссылки и эмодзи — как обычно в Discord',
      '▸ кнопка-ссылка: `https://… | Текст кнопки`',
      '',
      'Нужна картинка — команда `/объявление` (там есть поле «картинка»).',
    ].join('\n'));
  const rows = PANEL_ROWS.map((keys) => new ActionRowBuilder().addComponents(
    keys.map((k) => new ButtonBuilder().setCustomId(`announce:p:${k}`).setLabel(STYLES[k].name).setEmoji(STYLES[k].emoji).setStyle(ButtonStyle.Secondary)),
  ));
  return { embeds: [embed], components: rows, allowedMentions: NO_PINGS };
}

/** Варианты пинга для окна: никого, @everyone, @here и роли сервера (сверху вниз, без ролей ботов). */
export function pingOptions(guild) {
  const roles = [...guild.roles.cache.values()]
    .filter((r) => r.id !== guild.id && !r.managed)
    .sort((a, b) => b.position - a.position)
    .slice(0, 22)
    .map((r) => ({ label: `@${r.name}`.slice(0, 100), value: r.id }));
  return [{ label: 'Никого', value: 'none' }, { label: '@everyone — всем', value: 'everyone' }, { label: '@here — кто в сети', value: 'here' }, ...roles];
}

function panelModal(styleKey, guild) {
  const style = STYLES[styleKey] ?? STYLES.plain;
  const text = (cid, label, inputStyle, { required = false, max, placeholder }) => new LabelBuilder().setLabel(label).setTextInputComponent(
    new TextInputBuilder().setCustomId(cid).setStyle(inputStyle).setRequired(required).setMaxLength(max).setPlaceholder(placeholder),
  );
  return new ModalBuilder().setCustomId(`announce:pm:${styleKey}`).setTitle(`${style.emoji} ${style.name}`.slice(0, 45)).addLabelComponents(
    new LabelBuilder().setLabel('Канал').setChannelSelectMenuComponent(
      new ChannelSelectMenuBuilder().setCustomId('channel').setChannelTypes(ChannelType.GuildText, ChannelType.GuildAnnouncement).setRequired(true),
    ),
    text('title', 'Заголовок', TextInputStyle.Short, { max: 240, placeholder: `Пусто — «${style.title}»` }),
    text('body', 'Текст', TextInputStyle.Paragraph, { required: true, max: 3800, placeholder: 'Строки с «- » — пункты, {3/5} — полоска прогресса' }),
    new LabelBuilder().setLabel('Кого пинговать').setStringSelectMenuComponent(
      new StringSelectMenuBuilder().setCustomId('ping').setRequired(false).setMinValues(0).setMaxValues(1)
        .addOptions(pingOptions(guild)),
    ),
    text('link', 'Кнопка-ссылка (необязательно)', TextInputStyle.Short, { max: 300, placeholder: 'https://… | Регистрация' }),
  );
}

async function onPanelButton(interaction, styleKey) {
  if (!STYLES[styleKey]) return interaction.reply(ephemeral('Неизвестный стиль.'));
  if (!canAnnounce(interaction.member)) return interaction.reply(ephemeral('Объявления публикует только модерация (право «Управлять сообщениями»).'));
  return interaction.showModal(panelModal(styleKey, interaction.guild));
}

async function onPanelModal(interaction, styleKey) {
  if (!canAnnounce(interaction.member)) return interaction.reply(ephemeral('Объявления публикует только модерация (право «Управлять сообщениями»).'));
  const channelId = interaction.fields.getSelectedChannels('channel')?.first()?.id;
  if (!channelId) return interaction.reply(ephemeral('❌ Не выбран канал.'));
  let pick = 'none';
  try { pick = interaction.fields.getStringSelectValues('ping')[0] ?? 'none'; } catch { /* не выбрано */ }
  const ping = !['none', 'everyone', 'here'].includes(pick) ? { id: pick, role: true } : null;
  return publish(interaction, { channelId, style: STYLES[styleKey] ? styleKey : 'plain', everyone: pick === 'everyone', here: pick === 'here', ping, image: null });
}

/** Общая публикация для команды и панели: права, кнопка-ссылка, картинка, отправка, лог. */
async function publish(interaction, job) {
  const { guild, member } = interaction;
  const channel = guild.channels.cache.get(job.channelId);
  if (!channel) return interaction.reply(ephemeral('❌ Канал не найден.'));
  // Права проверяем повторно: пока окно было открыто, их могли снять.
  const role = job.ping?.role ? guild.roles.cache.get(job.ping.id) : null;
  const deny = denyReason(member, channel, { everyone: job.everyone || job.here, role, me: guild.members.me });
  if (deny) return interaction.reply(ephemeral(`❌ Нельзя: ${deny}.`));
  const get = (cid) => { try { return interaction.fields.getTextInputValue(cid).trim(); } catch { return ''; } };
  const title = get('title');
  const body = get('body');
  const when = get('when') || null;
  let link;
  try {
    link = parseLink(get('link'));
  } catch (err) {
    return interaction.reply(ephemeral(`❌ Кнопка: ${err.message}. Текст скопируй, пока не закрыл: \n${body.slice(0, 1700)}`));
  }
  await interaction.deferReply({ flags: EPHEMERAL });
  const files = [];
  let imageName = null;
  if (job.image) {
    const res = await fetch(job.image.url);
    if (!res.ok) throw new Error('не удалось скачать картинку');
    imageName = job.image.name.replace(/[^\w.-]/g, '_') || 'image.png';
    files.push(new AttachmentBuilder(Buffer.from(await res.arrayBuffer()), { name: imageName }));
  }
  const payload = buildAnnouncement({
    style: job.style, title, body, when, link, everyone: job.everyone, here: job.here, ping: job.ping, imageName,
    author: { name: member.displayName, iconURL: member.displayAvatarURL?.() },
    server: { name: guild.name, iconURL: guild.iconURL?.({ size: 256 }) ?? null },
  });
  const msg = await channel.send({ ...payload, files });
  if (channel.type === ChannelType.GuildAnnouncement) await msg.crosspost().catch(() => {});
  logEvent(guild, `📣 ${interaction.user} опубликовал объявление${title ? ` «${title}»` : ''} в ${channel} → ${msg.url}`, { kind: 'announce' });
  return interaction.editReply({ content: `✅ Опубликовано: ${msg.url}\nНужно поправить — удали сообщение и опубликуй заново.`, allowedMentions: NO_PINGS });
}

export function registerAnnounce(client) {
  client.on(Events.InteractionCreate, async (interaction) => {
    const isCmd = interaction.isChatInputCommand?.() && interaction.commandName === 'announce';
    const id = interaction.customId ?? '';
    if (!isCmd && !id.startsWith('announce:')) return;
    const [, kind, arg] = id.split(':');
    try {
      if (isCmd) await onCommand(interaction);
      else if (interaction.isButton?.() && kind === 'p') await onPanelButton(interaction, arg);
      else if (interaction.isModalSubmit?.() && kind === 'pm') await onPanelModal(interaction, arg);
      else if (interaction.isModalSubmit?.() && kind === 'm') await onModal(interaction, arg);
    } catch (err) {
      console.error('Объявление:', err.message);
      const content = `❌ Не получилось: ${err.message}`;
      if (interaction.deferred) await interaction.editReply({ content }).catch(() => {});
      else if (!interaction.replied) await interaction.reply(ephemeral(content)).catch(() => {});
    }
  });
}

export const internals = { pending, onCommand, onModal, textModal, panelModal, onPanelButton, onPanelModal, STYLES, progressBar, parseLink, styleBody };
