/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
// Ростер команд и учёт пропусков праков.
// Данные — data/roster.json рядом с ботом. Ростер — источник правды: бот сам выдаёт/снимает роли команды и капитана.
// В #ростеры: embed «Руководство» (из ролей) + по сообщению на команду с кнопками для её капитана и админов.
import fs from 'node:fs';
import path from 'node:path';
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
  TextInputBuilder,
  TextInputStyle,
  UserSelectMenuBuilder,
} from 'discord.js';
import { ROOT } from './config.js';
import { getNick } from './verify.js';

const FILE = path.join(ROOT, 'data', 'roster.json');
const EPHEMERAL = MessageFlags.Ephemeral;
const NO_PINGS = { parse: [] };

export const SLOTS = [
  ['jungle', 'Лес', '🌲'],
  ['roam', 'Роум', '🛡️'],
  ['mid', 'Мид', '🔮'],
  ['exp', 'Экспа', '⚔️'],
  ['gold', 'Голд', '🪙'],
];

// Роли руководства для embed «Руководство» (по имени, чтобы не зависеть от id).
// Основатели организации — показываются отдельной строкой над ролями руководства
const FOUNDERS = (process.env.FOUNDER_IDS ?? '').split(',').map((s) => s.trim()).filter(Boolean);
const STAFF_ROLES = ['Основатель империи', 'Глава организации', 'Зам.главы Организации', 'Менеджер организации', 'Следящий за порядком', 'Тренер', 'Аналитик'];

// ---------- хранение ----------

let cache = null;

export function loadRoster() {
  if (cache) return cache;
  try {
    cache = JSON.parse(fs.readFileSync(FILE, 'utf8'));
  } catch {
    cache = { channelId: null, staffMessageId: null, maxAbsences: 5, teams: {}, absences: {} };
  }
  return cache;
}

export function saveRoster() {
  fs.mkdirSync(path.dirname(FILE), { recursive: true });
  const tmp = `${FILE}.tmp`;
  fs.writeFileSync(tmp, JSON.stringify(cache, null, 1));
  fs.renameSync(tmp, FILE);
}

const members = (team) => [...new Set([...Object.values(team.slots).filter(Boolean), ...team.subs])];
const absCount = (data, userId) => (data.absences[userId] ?? []).length;
const teamOf = (data, userId) => Object.entries(data.teams).find(([, t]) => members(t).includes(userId))?.[0];

// ---------- отрисовка ----------

function teamEmbed(guild, data, team) {
  const max = data.maxAbsences;
  // Ник текстом виден всем, даже если клиент ещё не подгрузил участника в кэш;
  // упоминание в скобках — живая ссылка на профиль.
  const label = (id) => {
    const name = getNick(id) ?? guild?.members?.cache?.get(id)?.displayName;
    return name ? `${name} (<@${id}>)` : `<@${id}>`;
  };
  const who = (id) => {
    if (!id) return '—';
    const n = absCount(data, id);
    const crown = id === team.captainId ? ' 👑' : '';
    const abs = n ? ` · пропуски **${n}/${max}**${n >= max ? ' ⚠️' : ''}` : '';
    return `${label(id)}${crown}${abs}`;
  };
  const lines = [
    `👑 **Капитан:** ${team.captainId ? label(team.captainId) : 'не определён'}`,
    '',
    ...SLOTS.map(([key, title, emoji]) => `${emoji} **${title}:** ${who(team.slots[key])}`),
  ];
  lines.push('', `🔁 **Замены:** ${team.subs.length ? team.subs.map(who).join(', ') : '—'}`);
  return new EmbedBuilder()
    .setColor(team.color)
    .setTitle(`${team.emoji} ${team.name}`)
    .setDescription(lines.join('\n'))
    .setFooter({ text: `Пропуски праков — лимит ${max}. Кнопки — для капитана, менеджера и админов` })
    .setTimestamp();
}

function teamButtons(key) {
  return [new ActionRowBuilder().addComponents(
    new ButtonBuilder().setCustomId(`roster:edit:${key}`).setLabel('Состав').setEmoji('✏️').setStyle(ButtonStyle.Primary),
    new ButtonBuilder().setCustomId(`roster:subs:${key}`).setLabel('Замены').setEmoji('🔁').setStyle(ButtonStyle.Secondary),
    new ButtonBuilder().setCustomId(`roster:absent:${key}`).setLabel('Пропуск').setEmoji('📋').setStyle(ButtonStyle.Danger),
    new ButtonBuilder().setCustomId(`roster:admin:${key}`).setLabel('Админ').setEmoji('⚙️').setStyle(ButtonStyle.Secondary),
  )];
}

// Полная загрузка участников ограничена Discord (opcode 8): кэш, если полный, иначе ждём и повторяем.
export async function ensureMembers(guild) {
  if (guild.members.cache.size >= guild.memberCount) return;
  await guild.members.fetch().catch(async (err) => {
    if (!err.data?.retry_after) return;
    await new Promise((r) => setTimeout(r, Math.ceil(err.data.retry_after * 1000) + 500));
    await guild.members.fetch().catch(() => {});
  });
}

async function staffEmbed(guild) {
  await ensureMembers(guild);
  const lines = STAFF_ROLES.map((name) => {
    const role = guild.roles.cache.find((r) => r.name === name);
    const people = role ? role.members.map((m) => `<@${m.id}>`) : [];
    return `**${name}:** ${people.length ? people.join(', ') : '—'}`;
  });
  return new EmbedBuilder().setColor(0xff5a1f).setTitle('🏛 Руководство Phoenix Organization').setDescription([`**🏛 Основатели организации:** ${FOUNDERS.map((id) => `<@${id}>`).join(', ')}`, '', ...lines].join('\n'));
}

async function rosterChannel(guild, data) {
  return data.channelId ? guild.channels.fetch(data.channelId).catch(() => null) : null;
}

// Отличает «сообщения правда нет» (10008 Unknown Message) от временной сетевой ошибки.
// При таймауте/сбое пробрасываем ошибку, чтобы не пересоздать сообщение и не наплодить дубликатов.
async function fetchTracked(channel, id) {
  if (!id) return null;
  try {
    return await channel.messages.fetch(id);
  } catch (err) {
    if (err?.code === 10008) return null;
    throw err;
  }
}

async function renderTeam(guild, data, key) {
  const channel = await rosterChannel(guild, data);
  const team = data.teams[key];
  if (!channel || !team) return;
  const payload = { embeds: [teamEmbed(guild, data, team)], components: teamButtons(key), allowedMentions: NO_PINGS };
  const msg = await fetchTracked(channel, team.messageId);
  if (msg) await msg.edit(payload);
  else {
    team.messageId = (await channel.send(payload)).id;
    saveRoster();
  }
}

export async function renderStaff() {
  return; // Эмбед «Руководство» на CQC не используется.
}
async function renderStaffDisabled(guild) {
  const data = loadRoster();
  const channel = await rosterChannel(guild, data);
  if (!channel) return;
  const payload = { embeds: [await staffEmbed(guild)], allowedMentions: NO_PINGS };
  const msg = await fetchTracked(channel, data.staffMessageId);
  if (msg) await msg.edit(payload);
  else {
    data.staffMessageId = (await channel.send(payload)).id;
    saveRoster();
  }
}

/** Публикует ростер заново: удаляет старые сообщения бота в канале и рисует всё по порядку. */
export async function publishRoster(guild, channelId) {
  const data = loadRoster();
  data.channelId = channelId;
  data.staffMessageId = null;
  for (const t of Object.values(data.teams)) t.messageId = null;
  saveRoster();
  await renderStaff(guild);
  for (const key of Object.keys(data.teams)) await renderTeam(guild, data, key);
}

// ---------- роли ----------

export const teamRoleMemberIds = team => new Set([...members(team), team.captainId].filter(Boolean));

async function syncRoles(guild, team) {
  await ensureMembers(guild);
  const want = teamRoleMemberIds(team);
  const role = guild.roles.cache.get(team.roleId);
  const capRole = guild.roles.cache.get(team.captainRoleId);
  const changes = [];
  if (role) {
    for (const id of want) {
      const m = guild.members.cache.get(id);
      if (m && !m.roles.cache.has(role.id)) changes.push(m.roles.add(role));
    }
    for (const m of role.members.values()) if (!want.has(m.id)) changes.push(m.roles.remove(role));
  }
  if (capRole) {
    const cap = team.captainId && guild.members.cache.get(team.captainId);
    if (cap && !cap.roles.cache.has(capRole.id)) changes.push(cap.roles.add(capRole));
    for (const m of capRole.members.values()) if (m.id !== team.captainId) changes.push(m.roles.remove(capRole));
  }
  // Не глотаем отказы: чаще всего это роль команды выше роли бота (Discord 50013) — сообщаем, а не пишем «готово».
  const failed = (await Promise.allSettled(changes)).filter((r) => r.status === 'rejected');
  for (const f of failed) console.error(`[roster] ${team.name}: роль не выдана/не снята:`, f.reason?.code ?? '', f.reason?.message ?? f.reason);
  if (!failed.length) return '';
  const blocked = [role, capRole].filter((r) => r && r.editable === false).map((r) => r.name);
  return `\n⚠️ Не удалось выдать/снять роли (${failed.length}): ${blocked.length
    ? `роль **${blocked.join(', ')}** выше роли бота — подними роль бота над командными ролями в настройках сервера.`
    : 'подробности в логах бота.'}`;
}

// ---------- логи ----------

const findText = (guild, part) => guild.channels.cache.find((c) => c.type === ChannelType.GuildText && c.name.includes(part));

export const JOURNAL_FILE = path.join(ROOT, 'data', 'manager-log.jsonl');
const changeHooks = [];
/** Панель менеджера подписывается, чтобы обновлять сводку после любой правки ростера. */
export const setRosterChangeHook = (fn) => { changeHooks.push(fn); };

/** Запись в #логи и в журнал действий (его показывает панель менеджера). */
export function rosterLog(guild, text) {
  findText(guild, 'логи')?.send({ content: text, allowedMentions: NO_PINGS }).catch(() => {});
  try {
    fs.appendFileSync(JOURNAL_FILE, `${JSON.stringify({ at: Date.now(), text })}\n`);
  } catch {}
  for (const hook of changeHooks) hook(guild);
}
const log = rosterLog;

// ---------- обработчики ----------

// Должность «Менеджер организации»: прав Discord у роли нет — всё делает бот от её имени.
export const MANAGER_ROLE_ID = '1572174878696673392';
export const isOrgManager = (member) => member.permissions.has(PermissionFlagsBits.Administrator) || member.roles.cache.has(MANAGER_ROLE_ID);
const isAdmin = isOrgManager;
const canManage = (member, team) => isOrgManager(member) || member.id === team.captainId;

const userSelect = (id, label, { defaults = [], max = 1, required = false } = {}) => {
  const select = new UserSelectMenuBuilder().setCustomId(id).setRequired(required).setMinValues(required ? 1 : 0).setMaxValues(max);
  if (defaults.length) select.setDefaultUsers(defaults.slice(0, max));
  return new LabelBuilder().setLabel(label).setUserSelectMenuComponent(select);
};

const selected = (fields, id) => [...(fields.getSelectedUsers(id)?.keys() ?? [])];

async function onButton(interaction, action, key) {
  const data = loadRoster();
  const team = data.teams[key];
  if (!team) return interaction.reply({ content: 'Команда не найдена.', flags: EPHEMERAL });
  if (!canManage(interaction.member, team)) {
    return interaction.reply({ content: `Менять ростер ${team.name} может только её капитан, менеджер организации или админ.`, flags: EPHEMERAL });
  }

  if (action === 'edit') {
    const modal = new ModalBuilder().setCustomId(`roster:editsave:${key}`).setTitle(`Состав ${team.name}`.slice(0, 45))
      .addLabelComponents(...SLOTS.map(([slot, title, emoji]) => userSelect(slot, `${emoji} ${title}`, { defaults: team.slots[slot] ? [team.slots[slot]] : [] })));
    return interaction.showModal(modal);
  }
  if (action === 'subs') {
    const modal = new ModalBuilder().setCustomId(`roster:subssave:${key}`).setTitle(`Замены ${team.name}`.slice(0, 45))
      .addLabelComponents(userSelect('subs', 'Игроки на замене', { defaults: team.subs, max: 5 }));
    return interaction.showModal(modal);
  }
  if (action === 'absent') {
    const modal = new ModalBuilder().setCustomId(`roster:absentsave:${key}`).setTitle('Отметить пропуск')
      .addLabelComponents(
        userSelect('who', 'Кто пропустил', { max: 5, required: true }),
        new LabelBuilder().setLabel('Причина (пусто — без причины)').setTextInputComponent(
          new TextInputBuilder().setCustomId('reason').setStyle(TextInputStyle.Short).setRequired(false).setMaxLength(200),
        ),
      );
    return interaction.showModal(modal);
  }
  if (action === 'admin') {
    if (!isAdmin(interaction.member)) return interaction.reply({ content: 'Только для менеджера организации и админов.', flags: EPHEMERAL });
    const row = new ActionRowBuilder().addComponents(
      new ButtonBuilder().setCustomId(`roster:captain:${key}`).setLabel('Сменить капитана').setEmoji('👑').setStyle(ButtonStyle.Primary),
      new ButtonBuilder().setCustomId(`roster:undo:${key}`).setLabel('Снять пропуск').setEmoji('↩️').setStyle(ButtonStyle.Secondary),
      new ButtonBuilder().setCustomId(`roster:reset:${key}`).setLabel('Обнулить пропуски').setEmoji('🧹').setStyle(ButtonStyle.Danger),
    );
    const row2 = new ActionRowBuilder().addComponents(
      new ButtonBuilder().setCustomId(`roster:settings:${key}`).setLabel('Название, эмодзи, цвет').setEmoji('🎨').setStyle(ButtonStyle.Primary),
      new ButtonBuilder().setCustomId(`roster:delete:${key}`).setLabel('Удалить состав').setEmoji('🗑️').setStyle(ButtonStyle.Danger),
    );
    return interaction.reply({ content: `⚙️ Управление ${team.name}:`, components: [row, row2], flags: EPHEMERAL });
  }
  if (action === 'captain') {
    const modal = new ModalBuilder().setCustomId(`roster:captainsave:${key}`).setTitle(`Капитан ${team.name}`.slice(0, 45))
      .addLabelComponents(userSelect('captain', 'Капитан', { defaults: team.captainId ? [team.captainId] : [], required: true }));
    return interaction.showModal(modal);
  }
  if (action === 'undo') {
    const modal = new ModalBuilder().setCustomId(`roster:undosave:${key}`).setTitle('Снять последний пропуск')
      .addLabelComponents(userSelect('who', 'У кого', { required: true }));
    return interaction.showModal(modal);
  }
  if (action === 'reset') {
    const row = new ActionRowBuilder().addComponents(
      new ButtonBuilder().setCustomId(`roster:resetyes:${key}`).setLabel(`Да, обнулить у ${team.name}`).setStyle(ButtonStyle.Danger),
    );
    return interaction.reply({ content: 'Точно обнулить все пропуски команды?', components: [row], flags: EPHEMERAL });
  }
  if (action === 'settings') {
    if (!isAdmin(interaction.member)) return interaction.reply({ content: 'Только для менеджера организации и админов.', flags: EPHEMERAL });
    const cat = await teamCategory(interaction.guild, team);
    const input = (id, label, value, max, required = true) => {
      const field = new TextInputBuilder().setCustomId(id).setStyle(TextInputStyle.Short).setRequired(required).setMaxLength(max);
      if (value) field.setValue(value);
      return new LabelBuilder().setLabel(label).setTextInputComponent(field);
    };
    const modal = new ModalBuilder().setCustomId(`roster:settingssave:${key}`).setTitle(`Настройки ${team.name}`.slice(0, 45))
      .addLabelComponents(
        input('name', 'Название (роль команды тоже)', team.name, 40),
        input('emoji', 'Эмодзи', team.emoji, 16),
        input('color', 'Цвет карточки (#hex)', `#${team.color.toString(16).padStart(6, '0')}`, 7),
        input('category', 'Категория (не трогай — сменится сама)', cat?.name, 100, false),
      );
    return interaction.showModal(modal);
  }
  if (action === 'delete') {
    if (!isAdmin(interaction.member)) return interaction.reply({ content: 'Только для менеджера организации и админов.', flags: EPHEMERAL });
    const cat = await teamCategory(interaction.guild, team);
    const chans = cat ? interaction.guild.channels.cache.filter((c) => c.parentId === cat.id).map((c) => c.name) : [];
    const row = new ActionRowBuilder().addComponents(
      new ButtonBuilder().setCustomId(`roster:deleteyes:${key}`).setLabel(`Да, удалить ${team.name}`.slice(0, 80)).setStyle(ButtonStyle.Danger),
    );
    const what = [
      `карточка в ростере, роли <@&${team.roleId}> и <@&${team.captainRoleId}>`,
      cat ? `категория **${cat.name}** с каналами: ${chans.join(', ') || '—'}` : 'категория не найдена — каналы не тронутся',
    ];
    return interaction.reply({
      content: `🗑️ Удалить состав **${team.name}**? Это необратимо, удалятся:\n• ${what.join('\n• ')}\nИгроки останутся на сервере, их пропуски сохранятся.`,
      components: [row], flags: EPHEMERAL, allowedMentions: NO_PINGS,
    });
  }
  if (action === 'deleteyes') {
    if (!isAdmin(interaction.member)) return interaction.reply({ content: 'Только для менеджера организации и админов.', flags: EPHEMERAL });
    await interaction.update({ content: `⏳ Удаляю ${team.name}…`, components: [] });
    const done = await deleteTeam(interaction.guild, key);
    log(interaction.guild, `🗑️ ${interaction.user} удалил состав **${team.name}**: ${done.join(', ')}`);
    return interaction.editReply(`✅ Состав ${team.name} удалён: ${done.join(', ')}.`);
  }
  if (action === 'resetyes') {
    if (!isAdmin(interaction.member)) return interaction.reply({ content: 'Только для менеджера организации и админов.', flags: EPHEMERAL });
    for (const id of members(team)) delete data.absences[id];
    saveRoster();
    await renderTeam(interaction.guild, data, key);
    log(interaction.guild, `🧹 ${interaction.user} обнулил пропуски команды **${team.name}**`);
    return interaction.update({ content: `✅ Пропуски ${team.name} обнулены.`, components: [] });
  }
  return undefined;
}

async function onModal(interaction, action, key) {
  const data = loadRoster();
  const team = data.teams[key];
  const { guild, user, fields } = interaction;
  if (!team || !canManage(interaction.member, team)) return interaction.reply({ content: 'Нет доступа.', flags: EPHEMERAL });
  await interaction.deferReply({ flags: EPHEMERAL });

  if (action === 'editsave') {
    const before = { ...team.slots };
    const picked = SLOTS.map(([slot]) => selected(fields, slot)[0]).filter(Boolean);
    const twice = picked.find((id, i) => picked.indexOf(id) !== i);
    if (twice) return interaction.editReply(`❌ <@${twice}> выбран сразу на две линии — у игрока может быть только одна. Состав не изменён.`);
    for (const [slot] of SLOTS) team.slots[slot] = selected(fields, slot)[0] ?? null;
    const taken = new Set(Object.values(team.slots).filter(Boolean));
    team.subs = team.subs.filter((id) => !taken.has(id));
    const diff = SLOTS.filter(([s]) => before[s] !== team.slots[s])
      .map(([s, title]) => `${title}: ${before[s] ? `<@${before[s]}>` : '—'} → ${team.slots[s] ? `<@${team.slots[s]}>` : '—'}`);
    saveRoster();
    const warn = await syncRoles(guild, team);
    await renderTeam(guild, data, key);
    if (diff.length) log(guild, `✏️ ${user} изменил состав **${team.name}**:\n${diff.join('\n')}${warn}`);
    return interaction.editReply(diff.length ? `✅ Состав обновлён${warn ? '.' : ', роли команды выданы.'}${warn}` : `Ничего не изменилось.${warn}`);
  }

  if (action === 'subssave') {
    const inSlots = new Set(Object.values(team.slots).filter(Boolean));
    team.subs = selected(fields, 'subs').filter((id) => !inSlots.has(id));
    saveRoster();
    const warn = await syncRoles(guild, team);
    await renderTeam(guild, data, key);
    log(guild, `🔁 ${user} обновил замены **${team.name}**: ${team.subs.map((id) => `<@${id}>`).join(', ') || '—'}${warn}`);
    return interaction.editReply(`✅ Замены обновлены.${warn}`);
  }

  if (action === 'absentsave') {
    const reason = fields.getTextInputValue('reason').trim() || null;
    const marked = [];
    for (const id of selected(fields, 'who')) {
      (data.absences[id] ??= []).push({ at: new Date().toISOString(), reason, by: user.id, team: teamOf(data, id) ?? key });
      marked.push(id);
    }
    saveRoster();
    const touched = new Set(marked.map((id) => teamOf(data, id) ?? key));
    for (const k of touched) await renderTeam(guild, data, k);

    const max = data.maxAbsences;
    const summary = marked.map((id) => `<@${id}> — ${absCount(data, id)}/${max}`).join(', ');
    log(guild, `📋 ${user} отметил пропуск (${reason ?? 'без причины'}): ${summary}`);
    const over = marked.filter((id) => absCount(data, id) >= max);
    if (over.length) {
      findText(guild, 'штаб')?.send({
        content: `⚠️ Лимит пропусков (${max}) достигнут: ${over.map((id) => `<@${id}>`).join(', ')} — команда ${team.name}`,
        allowedMentions: NO_PINGS,
      }).catch(() => {});
    }
    return interaction.editReply(`✅ Пропуск записан: ${summary}`);
  }

  if (action === 'captainsave') {
    if (!isAdmin(interaction.member)) return interaction.editReply('Только для менеджера организации и админов.');
    const before = team.captainId;
    team.captainId = selected(fields, 'captain')[0] ?? null;
    saveRoster();
    const warn = await syncRoles(guild, team);
    await renderTeam(guild, data, key);
    log(guild, `👑 ${user} сменил капитана **${team.name}**: ${before ? `<@${before}>` : '—'} → <@${team.captainId}>${warn}`);
    return interaction.editReply(`✅ Капитан назначен.${warn}`);
  }

  if (action === 'settingssave') {
    if (!isAdmin(interaction.member)) return interaction.editReply('Только для менеджера организации и админов.');
    const hex = fields.getTextInputValue('color').trim().replace(/^#/, '');
    if (!/^[0-9a-f]{6}$/i.test(hex)) return interaction.editReply('Цвет — шесть hex-цифр, например #9b59b6.');
    const before = team.name;
    const lines = await editTeam(guild, key, {
      name: fields.getTextInputValue('name').trim(),
      emoji: fields.getTextInputValue('emoji').trim(),
      color: parseInt(hex, 16),
      category: fields.getTextInputValue('category').trim(),
    });
    if (lines.length) log(guild, `🎨 ${user} изменил состав **${before}**:\n${lines.join('\n')}`);
    return interaction.editReply(lines.length ? `✅ Готово:\n${lines.join('\n')}` : 'Ничего не изменилось.');
  }

  if (action === 'undosave') {
    if (!isAdmin(interaction.member)) return interaction.editReply('Только для менеджера организации и админов.');
    const id = selected(fields, 'who')[0];
    const list = data.absences[id] ?? [];
    if (!list.length) return interaction.editReply('У этого игрока нет пропусков.');
    list.pop();
    if (!list.length) delete data.absences[id];
    saveRoster();
    await renderTeam(guild, data, teamOf(data, id) ?? key);
    log(guild, `↩️ ${user} снял пропуск у <@${id}> — теперь ${absCount(data, id)}/${data.maxAbsences}`);
    return interaction.editReply(`✅ Снят один пропуск, теперь ${absCount(data, id)}/${data.maxAbsences}.`);
  }
  return interaction.editReply('Неизвестное действие.');
}

export function registerRoster(client) {
  client.on(Events.InteractionCreate, async (interaction) => {
    const id = interaction.customId ?? '';
    if (!interaction.inGuild() || !id.startsWith('roster:')) return;
    const [, action, key] = id.split(':');
    try {
      if (interaction.isButton()) await onButton(interaction, action, key);
      else if (interaction.isModalSubmit()) await onModal(interaction, action, key);
    } catch (err) {
      console.error('Ростер:', err);
      const reply = { content: `❌ Не получилось: ${err.message}`, flags: EPHEMERAL };
      if (interaction.deferred || interaction.replied) await interaction.editReply(reply).catch(() => {});
      else await interaction.reply(reply).catch(() => {});
    }
  });

  // Руководство собирается из ролей — обновляем, когда кому-то меняют эти роли.
  client.on(Events.GuildMemberUpdate, (before, after) => {
    const touched = STAFF_ROLES.some((name) => {
      const role = after.guild.roles.cache.find((r) => r.name === name);
      return role && before.roles.cache.has(role.id) !== after.roles.cache.has(role.id);
    });
    if (touched) renderStaff(after.guild).catch(() => {});
  });
}

/** Точечная правка команды (скриптом на сервере): слоты сливаются с текущими, роли и сообщение обновляются. */
export async function updateTeam(guild, key, { slots = {}, subs, captainId } = {}) {
  const data = loadRoster();
  const team = data.teams[key];
  if (!team) throw new Error(`Нет команды ${key}`);
  Object.assign(team.slots, slots);
  if (subs) team.subs = subs;
  if (captainId !== undefined) team.captainId = captainId;
  saveRoster();
  await syncRoles(guild, team);
  await renderTeam(guild, data, key);
  return team;
}

/** Добавляет одну команду и рисует её карточку. Остальные составы не трогает. */
export async function addTeam(guild, key, team) {
  const data = loadRoster();
  if (data.teams[key]) throw new Error(`Команда ${key} уже есть`);
  team.slots ??= { jungle: null, roam: null, mid: null, exp: null, gold: null };
  team.subs ??= [];
  team.messageId ??= null;
  data.teams[key] = team;
  saveRoster();
  await syncRoles(guild, team);
  await renderTeam(guild, data, key);
  return team;
}

// ---------- настройки и удаление состава ----------

/** Категория команды: сохранённая, иначе — та, что открыта роли команды (запоминаем). */
export async function teamCategory(guild, team) {
  await guild.channels.fetch();
  let cat = team.categoryId && guild.channels.cache.get(team.categoryId);
  if (!cat) {
    cat = guild.channels.cache.find((c) => c.type === ChannelType.GuildCategory
      && c.permissionOverwrites.cache.get(team.roleId)?.allow.has(PermissionFlagsBits.ViewChannel));
    if (cat) {
      team.categoryId = cat.id;
      saveRoster();
    }
  }
  return cat ?? null;
}

const escapeRe = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
// Старое название → новое без учёта регистра; если было капсом — новое тоже капсом
const swapName = (text, from, to) => (text ?? '').replace(new RegExp(escapeRe(from), 'gi'),
  (m) => (m === m.toUpperCase() && m !== m.toLowerCase() ? to.toUpperCase() : to));
const hexOf = (n) => `#${n.toString(16).padStart(6, '0')}`;

/** Название/эмодзи/цвет: роль команды, категория, её каналы и темы, карточка. Возвращает список изменений. */
export async function editTeam(guild, key, { name, emoji, color, category }) {
  const data = loadRoster();
  const team = data.teams[key];
  if (!team) throw new Error(`Нет команды ${key}`);
  const old = { name: team.name, emoji: team.emoji, color: team.color };
  const lines = [];
  if (name !== old.name) lines.push(`название: ${old.name} → ${name}`);
  if (emoji !== old.emoji) lines.push(`эмодзи: ${old.emoji} → ${emoji}`);
  if (color !== old.color) lines.push(`цвет: ${hexOf(old.color)} → ${hexOf(color)}`);

  const cat = await teamCategory(guild, team);
  if (cat) {
    // Поле категории не меняли — переименовываем сами по старому названию и эмодзи
    let catName = category;
    if (!category || category === cat.name) catName = swapName(cat.name, old.name, name).replace(old.emoji, emoji);
    if (catName !== cat.name) {
      lines.push(`категория: ${cat.name} → ${catName}`);
      await cat.setName(catName);
    }
    if (name !== old.name) {
      for (const ch of guild.channels.cache.filter((c) => c.parentId === cat.id).values()) {
        const patch = {};
        if (swapName(ch.name, old.name, name) !== ch.name) patch.name = swapName(ch.name, old.name, name);
        if (ch.topic && swapName(ch.topic, old.name, name) !== ch.topic) patch.topic = swapName(ch.topic, old.name, name);
        if (!Object.keys(patch).length) continue;
        if (patch.name) lines.push(`канал: ${ch.name} → ${patch.name}`);
        await ch.edit(patch);
      }
    }
  }
  if (name !== old.name) await guild.roles.cache.get(team.roleId)?.setName(name);
  Object.assign(team, { name, emoji, color });
  saveRoster();
  await renderTeam(guild, data, key);
  return lines;
}

/** Удаляет состав целиком: категорию с каналами, роли команды и капитана, карточку, запись в ростере. */
export async function deleteTeam(guild, key) {
  const data = loadRoster();
  const team = data.teams[key];
  if (!team) throw new Error(`Нет команды ${key}`);
  const done = [];
  const why = `Удалён состав ${team.name}`;
  const cat = await teamCategory(guild, team);
  if (cat) {
    const chans = [...guild.channels.cache.filter((c) => c.parentId === cat.id).values()];
    for (const ch of chans) await ch.delete(why);
    await cat.delete(why);
    done.push(`категория ${cat.name} и каналов: ${chans.length}`);
  }
  for (const id of [team.roleId, team.captainRoleId]) {
    const role = id && guild.roles.cache.get(id);
    if (!role) continue;
    await role.delete(why);
    done.push(`роль ${role.name}`);
  }
  const channel = await rosterChannel(guild, data);
  const msg = channel && team.messageId ? await channel.messages.fetch(team.messageId).catch(() => null) : null;
  if (msg) {
    await msg.delete();
    done.push('карточка');
  }
  delete data.teams[key];
  saveRoster();
  return done;
}

// ---------- для панели менеджера ----------

/** Перерисовывает руководство и все карточки, заодно сверяет роли составов. */
export async function rerenderAll(guild) {
  const data = loadRoster();
  await renderStaff(guild);
  for (const [key, team] of Object.entries(data.teams)) {
    await syncRoles(guild, team);
    await renderTeam(guild, data, key);
  }
}

/** Текстовый чат состава (канал «чат» в его категории). */
export async function teamChat(guild, team) {
  const cat = await teamCategory(guild, team);
  if (!cat) return null;
  const texts = guild.channels.cache.filter((c) => c.parentId === cat.id && c.type === ChannelType.GuildText);
  return texts.find((c) => c.name.includes('чат')) ?? texts.first() ?? null;
}

/** Создаёт состав под ключ: роль, роль капитана, закрытую категорию с каналами, карточку в ростере. */
export async function createTeam(guild, { name, emoji, color, captainId = null }) {
  const data = loadRoster();
  const same = (s) => s.toLowerCase() === name.toLowerCase();
  if (Object.values(data.teams).some((t) => same(t.name))) throw new Error(`Состав «${name}» уже есть`);
  await guild.roles.fetch();
  if (guild.roles.cache.some((r) => same(r.name))) throw new Error(`Роль «${name}» уже есть на сервере — выбери другое название`);
  const base = name.toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_|_$/g, '') || 'team';
  let key = base;
  for (let n = 2; data.teams[key]; n++) key = `${base}_${n}`;

  const why = `Новый состав ${name}`;
  const made = [];
  try {
    const role = await guild.roles.create({ name, hoist: true, mentionable: true, permissions: [], reason: why });
    made.push(role);
    const capRole = await guild.roles.create({ name: `Капитан ${name}`, permissions: [], reason: why });
    made.push(capRole);

    // Права категории — как у уже существующего состава (штаб и прочие роли сохраняются)
    let permissionOverwrites = [
      { id: guild.id, deny: [PermissionFlagsBits.ViewChannel] },
      { id: role.id, allow: [PermissionFlagsBits.ViewChannel] },
      { id: capRole.id, allow: [PermissionFlagsBits.ViewChannel] },
    ];
    for (const t of Object.values(data.teams)) {
      const tpl = await teamCategory(guild, t);
      if (!tpl) continue;
      const swap = { [t.roleId]: role.id, [t.captainRoleId]: capRole.id };
      permissionOverwrites = tpl.permissionOverwrites.cache.filter((o) => o.type === 0)
        .map((o) => ({ id: swap[o.id] ?? o.id, type: 0, allow: o.allow.bitfield, deny: o.deny.bitfield }));
      break;
    }
    const category = await guild.channels.create({ name: `${emoji} ${name.toUpperCase()}`, type: ChannelType.GuildCategory, permissionOverwrites, reason: why });
    made.push(category);
    for (const spec of [
      { name: '💬・чат', type: ChannelType.GuildText, topic: `Чат команды ${name}` },
      { name: `🔊 ${name}`, type: ChannelType.GuildVoice },
      { name: '🧠・драфты-и-стратегии', type: ChannelType.GuildText, topic: 'Пики, баны, стратегии, разборы' },
    ]) made.push(await guild.channels.create({ ...spec, parent: category.id, reason: why }));
    const voice = made.find((c) => c.type === ChannelType.GuildVoice);
    if (voice) await spectateVoice(voice).catch((e) => console.error('Войс команды для зрителей:', e.message));
    const staff = guild.channels.cache.find((c) => c.type === ChannelType.GuildCategory && c.name.includes('Штаб'));
    if (staff) await category.setPosition(staff.position).catch(() => {});

    return await addTeam(guild, key, { key, name, emoji, color, captainId, roleId: role.id, captainRoleId: capRole.id, categoryId: category.id });
  } catch (err) {
    for (const item of made.reverse()) await item.delete(`Откат: ${why}`).catch(() => {});
    if (data.teams[key]) {
      delete data.teams[key];
      saveRoster();
    }
    throw err;
  }
}

/**
 * Войс команды «для зрителей»: проверенные участники видят канал и кто в нём сидит, но зайти не могут.
 * Чат и драфты команды остаются закрытыми.
 */
export async function spectateVoice(voice) {
  const verified = voice.guild.roles.cache.find((r) => r.name === '✅ Проверен');
  if (!verified) return false;
  await voice.permissionOverwrites.edit(verified, { ViewChannel: true, Connect: false }, { reason: 'Войс команды виден всем, вход — только составу' });
  // модераторы должны модерировать и войсы команд (заходить, перемещать, мьютить)
  const mod = voice.guild.roles.cache.find((r) => r.name.includes('Модератор'));
  if (mod) await voice.permissionOverwrites.edit(mod, { ViewChannel: true, Connect: true, Speak: true, MoveMembers: true, MuteMembers: true, DeafenMembers: true }, { reason: 'Модерация войса команды' });
  return true;
}

// Убирает игрока из слотов и замен (и из капитанов, если просили). Возвращает, был ли он там.
function dropFrom(team, userId, { captain = true } = {}) {
  let was = false;
  for (const [slot] of SLOTS) {
    if (team.slots[slot] !== userId) continue;
    team.slots[slot] = null;
    was = true;
  }
  if (team.subs.includes(userId)) {
    team.subs = team.subs.filter((id) => id !== userId);
    was = true;
  }
  if (captain && team.captainId === userId) {
    team.captainId = null;
    was = true;
  }
  return was;
}

async function applyTeams(guild, data, keys) {
  saveRoster();
  for (const key of keys) {
    await syncRoles(guild, data.teams[key]);
    await renderTeam(guild, data, key);
  }
}

/** Перевод игрока: ставит на позицию (slot — ключ из SLOTS или 'sub'); по умолчанию убирает из остальных составов. */
export async function movePlayer(guild, userId, toKey, slot, { keepOthers = false } = {}) {
  const data = loadRoster();
  const target = data.teams[toKey];
  if (!target) throw new Error('Состав не найден');
  const lines = [];
  const touched = new Set([toKey]);
  if (!keepOthers) {
    for (const [key, team] of Object.entries(data.teams)) {
      if (key === toKey) continue;
      const wasCap = team.captainId === userId;
      if (!dropFrom(team, userId)) continue;
      touched.add(key);
      lines.push(`убран из **${team.name}**${wasCap ? ' (был капитаном — капитана теперь нет)' : ''}`);
    }
  }
  dropFrom(target, userId, { captain: false });
  if (slot === 'sub') {
    target.subs.push(userId);
    lines.push(`в заменах **${target.name}**`);
  } else {
    const [, title] = SLOTS.find(([s]) => s === slot) ?? [];
    if (!title) throw new Error('Неизвестная позиция');
    const prev = target.slots[slot];
    if (prev && prev !== userId) {
      target.subs.push(prev);
      lines.push(`<@${prev}> ушёл в замены`);
    }
    target.slots[slot] = userId;
    lines.push(`**${target.name}**, ${title}`);
  }
  await applyTeams(guild, data, touched);
  return lines;
}

/** Убирает игрока из состава (key) или из всех ('all'). Возвращает названия составов, где он был. */
export async function removePlayer(guild, userId, key = 'all') {
  const data = loadRoster();
  const touched = [];
  for (const [k, team] of Object.entries(data.teams)) {
    if (key !== 'all' && k !== key) continue;
    if (dropFrom(team, userId)) touched.push(k);
  }
  await applyTeams(guild, data, touched);
  return touched.map((k) => data.teams[k].name);
}

/** Начальная загрузка данных (вызывается скриптом на сервере). */
export async function seedRoster(guild, { channelId, teams }) {
  const data = loadRoster();
  data.teams = teams;
  data.absences = {};
  saveRoster();
  for (const team of Object.values(teams)) await syncRoles(guild, team);
  await publishRoster(guild, channelId);
}
