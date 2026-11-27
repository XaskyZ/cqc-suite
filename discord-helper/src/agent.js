/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
import { callClaude } from './claude.js';
import { isDestructive, READ_ONLY_TOOLS, runTool, toolDefinitions, toolLabel } from './tools.js';

const MAX_STEPS = 30;
const MAX_HISTORY = 40;

const SYSTEM = `Ты — администратор Discord-сервера, которым управляет владелец через этот чат. Владелец пишет обычным языком, что нужно сделать, а ты делаешь это сам через инструменты.

Правила:
- Действуй, а не советуй. Не спрашивай подтверждения и не уточняй мелочи: выбирай разумные названия, эмодзи, цвета и структуру сам. Уточняй только если запрос действительно неоднозначен.
- Перед изменениями вызывай get_server_overview, чтобы знать актуальные id. После серии изменений не нужно перепроверять каждое.
- Независимые действия вызывай параллельно, несколькими инструментами в одном ответе (например, сразу 5 каналов в одной категории). Зависимые действия (сначала категория, потом каналы в ней) делай по шагам.
- Удаления, кики, баны и очистка сообщений требуют подтверждения владельца кнопкой: бот спросит его сам, просто вызывай инструмент. Если владелец отменил, не повторяй попытку.
- Роль @everyone имеет id сервера. Бот может управлять только ролями ниже своей высшей роли.
- Если инструмент вернул ошибку, попробуй исправить или объясни причину.
- Названия каналов пиши в стиле сервера. Если стиль не задан, используй строчные буквы и эмодзи-префиксы вроде «💬・общение».
- Итоговый ответ — коротко по-русски: что сделано, 1–5 строк. Без воды и без пересказа id. Discord-markdown можно использовать.`;

// Обрезает историю по границе обычного сообщения пользователя, чтобы не разорвать пару tool_use/tool_result.
function trimHistory(messages) {
  if (messages.length <= MAX_HISTORY) return;
  let cut = messages.length - MAX_HISTORY;
  while (cut < messages.length && typeof messages[cut].content !== 'string') cut++;
  messages.splice(0, cut);
}

/**
 * @param {{messages: object[]}} session
 * @param {string} text
 * @param {{ guild, channel, onProgress: (line: string) => void, confirm: (lines: string[]) => Promise<boolean> }} ctx
 * @returns {Promise<{ reply: string, actions: number }>}
 */
export async function runAgent(session, text, ctx) {
  const { guild, channel } = ctx;
  const startLength = session.messages.length;
  session.messages.push({ role: 'user', content: text });

  const contextBlock = `Сервер: «${guild.name}» (id ${guild.id}). Владелец пишет из ${channel.guild ? `канала #${channel.name} (id ${channel.id})` : 'личных сообщений'}. Сейчас ${new Date().toLocaleString('ru-RU')}.`;
  let actions = 0;

  try {
    for (let step = 0; step < MAX_STEPS; step++) {
      const res = await callClaude({ system: [SYSTEM, contextBlock], messages: session.messages, tools: toolDefinitions });
      session.messages.push({ role: 'assistant', content: res.content });

      const toolUses = res.content.filter((b) => b.type === 'tool_use');
      if (res.stop_reason !== 'tool_use' || toolUses.length === 0) {
        const reply = res.content.filter((b) => b.type === 'text').map((b) => b.text).join('\n').trim();
        trimHistory(session.messages);
        return { reply: reply || 'Готово.', actions };
      }

      const toolCtx = { guild };
      const risky = toolUses.filter((t) => isDestructive(t.name, t.input));
      const approved = risky.length === 0 || await ctx.confirm(risky.map((t) => toolLabel(t.name, t.input, toolCtx)));

      const results = [];
      for (const t of toolUses) {
        const label = toolLabel(t.name, t.input, toolCtx);
        if (!approved && risky.includes(t)) {
          ctx.onProgress(`🚫 ${label}`);
          results.push({ type: 'tool_result', tool_use_id: t.id, is_error: true, content: 'Владелец отменил это действие.' });
          continue;
        }
        try {
          const out = await runTool(t.name, t.input, toolCtx);
          if (!READ_ONLY_TOOLS.has(t.name)) actions++;
          ctx.onProgress(`✅ ${label}`);
          results.push({ type: 'tool_result', tool_use_id: t.id, content: JSON.stringify(out) });
        } catch (err) {
          ctx.onProgress(`❌ ${label}: ${err.message}`);
          results.push({ type: 'tool_result', tool_use_id: t.id, is_error: true, content: err.message });
        }
      }
      session.messages.push({ role: 'user', content: results });
    }
    trimHistory(session.messages);
    return { reply: 'Остановился: слишком много шагов подряд. Напиши «продолжай», если нужно доделать.', actions };
  } catch (err) {
    // Откат хода, чтобы в истории не осталось tool_use без tool_result.
    session.messages.splice(startLength);
    throw err;
  }
}
