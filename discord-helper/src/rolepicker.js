/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
// Самостоятельный выбор ролей выпадающими меню: линии (несколько) и цвет ника (один).
// Роли ищутся по имени, поэтому переименование/пересоздание ролей не ломает меню.
import { ActionRowBuilder, EmbedBuilder, Events, MessageFlags, StringSelectMenuBuilder } from 'discord.js';

const GROUPS = {
  lanes: {
    placeholder: '🎮 Линии, на которых играешь',
    multi: true,
    none: ['Не играю / убрать', '🚫'],
    options: [['Голд', '🪙'], ['Мид', '🔮'], ['Роум', '🛡️'], ['Лес', '🌲'], ['Экспа', '⚔️'], ['Мультироль', '🔄']],
  },
  classes: {
    placeholder: '🦸 Класс, на котором мейнишь',
    multi: true,
    none: ['Убрать классы', '🚫'],
    options: [['Ассасин', '🗡️'], ['Стрелок', '🏹'], ['Маг', '🔮'], ['Танк', '🛡️'], ['Файтер', '⚔️'], ['Саппорт', '💚']],
  },
  vibe: {
    placeholder: '🎭 Характер игрока',
    multi: true,
    none: ['Убрать характер', '🚫'],
    options: [['Тащер', '🧠'], ['Токсик', '😤'], ['Чилловый', '😇'], ['Фармила', '🐢'], ['Ночной игрок', '🌙'], ['Трайхард', '🔥'], ['Казуал', '☕'], ['Соло-кью', '🎯']],
  },
  color: {
    placeholder: '🎨 Цвет ника',
    multi: false,
    none: ['Без цвета', '⚫'],
    // Меню вмещает 25 вариантов: 24 цвета + «Без цвета». Порядок — по кругу оттенков.
    options: [
      ['Алый', '🌹'], ['Красный', '🔴'], ['Вишнёвый', '🍒'], ['Коралловый', '🪸'], ['Персиковый', '🍑'], ['Оранжевый', '🟠'],
      ['Янтарный', '🍯'], ['Золотой', '🟡'], ['Лимонный', '🍋'], ['Лаймовый', '🍏'], ['Зелёный', '🟢'], ['Изумрудный', '💚'],
      ['Мятный', '🌿'], ['Бирюзовый', '🩵'], ['Аквамарин', '🌊'], ['Голубой', '🧊'], ['Небесный', '☁️'], ['Синий', '🔵'],
      ['Индиго', '🌌'], ['Фиолетовый', '🟣'], ['Лавандовый', '🪻'], ['Пурпурный', '💜'], ['Розовый', '🌸'], ['Белый', '⚪'],
    ],
  },
};
const NONE = '__none__';

export function buildRolePicker(guild) {
  const has = (name) => !guild || guild.roles.cache.some((r) => r.name === name);
  const embed = new EmbedBuilder()
    .setColor(0x2ecc71)
    .setTitle('🎭 Выбери свои роли')
    .setDescription('Выбирай сколько хочешь — цвет ника один, остальное можно несколько.\nВыбор меняется в любой момент, повтор снимает роль.');
  const rows = [];
  for (const [key, g] of Object.entries(GROUPS)) {
    const options = g.options.filter(([name]) => has(name));
    if (!options.length) continue; // на сервере нет таких ролей — не показываем группу
    rows.push(new ActionRowBuilder().addComponents(
      new StringSelectMenuBuilder()
        .setCustomId(`rolepick:${key}`)
        .setPlaceholder(g.placeholder)
        .setMinValues(1)
        .setMaxValues(g.multi ? options.length : 1)
        .addOptions([...options, g.none].map(([label, emoji]) => ({
          label, emoji, value: label === g.none[0] ? NONE : label,
        }))),
    ));
  }
  return { embeds: [embed], components: rows };
}

export function registerRolePicker(client) {
  client.on(Events.InteractionCreate, async (interaction) => {
    if (!interaction.inGuild() || !interaction.isStringSelectMenu() || !interaction.customId.startsWith('rolepick:')) return;
    const group = GROUPS[interaction.customId.split(':')[1]];
    if (!group) return;
    const { guild, member } = interaction;
    try {
      const chosen = interaction.values.includes(NONE) ? [] : interaction.values;
      const roleByName = (name) => guild.roles.cache.find((r) => r.name === name);
      const add = chosen.map(roleByName).filter(Boolean).filter((r) => !member.roles.cache.has(r.id));
      const remove = group.options.map(([name]) => roleByName(name)).filter(Boolean)
        .filter((r) => member.roles.cache.has(r.id) && !chosen.includes(r.name));
      if (remove.length) await member.roles.remove(remove);
      if (add.length) await member.roles.add(add);
      await interaction.reply({
        content: chosen.length ? `✅ Теперь у тебя: ${chosen.join(', ')}` : '✅ Убрано.',
        flags: MessageFlags.Ephemeral,
      });
    } catch (err) {
      console.error('Выбор ролей:', err);
      await interaction.reply({ content: `❌ Не получилось: ${err.message}`, flags: MessageFlags.Ephemeral }).catch(() => {});
    }
  });
}
