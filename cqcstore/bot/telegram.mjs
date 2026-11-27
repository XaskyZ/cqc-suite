/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
import {readFile,writeFile,rename,mkdir,open,unlink} from 'node:fs/promises';
import {resolve,dirname} from 'node:path';
import {fileURLToPath} from 'node:url';

export class TelegramError extends Error {
 constructor(method,code,kind='request',retryAfter=0){super(`Telegram ${method}: ${code} (${kind})`);this.code=code;this.kind=kind;this.retryAfter=retryAfter;}
}
export function apiClient(token){
 if(!/^\d+:[A-Za-z0-9_-]+$/.test(token||''))throw new Error('TELEGRAM_BOT_TOKEN missing or invalid');
 return async function api(method,payload={}){
  let response;
  try{response=await fetch(`https://api.telegram.org/bot${token}/${method}`,{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify(payload),signal:AbortSignal.timeout(method==='getUpdates'?40000:15000)});}catch{throw new TelegramError(method,0,'network');}
  let data;try{data=await response.json();}catch{throw new TelegramError(method,response.status,'invalid-response');}
  if(!data.ok){const desc=data.description||'';const kind=desc.includes('message is not modified')?'not-modified':desc.includes('message to edit not found')||desc.includes("message can't be edited")?'not-editable':'request';throw new TelegramError(method,data.error_code||response.status,kind,Number(data.parameters?.retry_after)||0);}
  return data.result;
 };
}
export function decodeUpdate(update,botId,username){
 const q=update.callback_query;const message=q?.message||update.message;const from=q?.from||message?.from;
 if(!Number.isSafeInteger(update.update_id)||!message||message.chat?.type!=='private'||!Number.isSafeInteger(from?.id)||from.is_bot||from.id!==message.chat.id)return null;
 if(q){if(message.from?.id!==botId||!Number.isSafeInteger(message.message_id)||typeof q.data!=='string'||typeof q.id!=='string')return null;
  return {userId:String(from.id),chatId:message.chat.id,callbackId:q.id,messageId:message.message_id,data:q.data,type:'callback'};
 }
 const text=typeof message.text==='string'?message.text.trim():'';
 if(text.startsWith('/')){const word=text.split(/\s/)[0];const [command,target]=word.split('@');if(target&&target.toLowerCase()!==username.toLowerCase())return null;return {userId:String(from.id),chatId:message.chat.id,type:'command',text:command.toLowerCase()};}
 return {userId:String(from.id),chatId:message.chat.id,type:'text',text};
}
export function keyboard(view,revision){
 if(!Number.isSafeInteger(revision)||revision<1||typeof view.text!=='string'||view.text.length>4096)throw new Error('Invalid bot view');
 return {inline_keyboard:(view.keyboard||[]).map(row=>row.map(button=>{
  const callback_data=revision.toString(36)+'|'+button.data;
  if(typeof button.text!=='string'||!button.text||typeof button.data!=='string'||Buffer.byteLength(callback_data,'utf8')>64)throw new Error('Invalid callback button');
  return {text:button.text,callback_data};
 }))};
}
export function callbackAction(event,record){
 if(!record||record.messageId!==event.messageId||typeof event.data!=='string')return null;
 const separator=event.data.indexOf('|');if(separator<1)return null;
 if(event.data.slice(0,separator)!==record.revision.toString(36))return null;
 const data=event.data.slice(separator+1);
 return record.view?.keyboard?.flat().some(b=>b.data===data)?data:null;
}
export async function atomicWrite(path,value){
 await mkdir(dirname(path),{recursive:true});const temp=path+`.tmp-${process.pid}`;
 const handle=await open(temp,'w',0o600);
 try{await handle.writeFile(JSON.stringify(value),{encoding:'utf8'});await handle.sync();}finally{await handle.close();}
 await rename(temp,path);
}
export async function acquireLock(path){
 await mkdir(dirname(path),{recursive:true});
 async function claim(){const handle=await open(path,'wx',0o600);await handle.writeFile(String(process.pid));await handle.close();}
 try{await claim();}catch(error){
  if(error.code!=='EEXIST')throw error;
  const pid=Number(await readFile(path,'utf8'));let alive=true;
  try{if(!Number.isSafeInteger(pid)||pid<=0)throw new Error('Invalid lock file');process.kill(pid,0);}catch(e){if(e.code==='ESRCH')alive=false;else throw new Error('Bot lock exists; inspect local process before restarting');}
  if(alive)throw new Error('Bot already running locally');
  await unlink(path);await claim();
 }
 return async()=>{try{if((await readFile(path,'utf8')).trim()===String(process.pid))await unlink(path);}catch{}};
}
export function retryDelay(error,failures){return Number.isFinite(error.retryAfter)&&error.retryAfter>0?Math.ceil(error.retryAfter)*1000:Math.min(30000,1000*2**Math.min(failures,4));}
const sleep=(ms,signal)=>new Promise(resolve=>{if(signal?.aborted){resolve();return;}const finish=()=>{clearTimeout(timer);signal?.removeEventListener('abort',finish);resolve();};const timer=setTimeout(finish,ms);signal?.addEventListener('abort',finish,{once:true});});

export async function runBot({api,flow,statePath,signal,log=console.log,identity}){
 let state;
 try{state=JSON.parse(await readFile(statePath,'utf8'));if(state.version!==1||state.botId!==identity.id||!Number.isSafeInteger(state.nextOffset)||!state.users||Array.isArray(state.users))throw new Error('Invalid state');}
 catch(error){if(error.code!=='ENOENT')throw new Error('Cannot read bot state; refused to overwrite history');state={version:1,botId:identity.id,nextOffset:0,users:{},outbox:null};}
 async function save(){await atomicWrite(statePath,state);}
 async function acknowledge(callbackId,text){if(!callbackId)return;try{await api('answerCallbackQuery',{callback_query_id:callbackId,...(text?{text}:{} )});}catch(error){if(error.code===401)throw error;}}
 async function deliver(){
  const out=state.outbox;if(!out)return;
  const payload={chat_id:out.chatId,text:out.view.text,reply_markup:keyboard(out.view,out.revision),link_preview_options:{is_disabled:true}};
  let message;
  try{
   if(out.editMessageId){
    try{message=await api('editMessageText',{...payload,message_id:out.editMessageId});}
    catch(error){if(error.kind==='not-modified')message={message_id:out.editMessageId};else if(error.kind==='not-editable')message=await api('sendMessage',payload);else throw error;}
   }else message=await api('sendMessage',payload);
  }catch(error){if(error.code===403){state.outbox=null;await save();log('Reply unavailable: user blocked bot.');return;}throw error;}
  state.users[out.userId].messageId=message.message_id;
  state.outbox=null;await save();
 }
 await save();log(`READY @${identity.username} — demo mode, polling started`);
 let failures=0,connected=false;
 while(!signal?.aborted){
  try{
   await deliver();
   const updates=await api('getUpdates',{offset:state.nextOffset,timeout:25,limit:20,allowed_updates:['message','callback_query']});
   if(!Array.isArray(updates))throw new Error('Unexpected update response');
   if(!connected){log('POLLING_CONFIRMED — Telegram update channel responds.');connected=true;}
   for(const update of updates){
    if(signal?.aborted)break;
    if(!Number.isSafeInteger(update.update_id)||update.update_id<state.nextOffset)continue;
    const event=decodeUpdate(update,identity.id,identity.username);
    if(!event){state.nextOffset=update.update_id+1;await save();continue;}
    const previous=state.users[event.userId];
    let action=event;
    if(event.type==='callback'){
     const data=callbackAction(event,previous);
     if(data===null){await acknowledge(event.callbackId,'Это старое меню. Откройте последнее сообщение или отправьте /start.');state.nextOffset=update.update_id+1;await save();continue;}
     action={type:'callback',data};await acknowledge(event.callbackId);
    }
    const result=flow.handleEvent(previous?.session||flow.createSession(),action);
    const revision=(previous?.revision||0)+1;
    keyboard(result.view,revision);
    state.users[event.userId]={session:result.session,revision,view:result.view,messageId:previous?.messageId||null};
    state.outbox={userId:event.userId,chatId:event.chatId,revision,view:result.view,editMessageId:event.type==='callback'?event.messageId:null};
    state.nextOffset=update.update_id+1;
    await save();await deliver();log(`Handled ${event.type}; saved demo state.`);
   }
   failures=0;
  }catch(error){
   if(error.code===401||error.code===409){log(error.code===409?'STOP: another polling connection or webhook is active.':'STOP: Telegram token no longer accepted.');throw new Error('Telegram connection unavailable');}
   if(!(error instanceof TelegramError))throw new Error('Bot state or handler error; stopped to preserve history');
   failures++;const delay=retryDelay(error,failures);
   log(`Telegram temporarily unavailable (${error.code||'network'}); retry in ${Math.ceil(delay/1000)}s.`);await sleep(delay,signal);
  }
 }
 await save();log('Bot stopped; history saved.');
}

async function main(){
 const root=resolve(dirname(fileURLToPath(import.meta.url)),'..');
 process.loadEnvFile(resolve(root,'.env.bot.local'));
 const api=apiClient(process.env.TELEGRAM_BOT_TOKEN);
 const identity=await api('getMe');const webhook=await api('getWebhookInfo');
 if(webhook.url)throw new Error('Existing webhook detected; no changes made');
 if(process.argv.includes('--check')){console.log(JSON.stringify({valid:true,username:identity.username,webhook_active:false}));return;}
 const directory=resolve(root,'work',`telegram-${identity.id}`);
 const unlock=await acquireLock(resolve(directory,'process.lock'));
 const controller=new AbortController();process.on('SIGINT',()=>controller.abort());process.on('SIGTERM',()=>controller.abort());
 try{
  const flow=await import('./flow.mjs');
  await api('setMyCommands',{commands:[{command:'start',description:'Главное меню'},{command:'shop',description:'Каталог алмазов'},{command:'orders',description:'Мои тестовые заказы'},{command:'accounts',description:'Сохранённые аккаунты'},{command:'help',description:'Помощь и ограничения демо'},{command:'cancel',description:'Прервать ввод и вернуться в меню'}]});
  await runBot({api,flow,statePath:resolve(directory,'state.json'),signal:controller.signal,identity});
 }finally{await unlock();}
}
if(process.argv[1]&&resolve(process.argv[1])===fileURLToPath(import.meta.url))main().catch(error=>{console.error(error instanceof TelegramError?error.message:['Existing webhook detected; no changes made','Bot already running locally','Cannot read bot state; refused to overwrite history','Bot lock exists; inspect local process before restarting','Telegram connection unavailable','Bot state or handler error; stopped to preserve history'].includes(error.message)?error.message:'Bot startup failed. Check local configuration; secrets are not logged.');process.exitCode=1;});
