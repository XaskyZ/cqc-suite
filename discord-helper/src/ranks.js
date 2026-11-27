/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
// Авторанги: одна роль ранга MLBB у игрока, по rank_level из подтверждённого профиля.
// Базовая лестница Moonton (Воин…Мифический Бессмертный) + наши престиж-ступени Бессмертного
// (Божественный 200★ … Абсолютный 1000★). rank_level растёт на 1 за звезду; Мифик начинается со 136.
// Moonton отдаёт ранг только по входу игрока (код из игры), поэтому роль обновляется
// при верификации / анкете / кнопке «Обновить ранг», а не по таймеру.

const MYTHIC = 136;

// [имя роли, первый rank_level ступени, цвет] — по возрастанию.
export const RANK_ROLES = [
  ['Воин', 1, 0x8b6b4a],
  ['Элита', 11, 0x9aa7b5],
  ['Мастер', 26, 0xd4a64a],
  ['Грандмастер', 46, 0x7fa7c9],
  ['Эпик', 76, 0x2eb88a],
  ['Легенда', 106, 0xe8803a],
  ['Мифический', MYTHIC, 0xa06cf0],
  ['Мифическая Честь', MYTHIC + 25, 0x3fc8e0],
  ['Мифическая Слава', MYTHIC + 50, 0xf2b33d],
  ['Мифический Бессмертный', MYTHIC + 100, 0xe9d8a6],
  ['Мифический Божественный', MYTHIC + 200, 0x5ee6f0],
  ['Мифический Небожитель', MYTHIC + 300, 0xb06cf6],
  ['Мифический Вечный', MYTHIC + 400, 0xff4d5e],
  ['Мифический Запредельный', MYTHIC + 500, 0xc9a0ff],
  ['Мифический Абсолютный', MYTHIC + 1000, 0xffd76a],
];
export const RANK_ROLE_NAMES = new Set(RANK_ROLES.map(([name]) => name));

/** rank_level → имя роли ранга, либо null, если уровень неизвестен. */
export function rankRoleName(level) {
  if (!Number.isInteger(level) || level < 1) return null;
  return RANK_ROLES.findLast(([, from]) => level >= from)[0];
}

/**
 * Ставит участнику ровно одну роль ранга (снимает прочие). Роли ищутся по имени — их создаёт
 * scripts/setup-rank-roles.mjs. Не бросает: возвращает имя выданной роли или null.
 */
export async function syncRankRole(member, level) {
  const name = rankRoleName(level);
  if (!member?.guild || !name) return null;
  const roles = member.guild.roles.cache;
  const target = roles.find((r) => r.name === name);
  const stale = member.roles.cache.filter((r) => RANK_ROLE_NAMES.has(r.name) && r.name !== name);
  try {
    if (stale.size) await member.roles.remove([...stale.values()], 'Авторанг: ранг изменился');
    if (target && !member.roles.cache.has(target.id)) await member.roles.add(target, 'Авторанг');
  } catch (err) {
    console.error(`[ranks] ${member.id}: роль ранга не выдана:`, err.code ?? '', err.message);
    return null;
  }
  return target ? name : null;
}
