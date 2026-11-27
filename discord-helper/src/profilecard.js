/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
// Карточка игрока: PNG из подтверждённого профиля (data/profiles.json) — команда /profile (/профиль).
// Только ранкед-статистика (см. RANKED_BATTLE_TYPE в mlaccount.js). Эмблема справа: значок ранга,
// с 200★ — наши престиж-драконы. Шрифты вшиты (assets/fonts), чтобы рендер не зависел от системы.
import path from 'node:path';
import { createCanvas, loadImage } from '@napi-rs/canvas';
import { AttachmentBuilder, Events, MessageFlags, SlashCommandBuilder } from 'discord.js';
import { ROOT } from './config.js';
import { loadProfiles } from './verify.js';
import { rankRoleName } from './ranks.js';
import { cleanName, countryName, FB, FR } from './cardfonts.js';

const ASSETS = path.join(ROOT, 'assets');

const MYTHIC = 136;
const RANK_ICON = {
  'Воин': 'warrior', 'Элита': 'elite', 'Мастер': 'master', 'Грандмастер': 'grandmaster', 'Эпик': 'epic', 'Легенда': 'legend',
  'Мифический': 'mythic', 'Мифическая Честь': 'honor', 'Мифическая Слава': 'glory', 'Мифический Бессмертный': 'immortal',
  'Мифический Божественный': 'divine', 'Мифический Небожитель': 'celestial', 'Мифический Вечный': 'eternal',
  'Мифический Запредельный': 'transcendent', 'Мифический Абсолютный': 'absolute',
};
// Большая эмблема справа: престиж — полноразмерный дракон, иначе значок ранга.
const PRESTIGE = {
  'Мифический Божественный': ['e200', '#36D3E0'], 'Мифический Небожитель': ['e300', '#B06CF6'],
  'Мифический Вечный': ['e400', '#FF4D5E'], 'Мифический Запредельный': ['e500', '#C9A0FF'], 'Мифический Абсолютный': ['e1000', '#FFD76A'],
};
const EMB = { x: 801, y: 40, w: 231, h: 298, glow: 44 }; // подобрано в тюнере

const W = 1080, H = 640, R = 28, PAD = 48;
const INK = '#E6EDF3', MUTED = '#9AA7B5', FAINT = '#6B7684', GOLD = '#E8B341', GREEN = '#57D98A', BLUR = '#8A93F7', PANEL = '#222B38', LINE = '#303a49';

const imageCache = new Map();
const asset = (rel) => {
  if (!imageCache.has(rel)) imageCache.set(rel, loadImage(path.join(ASSETS, rel)));
  return imageCache.get(rel);
};

async function loadAvatar(url) {
  if (!/^https?:\/\//.test(url ?? '')) return null;
  try {
    const res = await fetch(url, { signal: AbortSignal.timeout(6000) });
    return res.ok ? await loadImage(Buffer.from(await res.arrayBuffer())) : null;
  } catch {
    return null;
  }
}

/** Профиль → PNG (Buffer). fallbackName — отображаемое имя, если в профиле нет игрового ника. */
/**
 * Место игрока на сервере по текущим звёздам: среди верифицированных участников сервера (Мифики, rank_level ≥ 136).
 * Возвращает { place, total } или null.
 */
export function serverPlace(userId, profiles, isMember = () => true) {
  const me = profiles[userId];
  if (!me?.rank || me.rank < 136) return null;
  const list = Object.entries(profiles).filter(([id, p]) => p.rank >= 136 && isMember(id));
  const place = 1 + list.filter(([, p]) => p.rank > me.rank).length;
  return { place, total: list.length };
}

export async function renderProfileCard(p, { fallbackName = 'Игрок', place = null } = {}) {
  const info = p.info ?? {};
  const level = info.rank_level ?? p.rank ?? null;
  const peak = info.history_rank_level ?? p.peak ?? null;
  const stars = level >= MYTHIC ? level - MYTHIC : null;
  const rankName = rankRoleName(level) ?? 'Ранг неизвестен';
  const car = p.statsMode === 'ranked' ? p.career : null;
  const se = car?.season ?? null;
  const prestige = PRESTIGE[rankName];
  const glow = prestige?.[1] ?? GOLD;

  const cv = createCanvas(W, H);
  const c = cv.getContext('2d');
  const rr = (x, y, w, h, r) => { c.beginPath(); c.moveTo(x + r, y); c.arcTo(x + w, y, x + w, y + h, r); c.arcTo(x + w, y + h, x, y + h, r); c.arcTo(x, y + h, x, y, r); c.arcTo(x, y, x + w, y, r); c.closePath(); };
  const T = (t, x, y, size, color, font = FB, align = 'left') => { c.font = `${size}px ${font}`; c.fillStyle = color; c.textAlign = align; c.textBaseline = 'alphabetic'; c.fillText(t, x, y); };
  const width = (t, size, font = FB) => { c.font = `${size}px ${font}`; return c.measureText(t).width; };
  const fit = (t, size, max, font = FB) => { let s = size; while (s > 18 && width(t, s, font) > max) s -= 2; return s; };

  // фон
  const g = c.createLinearGradient(0, 0, W, H); g.addColorStop(0, '#1C2637'); g.addColorStop(0.6, '#0E1116'); g.addColorStop(1, '#0B0E12');
  rr(0, 0, W, H, R); c.fillStyle = g; c.fill();
  const rad = c.createRadialGradient(916, 190, 20, 916, 190, 420); rad.addColorStop(0, `${glow}33`); rad.addColorStop(1, `${glow}00`);
  rr(0, 0, W, H, R); c.fillStyle = rad; c.fill();
  c.lineWidth = 2; rr(1, 1, W - 2, H - 2, R); c.strokeStyle = LINE; c.stroke();
  rr(0, 0, W, 8, R); c.fillStyle = GOLD; c.fill();

  // аватар
  const ax = PAD + 94, ay = 152, ar = 94;
  const av = await loadAvatar(info.avatar);
  c.save(); c.beginPath(); c.arc(ax, ay, ar, 0, Math.PI * 2); c.clip();
  if (av) c.drawImage(av, ax - ar, ay - ar, ar * 2, ar * 2);
  else { c.fillStyle = '#2A3240'; c.fillRect(ax - ar, ay - ar, ar * 2, ar * 2); T([...cleanName(info.name ?? p.nick ?? fallbackName)][0]?.toUpperCase() ?? '?', ax, ay + 30, 88, MUTED, FB, 'center'); }
  c.restore();
  c.beginPath(); c.arc(ax, ay, ar, 0, Math.PI * 2); c.lineWidth = 5; c.strokeStyle = GOLD; c.stroke();
  if (info.level) {
    const lv = `ур. ${info.level}`;
    const lw = Math.max(76, width(lv, 21) + 26); // плашка по ширине текста — трёхзначный уровень не вылезает
    rr(ax - lw / 2, ay + ar - 20, lw, 38, 19); c.fillStyle = '#14181F'; c.fill(); c.lineWidth = 2; c.strokeStyle = GOLD; c.stroke();
    T(lv, ax, ay + ar + 6, 21, GOLD, FB, 'center');
  }

  // имя, аккаунт, ранг
  const nx = PAD + 212, textMax = EMB.x - nx - 16;
  const name = cleanName(info.name ?? p.nick ?? fallbackName) || cleanName(fallbackName);
  T(name, nx, 108, fit(name, 54, textMax), INK);
  const acc = [countryName(info.reg_country), p.roleId ? `ID ${p.roleId} (${p.zoneId})` : null].filter(Boolean).join(' · ');
  if (acc) T(acc, nx, 146, 23, MUTED, FR);
  const pillSize = fit(rankName, 28, textMax - 70);
  const pw = width(rankName, pillSize) + 70;
  rr(nx, 166, pw, 50, 25); c.fillStyle = 'rgba(232,179,65,0.15)'; c.fill(); c.lineWidth = 2; c.strokeStyle = 'rgba(232,179,65,0.55)'; c.stroke();
  if (RANK_ICON[rankName]) c.drawImage(await asset(`ranks/${RANK_ICON[rankName]}.png`), nx + 10, 171, 40, 40);
  T(rankName, nx + 56, 200, pillSize, GOLD);
  const sub = [stars != null ? `${stars}★` : null, peak ? `пик ${peak >= MYTHIC ? `${peak - MYTHIC}★` : rankRoleName(peak)}` : null,
    car ? `всё время ${(car.winrate * 100).toFixed(1)}% / ${car.matches.toLocaleString('ru')}` : null].filter(Boolean).join('  ·  ');
  if (sub) T(sub, nx, 250, fit(sub, 21, textMax, FR), FAINT, FR);
  // место на сервере по текущим звёздам — чип под звёздами (топ-3 — золотой)
  if (place?.place) {
    const label = `#${place.place} на сервере по звёздам · из ${place.total}`;
    const size = fit(label, 21, textMax - 40);
    const lw = width(label, size) + 36;
    const top3 = place.place <= 3;
    rr(nx, 272, lw, 42, 21);
    c.fillStyle = top3 ? 'rgba(232,179,65,0.9)' : 'rgba(255,255,255,0.07)'; c.fill();
    if (!top3) { c.lineWidth = 1.5; c.strokeStyle = 'rgba(255,255,255,0.18)'; c.stroke(); }
    T(label, nx + 18, 300, size, top3 ? '#1A1408' : INK, FB);
  }

  // эмблема справа
  const emblem = prestige ? await asset(`emblems/${prestige[0]}.png`) : RANK_ICON[rankName] ? await asset(`ranks/${RANK_ICON[rankName]}.png`) : null;
  if (emblem) {
    // престиж-драконы портретные (подобрано в тюнере), значки рангов квадратные — вписываем в тот же блок
    const box = prestige ? EMB : { x: EMB.x + 6, y: EMB.y + 40, w: 220, h: 220, glow: 30 };
    c.save(); c.shadowColor = glow; c.shadowBlur = box.glow; c.drawImage(emblem, box.x, box.y, box.w, box.h); c.restore();
  }

  // плитки ранкеда
  c.beginPath(); c.moveTo(PAD, 350); c.lineTo(W - PAD, 350); c.lineWidth = 1; c.strokeStyle = LINE; c.stroke();
  T(se ? `РАНКЕД · СЕЗОН ${se.id}` : 'РАНКЕД', PAD, 380, 18, FAINT, FB);
  const tiles = [
    ['Винрейт', se ? `${(se.winrate * 100).toFixed(1)}%` : '—', GREEN],
    ['Матчи', se ? se.matches.toLocaleString('ru') : '—', BLUR],
    ['KDA', se?.kda != null ? se.kda.toFixed(2) : '—', GREEN],
    ['Участие', se?.participation ? `${Math.round(se.participation)}%` : '—', BLUR],
    ['MVP', se?.mvp ? se.mvp.toLocaleString('ru') : '—', GOLD],
  ];
  const tw = (W - PAD * 2 - 4 * 20) / 5;
  tiles.forEach(([label, value, color], i) => {
    const x = PAD + i * (tw + 20);
    rr(x, 392, tw, 96, 16); c.fillStyle = PANEL; c.fill(); c.lineWidth = 1; c.strokeStyle = LINE; c.stroke();
    T(label, x + tw / 2, 424, 20, MUTED, FR, 'center');
    T(value, x + tw / 2, 466, fit(value, 38, tw - 16), color, FB, 'center');
  });

  // герои / подсказка
  const heroes = (se?.topHeroes ?? car?.topHeroes ?? []).slice(0, 3);
  if (heroes.length) {
    T('Топ герои', PAD, 548, 22, MUTED, FB);
    let hx = PAD + width('Топ герои', 22) + 22;
    for (const h of heroes) {
      const label = `${h.name}  ${h.winrate != null ? `${Math.round(h.winrate * 100)}%` : ''}`.trim();
      const lw = width(label, 23);
      if (hx + lw + 34 > W - PAD) break;
      rr(hx, 522, lw + 34, 38, 19); c.fillStyle = 'rgba(88,101,242,0.16)'; c.fill(); c.lineWidth = 1; c.strokeStyle = 'rgba(88,101,242,0.4)'; c.stroke();
      T(label, hx + 17, 548, 23, INK, FB); hx += lw + 34 + 14;
    }
  } else {
    T('⚠ Данные устарели — нажми «Обновить ранг» в канале верификации', PAD, 548, 23, GOLD, FB);
  }

  const date = p.at ? ` · данные от ${new Date(p.at).toLocaleDateString('ru-RU')}` : '';
  T(`✓ CQC · подтверждённый профиль${date}`, W / 2, 610, 19, FAINT, FR, 'center');
  return cv.toBuffer('image/png');
}

// ---------- команда ----------

export const VERIFY_CHANNEL_ID = '1572334360378740751';
/** Профиль без ранкед-статистики (старый или из анкеты) — карточка будет с прочерками. */
export const needsRefresh = (p) => !(p?.statsMode === 'ranked' && p?.career);
/** Подсказка текстом под карточкой (кликабельный канал — заметнее, чем строчка в картинке). */
export function refreshHint(p, self) {
  if (!needsRefresh(p)) return undefined;
  return `⚠️ ${self ? 'Твоя статистика' : 'Статистика'} не отображается — данные устарели. ${self ? 'Нажми' : 'Пусть нажмёт'} **🔄 Обновить ранг** в <#${VERIFY_CHANNEL_ID}> — это минута, тот же код из игры.`;
}

export const profileCommands = [
  new SlashCommandBuilder()
    .setName('profile').setNameLocalizations({ ru: 'профиль' })
    .setDescription('Карточка игрока: ранг и ранкед-статистика из игры')
    .setDescriptionLocalizations({ ru: 'Карточка игрока: ранг и ранкед-статистика из игры' })
    .addUserOption((o) => o.setName('player').setNameLocalizations({ ru: 'игрок' })
      .setDescription('Чья карточка (по умолчанию твоя)').setDescriptionLocalizations({ ru: 'Чья карточка (по умолчанию твоя)' })),
];

export async function onProfileCommand(interaction) {
  const user = interaction.options.getUser('player') ?? interaction.user;
  const p = loadProfiles()[user.id];
  if (!p) {
    const self = user.id === interaction.user.id;
    return interaction.reply({
      content: self ? 'У тебя ещё нет профиля — пройди верификацию в канале ✅・верификация.' : `У ${user} ещё нет профиля: он не проходил верификацию.`,
      flags: MessageFlags.Ephemeral, allowedMentions: { parse: [] },
    });
  }
  await interaction.deferReply();
  const member = interaction.guild?.members.cache.get(user.id);
  const place = serverPlace(user.id, loadProfiles(), (id) => Boolean(interaction.guild?.members.cache.has(id)));
  const png = await renderProfileCard(p, { fallbackName: member?.displayName ?? user.username, place });
  return interaction.editReply({ content: refreshHint(p, user.id === interaction.user.id), files: [new AttachmentBuilder(png, { name: 'profile.png' })], allowedMentions: { parse: [] } });
}

// Команда, набранная обычным текстом («/profile @ник» без выбора из списка Discord) — тоже понимаем.
export const TEXT_PROFILE = /^[/!](profile|профиль)(\s|$)/i;

async function onTextProfile(msg) {
  const user = msg.mentions.users.filter((u) => !u.bot).first() ?? msg.author;
  const p = loadProfiles()[user.id];
  if (!p) {
    return msg.reply({ content: user.id === msg.author.id ? 'У тебя ещё нет профиля — пройди верификацию в канале ✅・верификация.' : `У **${msg.guild.members.cache.get(user.id)?.displayName ?? user.username}** ещё нет профиля: он не проходил верификацию.`, allowedMentions: { repliedUser: false, parse: [] } });
  }
  await msg.channel.sendTyping().catch(() => {});
  const member = msg.guild.members.cache.get(user.id);
  const place = serverPlace(user.id, loadProfiles(), (id) => Boolean(msg.guild?.members.cache.has(id)));
  const png = await renderProfileCard(p, { fallbackName: member?.displayName ?? user.username, place });
  return msg.reply({ content: refreshHint(p, user.id === msg.author.id), files: [new AttachmentBuilder(png, { name: 'profile.png' })], allowedMentions: { repliedUser: false, parse: [] } });
}

export function registerProfileCard(client) {
  client.on(Events.MessageCreate, async (msg) => {
    if (!msg.guild || msg.author.bot || !TEXT_PROFILE.test(msg.content.trim())) return;
    await onTextProfile(msg).catch((err) => console.error('Профиль (текст):', err.message));
  });
  client.on(Events.InteractionCreate, async (interaction) => {
    if (!interaction.isChatInputCommand() || interaction.commandName !== 'profile') return;
    try {
      await onProfileCommand(interaction);
    } catch (err) {
      console.error('Профиль:', err);
      const msg = { content: `❌ Не получилось собрать карточку: ${err.message}`, allowedMentions: { parse: [] } };
      if (interaction.deferred) await interaction.editReply(msg).catch(() => {});
      else await interaction.reply({ ...msg, flags: MessageFlags.Ephemeral }).catch(() => {});
    }
  });
}
