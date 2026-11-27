/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
// Когда ИИ-агент бота берёт сообщение в работу. Ответ (reply) на сообщение бота Discord считает упоминанием —
// из-за этого «таста» под карточкой профиля превращалась в задачу. Теперь:
//   • ЛС — всегда;
//   • явный пинг <@бот> в тексте — всегда;
//   • ответ на сообщение бота — только если это ответ агента (продолжение разговора), а не карточка/панель/объявление.

const MAX_TRACKED = 500;
const agentMessages = new Set();

/** Запомнить сообщение, которое бот отправил как ответ агента. */
export function trackAgentMessage(id) {
  if (!id) return;
  agentMessages.add(id);
  if (agentMessages.size > MAX_TRACKED) agentMessages.delete(agentMessages.values().next().value);
}

export function shouldHandle({ isDM, content, botId, replyToId }) {
  if (isDM) return true;
  if (new RegExp(`<@!?${botId}>`).test(content ?? '')) return true;
  return Boolean(replyToId && agentMessages.has(replyToId));
}

export const _agentMessages = agentMessages;
