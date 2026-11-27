/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
// Тир-лист игроков из сайта phoenix-tierlist.netlify.app → одно сообщение в канале «тир-лист».
// Бот раз в 30 минут проверяет последний релиз и, если он новый, перерисовывает сообщение со стрелками ▲▼.
import fs from 'node:fs';
import path from 'node:path';
import { ChannelType, EmbedBuilder, Events } from 'discord.js';
import { ROOT } from './config.js';
import { publicationEnabled } from './publication-channels.js';

const SITE = 'https://phoenix-tierlist.netlify.app';
const API = `${SITE}/api/releases`;
const FILE = path.join(ROOT, 'data', 'tierlist.json');
const INTERVAL = 30 * 60_000;

const TIER_ICON = { s: '🟥', a: '🟧', b: '🟨', c: '🟩', d: '🟦' };
const ROLE = { gold: 'Голд', exp: 'Экспа', mid: 'Мид', jungle: 'Лес', roam: 'Роум', coach: 'Тренер' };

function loadState() {
  try {
    return JSON.parse(fs.readFileSync(FILE, 'utf8'));
  } catch {
    return { messageId: null, releaseId: null };
  }
}

function saveState(state) {
  fs.mkdirSync(path.dirname(FILE), { recursive: true });
  fs.writeFileSync(`${FILE}.tmp`, JSON.stringify(state, null, 1));
  fs.renameSync(`${FILE}.tmp`, FILE);
}

async function fetchReleases() {
  const res = await fetch(API, { signal: AbortSignal.timeout(15_000) });
  if (!res.ok) throw new Error(`Тир-лист API ${res.status}`);
  // сайт отдаёт { releases: [...] } (раньше — голый массив)
  const json = await res.json();
  const list = Array.isArray(json) ? json : json?.releases;
  if (!Array.isArray(list)) throw new Error('Тир-лист API: неожиданный формат ответа');
  return [...list].sort((a, b) => a.id.localeCompare(b.id));
}

// Индекс тира игрока в релизе (0 — высший), либо null.
function tierIndex(board, playerId) {
  const order = board.tiers.map((t) => t.id);
  for (const [tier, ids] of Object.entries(board.placement)) {
    if (ids.includes(playerId)) return order.indexOf(tier) >= 0 ? order.indexOf(tier) : null;
  }
  return null;
}

export function buildTierlistEmbed(release, previous) {
  const { board } = release;
  const embed = new EmbedBuilder()
    .setColor(0xff5a1f)
    .setTitle(`🏅 ${board.title || 'Тир-лист игроков'}`)
    .setURL(SITE)
    .setFooter({ text: `Релиз от ${release.id} · ▲▼ — по сравнению с прошлым релизом · полная версия на сайте` });

  for (const [i, tier] of board.tiers.entries()) {
    const ids = board.placement[tier.id] ?? [];
    const lines = ids.map((id) => {
      const p = board.players[id];
      if (!p) return null;
      const roles = (p.roles ?? []).map((r) => ROLE[r] ?? r).join('/');
      let mark = '';
      if (previous) {
        const before = tierIndex(previous.board, id);
        if (before === null) mark = ' 🆕';
        else if (before > i) mark = ' ▲';
        else if (before < i) mark = ' ▼';
      }
      return `**${p.nick}**${roles ? ` · ${roles}` : ''}${p.team ? ` · ${p.team}` : ''}${mark}`;
    }).filter(Boolean);
    embed.addFields({ name: `${TIER_ICON[tier.id] ?? '▪️'} ${tier.label}`, value: lines.join('\n').slice(0, 1024) || '—' });
  }
  return embed;
}

export async function updateTierlist(client, { force = false } = {}) {
  const releases = await fetchReleases();
  const latest = releases.at(-1);
  if (!latest) return;
  const state = loadState();
  // Уже показанный (или помеченный как устаревший) релиз не публикуем повторно.
  if (!force && state.releaseId === latest.id) return;

  const payload = { embeds: [buildTierlistEmbed(latest, releases.at(-2))], allowedMentions: { parse: [] } };
  for (const guild of client.guilds.cache.values()) {
    const channel = guild.channels.cache.find((c) => publicationEnabled(c) && c.type === ChannelType.GuildText && c.name.includes('тир-лист'));
    if (!channel) continue;
    const msg = state.messageId ? await channel.messages.fetch(state.messageId).catch(() => null) : null;
    if (msg) await msg.edit(payload);
    else state.messageId = (await channel.send(payload)).id;
  }
  state.releaseId = latest.id;
  saveState(state);
}

export function registerTierlist(client) {
  client.once(Events.ClientReady, () => {
    const run = () => updateTierlist(client).catch((err) => console.error('Тир-лист:', err.message));
    setTimeout(run, 90_000);
    setInterval(run, INTERVAL);
  });
}
