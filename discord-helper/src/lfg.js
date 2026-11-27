/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
// «Улучшенные слоты» — экспериментальный канал рядом с обычными слотами. Люди пишут как привыкли
// («@ROAM slot»), а бот дополняет: карточка с рангом, линиями и войсом ищущего, кнопка «✅ Нашёл»,
// защита от повторных пингов и автоуборка старых поисков. Обычный канал слотов бот не трогает.
import {
  ActionRowBuilder, ButtonBuilder, ButtonStyle, EmbedBuilder, Events, MessageFlags, PermissionFlagsBits,
} from 'discord.js';
import { loadProfiles } from './verify.js';
import { rankName } from './mlaccount.js';

export const LFG_CHANNEL = 'улучшенные-слоты';
const LANE_ROLES = ['JUNGLE', 'ROAM', 'MID', 'EXP', 'GOLD'];
const LANE_NAMES = { jungle: 'Лес', roam: 'Роум', mid: 'Мид', exp: 'Экспа', gold: 'Голд' };
export const PING_COOLDOWN_MS = 10 * 60_000;
export const EXPIRE_MS = 40 * 60_000;
const DONE_KEEP_MS = 5 * 60_000;
const NOTICE_MS = 8_000;
const NO_PINGS = { parse: [] };
const ephemeral = (content) => ({ content, flags: MessageFlags.Ephemeral, allowedMentions: NO_PINGS });

// Признаки поиска на русском/английском/казахском. \b не работает с кириллицей — граница слова через «не буква».
// Корни линий и «керек/нужен» — по началу слова (роумермын, мидер, лесник, нужна…), короткие — целым словом.
const PREFIXES = ['слот', 'slot', 'ищу', 'ищем', 'нужен', 'нужна', 'нужны', 'нужно', 'керек', 'іздеймін', 'издеймин', 'izdeimin',
  'роум', 'роам', 'roam', 'мид', 'лесник', 'лесн', 'джангл', 'jungl', 'голд', 'gold', 'эксп', 'танк', 'сапп', 'фулл', 'фул', 'пати',
  'дуо', 'трио', 'ранкед', 'ranked', 'lfg', 'lfm'];
const WHOLE = ['го', 'mid', 'exp', 'full', 'duo', 'trio', 'лес', 'кто со мной'];
export const SEARCH_WORDS = new RegExp(
  `(^|[^\\p{L}])((${PREFIXES.join('|')})\\p{L}*|(${WHOLE.join('|')})(?=$|[^\\p{L}]))|(^|\\s)\\+\\d\\b`, 'iu',
);

const isLfgChannel = (ch) => Boolean(ch?.name?.includes(LFG_CHANNEL));
const lastPing = new Map(); // `${userId}:${roleId}` → время
const cards = new Map(); // id карточки → { userId, sourceId }

/** Сколько ждать до следующего пинга этой роли (0 — можно). Отмечает пинг, если можно. */
export function pingWait(userId, roleIds, now = Date.now()) {
  let wait = 0;
  for (const r of roleIds) wait = Math.max(wait, PING_COOLDOWN_MS - (now - (lastPing.get(`${userId}:${r}`) ?? 0)));
  if (wait > 0) return wait;
  for (const r of roleIds) lastPing.set(`${userId}:${r}`, now);
  return 0;
}

/** Карточка поиска: что ищет, ранг и линии из верификации, войс. */
export function lfgCard({ member, roles, text, profile, voice, guildId }) {
  const lanes = (profile?.lanes ?? []).map((l) => LANE_NAMES[l]).filter(Boolean);
  const lines = [
    `🔎 Ищет: ${roles.length ? roles.map((r) => `**${r.name}**`).join(', ') : '**тиммейтов**'}`,
    profile?.rank ? `🏆 Ранг: **${rankName(profile.rank) ?? '—'}**` : '🏆 Ранг: не верифицирован',
    lanes.length ? `🎯 Линии: ${lanes.join(', ')}` : null,
    voice ? `🎙️ Сидит в **${voice.name}** (${voice.members.size}${voice.userLimit ? `/${voice.userLimit}` : ''})` : '🎙️ Пока не в войсе',
  ].filter(Boolean); // сам текст поиска не дублируем — он виден над карточкой (это ответ на сообщение)
  const embed = new EmbedBuilder()
    .setColor(0xa6ec3a)
    .setAuthor({ name: member.displayName, iconURL: member.displayAvatarURL() })
    .setDescription(lines.join('\n'))
    .setFooter({ text: `Поиск закроется сам через ${EXPIRE_MS / 60_000} мин` })
    .setTimestamp();
  const row = new ActionRowBuilder().addComponents(
    new ButtonBuilder().setCustomId(`lfg:done:${member.id}`).setLabel('Нашёл').setEmoji('✅').setStyle(ButtonStyle.Success),
  );
  if (voice) row.addComponents(new ButtonBuilder().setStyle(ButtonStyle.Link).setLabel('Зайти в войс').setEmoji('🎙️').setURL(`https://discord.com/channels/${guildId}/${voice.id}`));
  return { embeds: [embed], components: [row], allowedMentions: NO_PINGS };
}

const later = (ms, fn) => setTimeout(() => fn().catch(() => {}), ms).unref?.();

async function onMessage(msg) {
  if (!msg.guild || msg.author.bot || !isLfgChannel(msg.channel)) return;
  const roles = [...msg.mentions.roles.values()].filter((r) => LANE_ROLES.includes(r.name));
  // карточка — только на поиск (пинг роли линии или слова поиска), болтовню не трогаем
  if (!roles.length && !SEARCH_WORDS.test(msg.content)) return;
  if (roles.length) {
    const wait = pingWait(msg.author.id, roles.map((r) => r.id));
    if (wait > 0) {
      await msg.delete().catch(() => {});
      const note = await msg.channel.send({ content: `⏳ ${msg.author}, эту роль ты уже звал — повторный пинг через ${Math.ceil(wait / 60_000)} мин. Твой прошлый поиск ещё висит выше 👆`, allowedMentions: { users: [msg.author.id] } });
      later(NOTICE_MS, () => note.delete());
      return;
    }
  }
  const member = msg.member ?? await msg.guild.members.fetch(msg.author.id).catch(() => null);
  if (!member) return;
  const card = await msg.reply(lfgCard({
    member, roles, text: msg.content, profile: loadProfiles()[member.id], voice: member.voice?.channel ?? null, guildId: msg.guild.id,
  }));
  cards.set(card.id, { userId: member.id, sourceId: msg.id });
  later(EXPIRE_MS, async () => {
    if (!cards.has(card.id)) return;
    cards.delete(card.id);
    await card.delete().catch(() => {});
    await msg.delete().catch(() => {});
  });
}

async function onDone(i, authorId) {
  const mod = i.memberPermissions?.has(PermissionFlagsBits.ManageMessages);
  if (i.user.id !== authorId && !mod) return i.reply(ephemeral('Закрыть поиск может только тот, кто ищет.'));
  const info = cards.get(i.message.id);
  cards.delete(i.message.id);
  const old = i.message.embeds[0];
  const embed = EmbedBuilder.from(old).setColor(0x2ecc71)
    .setDescription(`## ✅ Пати собрана\n${old.description ?? ''}`)
    .setFooter({ text: 'Поиск закрыт · карточка исчезнет через 5 минут' });
  await i.update({ embeds: [embed], components: [] });
  later(DONE_KEEP_MS, async () => {
    await i.message.delete().catch(() => {});
    if (info?.sourceId) await i.channel.messages.delete(info.sourceId).catch(() => {});
  });
}

/** После перезапуска: убрать протухшие поиски (кроме закреплённых) и дать карточку свежим, оставшимся без неё. */
async function sweep(channel, now = Date.now()) {
  const msgs = await channel.messages.fetch({ limit: 100 }).catch(() => null);
  if (!msgs) return;
  const answered = new Set([...msgs.values()].filter((m) => m.author.bot && m.reference?.messageId).map((m) => m.reference.messageId));
  for (const m of [...msgs.values()].reverse()) {
    if (m.pinned || m.system) continue;
    if (now - m.createdTimestamp > EXPIRE_MS) await m.delete().catch(() => {});
    else if (!m.author.bot && !answered.has(m.id)) await onMessage(m).catch((e) => console.error('[lfg] догонка:', e.message));
  }
}

export function registerLfg(client) {
  client.on(Events.MessageCreate, (m) => onMessage(m).catch((e) => console.error('[lfg]', e.message)));
  client.on(Events.InteractionCreate, (i) => {
    if (!i.isButton?.() || !i.customId.startsWith('lfg:done:')) return;
    onDone(i, i.customId.split(':')[2]).catch((e) => console.error('[lfg] кнопка:', e.message));
  });
  client.once(Events.ClientReady, () => {
    for (const g of client.guilds.cache.values()) {
      const ch = g.channels.cache.find(isLfgChannel);
      if (ch) sweep(ch).catch(() => {});
    }
  });
}

export const _test = { lastPing, cards, isLfgChannel };
