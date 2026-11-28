import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { config } from './config.js';

const API_URL = 'https://api.anthropic.com/v1/messages';
const PREAMBLE = "You are Claude Code, Anthropic's official CLI for Claude.";
const HTTP_RETRY_DELAYS = [1500, 4000];
const NETWORK_RETRIES = 3;

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// Токен подписки: env CLAUDE_CODE_OAUTH_TOKEN, иначе локальный логин Claude Code
// (файл читается при каждом запросе — CLI сам его продлевает).
function getToken() {
  if (config.oauthToken) return config.oauthToken;
  const file = path.join(os.homedir(), '.claude', '.credentials.json');
  let oauth;
  try {
    oauth = JSON.parse(fs.readFileSync(file, 'utf8')).claudeAiOauth;
  } catch {
    throw new Error('Нет токена Claude: войди в Claude Code или задай CLAUDE_CODE_OAUTH_TOKEN (`claude setup-token`).');
  }
  if (!oauth?.accessToken) throw new Error('В ~/.claude/.credentials.json нет accessToken.');
  if (oauth.expiresAt && oauth.expiresAt <= Date.now()) {
    throw new Error('Токен Claude истёк: открой Claude Code (он обновит токен) или задай CLAUDE_CODE_OAUTH_TOKEN.');
  }
  return oauth.accessToken;
}

/**
 * @param {{ system: string[], messages: object[], tools?: object[] }} req
 * system[0] — статичный промпт (кэшируется), остальные блоки — динамический контекст.
 */
export async function callClaude({ system, messages, tools }) {
  if (!config.claudeEnabled) throw new Error('Claude отключён (CLAUDE_ENABLED=0)');
  const systemBlocks = [
    { type: 'text', text: PREAMBLE },
    ...system.map((text, i) => ({
      type: 'text',
      text,
      ...(i === 0 ? { cache_control: { type: 'ephemeral' } } : {}),
    })),
  ];
  const body = JSON.stringify({ model: config.model, max_tokens: 8192, system: systemBlocks, messages, tools });

  let httpAttempt = 0;
  let netAttempt = 0;
  for (;;) {
    let res;
    try {
      res = await fetch(API_URL, {
        method: 'POST',
        headers: {
          'content-type': 'application/json',
          authorization: `Bearer ${getToken()}`,
          'anthropic-version': '2023-06-01',
          'anthropic-beta': 'oauth-2025-04-20',
        },
        body,
      });
    } catch (err) {
      if (++netAttempt < NETWORK_RETRIES) { await sleep(300); continue; }
      throw new Error(`Сеть недоступна: ${err.message}`);
    }
    if (res.ok) return res.json();

    const text = await res.text();
    if ([429, 500, 502, 503, 529].includes(res.status) && httpAttempt < HTTP_RETRY_DELAYS.length) {
      await sleep(HTTP_RETRY_DELAYS[httpAttempt++]);
      continue;
    }
    throw new Error(`Claude API ${res.status}: ${text.slice(0, 300)}`);
  }
}
