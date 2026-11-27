/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
// «Без состава» для панелей капитана и менеджера: только фри агенты (те, кто сам ищет команду) без состава.
// Текстом, а не упоминаниями — Discord показывает незагруженных людей как «неизвестный-пользователь».
// Игровой ник, ранг и линии — из верификации, сортировка по рангу.
import { loadProfiles } from './verify.js';
import { rankName } from './mlaccount.js';

const LANES = { jungle: 'лес', roam: 'роум', mid: 'мид', exp: 'экспа', gold: 'голд' };
const FREE_AGENT_ROLE = 'Фри агент';
const MAX_LINES = 40;
const clean = (s) => String(s ?? '').replace(/[*_`~|>\\]/g, '').trim();

export function freePlayersText(members, takenIds, profiles = loadProfiles()) {
  const rows = [...members.values()]
    .filter((m) => !m.user.bot && !takenIds.has(m.id) && m.roles.cache.some((r) => r.name === FREE_AGENT_ROLE))
    .map((m) => ({ m, p: profiles[m.id] }))
    .sort((a, b) => ((b.p?.rank ?? -1) - (a.p?.rank ?? -1)) || (a.m.joinedTimestamp - b.m.joinedTimestamp));
  if (!rows.length) return '🧲 **Фри агентов без состава сейчас нет.** Игроки становятся фри агентами через анкету в канале «стать-агентом».';
  const line = ({ m, p }) => {
    // ник на сервере после верификации уже вида «Имя (игровой ник)» — убираем хвост, чтобы не дублировать
    const base = clean(m.displayName).replace(/\s*\([^()]*\)\s*$/, '') || clean(m.displayName);
    const name = p?.nick && clean(p.nick) !== base ? `**${clean(p.nick)}** (${base})` : `**${p?.nick ? clean(p.nick) : base}**`;
    const rank = p?.rank ? ` · ${rankName(p.rank)?.replace(' · ', ' ') ?? ''}` : ' · не верифицирован';
    const lanes = p?.lanes?.length ? ` · ${p.lanes.map((l) => LANES[l] ?? l).join('/')}` : '';
    return `• ${name}${rank}${lanes}`;
  };
  const shown = rows.slice(0, MAX_LINES).map(line);
  return [
    `🧲 **Фри агенты без состава: ${rows.length}** — ищут команду, анкеты у менеджеров агентов`,
    ...shown,
    rows.length > shown.length ? `…и ещё ${rows.length - shown.length}` : null,
  ].filter(Boolean).join('\n');
}
