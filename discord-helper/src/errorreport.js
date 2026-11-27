/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
// Все ошибки бота — в канал «ошибки-бота» штаба, о новом типе ошибки — сразу владельцу в ЛС.
// Перехватывает console.error (им пишут все модули), необработанные исключения и отказы промисов.
// Одинаковые ошибки склеиваются: в канал — раз в 30 мин с числом повторов, в ЛС — только первый раз за сутки.
import { EmbedBuilder, Events } from 'discord.js';
import { config } from './config.js';

export const ERRORS_CHANNEL = 'ошибки-бота';
const FLUSH_MS = 15_000;
const CHANNEL_REPEAT_MS = 30 * 60_000;
const DM_REPEAT_MS = 24 * 3600_000;
const NO_PINGS = { parse: [] };

// Шум, который не ошибка бота: сетевые таймауты Telegram-зеркала и т.п. — только счётчик в канале, без ЛС.
const QUIET = [/\[telegram\]/i, /ETIMEDOUT|ECONNRESET|ECONNREFUSED|EAI_AGAIN|ENOTFOUND|UND_ERR|fetch failed|socket hang up|AbortError|TimeoutError|aborted due to timeout|Connect Timeout|Headers Timeout|other side closed|Unknown interaction|сайт ответил 5\d\d/i];
/** Временный сетевой сбой внешнего сервиса (не баг бота): в журнале маркер [NET], без тревоги. */
export const isNetworkNoise = (text) => QUIET.some((re) => re.test(text));

/** Подпись ошибки для склейки: первая строка без чисел, id и кавычек. */
export function signature(text) {
  return String(text).split('\n')[0]
    .replace(/\d{5,}/g, '#').replace(/\d+/g, 'N').replace(/«[^»]*»|"[^"]*"|'[^']*'/g, '…')
    .slice(0, 160);
}

const seen = new Map(); // подпись → { count, lastChannel, lastDm, sample }
const queue = [];

const fmtArg = (a) => (a instanceof Error ? (a.stack || a.message) : typeof a === 'object' ? (() => { try { return JSON.stringify(a); } catch { return String(a); } })() : String(a));

export function record(text, now = Date.now()) {
  const sig = signature(text);
  const s = seen.get(sig) ?? { count: 0, lastChannel: 0, lastDm: 0, sample: text };
  s.count += 1;
  s.sample = text;
  seen.set(sig, s);
  if (!queue.includes(sig)) queue.push(sig);
  return s;
}

async function flush(client, getOwners) {
  if (!queue.length) return;
  const guild = client.guilds.cache.get(config.homeGuildId);
  const ch = guild?.channels.cache.find((c) => c.isTextBased?.() && c.name.includes(ERRORS_CHANNEL));
  const now = Date.now();
  for (const sig of queue.splice(0)) {
    const s = seen.get(sig);
    const quiet = QUIET.some((re) => re.test(s.sample));
    if (ch && now - s.lastChannel >= CHANNEL_REPEAT_MS) {
      s.lastChannel = now;
      const embed = new EmbedBuilder().setColor(quiet ? 0x99aab5 : 0xed4245)
        .setTitle(`${quiet ? '⚠️' : '🚨'} ${sig.slice(0, 240)}`)
        .setDescription(`\`\`\`\n${s.sample.slice(0, 1800)}\n\`\`\``)
        .setFooter({ text: `Повторов с запуска: ${s.count}` }).setTimestamp();
      await ch.send({ embeds: [embed], allowedMentions: NO_PINGS }).catch(() => {});
    }
    if (!quiet && now - s.lastDm >= DM_REPEAT_MS) {
      s.lastDm = now;
      for (const id of getOwners()) {
        const user = await client.users.fetch(id).catch(() => null);
        await user?.send({ content: `🚨 **Новая ошибка бота**${ch ? ` (подробности в ${ch})` : ''}\n\`\`\`\n${s.sample.slice(0, 1500)}\n\`\`\``, allowedMentions: NO_PINGS }).catch(() => {});
      }
    }
  }
}

let installed = false;
/** getOwners — кому слать ЛС (владельцы бота; известны после входа). */
export function registerErrorReport(client, getOwners = () => config.ownerIds) {
  if (installed) return;
  installed = true;
  const original = console.error.bind(console);
  console.error = (...args) => {
    original(...args);
    try {
      const text = args.map(fmtArg).join(' ');
      record(text);
      // одна строка-маркер на каждую ошибку — по ней следит мониторинг журнала (какие бы слова ни были в ошибке)
      process.stdout.write(`${isNetworkNoise(text) ? '[NET]' : '[ERR]'} ${signature(text)}\n`);
    } catch { /* сам репортёр не должен падать */ }
  };
  process.on('unhandledRejection', (r) => console.error('Необработанный отказ промиса:', r));
  process.on('uncaughtException', (e) => {
    console.error('Необработанное исключение:', e);
    // состояние процесса непредсказуемо — даём отчёту уйти и перезапускаемся (systemd поднимет)
    flush(client, getOwners).finally(() => setTimeout(() => process.exit(1), 2000));
  });
  client.once(Events.ClientReady, () => {
    setInterval(() => flush(client, getOwners).catch(() => {}), FLUSH_MS).unref();
  });
}

export const _test = { seen, queue, QUIET };
