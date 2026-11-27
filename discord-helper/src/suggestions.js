/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
// Канал «предложения»: сообщение участника превращается в embed с голосованием 👍/👎 и веткой для обсуждения.
import { EmbedBuilder, Events } from 'discord.js';

const isSuggestionChannel = (channel) => channel?.name?.includes('предложения');

export function registerSuggestions(client) {
  client.on(Events.MessageCreate, async (msg) => {
    if (!msg.guild || msg.author.bot || !isSuggestionChannel(msg.channel)) return;
    if (msg.mentions.users.has(client.user.id)) return; // команда боту — обрабатывает index.js
    const text = msg.content.trim();
    if (!text && msg.attachments.size === 0) return;

    const embed = new EmbedBuilder()
      .setColor(0xf5c518)
      .setAuthor({ name: msg.member?.displayName ?? msg.author.username, iconURL: msg.author.displayAvatarURL() })
      .setTitle('💡 Предложение')
      .setDescription(text.slice(0, 4000) || '*(вложение)*')
      .setFooter({ text: 'Голосуй: 👍 за · 👎 против · обсуждение в ветке' })
      .setTimestamp();

    try {
      const post = await msg.channel.send({
        embeds: [embed],
        files: msg.attachments.map((a) => ({ attachment: a.url, name: a.name })),
        allowedMentions: { parse: [] },
      });
      await post.react('👍');
      await post.react('👎');
      await post.startThread({ name: (text.split('\n')[0] || 'Обсуждение').slice(0, 80) }).catch(() => {});
      await msg.delete().catch(() => {});
    } catch (err) {
      console.error('Предложение не оформлено:', err.message);
    }
  });
}
