/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
import {
  ActionRowBuilder,
  AuditLogEvent,
  ButtonBuilder,
  ButtonStyle,
  Client,
  Events,
  GatewayIntentBits,
  Partials,
  Team,
} from 'discord.js';
import { runAgent } from './agent.js';
import { config } from './config.js';
import { registerLogs } from './logs.js';
import { registerManager } from './manager.js';
import { registerCaptain } from './captain.js';
import { registerSuggestions } from './suggestions.js';
import { registerTelegram } from './telegram.js';
import { registerTickets } from './tickets.js';
import { registerFreeAgents } from './freeagents.js';
import { registerVerify, verifyCommands } from './verify.js';
import { announceCommands, registerAnnounce } from './announce.js';
import { homeScoped } from './home.js';
import { registerAutoVoice } from './autovoice.js';
import { registerActivityJobs, statsCommands } from './activityjobs.js';
import { registerLfg } from './lfg.js';
import { registerRankRemind } from './rankremind.js';
import { registerJudgePanel } from './judgepanel.js';
import { inviteCommands, registerInvites } from './invites.js';
import { registerRosterBoard } from './rosterboard.js';
import { registerSiteSync } from './sitesync.js';
import { registerErrorReport } from './errorreport.js';
import { registerGuests } from './guests.js';
import { levelCommands, registerLevels } from './levels.js';
import { metaCommands, registerMeta } from './meta.js';
import { mlCommands, registerMlStats } from './mlstats.js';
import { profileCommands, registerProfileCard } from './profilecard.js';
import { registerBanner } from './banner.js';
import { helpCommands, registerHelp } from './help.js';
import { shouldHandle, trackAgentMessage } from './trigger.js';
import { heroesCommands, registerHeroesCard } from './heroescard.js';
import { registerPatches } from './patches.js';
import { registerRolePicker } from './rolepicker.js';
import { registerRoster } from './roster.js';
import { registerStaffRoles } from './staff-roles.js';
import { registerTierlist } from './tierlist.js';

const NO_PINGS = { parse: [] };
const MSG_LIMIT = 1900;
const CONFIRM_TIMEOUT_MS = 120_000;

if (!config.discordToken) {
  console.error('Нет токена бота: положи DISCORD_TOKEN в .env (или token = "..." в bottoken.env).');
  process.exit(1);
}

const client = new Client({
  intents: [
    GatewayIntentBits.Guilds,
    GatewayIntentBits.GuildMessages,
    GatewayIntentBits.GuildMembers,
    GatewayIntentBits.MessageContent,
    GatewayIntentBits.DirectMessages,
    GatewayIntentBits.GuildModeration,
    GatewayIntentBits.GuildVoiceStates,
    GatewayIntentBits.GuildInvites,
  ],
  partials: [Partials.Channel, Partials.Message],
  allowedMentions: NO_PINGS,
});
// Каждый модуль вешает свои обработчики на клиент — стандартного лимита в 10 уже не хватает.
client.setMaxListeners(30);

const owners = new Set(config.ownerIds);
const sessions = new Map(); // channelId -> { messages }
const busy = new Set();

function splitText(text) {
  const parts = [];
  let rest = text;
  while (rest.length > MSG_LIMIT) {
    let cut = rest.lastIndexOf('\n', MSG_LIMIT);
    if (cut < MSG_LIMIT / 2) cut = MSG_LIMIT;
    parts.push(rest.slice(0, cut));
    rest = rest.slice(cut).replace(/^\n/, '');
  }
  parts.push(rest);
  return parts;
}

function inviteUrl() {
  return `https://discord.com/oauth2/authorize?client_id=${client.user.id}&scope=bot&permissions=8`;
}

function resolveGuild(message) {
  if (message.guild) return { guild: message.guild };
  const homeId = config.guildId ?? config.homeGuildId;
  if (homeId) {
    const guild = client.guilds.cache.get(homeId);
    return guild ? { guild } : { error: `Я не состою на сервере ${homeId}.` };
  }
  const guilds = [...client.guilds.cache.values()];
  if (guilds.length === 1) return { guild: guilds[0] };
  if (guilds.length === 0) return { error: `Я ещё не добавлен ни на один сервер. Пригласи меня: ${inviteUrl()}` };
  return { error: `Я на нескольких серверах (${guilds.map((g) => g.name).join(', ')}). Упомяни меня на нужном сервере или задай GUILD_ID в .env.` };
}

// Одно сообщение-статус, которое обновляется по ходу работы (не чаще раза в 1.2 с).
function createStatus(message) {
  const lines = [];
  let statusMsg = null;
  let timer = null;
  const ready = message.reply({ content: '⏳ Думаю…', allowedMentions: NO_PINGS }).then((m) => { statusMsg = m; trackAgentMessage(m.id); }, () => {});
  const render = () => ['⏳ Работаю…', ...lines.slice(-12)].join('\n').slice(0, MSG_LIMIT);

  return {
    push(line) {
      lines.push(line);
      if (timer) return;
      timer = setTimeout(async () => {
        timer = null;
        await ready;
        await statusMsg?.edit(render()).catch(() => {});
      }, 1200);
    },
    async finish(text) {
      clearTimeout(timer);
      timer = null;
      await ready;
      const [first, ...rest] = splitText(text);
      if (statusMsg) await statusMsg.edit(first);
      else trackAgentMessage((await message.channel.send({ content: first, allowedMentions: NO_PINGS }))?.id);
      for (const part of rest) trackAgentMessage((await message.channel.send({ content: part, allowedMentions: NO_PINGS }))?.id);
    },
  };
}

async function askConfirm(message, items) {
  const row = new ActionRowBuilder().addComponents(
    new ButtonBuilder().setCustomId('confirm').setLabel('Подтвердить').setStyle(ButtonStyle.Danger),
    new ButtonBuilder().setCustomId('cancel').setLabel('Отмена').setStyle(ButtonStyle.Secondary),
  );
  const text = `⚠️ Подтверди действия:\n${items.map((t) => `• ${t}`).join('\n')}`.slice(0, MSG_LIMIT);
  const prompt = await message.channel.send({ content: text, components: [row], allowedMentions: NO_PINGS });
  try {
    const click = await prompt.awaitMessageComponent({ filter: (i) => owners.has(i.user.id), time: CONFIRM_TIMEOUT_MS });
    const ok = click.customId === 'confirm';
    await click.update({ content: `${text}\n\n${ok ? '✅ Подтверждено' : '🚫 Отменено'}`, components: [] });
    return ok;
  } catch {
    await prompt.edit({ content: `${text}\n\n⌛ Время вышло, отменено`, components: [] }).catch(() => {});
    return false;
  }
}

// Все ошибки — в канал «ошибки-бота» штаба и владельцу в ЛС (новые типы).
registerErrorReport(client, () => [...owners]);

// Без обработчика ошибка клиента (например, rate limit шлюза) роняет процесс.
client.on(Events.Error, (err) => console.error('Discord client error:', err.message));

// Функции CQC — только на домашнем сервере; на остальных серверах бот даёт лишь /объявление.
const home = homeScoped(client, config.homeGuildId);
registerLogs(home);
registerSuggestions(home);
registerTickets(home);
registerRoster(home);
registerStaffRoles(home);
registerManager(home);
registerCaptain(home);
registerRolePicker(home);
registerPatches(home);
registerMlStats(home);
registerTierlist(home);
registerLevels(home);
registerTelegram(home);
registerMeta(home);
registerGuests(home);
registerFreeAgents(home);
registerVerify(home);
registerProfileCard(home);
registerBanner(home);
registerHelp(home);
registerHeroesCard(home);
registerAutoVoice(home);
registerActivityJobs(home);
registerLfg(home);
registerRankRemind(home);
registerJudgePanel(home);
registerInvites(home);
registerRosterBoard(home);
registerSiteSync(home);
registerAnnounce(client);

const isHome = (guild) => !config.homeGuildId || guild.id === config.homeGuildId;
const HOME_COMMANDS = [...mlCommands, ...levelCommands, ...metaCommands, ...profileCommands, ...helpCommands, ...heroesCommands, ...verifyCommands, ...announceCommands, ...statsCommands, ...inviteCommands];
async function registerCommands(guild) {
  const list = isHome(guild) ? HOME_COMMANDS : announceCommands;
  await guild.commands.set(list.map((c) => (typeof c.toJSON === 'function' ? c.toJSON() : c)))
    .catch((err) => console.error(`Команды на ${guild.name}:`, err.message));
}
/** Кто добавил бота: из журнала аудита, если у бота есть на это право (иначе null). */
async function whoAdded(guild) {
  const logs = await guild.fetchAuditLogs({ type: AuditLogEvent.BotAdd, limit: 5 }).catch(() => null);
  return logs?.entries.find((e) => e.target?.id === client.user.id)?.executor ?? null;
}

/** Сообщить владельцу бота в ЛС (добавили/убрали с сервера). */
async function notifyOwners(text) {
  for (const id of owners) {
    const user = await client.users.fetch(id).catch(() => null);
    await user?.send({ content: text, allowedMentions: NO_PINGS }).catch((err) => console.error('ЛС владельцу:', err.message));
  }
}

// Новый сервер — команды сразу, без перезапуска, и уведомление владельцу.
client.on(Events.GuildCreate, async (guild) => {
  console.log(`➕ Добавлен на сервер ${guild.name} (${guild.id})`);
  await registerCommands(guild);
  const [owner, adder] = await Promise.all([guild.fetchOwner().catch(() => null), whoAdded(guild)]);
  await notifyOwners([
    `➕ **Робофеникса добавили на сервер «${guild.name}»**`,
    `• Участников: ${guild.memberCount} · id \`${guild.id}\``,
    `• Владелец сервера: ${owner ? `${owner.user.username} (\`${owner.id}\`)` : 'неизвестно'}`,
    `• Добавил: ${adder ? `${adder.username} (\`${adder.id}\`)` : 'не видно (нет доступа к журналу аудита)'}`,
    '-# Там доступна только команда /объявление.',
  ].join('\n'));
});

client.on(Events.GuildDelete, async (guild) => {
  if (!guild.available) return; // сбой Discord, а не удаление
  console.log(`➖ Удалён с сервера ${guild.name} (${guild.id})`);
  await notifyOwners(`➖ **Робофеникса убрали с сервера «${guild.name ?? guild.id}»** (\`${guild.id}\`)`);
});

client.once(Events.ClientReady, async () => {
  if (owners.size === 0) {
    const app = await client.application.fetch();
    if (app.owner instanceof Team) app.owner.members.forEach((m) => owners.add(m.id));
    else if (app.owner) owners.add(app.owner.id);
  }
  // Slash-команды ML Stats регистрируем на каждом сервере (обновляются мгновенно, в отличие от глобальных).
  for (const guild of client.guilds.cache.values()) await registerCommands(guild);
  console.log(`✅ Бот ${client.user.tag} запущен. Модель: ${config.model}`);
  console.log(`   Владелец: ${[...owners].join(', ') || 'не определён — задай OWNER_ID'}`);
  console.log(`   Серверы: ${client.guilds.cache.map((g) => g.name).join(', ') || 'нет'}`);
  console.log(`   Пригласить на сервер: ${inviteUrl()}`);
});

// ИИ-агент — только на домашнем сервере (и в ЛС); на других серверах бот без ИИ совсем.
home.on(Events.MessageCreate, async (message) => {
  if (message.author.bot) return;
  const isDM = !message.guild;
  if (!shouldHandle({ isDM, content: message.content, botId: client.user.id, replyToId: message.reference?.messageId })) return;

  if (!owners.has(message.author.id)) {
    if (isDM) {
      // ЛС боту от участника — пересылаем владельцу (и в журнал), чтобы на разговор можно было ответить.
      const text = (message.content || '(без текста)').slice(0, 1500);
      const files = message.attachments.map((a) => a.url).join(' ');
      console.log(`[DM] ${message.author.username} ${message.author.id}: ${text.replace(/\n/g, ' ⏎ ')}${files ? ` ${files}` : ''}`);
      await notifyOwners(`📩 **ЛС боту от ${message.author.username}** (\`${message.author.id}\`):\n${text}${files ? `\n${files}` : ''}`);
      await message.react('👀').catch(() => {});
    }
    return;
  }

  const text = message.content.replace(new RegExp(`<@!?${client.user.id}>`, 'g'), '').trim();
  const key = message.channelId;

  if (!text) {
    await message.reply('Напиши, что сделать с сервером. Например: «создай категорию Игры с голосовыми каналами CS2 и Dota».');
    return;
  }
  if (/^(!reset|сброс|забудь)$/i.test(text)) {
    sessions.delete(key);
    await message.reply('🧹 Контекст очищен.');
    return;
  }
  if (busy.has(key)) {
    await message.reply('⏳ Ещё выполняю прошлую задачу, подожди.');
    return;
  }

  const { guild, error } = resolveGuild(message);
  if (error) {
    await message.reply(error);
    return;
  }

  busy.add(key);
  const status = createStatus(message);
  try {
    if (!sessions.has(key)) sessions.set(key, { messages: [] });
    const { reply, actions } = await runAgent(sessions.get(key), text, {
      guild,
      channel: message.channel,
      onProgress: (line) => status.push(line),
      confirm: (items) => askConfirm(message, items),
    });
    await status.finish(actions ? `${reply}\n-# Действий: ${actions}` : reply);
  } catch (err) {
    console.error(err);
    await status.finish(`❌ ${err.message}`).catch(() => {});
  } finally {
    busy.delete(key);
  }
});

client.login(config.discordToken).catch((err) => {
  if (/disallowed intents/i.test(err.message)) {
    console.error('❌ Discord отклонил интенты. Открой https://discord.com/developers/applications → твоё приложение → Bot →');
    console.error('   включи «SERVER MEMBERS INTENT» и «MESSAGE CONTENT INTENT», сохрани и перезапусти бота.');
  } else {
    console.error('❌ Не удалось войти в Discord:', err.message);
  }
  process.exit(1);
});
