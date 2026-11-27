/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
// Explicit destinations override name-based discovery, allowing a feed to move
// to another guild without deleting the original channel and its history.
import { config } from './config.js';

export const publicationEnabled = channel => Boolean(channel) && !config.archivedChannelIds.includes(channel.id);

export function publicationChannels(client, configuredIds, matches) {
  const eligible = channel => publicationEnabled(channel) && matches(channel);
  if (configuredIds?.length) {
    const channels = new Map();
    for (const guild of client.guilds.cache.values()) {
      for (const channel of guild.channels.cache.values()) channels.set(channel.id, channel);
    }
    return [...new Set(configuredIds)].map(id => channels.get(id)).filter(eligible);
  }
  return [...client.guilds.cache.values()]
    .map(guild => guild.channels.cache.find(eligible)).filter(Boolean);
}
