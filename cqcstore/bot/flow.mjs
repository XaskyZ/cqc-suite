/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
import {randomUUID} from 'node:crypto';
import {PRODUCTS,DEMO_ACCOUNT,product,demoLookup,total,createOrder,transition,expireOrders,freshDraft} from '../lib/shop.mjs';

const button=(text,data)=>({text,data});
const money=n=>new Intl.NumberFormat('ru-RU').format(n)+' ₸';
const name=p=>p?.ru??`${p?.base} + ${p?.bonus} 💎`;
const HOME=[button('🏠 Главное меню','home')];
const DEMO='🧪 Тестовый магазин: реальные платежи и выдача отключены. Цены — примеры.';
const STATUS={pending:'⏳ Ожидает тестовой оплаты',paid:'✅ Тестовая оплата отмечена',delivered:'💎 Тестовая выдача завершена',cancelled:'❌ Заказ отменён',expired:'⌛ Срок оплаты истёк'};
const chunks=(rows,n=2)=>Array.from({length:Math.ceil(rows.length/n)},(_,i)=>rows.slice(i*n,i*n+n));
const notice=s=>s.notice?`${s.notice}\n\n`:'';
const validProduct=s=>product(s.draft?.productId);
const currentOrder=s=>s.orders.find(o=>o.id===s.orderId);
const resetConfirmation=s=>{s.draft={...s.draft,id:randomUUID(),account:null,confirmed:false};s.candidate=null;};
const changeDraft=(s,patch)=>{s.draft={...s.draft,...patch,id:randomUUID()};};
const toAccount=(s,origin='checkout')=>{s.screen='account';s.accountOrigin=origin;s.candidate=null;};
const stale=s=>{s.notice='Эта кнопка больше не подходит к текущему шагу. Продолжите с актуального экрана.';};

export function createSession(){return {version:1,draft:freshDraft(randomUUID()),orders:[],accounts:[],screen:'home',category:'all',historyPage:0,orderId:null,candidate:null,accountOrigin:'checkout',notice:''};}

export function render(session,now=Date.now()){
 const s={...session,orders:expireOrders(session.orders,now)};
 const p=validProduct(s),prefix=notice(s);
 switch(s.screen){
  case 'catalog':{
   const items=PRODUCTS.filter(item=>s.category==='all'||item.type===s.category);
   const categoryNames={all:'Все пакеты',diamonds:'Алмазы',passes:'Пропуски',bonus:'Двойной бонус'};
   const note=s.category==='bonus'?'\n\nПраво на двойной бонус зависит от истории пополнений и условий пакета. В демо оно не проверяется.':s.category==='passes'?'\n\nНаграды пропусков выдаются постепенно. Реальные условия ещё сверяются с поставщиком.':'';
   return {text:`${prefix}💎 Mobile Legends · Global\n${categoryNames[s.category]||'Все пакеты'}\n\nВыберите пакет. Цена указана на кнопке.${note}\n\n${DEMO}`,keyboard:[...chunks(items.map(item=>button(`${name(item)} — ${money(item.price)}`,`pick:${item.id}`))),[button('Все','cat:all'),button('Алмазы','cat:diamonds')],[button('Пропуски','cat:passes'),button('×2 Бонус','cat:bonus')],...(p?[[button('Продолжить выбор','product')]]:[]),HOME]};
  }
  case 'product':{
   if(!p)return {text:`${prefix}Сначала выберите пакет.`,keyboard:[[button('💎 Каталог','catalog')],HOME]};
   const controls=[];if(s.draft.quantity>1)controls.push(button('−','qty:-'));if(s.draft.quantity<p.max)controls.push(button('+','qty:+'));
   const desc=p.type==='bonus'?'Двойной бонус зависит от условий первой покупки; в демо право на него не проверяется.':p.type==='passes'?'Награды пропуска выдаются постепенно. Состав и лимиты будут проверены перед запуском.':'Пример пакета из каталога. Реальная доступность пока не проверяется.';
   return {text:`${prefix}💎 ${name(p)}\nMobile Legends · Global\n\nКоличество: ${s.draft.quantity} (максимум ${p.max})\nИтого: ${money(total(s.draft))}\n\n${desc}\n\n${s.draft.confirmed?`Аккаунт: ${s.draft.account.nickname}\n${s.draft.account.uid} (${s.draft.account.zone})`:'Получатель ещё не выбран.'}\n\n${DEMO}`,keyboard:[...(controls.length?[controls]:[]),[button('Продолжить →','next')],...(s.draft.confirmed?[[button('Изменить аккаунт','editaccount')]]:[]),[button('← Другой пакет','catalog'),button('Очистить выбор','clear')],HOME]};
  }
  case 'account':return {text:`${prefix}🎮 Кому пополняем?\n\nНапишите Game ID и Zone ID одним сообщением.\nПример: 123456789 (1234)\n\nОткройте профиль Mobile Legends: Zone ID — число в скобках рядом с ID.\n\n⚠️ Smile One пока не подключён. Реальные аккаунты не проверяются. Для теста нажмите кнопку демо-аккаунта.`,keyboard:[...(s.accounts.length?[[button(`👤 ${s.accounts[0].nickname} · сохранённый`,'saved')]]:[]),[button('🧪 Использовать демо-аккаунт','demo')],[button('← Назад',s.accountOrigin==='accounts'?'accounts':p?'product':'catalog')],HOME]};
  case 'confirm':{
   if(!s.candidate)return {text:'Введите игровой аккаунт заново.',keyboard:[[button('Ввести ID','editaccount')],HOME]};
   const a=s.candidate;return {text:`${prefix}Это ваш аккаунт?\n\n👤 Никнейм: ${a.nickname}\n🆔 Game ID: ${a.uid}\n🌐 Zone ID: ${a.zone}\n\n🧪 Это демонстрационные данные, реальная проверка не выполнялась.\nПосле подтверждения аккаунт сохранится для следующей покупки.`,keyboard:[[button('✅ Да, это мой аккаунт','confirm')],[button('✏️ Изменить ID','editaccount')],[button('← Назад',s.accountOrigin==='accounts'?'accounts':p?'product':'catalog')],HOME]};
  }
  case 'review':{
   if(!p||!s.draft.confirmed||!s.draft.account)return {text:'Выберите пакет и подтвердите получателя.',keyboard:[[button('Продолжить выбор','product')],HOME]};
   const a=s.draft.account;return {text:`${prefix}Проверьте заказ\n\n💎 ${name(p)} × ${s.draft.quantity}\n👤 ${a.nickname}\n🆔 ${a.uid} (${a.zone})\n🌐 Global\n\nИтого: ${money(total(s.draft))}\n\nKaspi Pay пока не подключён. Сейчас можно создать только тестовый заказ без списания денег.\n\n${DEMO}`,keyboard:[[button('Создать тестовый заказ','checkout')],[button('Изменить пакет / количество','product')],[button('Изменить аккаунт','editaccount')],HOME]};
  }
  case 'order':{
   const o=currentOrder(s);if(!o)return {text:'Заказ не найден в вашей истории.',keyboard:[[button('Мои заказы','orders')],HOME]};
   const actions=o.status==='pending'?[[button('🧪 Сымитировать оплату','pay')],[button('Отменить заказ','cancelorder')]]:o.status==='paid'?[[button('🧪 Сымитировать выдачу','deliver')]]:[[button('Повторить покупку','repeat')]];
   return {text:`${prefix}${STATUS[o.status]}\n\n${o.id}\n💎 ${name(product(o.productId))} × ${o.quantity}\n👤 ${o.account.nickname}\n🆔 ${o.account.uid} (${o.account.zone})\nИтого: ${money(o.amount)}\n${o.status==='pending'?`\nСрок тестовой оплаты: ${new Date(o.expiresAt).toLocaleString('ru-RU',{timeZone:'Asia/Qyzylorda',hour:'2-digit',minute:'2-digit',day:'2-digit',month:'2-digit'})}\n`:''}\nЭто демонстрация статусов. Никаких платежей в Kaspi и покупок в Smile One не выполняется.`,keyboard:[...actions,[button('← История заказов','orders')],HOME]};
  }
  case 'orders':{
   const pages=Math.max(1,Math.ceil(s.orders.length/5)),page=Math.min(Math.max(0,s.historyPage||0),pages-1),items=s.orders.slice(page*5,page*5+5);
   return {text:`${prefix}📦 Мои заказы\n\n${items.length?`Страница ${page+1} из ${pages}. Выберите заказ для подробностей.`:'Здесь появится история ваших тестовых пополнений.'}\n\n${DEMO}`,keyboard:[...items.map(o=>[button(`${name(product(o.productId))} · ${money(o.amount)} · ${STATUS[o.status]}`,`order:${o.draftId}`)]),...(pages>1?[[...(page>0?[button('← Раньше',`page:${page-1}`)]:[]),...(page<pages-1?[button('Далее →',`page:${page+1}`)]:[])]]:[]),[button('💎 Каталог','catalog')],HOME]};
  }
  case 'accounts':return {text:`${prefix}👤 Сохранённые аккаунты\n\n${s.accounts.length?s.accounts.map(a=>`${a.nickname}\n${a.uid} (${a.zone})\nДемо-аккаунт`).join('\n\n'):'Сохранённых аккаунтов пока нет.'}\n\nВ этой версии доступен только тестовый игрок.`,keyboard:s.accounts.length?[[button('Выбрать аккаунт','usesaved')],[button('Удалить сохранённый','deleteaccount')],HOME]:[[button('Добавить аккаунт','addaccount')],HOME]};
  case 'deleteaccount':return {text:'Удалить сохранённый демо-аккаунт?\n\nСозданные заказы останутся в истории.',keyboard:[[button('Да, удалить','deleteconfirm')],[button('Нет, оставить','accounts')],HOME]};
  case 'help':return {text:`${prefix}Помощь\n\n1. Выберите пакет и количество.\n2. Укажите Game ID и Zone ID, затем подтвердите никнейм.\n3. Проверьте сумму и создайте тестовый заказ.\n\nГде взять ID: профиль игры → число ID и Zone ID в скобках.\n\nДля теста: 123456789 (1234), Nova Player. Для других ID реальная проверка пока недоступна.\n\nKaspi и выдача Smile One не подключены. Двойной бонус и ограничения пропусков не проверяются. Контакт поддержки ещё не задан.\n\nКоманды: /start, /shop, /orders, /accounts, /help, /cancel.`,keyboard:[[button('💎 Каталог','catalog')],HOME]};
  default:return {text:`${prefix}💎 MLBB Store\n\nАлмазы для следующей победы.\nВыберите пакет, подтвердите аккаунт и следите за заказом.\n\n${DEMO}\n\nРаботает тестовый сценарий в Telegram. История этого бота пока не синхронизируется с веб-прототипом.`,keyboard:[[button('💎 Купить алмазы','catalog')],...(p?[[button('Продолжить выбор','product')]]:[]),[button('📦 Мои заказы','orders'),button('👤 Аккаунты','accounts')],[button('💬 Помощь','help')]]};
 }
}

export function handleEvent(session,event,now=Date.now()){
 const s=structuredClone(session||createSession());s.orders=expireOrders(s.orders,now);s.notice='';
 const output=()=>({session:s,view:render(s,now)});
 const text=typeof event?.text==='string'?event.text.trim():'';
 if(event?.type==='command'||(event?.type==='text'&&text.startsWith('/'))){
  const command=text.split(/\s/)[0].split('@')[0].toLowerCase();
  const screens={'/start':'home','/shop':'catalog','/orders':'orders','/accounts':'accounts','/help':'help','/cancel':'home'};
  if(Object.hasOwn(screens,command)){s.screen=screens[command];s.candidate=null;s.historyPage=0;if(command==='/cancel')s.notice='Текущий шаг закрыт. Выбор и история сохранены; оплаченный заказ не отменяется.';}
  else{s.notice='Неизвестная команда. Используйте /start, /shop, /orders, /accounts, /help или /cancel.';}
  return output();
 }
 if(event?.type==='text'){
  if(s.screen!=='account'){s.notice='Выберите действие кнопками. Чтобы начать, отправьте /start.';return output();}
  resetConfirmation(s);
  try{s.candidate=demoLookup(text);s.screen='confirm';}catch(e){s.notice=e.message==='INVALID_ACCOUNT'?'Введите числовой Game ID и Zone ID. Пример: 123456789 (1234).':'Проверка реальных аккаунтов ещё не подключена. Для демонстрации используйте 123456789 (1234).';}
  return output();
 }
 if(event?.type!=='callback'||typeof event.data!=='string')return output();
 const data=event.data;
 const globalScreens={home:'home',catalog:'catalog',orders:'orders',accounts:'accounts',help:'help'};
 if(Object.hasOwn(globalScreens,data)){s.screen=globalScreens[data];s.candidate=null;if(data==='orders')s.historyPage=0;return output();}
 if(data.startsWith('cat:')){const cat=data.slice(4);if(s.screen==='catalog'&&['all','diamonds','passes','bonus'].includes(cat))s.category=cat;else stale(s);return output();}
 if(data.startsWith('pick:')){const p=product(data.slice(5));if(s.screen==='catalog'&&p){changeDraft(s,{productId:p.id,quantity:1});s.screen='product';}else stale(s);return output();}
 if(data==='product'){if(validProduct(s))s.screen='product';else{s.screen='catalog';s.notice='Сначала выберите пакет.';}s.candidate=null;return output();}
 if(data==='clear'){if(s.screen==='product'){changeDraft(s,{productId:null,quantity:1});s.screen='catalog';}else stale(s);return output();}
 if(data==='qty:+'||data==='qty:-'){const p=validProduct(s);if(s.screen==='product'&&p){changeDraft(s,{quantity:Math.max(1,Math.min(p.max,s.draft.quantity+(data==='qty:+'?1:-1)))});}else stale(s);return output();}
 if(data==='next'){if(s.screen==='product'&&validProduct(s)){if(s.draft.confirmed&&s.draft.account)s.screen='review';else toAccount(s);}else stale(s);return output();}
 if(data==='editaccount'){if(['product','account','confirm','review'].includes(s.screen)){const origin=['product','review'].includes(s.screen)?'checkout':s.accountOrigin||'checkout';resetConfirmation(s);toAccount(s,origin);}else stale(s);return output();}
 if(data==='addaccount'){if(s.screen==='accounts'){resetConfirmation(s);toAccount(s,'accounts');}else stale(s);return output();}
 if(data==='demo'||data==='saved'){if(s.screen==='account'&&(data==='demo'||s.accounts.length)){resetConfirmation(s);s.candidate=demoLookup(DEMO_ACCOUNT.uid,DEMO_ACCOUNT.zone);s.screen='confirm';}else stale(s);return output();}
 if(data==='usesaved'){if(s.screen==='accounts'&&s.accounts.length){resetConfirmation(s);s.candidate=demoLookup(s.accounts[0].uid,s.accounts[0].zone);s.accountOrigin='checkout';s.screen='confirm';}else stale(s);return output();}
 if(data==='confirm'){if(s.screen==='confirm'&&s.candidate){const a=demoLookup(s.candidate.uid,s.candidate.zone);changeDraft(s,{account:{...a},confirmed:true});s.accounts=[{...a}];s.candidate=null;if(s.accountOrigin==='accounts'){s.screen='accounts';s.notice='Аккаунт сохранён.';}else{s.screen=validProduct(s)?'review':'catalog';}}else stale(s);return output();}
 if(data==='checkout'){if(s.screen==='review'){try{const result=createOrder(s.orders,s.draft,now);s.orders=result.orders;s.orderId=result.order.id;s.screen='order';}catch{s.notice='Не удалось оформить: выберите пакет и заново подтвердите аккаунт.';}}else stale(s);return output();}
 if(data.startsWith('order:')){if(s.screen==='orders'){const o=s.orders.find(o=>o.draftId===data.slice(6));if(o){s.orderId=o.id;s.screen='order';}else s.notice='Заказ не найден в вашей истории.';}else stale(s);return output();}
 if(data.startsWith('page:')){const page=Number(data.slice(5));if(s.screen==='orders'&&Number.isInteger(page)&&page>=0&&page<Math.max(1,Math.ceil(s.orders.length/5)))s.historyPage=page;else stale(s);return output();}
 if(['pay','deliver','cancelorder'].includes(data)){const o=currentOrder(s),eventName={pay:'pay',deliver:'deliver',cancelorder:'cancel'}[data];if(s.screen==='order'&&o){s.orders=s.orders.map(item=>item.id===o.id?transition(item,eventName,now):item);}else stale(s);return output();}
 if(data==='repeat'){const o=currentOrder(s);if(s.screen==='order'&&o&&['delivered','cancelled','expired'].includes(o.status)){s.draft={...freshDraft(randomUUID()),productId:o.productId,quantity:o.quantity};s.screen='product';s.candidate=null;s.accountOrigin='checkout';}else stale(s);return output();}
 if(data==='deleteaccount'){if(s.screen==='accounts'&&s.accounts.length)s.screen='deleteaccount';else stale(s);return output();}
 if(data==='deleteconfirm'){if(s.screen==='deleteaccount'){s.accounts=[];s.screen='accounts';s.notice='Сохранённый аккаунт удалён. История заказов сохранена.';}else stale(s);return output();}
 stale(s);return output();
}
