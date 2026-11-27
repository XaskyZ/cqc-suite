/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
import test from 'node:test';
import assert from 'node:assert/strict';
import {mkdtemp,readFile,rm} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join,resolve,sep} from 'node:path';
import {decodeUpdate,keyboard,callbackAction,atomicWrite,acquireLock,runBot,TelegramError} from '../bot/telegram.mjs';

const identity={id:999,username:'test_demo_bot'};
const view={text:'Demo menu',keyboard:[[{text:'Open',data:'open'}]]};
const message=(updateId,userId=101,text='/start')=>({update_id:updateId,message:{message_id:updateId,chat:{id:userId,type:'private'},from:{id:userId,is_bot:false},text}});
const callback=(updateId=2,userId=101,data='1|open',messageId=10)=>({update_id:updateId,callback_query:{id:'callback-'+updateId,from:{id:userId,is_bot:false},data,message:{message_id:messageId,chat:{id:userId,type:'private'},from:{id:999,is_bot:true}}}});
async function tempState(t){
 const root=resolve(tmpdir());const directory=await mkdtemp(join(root,'mlbb-transport-test-'));
 t.after(async()=>{const target=resolve(directory);assert.ok(target.startsWith(root+sep)&&target.slice(root.length+1).startsWith('mlbb-transport-test-'));await rm(target,{recursive:true,force:true});});
 return join(directory,'state.json');
}
const makeFlow=()=>({calls:[],createSession(){return {count:0,events:[]};},handleEvent(session,event){this.calls.push(event);return {session:{count:session.count+1,events:[...session.events,event.text||event.data]},view};}});

test('private updates bind sender to their own chat; commands target this bot',()=>{
 assert.deepEqual(decodeUpdate(message(1),identity.id,identity.username),{userId:'101',chatId:101,type:'command',text:'/start'});
 assert.equal(decodeUpdate(message(1,101,'/start@another_bot'),identity.id,identity.username),null);
 assert.equal(decodeUpdate(message(1,101,'/SHOP@Test_Demo_Bot value'),identity.id,identity.username).text,'/shop');
 const group=message(1);group.message.chat.type='group';assert.equal(decodeUpdate(group,999,identity.username),null);
 const other=message(1);other.message.from.id=102;assert.equal(decodeUpdate(other,999,identity.username),null);
 const bot=message(1);bot.message.from.is_bot=true;assert.equal(decodeUpdate(bot,999,identity.username),null);
});

test('callback must originate from this bot in sender private chat',()=>{
 const update=callback();assert.equal(decodeUpdate(update,999,identity.username).type,'callback');
 update.callback_query.message.from.id=777;assert.equal(decodeUpdate(update,999,identity.username),null);
 update.callback_query.message.from.id=999;update.callback_query.from.id=102;assert.equal(decodeUpdate(update,999,identity.username),null);
});

test('callback guard binds message, exact revision, and allowed button data',()=>{
 const record={messageId:10,revision:1,view};const event={messageId:10,data:'1|open'};
 assert.equal(callbackAction(event,record),'open');
 for(const changed of [{messageId:9},{data:'0|open'},{data:'01|open'},{data:'1|pay'},{data:'1|__proto__'},{data:'open'}])assert.equal(callbackAction({...event,...changed},record),null);
 assert.equal(callbackAction(event,null),null);
});

test('inline keyboard enforces UTF-8 Telegram callback limit',()=>{
 const sixtyFour={text:'ok',keyboard:[[{text:'x',data:'a'.repeat(62)}]]};
 assert.equal(Buffer.byteLength(keyboard(sixtyFour,1).inline_keyboard[0][0].callback_data),64);
 assert.throws(()=>keyboard({text:'ok',keyboard:[[{text:'x',data:'a'.repeat(63)}]]},1));
 assert.throws(()=>keyboard({text:'ok',keyboard:[[{text:'x',data:'💎'.repeat(16)}]]},1));
 assert.throws(()=>keyboard({text:'x'.repeat(4097),keyboard:[]},1));
 assert.throws(()=>keyboard(view,0));
});

test('atomic state replacement and exclusive local lock',async t=>{
 const statePath=await tempState(t);await atomicWrite(statePath,{count:1});await atomicWrite(statePath,{count:2});
 assert.deepEqual(JSON.parse(await readFile(statePath,'utf8')),{count:2});
 const unlock=await acquireLock(statePath+'.lock');await assert.rejects(acquireLock(statePath+'.lock'),/already running/);await unlock();
 const unlockAgain=await acquireLock(statePath+'.lock');await unlockAgain();
});

test('polling ignores duplicate updates and keeps separate user sessions',async t=>{
 const statePath=await tempState(t);const controller=new AbortController();const flow=makeFlow();let polls=0;const sent=[];
 const api=async(method,payload)=>{
  if(method==='getUpdates'){if(polls++===0)return [message(1,101),message(1,101),message(2,202),message(3,101,'hello')];controller.abort();return [];}
  if(method==='sendMessage'){sent.push(payload);return {message_id:10+sent.length};}
  throw new Error('Unexpected mocked method '+method);
 };
 await runBot({api,flow,statePath,signal:controller.signal,identity,log:()=>{}});
 const state=JSON.parse(await readFile(statePath,'utf8'));
 assert.equal(flow.calls.length,3);assert.equal(sent.length,3);assert.equal(state.users['101'].session.count,2);assert.equal(state.users['202'].session.count,1);assert.equal(state.nextOffset,4);assert.equal(state.outbox,null);
});

test('stale and forged buttons are acknowledged without running business action',async t=>{
 const statePath=await tempState(t);const controller=new AbortController();const flow=makeFlow();let polls=0;const acknowledgements=[];
 const api=async(method,payload)=>{
  if(method==='getUpdates'){if(polls++===0)return [message(1),callback(2,101,'0|open',10),callback(3,101,'1|pay',10),callback(4,101,'1|open',99),callback(5,101,'1|open',10)];controller.abort();return [];}
  if(method==='sendMessage')return {message_id:10};
  if(method==='editMessageText')return {message_id:payload.message_id};
  if(method==='answerCallbackQuery'){acknowledgements.push(payload);return true;}
  throw new Error('Unexpected mocked method '+method);
 };
 await runBot({api,flow,statePath,signal:controller.signal,identity,log:()=>{}});
 assert.equal(flow.calls.length,2);assert.equal(acknowledgements.length,4);assert.equal(acknowledgements.filter(a=>a.text).length,3);
 const state=JSON.parse(await readFile(statePath,'utf8'));assert.equal(state.users['101'].revision,2);
});

test('persisted outbox replays reply after restart without repeating order mutation',async t=>{
 const statePath=await tempState(t);const first=makeFlow();
 const failingApi=async method=>{if(method==='getUpdates')return [message(10)];if(method==='sendMessage')throw new Error('simulated crash after state commit');throw new Error('Unexpected method');};
 await assert.rejects(runBot({api:failingApi,flow:first,statePath,identity,log:()=>{}}),/state or handler error/);
 const before=JSON.parse(await readFile(statePath,'utf8'));assert.equal(before.nextOffset,11);assert.ok(before.outbox);assert.equal(first.calls.length,1);
 const second=makeFlow();const controller=new AbortController();let replies=0;
 const api=async(method,payload)=>{if(method==='sendMessage'){replies++;return {message_id:55};}if(method==='getUpdates'){assert.equal(payload.offset,11);controller.abort();return [];}throw new Error('Unexpected method');};
 await runBot({api,flow:second,statePath,identity,signal:controller.signal,log:()=>{}});
 const after=JSON.parse(await readFile(statePath,'utf8'));assert.equal(replies,1);assert.equal(second.calls.length,0);assert.equal(after.users['101'].session.count,1);assert.equal(after.users['101'].messageId,55);assert.equal(after.outbox,null);
});

test('409 conflict stops instead of competing for polling',async t=>{
 const statePath=await tempState(t);let requests=0;
 const api=async()=>{requests++;throw new TelegramError('getUpdates',409);};
 await assert.rejects(runBot({api,flow:makeFlow(),statePath,identity,log:()=>{}}),/connection unavailable/);assert.equal(requests,1);
});

test('invalid state is preserved and never reset to an empty history',async t=>{
 const statePath=await tempState(t);await atomicWrite(statePath,{version:1,botId:888,nextOffset:1,users:{}});let requests=0;
 await assert.rejects(runBot({api:async()=>{requests++;},flow:makeFlow(),statePath,identity,log:()=>{}}),/refused to overwrite/);
 assert.equal(requests,0);assert.equal(JSON.parse(await readFile(statePath,'utf8')).botId,888);
});
