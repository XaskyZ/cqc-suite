/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
// /my-heroes (/мои-герои): статистика игрока по героям в ранкеде — картинкой в стиле карточки профиля.
// Полная разбивка — из сохранённого сырого ответа Moonton (data/career-raw). Если его нет (профиль до
// 2026-11-19) — топ героев из сводки и подсказка «Обновить ранг».
import { createCanvas, loadImage } from '@napi-rs/canvas';
import { AttachmentBuilder, Events, MessageFlags, SlashCommandBuilder } from 'discord.js';
import { heroBreakdown } from './mlaccount.js';
import { loadHeroes } from './mlstats.js';
import { loadCareerRaw, loadProfiles } from './verify.js';
import { cleanName, FB, FR } from './cardfonts.js';

const MAX_ROWS = 10;
const MIN_FOR_RATE = 5; // сортировка по винрейту/KDA — только герои с ≥5 матчами, иначе шум
const INK = '#E6EDF3', MUTED = '#9AA7B5', FAINT = '#6B7684', GOLD = '#E8B341', GREEN = '#57D98A', RED = '#FF6B6B', BLUR = '#8A93F7', LINE = '#303a49';

const SORTS = {
  matches: { label: 'по матчам', fn: (a, b) => b.matches - a.matches },
  winrate: { label: 'по винрейту', fn: (a, b) => b.winrate - a.winrate || b.matches - a.matches, min: MIN_FOR_RATE },
  kda: { label: 'по KDA', fn: (a, b) => (b.kda ?? 0) - (a.kda ?? 0) || b.matches - a.matches, min: MIN_FOR_RATE },
};

/** Герои игрока: полная разбивка из сырого ответа, иначе топ из сводки (без KDA/урона). */
export function playerHeroes(discordId, { period = 'season' } = {}) {
  const raw = loadCareerRaw(discordId);
  const full = raw ? heroBreakdown(raw.data, { period }) : null;
  if (full) return { full: true, seasonId: full.seasonId, heroes: full.heroes, at: raw.at };
  const p = loadProfiles()[discordId];
  const car = p?.statsMode === 'ranked' ? p.career : null;
  const list = period === 'all' ? car?.topHeroes : car?.season?.topHeroes;
  return {
    full: false,
    seasonId: period === 'all' ? null : car?.season?.id ?? null,
    heroes: (list ?? []).map((h) => ({ id: h.id, name: h.name, matches: h.matches, winrate: h.winrate ?? 0, kda: null, mvp: null, damage: null })),
    at: p?.at ?? null,
  };
}

export function sortHeroes(heroes, sort = 'matches') {
  const s = SORTS[sort] ?? SORTS.matches;
  const pool = s.min ? heroes.filter((h) => h.matches >= s.min) : heroes;
  return [...(pool.length ? pool : heroes)].sort(s.fn);
}

const iconCache = new Map();
async function heroIcon(url) {
  if (!url) return null;
  if (!iconCache.has(url)) {
    iconCache.set(url, fetch(url, { signal: AbortSignal.timeout(6000) })
      .then((r) => (r.ok ? r.arrayBuffer() : null)).then((b) => (b ? loadImage(Buffer.from(b)) : null)).catch(() => null));
  }
  return iconCache.get(url);
}

export async function renderHeroesCard({ name, period, sort, data }) {
  const meta = await loadHeroes().then((h) => h.byId).catch(() => new Map());
  const rows = sortHeroes(data.heroes, sort).slice(0, MAX_ROWS);
  const W = 1080, HEAD = 150, ROW = 64, H = HEAD + 46 + Math.max(rows.length, 1) * ROW + 70;
  const cv = createCanvas(W, H);
  const c = cv.getContext('2d');
  const rr = (x, y, w, h, r) => { c.beginPath(); c.roundRect(x, y, w, h, r); };
  const T = (t, x, y, size, color, font = FB, align = 'left') => { c.font = `${size}px ${font}`; c.fillStyle = color; c.textAlign = align; c.fillText(t, x, y); };

  const g = c.createLinearGradient(0, 0, W, H); g.addColorStop(0, '#1C2637'); g.addColorStop(0.6, '#0E1116'); g.addColorStop(1, '#0B0E12');
  rr(0, 0, W, H, 28); c.fillStyle = g; c.fill();
  c.lineWidth = 2; rr(1, 1, W - 2, H - 2, 28); c.strokeStyle = LINE; c.stroke();
  rr(0, 0, W, 8, 28); c.fillStyle = GOLD; c.fill();

  const total = data.heroes.reduce((n, h) => n + h.matches, 0);
  T(cleanName(name), 48, 78, 46, INK);
  const scope = period === 'all' ? 'ранкед · всё время' : `ранкед · сезон ${data.seasonId ?? '—'}`;
  T(`ГЕРОИ · ${scope.toUpperCase()}`, 48, 116, 20, GOLD);
  T(`${data.heroes.length} героев · ${total.toLocaleString('ru')} матчей · сортировка ${SORTS[sort]?.label ?? SORTS.matches.label}`, W - 48, 116, 20, MUTED, FR, 'right');

  // шапка таблицы
  const X = { hero: 48, matches: 440, wr: 470, kda: 775, mvp: 875, dmg: 1032 }; // винрейт: полоска 110 + «79%» до ~660
  const hy = HEAD + 26;
  T('Герой', X.hero, hy, 18, FAINT, FB);
  T('Матчи', X.matches, hy, 18, FAINT, FB, 'right');
  T('Винрейт', X.wr, hy, 18, FAINT, FB);
  T('KDA', X.kda, hy, 18, FAINT, FB, 'right');
  T('MVP', X.mvp, hy, 18, FAINT, FB, 'right');
  T('Урон', X.dmg, hy, 18, FAINT, FB, 'right');
  c.fillStyle = LINE; c.fillRect(48, hy + 12, W - 96, 1);

  if (!rows.length) T('Нет ранкед-матчей за этот период', 48, HEAD + 100, 24, MUTED, FR);
  for (const [i, h] of rows.entries()) {
    const y = HEAD + 46 + i * ROW;
    if (i % 2 === 0) { rr(36, y, W - 72, ROW - 6, 12); c.fillStyle = 'rgba(255,255,255,0.03)'; c.fill(); }
    const m = meta.get(h.id);
    const icon = await heroIcon(m?.icon);
    const cy = y + (ROW - 6) / 2;
    c.save(); c.beginPath(); c.arc(X.hero + 24, cy, 22, 0, Math.PI * 2); c.clip();
    if (icon) c.drawImage(icon, X.hero, cy - 22, 44, 44); else { c.fillStyle = '#2A3240'; c.fillRect(X.hero, cy - 22, 44, 44); }
    c.restore();
    T(m?.nameRu ?? m?.name ?? h.name ?? `#${h.id}`, X.hero + 60, cy + 8, 24, INK);
    T(String(h.matches), X.matches, cy + 8, 24, BLUR, FB, 'right');
    const wr = h.winrate;
    const col = wr >= 0.55 ? GREEN : wr < 0.47 ? RED : INK;
    rr(X.wr, cy - 7, 110, 14, 7); c.fillStyle = '#2A3240'; c.fill();
    rr(X.wr, cy - 7, Math.max(10, 110 * wr), 14, 7); c.fillStyle = col; c.fill();
    T(`${(wr * 100).toFixed(0)}%`, X.wr + 122, cy + 8, 24, col, FB);
    T(h.kda != null ? h.kda.toFixed(2) : '—', X.kda, cy + 8, 24, h.kda != null ? INK : FAINT, FB, 'right');
    T(h.mvp != null ? String(h.mvp) : '—', X.mvp, cy + 8, 24, h.mvp != null ? GOLD : FAINT, FB, 'right');
    T(h.damage ? `${(h.damage / 1000).toFixed(1)}k` : '—', X.dmg, cy + 8, 24, h.damage ? INK : FAINT, FB, 'right');
  }
  const foot = data.full
    ? `✓ данные Moonton от ${data.at ? new Date(data.at).toLocaleDateString('ru-RU') : '—'} · винрейт/KDA — герои с ≥${MIN_FOR_RATE} матчами`
    : '⚠ Данные устарели — нажми «Обновить ранг» в канале верификации';
  T(foot, W / 2, H - 28, data.full ? 18 : 21, data.full ? FAINT : GOLD, data.full ? FR : FB, 'center');
  return cv.toBuffer('image/png');
}

export const heroesCommands = [
  new SlashCommandBuilder()
    .setName('my-heroes').setNameLocalizations({ ru: 'мои-герои' })
    .setDescription('Твоя статистика по героям в ранкеде: матчи, винрейт, KDA, MVP, урон')
    .setDescriptionLocalizations({ ru: 'Твоя статистика по героям в ранкеде: матчи, винрейт, KDA, MVP, урон' })
    .addUserOption((o) => o.setName('player').setNameLocalizations({ ru: 'игрок' })
      .setDescription('Чьи герои (по умолчанию твои)').setDescriptionLocalizations({ ru: 'Чьи герои (по умолчанию твои)' }))
    .addStringOption((o) => o.setName('period').setNameLocalizations({ ru: 'период' })
      .setDescription('Сезон или всё время').setDescriptionLocalizations({ ru: 'Сезон или всё время' })
      .addChoices({ name: 'Текущий сезон', value: 'season', name_localizations: { ru: 'Текущий сезон' } }, { name: 'Всё время', value: 'all', name_localizations: { ru: 'Всё время' } }))
    .addStringOption((o) => o.setName('sort').setNameLocalizations({ ru: 'сортировка' })
      .setDescription('Как сортировать').setDescriptionLocalizations({ ru: 'Как сортировать' })
      .addChoices(
        { name: 'По матчам', value: 'matches', name_localizations: { ru: 'По матчам' } },
        { name: 'По винрейту', value: 'winrate', name_localizations: { ru: 'По винрейту' } },
        { name: 'По KDA', value: 'kda', name_localizations: { ru: 'По KDA' } },
      )),
];

export async function onHeroesCommand(interaction) {
  const user = interaction.options.getUser('player') ?? interaction.user;
  const period = interaction.options.getString('period') ?? 'season';
  const sort = interaction.options.getString('sort') ?? 'matches';
  const p = loadProfiles()[user.id];
  if (!p) {
    const self = user.id === interaction.user.id;
    return interaction.reply({
      content: self ? 'У тебя ещё нет профиля — пройди верификацию в канале ✅・верификация.' : `У ${user} ещё нет профиля: он не проходил верификацию.`,
      flags: MessageFlags.Ephemeral, allowedMentions: { parse: [] },
    });
  }
  await interaction.deferReply();
  const data = playerHeroes(user.id, { period });
  const name = p.info?.name ?? p.nick ?? interaction.guild?.members.cache.get(user.id)?.displayName ?? user.username;
  const png = await renderHeroesCard({ name, period, sort, data });
  return interaction.editReply({ content: heroesHint(data, user.id === interaction.user.id), files: [new AttachmentBuilder(png, { name: 'heroes.png' })], allowedMentions: { parse: [] } });
}

/** Подсказка под картинкой, если полной разбивки нет (профиль до 19.11 или без ранкед-данных). */
function heroesHint(data, self) {
  if (data.full) return undefined;
  return `⚠️ Показан только топ из старой сводки. Для полной статистики по всем героям ${self ? 'нажми' : 'пусть нажмёт'} **🔄 Обновить ранг** в <#1572334360378740751>.`;
}

// «/мои-герои @ник» обычным текстом — тоже понимаем (сезон, сортировка по матчам).
export const TEXT_HEROES = /^[/!](my-heroes|мои-герои|герои-игрока)(\s|$)/i;

export function registerHeroesCard(client) {
  client.on(Events.MessageCreate, async (msg) => {
    if (!msg.guild || msg.author.bot || !TEXT_HEROES.test(msg.content.trim())) return;
    try {
      const user = msg.mentions.users.filter((u) => !u.bot).first() ?? msg.author;
      const p = loadProfiles()[user.id];
      if (!p) return void await msg.reply({ content: `У **${msg.guild.members.cache.get(user.id)?.displayName ?? user.username}** ещё нет профиля: он не проходил верификацию.`, allowedMentions: { repliedUser: false, parse: [] } });
      await msg.channel.sendTyping().catch(() => {});
      const all = /все|all|всё/i.test(msg.content);
      const name = p.info?.name ?? p.nick ?? msg.guild.members.cache.get(user.id)?.displayName ?? user.username;
      const png = await renderHeroesCard({ name, period: all ? 'all' : 'season', sort: 'matches', data: playerHeroes(user.id, { period: all ? 'all' : 'season' }) });
      await msg.reply({ content: heroesHint(data, user.id === msg.author.id), files: [new AttachmentBuilder(png, { name: 'heroes.png' })], allowedMentions: { repliedUser: false, parse: [] } });
    } catch (err) {
      console.error('Мои герои (текст):', err.message);
    }
  });
  client.on(Events.InteractionCreate, async (interaction) => {
    if (!interaction.isChatInputCommand() || interaction.commandName !== 'my-heroes') return;
    try {
      await onHeroesCommand(interaction);
    } catch (err) {
      console.error('Мои герои:', err);
      const msg = { content: `❌ Не получилось собрать статистику: ${err.message}`, allowedMentions: { parse: [] } };
      if (interaction.deferred) await interaction.editReply(msg).catch(() => {});
      else await interaction.reply({ ...msg, flags: MessageFlags.Ephemeral }).catch(() => {});
    }
  });
}
