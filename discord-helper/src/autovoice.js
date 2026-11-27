/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
// Саморасширяющиеся войсы в ЛОББИ: в каждой группе (FULL/TRIPLE/DUO) всегда ровно один пустой канал.
// Все заняты — бот создаёт следующий (копия соседнего: права, лимит, битрейт). Пустых больше одного — лишние удаляет.
// Игрокам ничего нового: просто заходят в канал, как раньше.
import { ChannelType, Events } from 'discord.js';

export const LOBBY_CATEGORY = '1557463789270597802';
export const GROUPS = [
  { prefix: '🔊┃5 FULL', limit: 5 },
  { prefix: '🔊┃3 TRIPLE', limit: 3 },
  { prefix: '🔊┃2 DUO', limit: 2 },
];
const DEBOUNCE_MS = 8_000; // пережидаем «перескоки» между каналами

/** Номер канала группы по имени («🔊┃2 DUO #3» → 3) или null, если канал не из группы. */
export function channelNumber(name, prefix) {
  if (!name.startsWith(`${prefix} #`)) return null;
  const n = Number(name.slice(prefix.length + 2));
  return Number.isInteger(n) && n > 0 ? n : null;
}

/**
 * План для одной группы: { create: номер | null, remove: [id…] }.
 * channels — [{ id, number, empty }]. Оставляем ровно один пустой — с наименьшим номером.
 */
export function planGroup(channels) {
  const empty = channels.filter((c) => c.empty).sort((a, b) => a.number - b.number);
  if (empty.length === 0) {
    const used = new Set(channels.map((c) => c.number));
    let n = 1;
    while (used.has(n)) n += 1;
    return { create: n, remove: [] };
  }
  return { create: null, remove: empty.slice(1).map((c) => c.id) };
}

async function syncLobby(guild) {
  const category = guild.channels.cache.get(LOBBY_CATEGORY);
  if (!category) return;
  const voices = [...guild.channels.cache.values()].filter((c) => c.parentId === LOBBY_CATEGORY && c.type === ChannelType.GuildVoice);
  let changed = false;
  for (const group of GROUPS) {
    const mine = voices
      .map((c) => ({ ch: c, id: c.id, number: channelNumber(c.name, group.prefix), empty: c.members.size === 0 }))
      .filter((c) => c.number != null);
    const plan = planGroup(mine);
    for (const id of plan.remove) {
      await guild.channels.cache.get(id)?.delete('Авто-войсы: лишний пустой канал').catch((e) => console.error('[autovoice] delete:', e.message));
      changed = true;
    }
    if (plan.create != null) {
      const name = `${group.prefix} #${plan.create}`;
      const source = mine[0]?.ch;
      const created = source
        ? await source.clone({ name, userLimit: group.limit, reason: 'Авто-войсы: все каналы заняты' })
        : await guild.channels.create({ name, type: ChannelType.GuildVoice, parent: category, userLimit: group.limit,
          permissionOverwrites: [...category.permissionOverwrites.cache.values()], reason: 'Авто-войсы: все каналы заняты' });
      if (created) changed = true;
    }
  }
  if (changed) await orderLobby(guild);
}

/** Порядок: FULL, TRIPLE, DUO; внутри группы — по номеру. */
async function orderLobby(guild) {
  const voices = [...guild.channels.cache.values()].filter((c) => c.parentId === LOBBY_CATEGORY && c.type === ChannelType.GuildVoice);
  const rank = (c) => {
    for (const [gi, g] of GROUPS.entries()) {
      const n = channelNumber(c.name, g.prefix);
      if (n != null) return gi * 1000 + n;
    }
    return 10_000 + c.rawPosition; // чужие каналы — в конец, в прежнем порядке
  };
  const sorted = voices.sort((a, b) => rank(a) - rank(b));
  const base = Math.min(...sorted.map((c) => c.rawPosition));
  const moves = sorted.map((c, i) => ({ channel: c.id, position: base + i })).filter((m, i) => sorted[i].rawPosition !== m.position);
  if (moves.length) await guild.channels.setPositions(moves).catch((e) => console.error('[autovoice] order:', e.message));
}

export function registerAutoVoice(client) {
  let timer = null;
  let running = false;
  let again = false;
  const schedule = (guild) => {
    clearTimeout(timer);
    timer = setTimeout(async () => {
      if (running) { again = true; return; }
      running = true;
      try { await syncLobby(guild); } catch (e) { console.error('[autovoice]', e.message); }
      running = false;
      if (again) { again = false; schedule(guild); }
    }, DEBOUNCE_MS);
  };
  client.on(Events.VoiceStateUpdate, (before, after) => {
    const lobby = (s) => s.channel?.parentId === LOBBY_CATEGORY;
    if (lobby(before) || lobby(after)) schedule(after.guild ?? before.guild);
  });
  client.once(Events.ClientReady, () => {
    for (const guild of client.guilds.cache.values()) schedule(guild);
  });
}
