/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
// MCP-сервер: те же инструменты управления сервером, но для Claude Code.
// stdout занят протоколом MCP — логировать только в stderr.
import { Server } from '@modelcontextprotocol/sdk/server/index.js';
import { StdioServerTransport } from '@modelcontextprotocol/sdk/server/stdio.js';
import { CallToolRequestSchema, ListToolsRequestSchema } from '@modelcontextprotocol/sdk/types.js';
import { Client, Events, GatewayIntentBits } from 'discord.js';
import { config } from './config.js';
import { mayBeDestructive, READ_ONLY_TOOLS, runTool, toolDefinitions } from './tools.js';

const discord = new Client({ intents: [GatewayIntentBits.Guilds, GatewayIntentBits.GuildMembers] });
discord.on(Events.Error, (err) => console.error('[discord-helper] client error:', err.message));
let readyPromise = null;

function ensureReady() {
  if (!config.discordToken) return Promise.reject(new Error('Нет токена бота (DISCORD_TOKEN в .env или token в bottoken.env).'));
  readyPromise ??= new Promise((resolve, reject) => {
    discord.once(Events.ClientReady, resolve);
    discord.login(config.discordToken).catch((err) => {
      readyPromise = null;
      reject(err);
    });
  });
  return readyPromise;
}

function resolveGuild(guildId) {
  const id = guildId ?? config.guildId;
  if (id) {
    const guild = discord.guilds.cache.get(id);
    if (!guild) throw new Error(`Бот не состоит на сервере ${id}.`);
    return guild;
  }
  const guilds = [...discord.guilds.cache.values()];
  if (guilds.length === 1) return guilds[0];
  if (guilds.length === 0) {
    throw new Error(`Бот ещё не добавлен ни на один сервер. Ссылка: https://discord.com/oauth2/authorize?client_id=${discord.user.id}&scope=bot&permissions=8`);
  }
  throw new Error(`Бот на нескольких серверах — передай guild_id: ${guilds.map((g) => `${g.name} (${g.id})`).join(', ')}`);
}

const GUILD_ID_PROP = { type: 'string', description: 'id сервера; можно не указывать, если бот на одном сервере' };

const tools = [
  {
    name: 'list_servers',
    description: 'Серверы, на которых состоит бот.',
    inputSchema: { type: 'object', properties: {} },
    annotations: { readOnlyHint: true },
  },
  ...toolDefinitions.map((t) => ({
    name: t.name,
    description: t.description,
    inputSchema: { ...t.input_schema, properties: { guild_id: GUILD_ID_PROP, ...t.input_schema.properties } },
    annotations: READ_ONLY_TOOLS.has(t.name)
      ? { readOnlyHint: true }
      : { readOnlyHint: false, destructiveHint: mayBeDestructive(t.name) },
  })),
];

const server = new Server(
  { name: 'discord-helper', version: '1.0.0' },
  {
    capabilities: { tools: {} },
    instructions: 'Управление Discord-сервером через бота helper. Перед изменениями вызови get_server_overview, чтобы узнать id каналов и ролей. Независимые действия вызывай параллельно. @everyone = id сервера.',
  },
);

server.setRequestHandler(ListToolsRequestSchema, async () => ({ tools }));

server.setRequestHandler(CallToolRequestSchema, async (req) => {
  const { name, arguments: args = {} } = req.params;
  try {
    await ensureReady();
    let result;
    if (name === 'list_servers') {
      result = discord.guilds.cache.map((g) => ({ id: g.id, name: g.name, member_count: g.memberCount }));
    } else {
      const { guild_id, ...input } = args;
      result = await runTool(name, input, { guild: resolveGuild(guild_id) });
    }
    return { content: [{ type: 'text', text: JSON.stringify(result, null, 1) }] };
  } catch (err) {
    return { isError: true, content: [{ type: 'text', text: err.message }] };
  }
});

await server.connect(new StdioServerTransport());
ensureReady().catch((err) => console.error('[discord-helper] вход в Discord не удался:', err.message));
