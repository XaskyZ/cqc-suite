/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
import test from 'node:test';
import assert from 'node:assert/strict';
import { EventEmitter } from 'node:events';
import { Collection, ChannelType, Events, PermissionFlagsBits } from 'discord.js';
import { publicationChannels } from '../src/publication-channels.js';
import { buildTicketPanel, registerTickets } from '../src/tickets.js';

test('explicit destination moves a feed to CQC without posting into the matching Phoenix channel', () => {
  const old={id:'old',name:'патчи-mlbb'}, next={id:'new',name:'патчи-mlbb'};
  const client={guilds:{cache:new Collection([['phoenix',{channels:{cache:new Collection([['old',old]])}}],['cqc',{channels:{cache:new Collection([['new',next]])}}]])}};
  const matches=c=>c.name.includes('патчи');
  assert.deepEqual(publicationChannels(client,['new','new'],matches),[next]);
  assert.deepEqual(publicationChannels(client,['missing'],matches),[]);
  assert.deepEqual(publicationChannels(client,[],matches),[old,next]);
});

test('existing ticket panel keeps its four entry points and adds a valid suggestion button', () => {
  const panel=buildTicketPanel();
  const row=panel.components[0].toJSON();
  assert.equal(row.components.length,5);
  assert.deepEqual(new Set(row.components.map(b=>b.custom_id)),new Set(['ticket:open:suggestion','ticket:open:apply','ticket:open:report','ticket:open:anon','ticket:open:question']));
  assert.ok(panel.embeds[0].toJSON().description.includes('Предложить идею'));
});

test('suggestion button opens a form and submission creates an author-only ticket', async () => {
  const client=new EventEmitter(); registerTickets(client);
  const handler=client.listeners(Events.InteractionCreate)[0];
  let modal, creation, posted, reply;
  const guild={id:'guild',channels:{cache:new Collection([['cat',{id:'cat',name:'🎫 Тикеты',type:ChannelType.GuildCategory}]]),create:async input=>{
    creation=input;
    return {id:'ticket',toString:()=>'<#ticket>',send:async payload=>{posted=payload;}};
  }}};
  const user={id:'author',username:'tester',displayAvatarURL:()=>null,toString:()=>'<@author>'};
  await handler({customId:'ticket:open:suggestion',inGuild:()=>true,isButton:()=>true,guild,user,showModal:async m=>{modal=m.toJSON();}});
  assert.equal(modal.custom_id,'ticket:submit:suggestion');
  assert.equal(modal.components.length,3);
  await handler({customId:'ticket:submit:suggestion',inGuild:()=>true,isButton:()=>false,isModalSubmit:()=>true,guild,user,fields:{getTextInputValue:id=>({topic:'Расписание праков',details:'Предлагаю общий календарь.',example:''}[id])},deferReply:async()=>{},editReply:async text=>{reply=text;}});
  assert.equal(creation.topic,'ticket:suggestion:author');
  assert.ok(creation.permissionOverwrites.find(o=>o.id==='guild').deny.includes(PermissionFlagsBits.ViewChannel));
  assert.ok(creation.permissionOverwrites.find(o=>o.id==='author').allow.includes(PermissionFlagsBits.ViewChannel));
  assert.equal(creation.permissionOverwrites.length,2);
  assert.equal(posted.embeds[0].toJSON().fields[0].value,'Расписание праков');
  assert.equal(posted.components[0].toJSON().components[0].custom_id,'ticket:close');
  assert.equal(reply,'✅ Тикет создан: <#ticket>');
});

test('opening an existing suggestion points to the same ticket instead of another form', async () => {
  const client=new EventEmitter(); registerTickets(client);
  const handler=client.listeners(Events.InteractionCreate)[0];
  let reply,shown=false;
  const ticket={id:'existing',topic:'ticket:suggestion:author',toString:()=>'<#existing>'};
  await handler({customId:'ticket:open:suggestion',inGuild:()=>true,isButton:()=>true,user:{id:'author'},guild:{channels:{cache:new Collection([['existing',ticket]])}},reply:async value=>{reply=value;},showModal:async()=>{shown=true;}});
  assert.equal(shown,false);
  assert.match(reply.content,/<#existing>/);
});

test('closing a Cyrillic ticket uploads a UTF-8 BOM and preserves text and emoji', async (t) => {
  const timers=[];
  t.mock.method(globalThis,'setTimeout',(fn,delay)=>{timers.push({fn,delay});return 1;});
  const client=new EventEmitter();registerTickets(client);
  const handler=client.listeners(Events.InteractionCreate)[0];
  let logged;
  const logs={id:'logs',type:ChannelType.GuildText,name:'📋・логи',send:async payload=>{logged=payload;}};
  const message={createdTimestamp:Date.UTC(2026,10,5,14,21,44),author:{username:'Робофеникс'},content:'Тикет открыт — можешь прикрепить скриншоты.',embeds:[{title:'💡 Предложение',fields:[{name:'Идея',value:'Расписание праков'}]}],attachments:new Collection()};
  const channel={name:'идея-дмитрий',topic:'ticket:suggestion:author',messages:{fetch:async()=>new Collection([['message',message]])},delete:async()=>{}};
  await handler({customId:'ticket:close',inGuild:()=>true,isButton:()=>true,channel,member:{id:'author',toString:()=>'<@author>'},guild:{channels:{cache:new Collection([['logs',logs]])}},reply:async()=>{}});
  const bytes=logged.files[0].attachment;
  assert.ok(Buffer.isBuffer(bytes));
  assert.deepEqual([...bytes.subarray(0,3)],[0xef,0xbb,0xbf]);
  const decoded=new TextDecoder('utf-8',{fatal:true}).decode(bytes);
  assert.ok(decoded.includes('Робофеникс: Тикет открыт — можешь прикрепить скриншоты.'));
  assert.ok(decoded.includes('💡 Предложение | Идея: Расписание праков'));
  assert.equal(timers.length,1);
  assert.equal(timers[0].delay,5000);
});
