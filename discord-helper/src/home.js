/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
// Ограничение модулей домашним сервером. Модули CQC (гости, уровни, ленты, верификация…) ищут роли и каналы
// по имени и обходят все серверы бота — на чужом сервере они начали бы там хозяйничать.
// homeScoped(client) отдаёт модулю «вид» клиента, в котором события чужих серверов не приходят,
// а client.guilds.cache содержит только домашний сервер.
import { Guild } from 'discord.js';

/** id сервера, к которому относится аргумент события (или null — событие не серверное). */
export function guildIdOf(arg) {
  if (!arg || typeof arg !== 'object') return null;
  if (arg instanceof Guild) return arg.id;
  return arg.guildId ?? arg.guild?.id ?? arg.message?.guildId ?? null; // message — для реакций
}

export function homeScoped(client, homeId) {
  if (!homeId) return client;
  const wrap = (handler) => (...args) => {
    const id = guildIdOf(args[0]);
    if (id && id !== homeId) return undefined;
    return handler(...args);
  };
  const scoped = Object.create(client);
  const handlers = new WeakMap();
  const wrapped = (h) => {
    if (!handlers.has(h)) handlers.set(h, wrap(h));
    return handlers.get(h);
  };
  scoped.on = (event, handler) => { client.on(event, wrapped(handler)); return scoped; };
  scoped.once = (event, handler) => { client.once(event, wrapped(handler)); return scoped; };
  scoped.off = (event, handler) => { client.off(event, wrapped(handler)); return scoped; };
  Object.defineProperty(scoped, 'guilds', {
    get: () => Object.create(client.guilds, { cache: { get: () => client.guilds.cache.filter((g) => g.id === homeId) } }),
  });
  return scoped;
}
