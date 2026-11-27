/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
// Лог событий сервера в канал «логи»: входы/выходы, удалённые и изменённые сообщения, баны.
import { ChannelType, EmbedBuilder, Events } from 'discord.js';
import { config } from './config.js';

const COLORS = { join: 0x3ba55d, leave: 0x99aab5, delete: 0xed4245, edit: 0xfaa61a, ban: 0x992d22, unban: 0x5865f2, voiceIn: 0x2ecc71, voiceOut: 0x95a5a6, voiceMove: 0x3498db, verify: 0x5865f2, announce: 0xe8b341 };
const clip = (text, max = 1000) => (text.length > max ? `${text.slice(0, max)}…` : text);

function logChannel(guild) {
  if (config.logChannelId) return guild.channels.cache.get(config.logChannelId) ?? null;
  return guild.channels.cache.find((c) => c.type === ChannelType.GuildText && c.name.includes('логи')) ?? null;
}

const now = () => `<t:${Math.floor(Date.now() / 1000)}:f>`;

/** Длительность словами: «1 ч 5 мин», «40 сек». */
export function duration(ms) {
  const sec = Math.round(ms / 1000);
  if (sec < 60) return `${sec} сек`;
  const h = Math.floor(sec / 3600);
  const m = Math.floor((sec % 3600) / 60);
  return h ? `${h} ч ${m} мин` : `${m} мин`;
}

// Когда участник зашёл в войс (по «сервер:участник») — чтобы при выходе показать, сколько он там был.
const voiceSince = new Map();

/** Запись о смене войса или null, если канал не менялся (мут, стрим и т.п.). */
export function voiceEntry(before, after, at = Date.now()) {
  if (before.channelId === after.channelId) return null;
  const member = after.member ?? before.member;
  if (!member || member.user?.bot) return null;
  const key = `${after.guild.id}:${member.id}`;
  const since = voiceSince.get(key);
  const who = `${member} **${member.user.username}**`;
  if (!before.channelId) {
    voiceSince.set(key, at);
    return { kind: 'voiceIn', text: `🎙 ${who} зашёл в войс ${after.channel}` };
  }
  if (!after.channelId) {
    voiceSince.delete(key);
    return { kind: 'voiceOut', text: `🔇 ${who} вышел из войса ${before.channel}${since !== undefined ? ` · был в войсе ${duration(at - since)}` : ''}` };
  }
  return { kind: 'voiceMove', text: `🔀 ${who} перешёл: ${before.channel} → ${after.channel}` };
}

async function send(guild, kind, description, fields = []) {
  const channel = guild && logChannel(guild);
  if (!channel) return;
  const embed = new EmbedBuilder().setColor(COLORS[kind]).setDescription(description).setTimestamp();
  if (fields.length) embed.addFields(fields);
  await channel.send({ embeds: [embed], allowedMentions: { parse: [] } }).catch(() => {});
}

/** Публичная запись в канал логов (для других модулей, напр. верификации). */
export function logEvent(guild, description, { kind = 'verify', fields = [] } = {}) {
  return send(guild, kind, description, fields);
}

export function registerLogs(client) {
  client.on(Events.GuildMemberAdd, (m) => {
    const created = Math.floor(m.user.createdTimestamp / 1000);
    send(m.guild, 'join', `📥 ${m} **${m.user.username}** зашёл на сервер\nКогда: ${now()}\nАккаунт создан <t:${created}:R>`);
  });

  client.on(Events.GuildMemberRemove, (m) => {
    const roles = m.roles?.cache.filter((r) => r.id !== m.guild.id).map((r) => r.name).join(', ');
    send(m.guild, 'leave', `📤 ${m} **${m.user.username}** покинул сервер\nКогда: ${now()}${m.joinedTimestamp ? `\nБыл на сервере с <t:${Math.floor(m.joinedTimestamp / 1000)}:D>` : ''}${roles ? `\nРоли: ${roles}` : ''}`);
    // О входе Discord пишет сам в системный канал, о выходе — нет; дополняем.
    m.guild.systemChannel
      ?.send({ content: `📤 **${m.displayName}** покинул(а) сервер.`, allowedMentions: { parse: [] } })
      .catch(() => {});
  });

  client.on(Events.VoiceStateUpdate, (before, after) => {
    const entry = voiceEntry(before, after);
    if (entry) send(after.guild, entry.kind, `${entry.text}\nКогда: ${now()}`);
  });

  client.on(Events.MessageDelete, (msg) => {
    if (!msg.guild || msg.author?.bot) return;
    if (msg.partial) {
      send(msg.guild, 'delete', `🗑 Удалено сообщение в ${msg.channel} (старое, текста нет в памяти бота)`);
      return;
    }
    const attachments = msg.attachments.map((a) => a.name).join(', ');
    send(msg.guild, 'delete', `🗑 Удалено сообщение ${msg.author} в ${msg.channel}`, [
      ...(msg.content ? [{ name: 'Текст', value: clip(msg.content) }] : []),
      ...(attachments ? [{ name: 'Вложения', value: clip(attachments) }] : []),
    ]);
  });

  client.on(Events.MessageUpdate, (before, after) => {
    if (!after.guild || after.author?.bot || before.partial || before.content === after.content) return;
    send(after.guild, 'edit', `✏️ ${after.author} изменил [сообщение](${after.url}) в ${after.channel}`, [
      { name: 'Было', value: clip(before.content || '—') },
      { name: 'Стало', value: clip(after.content || '—') },
    ]);
  });

  client.on(Events.GuildBanAdd, (ban) => {
    send(ban.guild, 'ban', `🔨 ${ban.user} **${ban.user.username}** забанен${ban.reason ? `\nПричина: ${ban.reason}` : ''}`);
  });

  client.on(Events.GuildBanRemove, (ban) => {
    send(ban.guild, 'unban', `🕊 ${ban.user} **${ban.user.username}** разбанен`);
  });
}
