/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
import {test} from 'node:test';
import assert from 'node:assert/strict';
import {retryDelay} from '../bot/telegram.mjs';
test('honor Telegram retry_after longer than local backoff cap',()=>{assert.equal(retryDelay({retryAfter:60},1),60000);assert.equal(retryDelay({retryAfter:120},2),120000);assert.equal(retryDelay({retryAfter:-1},1),2000);assert.equal(retryDelay({retryAfter:Infinity},100),16000);});
