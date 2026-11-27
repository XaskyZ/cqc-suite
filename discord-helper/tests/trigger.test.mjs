/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
import test from 'node:test';
import assert from 'node:assert/strict';
import { shouldHandle, trackAgentMessage, _agentMessages } from '../src/trigger.js';

const BOT = '1555175808291569715';

test('agent answers DMs and explicit pings, ignores replies under cards/panels', () => {
  _agentMessages.clear();
  assert.ok(shouldHandle({ isDM: true, content: 'таста', botId: BOT }));
  assert.ok(shouldHandle({ isDM: false, content: `<@${BOT}> создай канал`, botId: BOT }));
  assert.ok(shouldHandle({ isDM: false, content: `<@!${BOT}> привет`, botId: BOT }));
  // ответ на карточку профиля (не ответ агента) — молчим
  assert.ok(!shouldHandle({ isDM: false, content: 'таста', botId: BOT, replyToId: 'card-msg' }));
  assert.ok(!shouldHandle({ isDM: false, content: 'просто болтаем', botId: BOT }));
});

test('reply to the agent\'s own answer continues the conversation', () => {
  _agentMessages.clear();
  trackAgentMessage('agent-msg');
  assert.ok(shouldHandle({ isDM: false, content: 'а ещё переименуй', botId: BOT, replyToId: 'agent-msg' }));
});
