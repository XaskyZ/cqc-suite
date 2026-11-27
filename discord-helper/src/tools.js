/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
import {
  AutoModerationActionType,
  AutoModerationRuleEventType,
  AutoModerationRuleTriggerType,
  ChannelType,
  GuildDefaultMessageNotifications,
  GuildExplicitContentFilter,
  GuildOnboardingMode,
  GuildOnboardingPromptType,
  GuildVerificationLevel,
  OverwriteType,
  PermissionFlagsBits,
  PermissionsBitField,
  resolveColor,
} from 'discord.js';
import { buildFormPanel, buildFreeAgentPanel, buildRatingPanel } from './freeagents.js';
import { buildRolePicker } from './rolepicker.js';
import { buildTicketPanel } from './tickets.js';

const CHANNEL_TYPES = {
  text: ChannelType.GuildText,
  voice: ChannelType.GuildVoice,
  category: ChannelType.GuildCategory,
  announcement: ChannelType.GuildAnnouncement,
  forum: ChannelType.GuildForum,
  stage: ChannelType.GuildStageVoice,
};
const TYPE_NAMES = Object.fromEntries(Object.entries(CHANNEL_TYPES).map(([k, v]) => [v, k]));

const VERIFICATION = {
  none: GuildVerificationLevel.None,
  low: GuildVerificationLevel.Low,
  medium: GuildVerificationLevel.Medium,
  high: GuildVerificationLevel.High,
  very_high: GuildVerificationLevel.VeryHigh,
};

const AUTOMOD_TRIGGERS = {
  keyword: AutoModerationRuleTriggerType.Keyword,
  spam: AutoModerationRuleTriggerType.Spam,
  keyword_preset: AutoModerationRuleTriggerType.KeywordPreset,
  mention_spam: AutoModerationRuleTriggerType.MentionSpam,
};
const AUTOMOD_TRIGGER_NAMES = Object.fromEntries(Object.entries(AUTOMOD_TRIGGERS).map(([k, v]) => [v, k]));

// ---------- helpers ----------

function permNames(names = []) {
  const bad = names.filter((n) => !(n in PermissionFlagsBits));
  if (bad.length) throw new Error(`Неизвестные права: ${bad.join(', ')}. Используй имена из PermissionFlagsBits (ViewChannel, SendMessages, ...).`);
  return names;
}

async function getChannel(guild, id) {
  const ch = await guild.channels.fetch(id).catch(() => null);
  if (!ch) throw new Error(`Канал ${id} не найден`);
  return ch;
}

async function getRole(guild, id) {
  const role = await guild.roles.fetch(id).catch(() => null);
  if (!role) throw new Error(`Роль ${id} не найдена`);
  return role;
}

// Полная загрузка участников ограничена Discord (opcode 8): берём кэш, если он полный, иначе ждём и повторяем.
async function fetchAllMembers(guild) {
  if (guild.members.cache.size >= guild.memberCount) return guild.members.cache;
  try {
    return await guild.members.fetch();
  } catch (err) {
    const wait = err.data?.retry_after;
    if (!wait) throw err;
    await new Promise((r) => setTimeout(r, Math.ceil(wait * 1000) + 500));
    return guild.members.fetch();
  }
}

async function getMember(guild, id) {
  const member = await guild.members.fetch(id).catch(() => null);
  if (!member) throw new Error(`Участник ${id} не найден на сервере`);
  return member;
}

// Убирает undefined-поля, чтобы не затирать настройки при edit().
const defined = (obj) => Object.fromEntries(Object.entries(obj).filter(([, v]) => v !== undefined));

const byPosition = (a, b) => a.position - b.position;

function channelInfo(guild, c) {
  const everyone = c.permissionsFor(guild.roles.everyone);
  return defined({
    id: c.id,
    name: c.name,
    type: TYPE_NAMES[c.type] ?? `type_${c.type}`,
    topic: c.topic || undefined,
    private: everyone ? !everyone.has(PermissionFlagsBits.ViewChannel) : undefined,
    synced_with_category: c.parentId ? c.permissionsLocked : undefined,
  });
}

function roleInfo(r) {
  return {
    id: r.id,
    name: r.name,
    color: r.hexColor,
    position: r.position,
    hoist: r.hoist,
    mentionable: r.mentionable,
    managed: r.managed,
    permissions: r.permissions.has(PermissionFlagsBits.Administrator) ? ['Administrator'] : r.permissions.toArray(),
  };
}

function buildEmbed(embed) {
  if (!embed) return undefined;
  return [defined({
    title: embed.title,
    description: embed.description,
    color: embed.color ? resolveColor(embed.color) : undefined,
    footer: embed.footer ? { text: embed.footer } : undefined,
  })];
}

// ---------- schema shortcuts ----------

const str = (description) => ({ type: 'string', description });
const int = (description) => ({ type: 'integer', description });
const bool = (description) => ({ type: 'boolean', description });
const strArr = (description) => ({ type: 'array', items: { type: 'string' }, description });
const obj = (properties, required = []) => ({ type: 'object', properties, required });

const PERMS_HINT = 'Имена прав discord.js: ViewChannel, SendMessages, ReadMessageHistory, Connect, Speak, ManageMessages, ManageChannels, ManageRoles, KickMembers, BanMembers, ModerateMembers, MentionEveryone, AttachFiles, EmbedLinks, AddReactions, UseApplicationCommands, MuteMembers, DeafenMembers, MoveMembers, Stream, CreateInstantInvite, ChangeNickname, ManageNicknames, ManageGuild, Administrator и т.д.';
const EMBED = obj({ title: str('Заголовок'), description: str('Текст (markdown)'), color: str('Цвет #RRGGBB'), footer: str('Подпись внизу') });

// ---------- tools ----------

const TOOLS = {
  get_server_overview: {
    description: 'Структура сервера: категории и каналы (с id), роли (с id, правами, позицией), сведения о боте. Вызывай перед изменениями, чтобы узнать актуальные id.',
    input_schema: obj({}),
    label: () => 'Осмотр сервера',
    async run(_, { guild }) {
      await guild.channels.fetch();
      await guild.roles.fetch();
      const channels = [...guild.channels.cache.values()].filter((c) => !c.isThread());
      const categories = channels.filter((c) => c.type === ChannelType.GuildCategory).sort(byPosition);
      const me = guild.members.me;
      return {
        server: {
          id: guild.id,
          name: guild.name,
          description: guild.description,
          member_count: guild.memberCount,
          owner_id: guild.ownerId,
          community: guild.features.includes('COMMUNITY'),
          verification_level: Object.keys(VERIFICATION).find((k) => VERIFICATION[k] === guild.verificationLevel),
          system_channel_id: guild.systemChannelId,
          everyone_role_id: guild.id,
        },
        bot: { id: me.id, highest_role: me.roles.highest.name, highest_role_position: me.roles.highest.position, is_admin: me.permissions.has(PermissionFlagsBits.Administrator) },
        channels_without_category: channels.filter((c) => !c.parentId && c.type !== ChannelType.GuildCategory).sort(byPosition).map((c) => channelInfo(guild, c)),
        categories: categories.map((cat) => ({
          ...channelInfo(guild, cat),
          channels: channels.filter((c) => c.parentId === cat.id).sort(byPosition).map((c) => channelInfo(guild, c)),
        })),
        roles: [...guild.roles.cache.values()].sort((a, b) => b.position - a.position).map(roleInfo),
      };
    },
  },

  get_channel_permissions: {
    description: 'Переопределения прав (permission overwrites) канала или категории.',
    input_schema: obj({ channel_id: str('id канала') }, ['channel_id']),
    label: () => 'Чтение прав канала',
    async run({ channel_id }, { guild }) {
      const ch = await getChannel(guild, channel_id);
      return {
        channel: ch.name,
        synced_with_category: ch.parentId ? ch.permissionsLocked : null,
        overwrites: ch.permissionOverwrites.cache.map((o) => ({
          target_id: o.id,
          target_type: o.type === OverwriteType.Role ? 'role' : 'member',
          target_name: o.type === OverwriteType.Role ? guild.roles.cache.get(o.id)?.name : guild.members.cache.get(o.id)?.user.username,
          allow: o.allow.toArray(),
          deny: o.deny.toArray(),
        })),
      };
    },
  },

  create_channel: {
    description: 'Создать канал или категорию. Канал в категории без явных прав наследует права категории.',
    input_schema: obj({
      name: str('Название'),
      type: { type: 'string', enum: Object.keys(CHANNEL_TYPES), description: 'announcement/forum/stage требуют сервера-сообщества' },
      parent_id: str('id категории'),
      topic: str('Описание (текст/форум/новости)'),
      nsfw: bool('18+'),
      slowmode_seconds: int('Медленный режим, сек'),
      user_limit: int('Лимит людей (голосовой)'),
      position: int('Позиция'),
      private: bool('Скрыть от @everyone'),
      allowed_role_ids: strArr('Для private: роли, которым канал виден'),
    }, ['name', 'type']),
    label: (i) => `Новый ${i.type === 'category' ? 'раздел' : 'канал'}: ${i.name}`,
    async run(i, { guild }) {
      const ch = await guild.channels.create(defined({
        name: i.name,
        type: CHANNEL_TYPES[i.type],
        parent: i.parent_id,
        topic: i.topic,
        nsfw: i.nsfw,
        rateLimitPerUser: i.slowmode_seconds,
        userLimit: i.user_limit,
        position: i.position,
        permissionOverwrites: i.private
          ? [{ id: guild.id, deny: ['ViewChannel'] }, ...(i.allowed_role_ids ?? []).map((id) => ({ id, allow: ['ViewChannel'] }))]
          : undefined,
      }));
      return { id: ch.id, name: ch.name, type: TYPE_NAMES[ch.type] };
    },
  },

  edit_channel: {
    description: 'Изменить канал/категорию: имя, описание, категорию, позицию и т.д. Передавай только то, что меняешь.',
    input_schema: obj({
      channel_id: str('id канала'),
      name: str('Новое имя'),
      topic: str('Описание'),
      parent_id: { type: ['string', 'null'], description: 'id новой категории; null — вынести из категории' },
      position: int('Позиция'),
      slowmode_seconds: int('Медленный режим, сек'),
      nsfw: bool('18+'),
      user_limit: int('Лимит людей (голосовой)'),
      sync_with_category: bool('Синхронизировать права с категорией'),
    }, ['channel_id']),
    label: (i, { guild }) => `Правка канала: ${guild.channels.cache.get(i.channel_id)?.name ?? i.channel_id}`,
    async run(i, { guild }) {
      const ch = await getChannel(guild, i.channel_id);
      const changes = defined({
        name: i.name,
        topic: i.topic,
        parent: i.parent_id,
        position: i.position,
        rateLimitPerUser: i.slowmode_seconds,
        nsfw: i.nsfw,
        userLimit: i.user_limit,
      });
      if ('parent' in changes) changes.lockPermissions = i.sync_with_category ?? false;
      if (Object.keys(changes).length) await ch.edit(changes);
      if (i.sync_with_category && !('parent' in changes)) await ch.lockPermissions();
      return { ok: true, id: ch.id, name: ch.name };
    },
  },

  delete_channel: {
    destructive: true,
    description: 'Удалить канал или категорию (каналы внутри категории не удаляются — удаляй их отдельно).',
    input_schema: obj({ channel_id: str('id канала') }, ['channel_id']),
    label: (i, { guild }) => `Удалить канал «${guild.channels.cache.get(i.channel_id)?.name ?? i.channel_id}»`,
    async run({ channel_id }, { guild }) {
      const ch = await getChannel(guild, channel_id);
      await ch.delete();
      return { ok: true, deleted: ch.name };
    },
  },

  set_channel_permissions: {
    description: `Задать права роли или участника в канале/категории. Для @everyone target_id = id сервера. ${PERMS_HINT}`,
    input_schema: obj({
      channel_id: str('id канала или категории'),
      target_id: str('id роли или участника'),
      allow: strArr('Разрешить'),
      deny: strArr('Запретить'),
      reset: strArr('Вернуть в «наследовать»'),
    }, ['channel_id', 'target_id']),
    label: (i, { guild }) => `Права в «${guild.channels.cache.get(i.channel_id)?.name ?? i.channel_id}» для ${guild.roles.cache.get(i.target_id)?.name ?? i.target_id}`,
    async run(i, { guild }) {
      const ch = await getChannel(guild, i.channel_id);
      const overwrite = {};
      for (const p of permNames(i.allow)) overwrite[p] = true;
      for (const p of permNames(i.deny)) overwrite[p] = false;
      for (const p of permNames(i.reset)) overwrite[p] = null;
      const isRole = guild.roles.cache.has(i.target_id) || (await guild.roles.fetch(i.target_id).catch(() => null));
      if (!isRole) await getMember(guild, i.target_id);
      await ch.permissionOverwrites.edit(i.target_id, overwrite, { type: isRole ? OverwriteType.Role : OverwriteType.Member });
      return { ok: true };
    },
  },

  remove_channel_permissions: {
    description: 'Полностью убрать переопределение прав роли/участника в канале.',
    input_schema: obj({ channel_id: str('id канала'), target_id: str('id роли или участника') }, ['channel_id', 'target_id']),
    label: (i, { guild }) => `Сброс прав в «${guild.channels.cache.get(i.channel_id)?.name ?? i.channel_id}»`,
    async run(i, { guild }) {
      const ch = await getChannel(guild, i.channel_id);
      await ch.permissionOverwrites.delete(i.target_id);
      return { ok: true };
    },
  },

  create_role: {
    description: `Создать роль. Без permissions роль не даёт дополнительных прав. ${PERMS_HINT}`,
    input_schema: obj({
      name: str('Название'),
      color: str('Цвет #RRGGBB'),
      hoist: bool('Показывать отдельно в списке участников'),
      mentionable: bool('Можно упоминать'),
      permissions: strArr('Права'),
      position: int('Позиция (выше = главнее; не выше роли бота)'),
    }, ['name']),
    label: (i) => `Новая роль: ${i.name}`,
    async run(i, { guild }) {
      const role = await guild.roles.create(defined({
        name: i.name,
        colors: i.color ? { primaryColor: i.color } : undefined,
        hoist: i.hoist,
        mentionable: i.mentionable,
        permissions: permNames(i.permissions ?? []),
        position: i.position,
      }));
      return { id: role.id, name: role.name, position: role.position };
    },
  },

  edit_role: {
    description: `Изменить роль. permissions заменяет все права; add_permissions/remove_permissions меняют точечно. ${PERMS_HINT}`,
    input_schema: obj({
      role_id: str('id роли'),
      name: str('Новое имя'),
      color: str('Цвет #RRGGBB'),
      hoist: bool('Показывать отдельно'),
      mentionable: bool('Можно упоминать'),
      permissions: strArr('Полный новый набор прав'),
      add_permissions: strArr('Добавить права'),
      remove_permissions: strArr('Убрать права'),
      position: int('Абсолютная позиция снизу (1 — над @everyone); лучше below_role_id'),
      below_role_id: str('Поставить роль сразу под этой ролью'),
    }, ['role_id']),
    label: (i, { guild }) => `Правка роли: ${guild.roles.cache.get(i.role_id)?.name ?? i.role_id}`,
    async run(i, { guild }) {
      const role = await getRole(guild, i.role_id);
      let permissions;
      if (i.permissions || i.add_permissions || i.remove_permissions) {
        permissions = new PermissionsBitField(i.permissions ? permNames(i.permissions) : role.permissions)
          .add(permNames(i.add_permissions))
          .remove(permNames(i.remove_permissions));
      }
      const changes = defined({
        name: i.name,
        colors: i.color ? { primaryColor: i.color } : undefined,
        hoist: i.hoist,
        mentionable: i.mentionable,
        permissions,
      });
      if (Object.keys(changes).length) await role.edit(changes);
      let position = i.position;
      if (i.below_role_id) {
        const anchor = await getRole(guild, i.below_role_id);
        position = anchor.position > role.position ? anchor.position - 1 : anchor.position;
      }
      if (position !== undefined) {
        const max = guild.members.me.roles.highest.position - 1;
        if (position < 1 || position > max) throw new Error(`Позиция ${position} вне диапазона 1–${max} (выше роли бота ставить нельзя)`);
        await role.setPosition(position);
      }
      const fresh = await guild.roles.fetch(role.id, { force: true });
      return { ok: true, id: fresh.id, name: fresh.name, position: fresh.position };
    },
  },

  delete_role: {
    destructive: true,
    description: 'Удалить роль.',
    input_schema: obj({ role_id: str('id роли') }, ['role_id']),
    label: (i, { guild }) => `Удалить роль «${guild.roles.cache.get(i.role_id)?.name ?? i.role_id}»`,
    async run({ role_id }, { guild }) {
      const role = await getRole(guild, role_id);
      await role.delete();
      return { ok: true, deleted: role.name };
    },
  },

  list_members: {
    description: 'Список участников: поиск по имени, фильтр по роли.',
    input_schema: obj({
      query: str('Начало ника/имени'),
      role_id: str('Только с этой ролью'),
      limit: int('Максимум (по умолчанию 100)'),
    }),
    label: (i) => (i.query ? `Поиск участника: ${i.query}` : 'Список участников'),
    async run(i, { guild }) {
      const limit = Math.min(i.limit ?? 100, 1000);
      let members = i.query
        ? await guild.members.fetch({ query: i.query, limit: Math.min(limit, 100) })
        : await fetchAllMembers(guild);
      if (i.role_id) members = members.filter((m) => m.roles.cache.has(i.role_id));
      return {
        total: members.size,
        members: [...members.values()].slice(0, limit).map((m) => ({
          id: m.id,
          username: m.user.username,
          display_name: m.displayName,
          bot: m.user.bot,
          roles: m.roles.cache.filter((r) => r.id !== guild.id).map((r) => r.name),
        })),
      };
    },
  },

  update_member_roles: {
    description: 'Выдать и/или забрать роли у одного или нескольких участников.',
    input_schema: obj({
      user_ids: strArr('id участников'),
      add_role_ids: strArr('Выдать роли'),
      remove_role_ids: strArr('Забрать роли'),
    }, ['user_ids']),
    label: (i) => `Роли участникам (${i.user_ids?.length ?? 0})`,
    async run(i, { guild }) {
      const failed = [];
      for (const id of i.user_ids) {
        try {
          const member = await getMember(guild, id);
          if (i.add_role_ids?.length) await member.roles.add(i.add_role_ids);
          if (i.remove_role_ids?.length) await member.roles.remove(i.remove_role_ids);
        } catch (err) {
          failed.push({ id, error: err.message });
        }
      }
      return { ok: failed.length === 0, updated: i.user_ids.length - failed.length, failed };
    },
  },

  moderate_member: {
    description: 'Модерация: kick, ban, unban, timeout (мут на N минут), untimeout.',
    input_schema: obj({
      user_id: str('id участника'),
      action: { type: 'string', enum: ['kick', 'ban', 'unban', 'timeout', 'untimeout'] },
      reason: str('Причина'),
      duration_minutes: int('Для timeout: длительность в минутах (макс. 40320)'),
      delete_message_hours: int('Для ban: удалить его сообщения за последние N часов (макс. 168)'),
    }, ['user_id', 'action']),
    destructiveIf: (i) => i.action === 'kick' || i.action === 'ban',
    label: (i) => `${{ kick: 'Кикнуть', ban: 'Забанить', unban: 'Разбанить', timeout: 'Мут', untimeout: 'Снять мут' }[i.action]} <@${i.user_id}>`,
    async run(i, { guild }) {
      switch (i.action) {
        case 'ban':
          await guild.members.ban(i.user_id, defined({ reason: i.reason, deleteMessageSeconds: i.delete_message_hours ? i.delete_message_hours * 3600 : undefined }));
          break;
        case 'unban':
          await guild.members.unban(i.user_id, i.reason);
          break;
        case 'kick':
          await (await getMember(guild, i.user_id)).kick(i.reason);
          break;
        case 'timeout':
          await (await getMember(guild, i.user_id)).timeout((i.duration_minutes ?? 10) * 60_000, i.reason);
          break;
        case 'untimeout':
          await (await getMember(guild, i.user_id)).timeout(null, i.reason);
          break;
      }
      return { ok: true };
    },
  },

  set_nickname: {
    description: 'Сменить ник участника на сервере (пустая строка — сбросить).',
    input_schema: obj({ user_id: str('id участника'), nickname: str('Новый ник') }, ['user_id', 'nickname']),
    label: (i) => `Ник для <@${i.user_id}>`,
    async run(i, { guild }) {
      await (await getMember(guild, i.user_id)).setNickname(i.nickname || null);
      return { ok: true };
    },
  },

  send_message: {
    description: 'Отправить сообщение от имени бота (текст и/или embed) — правила, приветствие, объявление. Укажи channel_id для канала или user_id для личного сообщения участнику.',
    input_schema: obj({ channel_id: str('id канала'), user_id: str('id участника — для личного сообщения в ЛС'), content: str('Текст (markdown)'), embed: EMBED }, []),
    label: (i, { guild }) => (i.user_id ? `ЛС участнику ${i.user_id}` : `Сообщение в «${guild.channels.cache.get(i.channel_id)?.name ?? i.channel_id}»`),
    async run(i, { guild }) {
      const payload = defined({ content: i.content, embeds: buildEmbed(i.embed) });
      if (i.user_id) {
        const member = await guild.members.fetch(i.user_id);
        const msg = await member.send(payload);
        return { ok: true, message_id: msg.id, dm: true };
      }
      if (!i.channel_id) throw new Error('Нужен channel_id или user_id');
      const ch = await getChannel(guild, i.channel_id);
      if (!ch.isTextBased()) throw new Error('В этот канал нельзя писать');
      const msg = await ch.send(payload);
      return { ok: true, message_id: msg.id };
    },
  },

  edit_message: {
    description: 'Изменить сообщение, ранее отправленное ботом.',
    input_schema: obj({ channel_id: str('id канала'), message_id: str('id сообщения'), content: str('Новый текст'), embed: EMBED }, ['channel_id', 'message_id']),
    label: () => 'Правка сообщения',
    async run(i, { guild }) {
      const ch = await getChannel(guild, i.channel_id);
      const msg = await ch.messages.fetch(i.message_id);
      await msg.edit(defined({ content: i.content, embeds: buildEmbed(i.embed) }));
      return { ok: true };
    },
  },

  purge_messages: {
    destructive: true,
    description: 'Удалить последние N сообщений в канале (до 100, не старше 14 дней).',
    input_schema: obj({ channel_id: str('id канала'), count: int('Сколько (1–100)') }, ['channel_id', 'count']),
    label: (i, { guild }) => `Удалить ${i.count} сообщений в «${guild.channels.cache.get(i.channel_id)?.name ?? i.channel_id}»`,
    async run(i, { guild }) {
      const ch = await getChannel(guild, i.channel_id);
      const deleted = await ch.bulkDelete(Math.max(1, Math.min(i.count, 100)), true);
      return { ok: true, deleted: deleted.size };
    },
  },

  edit_server: {
    description: 'Настройки сервера: имя, описание, уровень проверки, системный/AFK канал, уведомления по умолчанию.',
    input_schema: obj({
      name: str('Имя сервера'),
      description: str('Описание (для сообществ)'),
      verification_level: { type: 'string', enum: Object.keys(VERIFICATION) },
      default_notifications: { type: 'string', enum: ['all', 'mentions'] },
      system_channel_id: { type: ['string', 'null'], description: 'Канал системных сообщений (приветствия); null — отключить' },
      afk_channel_id: { type: ['string', 'null'], description: 'AFK-канал; null — отключить' },
      afk_timeout_seconds: { type: 'integer', enum: [60, 300, 900, 1800, 3600] },
    }),
    label: () => 'Настройки сервера',
    async run(i, { guild }) {
      await guild.edit(defined({
        name: i.name,
        description: i.description,
        verificationLevel: i.verification_level && VERIFICATION[i.verification_level],
        defaultMessageNotifications: i.default_notifications && (i.default_notifications === 'all'
          ? GuildDefaultMessageNotifications.AllMessages
          : GuildDefaultMessageNotifications.OnlyMentions),
        systemChannel: i.system_channel_id,
        afkChannel: i.afk_channel_id,
        afkTimeout: i.afk_timeout_seconds,
      }));
      return { ok: true };
    },
  },

  read_messages: {
    description: 'Прочитать последние сообщения канала (текст и embed), например чтобы переписать правила.',
    input_schema: obj({ channel_id: str('id канала'), limit: int('Сколько (по умолчанию 20, макс. 100)') }, ['channel_id']),
    label: (i, { guild }) => `Чтение «${guild.channels.cache.get(i.channel_id)?.name ?? i.channel_id}»`,
    async run(i, { guild }) {
      const ch = await getChannel(guild, i.channel_id);
      if (!ch.isTextBased()) throw new Error('У канала нет сообщений');
      const msgs = await ch.messages.fetch({ limit: Math.min(i.limit ?? 20, 100) });
      return [...msgs.values()].reverse().map((m) => defined({
        id: m.id,
        author: m.author.username,
        bot: m.author.bot || undefined,
        content: m.content || undefined,
        embeds: m.embeds.length ? m.embeds.map((e) => defined({ title: e.title ?? undefined, description: e.description ?? undefined })) : undefined,
      }));
    },
  },

  enable_community: {
    description: 'Включить режим «Сообщество» (нужен для Onboarding, анонсов, форумов). Сам ставит проверку ≥ low и фильтр медиа для всех.',
    input_schema: obj({
      rules_channel_id: str('Канал правил'),
      updates_channel_id: str('Канал служебных сообщений Discord для модераторов (лучше скрытый)'),
    }, ['rules_channel_id', 'updates_channel_id']),
    label: () => 'Режим «Сообщество»',
    async run(i, { guild }) {
      await guild.edit({
        features: [...new Set([...guild.features, 'COMMUNITY'])],
        rulesChannel: i.rules_channel_id,
        publicUpdatesChannel: i.updates_channel_id,
        verificationLevel: Math.max(guild.verificationLevel, GuildVerificationLevel.Low),
        explicitContentFilter: GuildExplicitContentFilter.AllMembers,
      });
      return { ok: true, community: guild.features.includes('COMMUNITY') };
    },
  },

  list_automod_rules: {
    description: 'Правила AutoMod сервера.',
    input_schema: obj({}),
    label: () => 'Чтение AutoMod',
    async run(_, { guild }) {
      const rules = await guild.autoModerationRules.fetch();
      return rules.map((r) => ({
        id: r.id,
        name: r.name,
        enabled: r.enabled,
        trigger: AUTOMOD_TRIGGER_NAMES[r.triggerType],
        metadata: r.triggerMetadata,
        actions: r.actions.map((a) => ({ type: a.type, channel_id: a.metadata?.channelId, duration: a.metadata?.durationSeconds })),
        exempt_roles: [...r.exemptRoles.keys()],
        exempt_channels: [...r.exemptChannels.keys()],
      }));
    },
  },

  set_automod_rule: {
    description: 'Создать или изменить (если передан rule_id) правило встроенного AutoMod Discord. Триггеры: keyword (keywords/regex_patterns/allow_list; regex — синтаксис Rust, без lookahead), spam, keyword_preset (presets: profanity, sexual_content, slurs), mention_spam (mention_limit). Админы AutoMod не затрагивает.',
    input_schema: obj({
      rule_id: str('id правила для изменения'),
      name: str('Название'),
      trigger: { type: 'string', enum: Object.keys(AUTOMOD_TRIGGERS) },
      keywords: strArr('Слова/подстроки (* — подстановка)'),
      regex_patterns: strArr('Regex (до 10, Rust)'),
      allow_list: strArr('Исключения'),
      presets: strArr('Для keyword_preset: profanity, sexual_content, slurs'),
      mention_limit: int('Для mention_spam: макс. упоминаний в сообщении'),
      block: bool('Блокировать сообщение (по умолчанию да)'),
      block_message: str('Текст, который увидит автор'),
      alert_channel_id: str('Куда слать уведомление'),
      timeout_seconds: int('Таймаут автору (только keyword/mention_spam)'),
      exempt_role_ids: strArr('Роли-исключения'),
      exempt_channel_ids: strArr('Каналы-исключения'),
      enabled: bool('Включено (по умолчанию да)'),
    }, ['name', 'trigger']),
    label: (i) => `AutoMod: ${i.name}`,
    async run(i, { guild }) {
      const actions = [];
      if (i.block !== false) actions.push({ type: AutoModerationActionType.BlockMessage, metadata: defined({ customMessage: i.block_message }) });
      if (i.alert_channel_id) actions.push({ type: AutoModerationActionType.SendAlertMessage, metadata: { channel: i.alert_channel_id } });
      if (i.timeout_seconds) actions.push({ type: AutoModerationActionType.Timeout, metadata: { durationSeconds: i.timeout_seconds } });
      const presetMap = { profanity: 1, sexual_content: 2, slurs: 3 };
      const data = defined({
        name: i.name,
        eventType: AutoModerationRuleEventType.MessageSend,
        triggerType: AUTOMOD_TRIGGERS[i.trigger],
        triggerMetadata: defined({
          keywordFilter: i.keywords,
          regexPatterns: i.regex_patterns,
          allowList: i.allow_list,
          presets: i.presets?.map((p) => presetMap[p] ?? p),
          mentionTotalLimit: i.mention_limit,
        }),
        actions,
        enabled: i.enabled ?? true,
        exemptRoles: i.exempt_role_ids,
        exemptChannels: i.exempt_channel_ids,
      });
      const rule = i.rule_id
        ? await guild.autoModerationRules.edit(i.rule_id, { ...data, triggerType: undefined })
        : await guild.autoModerationRules.create(data);
      return { ok: true, id: rule.id };
    },
  },

  delete_automod_rule: {
    destructive: true,
    description: 'Удалить правило AutoMod.',
    input_schema: obj({ rule_id: str('id правила') }, ['rule_id']),
    label: (i) => `Удалить правило AutoMod ${i.rule_id}`,
    async run({ rule_id }, { guild }) {
      await guild.autoModerationRules.delete(rule_id);
      return { ok: true };
    },
  },

  get_onboarding: {
    description: 'Текущие настройки Onboarding (вопросы новичкам, каналы по умолчанию).',
    input_schema: obj({}),
    label: () => 'Чтение Onboarding',
    async run(_, { guild }) {
      const ob = await guild.fetchOnboarding();
      return {
        enabled: ob.enabled,
        default_channel_ids: [...ob.defaultChannels.keys()],
        prompts: ob.prompts.map((p) => ({
          id: p.id,
          title: p.title,
          single_select: p.singleSelect,
          required: p.required,
          options: p.options.map((o) => ({ id: o.id, title: o.title, role_ids: [...o.roles.keys()], channel_ids: [...o.channels.keys()] })),
        })),
      };
    },
  },

  set_onboarding: {
    description: 'Настроить Onboarding (нужен режим «Сообщество»): вопросы при входе, выдающие роли/каналы, и каналы по умолчанию. Discord требует ≥7 каналов по умолчанию, из них ≥5 с правом писать для @everyone. prompts заменяет все вопросы целиком.',
    input_schema: obj({
      enabled: bool('Включить'),
      default_channel_ids: strArr('Каналы, которые видят все новички'),
      prompts: {
        type: 'array',
        items: obj({
          title: str('Вопрос'),
          single_select: bool('Только один вариант'),
          required: bool('Обязательный'),
          options: {
            type: 'array',
            items: obj({
              title: str('Вариант'),
              description: str('Пояснение'),
              emoji: str('Эмодзи (unicode)'),
              role_ids: strArr('Выдаваемые роли'),
              channel_ids: strArr('Открываемые каналы'),
            }, ['title']),
          },
        }, ['title', 'options']),
      },
    }),
    label: () => 'Настройка Onboarding',
    async run(i, { guild }) {
      const ob = await guild.editOnboarding(defined({
        enabled: i.enabled,
        mode: GuildOnboardingMode.OnboardingDefault,
        defaultChannels: i.default_channel_ids,
        prompts: i.prompts?.map((p) => ({
          title: p.title,
          singleSelect: p.single_select ?? false,
          required: p.required ?? false,
          inOnboarding: true,
          type: GuildOnboardingPromptType.MultipleChoice,
          options: p.options.map((o) => defined({
            title: o.title,
            description: o.description,
            emoji: o.emoji,
            roles: o.role_ids,
            channels: o.channel_ids,
          })),
        })),
      }));
      return { ok: true, enabled: ob.enabled, prompts: ob.prompts.size };
    },
  },

  post_ticket_panel: {
    description: 'Опубликовать панель тикетов (заявка в штаб, репорт, анонимный репорт, вопрос) в канал. Обрабатывает нажатия запущенный бот.',
    input_schema: obj({ channel_id: str('id канала') }, ['channel_id']),
    label: (i, { guild }) => `Панель тикетов в «${guild.channels.cache.get(i.channel_id)?.name ?? i.channel_id}»`,
    async run(i, { guild }) {
      const ch = await getChannel(guild, i.channel_id);
      const msg = await ch.send(buildTicketPanel());
      return { ok: true, message_id: msg.id };
    },
  },

  post_role_picker: {
    description: 'Опубликовать меню самостоятельного выбора ролей (линии и цвет ника) в канал. Обрабатывает выбор запущенный бот.',
    input_schema: obj({ channel_id: str('id канала') }, ['channel_id']),
    label: (i, { guild }) => `Меню ролей в «${guild.channels.cache.get(i.channel_id)?.name ?? i.channel_id}»`,
    async run(i, { guild }) {
      const ch = await getChannel(guild, i.channel_id);
      const msg = await ch.send(buildRolePicker(guild));
      return { ok: true, message_id: msg.id };
    },
  },

  post_free_agent_panel: {
    description: 'Опубликовать панель фри агентов. panel=join (по умолчанию; form — то же самое) — «Стать фри агентом»: анкета из игрового аккаунта, после отправки выдаётся роль «Фри агент», плюс «Снять роль»; panel=rating — оценка игроков менеджерами агентов через модальное окно. Нажатия обрабатывает запущенный бот.',
    input_schema: obj({ channel_id: str('id канала'), panel: { type: 'string', enum: ['join', 'form', 'rating'], description: 'Какая панель' } }, ['channel_id']),
    label: (i, { guild }) => `Панель фри агентов в «${guild.channels.cache.get(i.channel_id)?.name ?? i.channel_id}»`,
    async run(i, { guild }) {
      const ch = await getChannel(guild, i.channel_id);
      const build = { rating: buildRatingPanel, form: buildFormPanel }[i.panel] ?? buildFreeAgentPanel;
      const msg = await ch.send(build());
      return { ok: true, message_id: msg.id };
    },
  },

  create_invite: {
    description: 'Создать ссылку-приглашение.',
    input_schema: obj({
      channel_id: str('id канала'),
      max_age_hours: int('Срок жизни в часах, 0 — бессрочно (по умолчанию 24)'),
      max_uses: int('Макс. использований, 0 — без лимита'),
    }, ['channel_id']),
    label: () => 'Приглашение',
    async run(i, { guild }) {
      const ch = await getChannel(guild, i.channel_id);
      const invite = await ch.createInvite({ maxAge: (i.max_age_hours ?? 24) * 3600, maxUses: i.max_uses ?? 0, unique: true });
      return { url: invite.url };
    },
  },
};

export const READ_ONLY_TOOLS = new Set(['get_server_overview', 'get_channel_permissions', 'list_members', 'read_messages', 'list_automod_rules', 'get_onboarding']);

export const toolDefinitions = Object.entries(TOOLS).map(([name, t]) => ({
  name,
  description: t.description,
  input_schema: t.input_schema,
}));

// Может ли инструмент что-то необратимо удалить хотя бы при каких-то аргументах.
export const mayBeDestructive = (name) => Boolean(TOOLS[name]?.destructive || TOOLS[name]?.destructiveIf);

export const isDestructive = (name, input) => {
  const t = TOOLS[name];
  return Boolean(t?.destructive || t?.destructiveIf?.(input));
};

export function toolLabel(name, input, ctx) {
  try {
    return TOOLS[name]?.label(input, ctx) ?? name;
  } catch {
    return name;
  }
}

export async function runTool(name, input, ctx) {
  const t = TOOLS[name];
  if (!t) throw new Error(`Нет инструмента ${name}`);
  return t.run(input ?? {}, ctx);
}
