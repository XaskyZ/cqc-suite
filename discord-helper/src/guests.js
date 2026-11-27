/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
// Роль «Гость»: у участника нет ни командной, ни штабной роли. Бот держит её актуальной сам.
import { Events } from 'discord.js';
import { loadRoster } from './roster.js';

export const GUEST_ROLE = 'Гость';
// Штабные роли, с которыми человек уже «свой» (по имени). Роли команд берутся из ростера по id.
const MEMBER_ROLES = [
  'Глава организации', 'Зам.главы Организации', 'Менеджер', 'Менеджер организации', 'Тренер', 'Аналитик',
  'Важнейший', 'Следящий за порядком', 'Основатель империи', 'Партнёр',
];

const guestRole = (guild) => guild.roles.cache.find((r) => r.name === GUEST_ROLE);
const teamRoleIds = () => new Set(Object.values(loadRoster().teams).map((t) => t.roleId));
const isMember = (member) => {
  const teams = teamRoleIds();
  return member.roles.cache.some((r) => teams.has(r.id) || MEMBER_ROLES.includes(r.name));
};

async function syncGuest(member) {
  const role = guestRole(member.guild);
  if (!role || member.user.bot) return;
  const shouldBeGuest = !isMember(member);
  const has = member.roles.cache.has(role.id);
  if (shouldBeGuest && !has) await member.roles.add(role).catch((err) => console.error('Гость +:', err.message));
  if (!shouldBeGuest && has) await member.roles.remove(role).catch((err) => console.error('Гость −:', err.message));
}

/** Разовая сверка всех участников (при старте и вручную). */
export async function syncAllGuests(guild) {
  // Полная загрузка участников ограничена Discord (opcode 8): кэш, если полный, иначе ждём и повторяем.
  let members = guild.members.cache;
  if (members.size < guild.memberCount) {
    members = await guild.members.fetch().catch(async (err) => {
      if (!err.data?.retry_after) throw err;
      await new Promise((r) => setTimeout(r, Math.ceil(err.data.retry_after * 1000) + 500));
      return guild.members.fetch();
    });
  }
  for (const member of members.values()) await syncGuest(member);
}

export function registerGuests(client) {
  client.on(Events.GuildMemberAdd, (member) => syncGuest(member));
  client.on(Events.GuildMemberUpdate, (before, after) => {
    if (before.roles.cache.size !== after.roles.cache.size || !before.roles.cache.equals(after.roles.cache)) syncGuest(after);
  });
  client.once(Events.ClientReady, () => {
    setTimeout(() => {
      for (const guild of client.guilds.cache.values()) syncAllGuests(guild).catch((err) => console.error('Гости:', err.message));
    }, 30_000);
  });
}
