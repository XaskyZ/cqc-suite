/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
import fs from 'node:fs/promises';
import path from 'node:path';
import {
  ActionRowBuilder, ButtonBuilder, ButtonStyle, EmbedBuilder, Events,
  LabelBuilder, MessageFlags, ModalBuilder, PermissionFlagsBits,
  StringSelectMenuBuilder, UserSelectMenuBuilder,
} from 'discord.js';
import { ROOT } from './config.js';

export const STAFF_GUILD_ID = '1536414064270639294';
export const STAFF_CHANNEL_ID = '1555516185389432894';
const LOG_CHANNEL_ID = '1555516187792642089';
export const STAFF_ROLE_IDS = [
  '1550878062969622670', // Глава организации
  '1550878107349680228', // Заместитель
  '1550878139276861440', // Менеджер
  '1550878281325355048', // Тренер
  '1550878259544195162', // Аналитик
  '1555529504099803176', // Следящий за порядком
  '1568596535850041504', // Партнёр
  '1555529509468635149', // Основатель империи
];
const NO_PINGS = { parse: [] };
const STATE_FILE = path.join(ROOT, 'data', 'staff-roles.json');
const PRIVILEGED = PermissionFlagsBits.Administrator | PermissionFlagsBits.ManageRoles;
const title = '🏛 Назначения в штабе';

export function canManageStaff(actor, guild) {
  return actor.id === guild.ownerId || actor.permissions.has(PermissionFlagsBits.ManageRoles);
}

function roleAccessError(guild, actor, role, bot) {
  if (!canManageStaff(actor, guild)) return 'Нужно право «Управлять ролями».';
  if (!role || !STAFF_ROLE_IDS.includes(role.id) || role.managed) return 'Этой ролью нельзя управлять через панель штаба.';
  if (!bot.permissions.has(PermissionFlagsBits.ManageRoles) || bot.roles.highest.comparePositionTo(role) <= 0) {
    return 'Бот не может управлять этой ролью: проверьте его права и положение в списке ролей.';
  }
  if (actor.id !== guild.ownerId) {
    if (role.permissions.any(PRIVILEGED)) return 'Эту роль с административными правами меняет только владелец сервера.';
    if (actor.roles.highest.comparePositionTo(role) <= 0) return 'Можно управлять только ролями ниже вашей высшей роли.';
  }
  return null;
}

export async function changeStaffRole({ guild, actor, target, role, bot, action }) {
  if (guild.id !== STAFF_GUILD_ID || !['add', 'remove'].includes(action)) throw new Error('Недопустимое действие.');
  const error = roleAccessError(guild, actor, role, bot);
  if (error) throw new Error(error);
  if (target.user.bot) throw new Error('Выберите участника, а не бота.');
  if (actor.id !== guild.ownerId && (target.id === guild.ownerId || actor.roles.highest.comparePositionTo(target.roles.highest) <= 0)) {
    throw new Error('Назначения участника с равной или более высокой ролью меняет владелец сервера.');
  }
  const has = target.roles.cache.has(role.id);
  if ((action === 'add') === has) return { changed: false };
  const reason = `Staff panel: ${actor.user.username} (${actor.id}) ${action} ${role.name}`.slice(0, 500);
  if (action === 'add') await target.roles.add(role.id, reason);
  else await target.roles.remove(role.id, reason);
  return { changed: true };
}

export function buildStaffPanel(guild) {
  const lines = STAFF_ROLE_IDS.map(id => {
    const role = guild.roles.cache.get(id);
    if (!role) return null;
    const people = role.members.filter(member => !member.user.bot).map(member => `<@${member.id}>`);
    const names = people.slice(0, 12).join(', ') || '—';
    return `**${role.name}:** ${names}${people.length > 12 ? ` и ещё ${people.length - 12}` : ''}`;
  }).filter(Boolean);
  const embed = new EmbedBuilder().setColor(0xff5a1f).setTitle(title)
    .setDescription(`${lines.join('\n')}\n\nВыберите действие, затем участника и должность. Меняется только выбранная роль.\nДоступ: владелец сервера и участники с правом «Управлять ролями», с учётом иерархии. Административные роли — только владелец.`);
  const row = new ActionRowBuilder().addComponents(
    new ButtonBuilder().setCustomId('staffroles:add').setLabel('Назначить роль').setStyle(ButtonStyle.Success),
    new ButtonBuilder().setCustomId('staffroles:remove').setLabel('Снять роль').setStyle(ButtonStyle.Danger),
  );
  return { embeds: [embed], components: [row], allowedMentions: NO_PINGS };
}

export function buildStaffModal(action, roles) {
  return new ModalBuilder().setCustomId(`staffroles:save:${action}`)
    .setTitle(action === 'add' ? 'Назначить должность' : 'Снять должность')
    .addLabelComponents(
      new LabelBuilder().setLabel('Участник').setUserSelectMenuComponent(
        new UserSelectMenuBuilder().setCustomId('person').setMinValues(1).setMaxValues(1).setRequired(true),
      ),
      new LabelBuilder().setLabel('Должность').setStringSelectMenuComponent(
        new StringSelectMenuBuilder().setCustomId('role').setMinValues(1).setMaxValues(1).setRequired(true)
          .addOptions(roles.map(role => ({ label: role.name, value: role.id }))),
      ),
    );
}

let panelQueue = Promise.resolve();
export function refreshStaffPanel(guild) {
  panelQueue = panelQueue.catch(() => {}).then(async () => {
    if (guild.id !== STAFF_GUILD_ID) return;
    const channel = await guild.channels.fetch(STAFF_CHANNEL_ID);
    if (!channel || channel.guild.id !== STAFF_GUILD_ID) throw new Error('Канал штаба не найден.');
    // REST pagination avoids the gateway's full-member-list rate limit.
    if (guild.members.cache.size < guild.memberCount) {
      let after;
      while (true) {
        const members = await guild.members.list({ limit: 1000, ...(after ? { after } : {}) });
        if (members.size < 1000) break;
        after = members.last().id;
      }
    }
    let state;
    try { state = JSON.parse(await fs.readFile(STATE_FILE, 'utf8')); }
    catch (error) { if (error.code !== 'ENOENT') throw error; }
    let message;
    if (state?.channelId === channel.id && state.guildId === guild.id) {
      try { message = await channel.messages.fetch(state.messageId); }
      catch (error) { if (error.code !== 10008) throw error; }
    }
    if (!message) {
      const messages = await channel.messages.fetch({ limit: 100 });
      message = messages.find(item => item.author.id === guild.client.user.id && item.embeds[0]?.title === title);
    }
    if (message && message.author.id !== guild.client.user.id) throw new Error('Панель принадлежит другому автору.');
    const payload = buildStaffPanel(guild);
    if (message) await message.edit(payload);
    else message = await channel.send(payload);
    await fs.mkdir(path.dirname(STATE_FILE), { recursive: true });
    await fs.writeFile(`${STATE_FILE}.tmp`, JSON.stringify({ guildId: guild.id, channelId: channel.id, messageId: message.id }));
    await fs.rename(`${STATE_FILE}.tmp`, STATE_FILE);
    return message;
  });
  return panelQueue;
}

async function writeAudit(guild, actor, target, role, action) {
  const record = { at: new Date().toISOString(), guildId: guild.id, actorId: actor.id, targetId: target.id, roleId: role.id, action };
  const folder = path.join(ROOT, 'data', 'discord-audit');
  await fs.mkdir(folder, { recursive: true });
  await fs.appendFile(path.join(folder, 'staff-role-changes.jsonl'), `${JSON.stringify(record)}\n`);
  const channel = await guild.channels.fetch(LOG_CHANNEL_ID);
  await channel.send({ content: `🏛 <@${actor.id}> ${action === 'add' ? 'назначил' : 'снял'} роль **${role.name}** ${action === 'add' ? 'участнику' : 'у участника'} <@${target.id}>.`, allowedMentions: NO_PINGS });
}

export async function handleStaffInteraction(interaction, { refresh = refreshStaffPanel, audit = writeAudit } = {}) {
  if (!interaction.inGuild() || !interaction.customId?.startsWith('staffroles:')) return;
  if (interaction.guildId !== STAFF_GUILD_ID || interaction.channelId !== STAFF_CHANNEL_ID) {
    return interaction.reply({ content: 'Эта панель работает только в штабе Phoenix.', flags: MessageFlags.Ephemeral });
  }
  try {
    const { guild } = interaction;
    if (interaction.isButton()) {
      const action = interaction.customId.split(':')[1];
      if (!['add', 'remove'].includes(action)) throw new Error('Неизвестное действие.');
      const actor = interaction.member;
      if (!canManageStaff(actor, guild)) throw new Error('Нужно право «Управлять ролями».');
      const roles = STAFF_ROLE_IDS.map(id => guild.roles.cache.get(id))
        .filter(role => !roleAccessError(guild, actor, role, guild.members.me));
      if (!roles.length) throw new Error('Нет доступных для управления должностей.');
      return await interaction.showModal(buildStaffModal(action, roles));
    }
    if (!interaction.isModalSubmit()) return;
    await interaction.deferReply({ flags: MessageFlags.Ephemeral });
    const [, verb, action] = interaction.customId.split(':');
    if (verb !== 'save' || !['add', 'remove'].includes(action)) throw new Error('Неизвестное действие.');
    const users = interaction.fields.getSelectedUsers('person');
    const roles = interaction.fields.getStringSelectValues('role');
    if (users.size !== 1 || roles.length !== 1 || !STAFF_ROLE_IDS.includes(roles[0])) throw new Error('Выберите одного участника и одну должность.');
    // Recheck live roles and permissions on submission, not just when opening the modal.
    await guild.roles.fetch();
    const [actor, target, bot] = await Promise.all([
      guild.members.fetch({ user: interaction.user.id, force: true }),
      guild.members.fetch({ user: users.first().id, force: true }),
      guild.members.fetchMe({ force: true }),
    ]);
    const role = guild.roles.cache.get(roles[0]);
    const result = await changeStaffRole({ guild, actor, target, bot, role, action });
    if (!result.changed) return interaction.editReply({ content: action === 'add' ? 'Эта роль уже назначена.' : 'У участника уже нет этой роли.', allowedMentions: NO_PINGS });
    const warnings = [];
    try { await audit(guild, actor, target, role, action); }
    catch (error) { console.error('[staff-roles] audit:', error.message); warnings.push('Не удалось полностью записать журнал.'); }
    try { await refresh(guild); }
    catch (error) { console.error('[staff-roles] refresh:', error.message); warnings.push('Не удалось обновить карточку.'); }
    return await interaction.editReply({ content: `✅ Роль **${role.name}** ${action === 'add' ? 'назначена' : 'снята'}: <@${target.id}>.${warnings.length ? `\n${warnings.join(' ')}` : ''}`, allowedMentions: NO_PINGS });
  } catch (error) {
    console.error('[staff-roles]', error.message);
    const payload = { content: `❌ ${error.message}`, allowedMentions: NO_PINGS };
    if (interaction.deferred || interaction.replied) await interaction.editReply(payload).catch(() => {});
    else await interaction.reply({ ...payload, flags: MessageFlags.Ephemeral }).catch(() => {});
  }
}

export function registerStaffRoles(client) {
  client.on(Events.InteractionCreate, interaction => handleStaffInteraction(interaction));
  const refresh = guild => refreshStaffPanel(guild).catch(error => console.error('[staff-roles] panel:', error.message));
  client.once(Events.ClientReady, () => {
    const guild = client.guilds.cache.get(STAFF_GUILD_ID);
    if (guild) refresh(guild);
  });
  let timer;
  const schedule = guild => {
    if (guild.id !== STAFF_GUILD_ID) return;
    clearTimeout(timer);
    timer = setTimeout(() => refresh(guild), 1500);
  };
  client.on(Events.GuildMemberUpdate, (before, after) => {
    if (STAFF_ROLE_IDS.some(id => before.roles.cache.has(id) !== after.roles.cache.has(id))) schedule(after.guild);
  });
  client.on(Events.GuildMemberRemove, member => {
    if (STAFF_ROLE_IDS.some(id => member.roles.cache.has(id))) schedule(member.guild);
  });
  client.on(Events.GuildRoleUpdate, (before, after) => {
    if (STAFF_ROLE_IDS.includes(after.id)) schedule(after.guild);
  });
}
