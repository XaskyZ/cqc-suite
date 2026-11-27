/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
export const PRODUCTS = [
  { id:'weekly', ru:'Алмазный пропуск', kz:'Алмас абонементі', base:220, bonus:0, price:728, type:'passes', max:1, tag:'7 дней', detail:'Награды выдаются в течение 7 дней. Состав и лимиты перед запуском сверяются со Smile One.' },
  { id:'twilight', ru:'Сумеречный пропуск', kz:'Ымырт абонементі', base:0, bonus:0, price:3853, type:'passes', max:1, tag:'Пропуск', detail:'Условия получения наград и доступность проверяются перед запуском продаж.' },
  { id:'d55', base:50, bonus:5, price:374, type:'diamonds', max:5 },
  { id:'d86', base:78, bonus:8, price:589, type:'diamonds', max:5 },
  { id:'d172', base:156, bonus:16, price:1168, type:'diamonds', max:5 },
  { id:'d257', base:234, bonus:23, price:1699, type:'diamonds', max:5 },
  { id:'d344', base:312, bonus:32, price:2288, type:'diamonds', max:5 },
  { id:'d706', base:625, bonus:81, price:4594, type:'diamonds', max:5 },
  { id:'d2195', base:1860, bonus:335, price:13907, type:'diamonds', max:5 },
  { id:'b100', base:50, bonus:50, price:374, type:'bonus', max:1 },
  { id:'b300', base:150, bonus:150, price:1120, type:'bonus', max:1 },
  { id:'b500', base:250, bonus:250, price:1795, type:'bonus', max:1 },
  { id:'b1000', base:500, bonus:500, price:3685, type:'bonus', max:1 },
];
export const DEMO_ACCOUNT = { uid:'123456789', zone:'1234', nickname:'Nova Player', label:'Демо-аккаунт' };
export function product(id) { return PRODUCTS.find(p=>p.id===id); }
export function parseAccount(input,zone='') {
 const text=String(input).trim();
 const combined=text.match(/^(\d+)\s*(?:\((\d+)\)|\s+(\d+))$/);
 const uid=combined?combined[1]:text;
 const server=combined?(combined[2]||combined[3]):String(zone).trim();
 if(combined&&String(zone).trim()&&String(zone).trim()!==server) throw new Error('INVALID_ACCOUNT');
 if(!/^\d{1,30}$/.test(uid)||!/^\d{1,10}$/.test(server)||/^0+$/.test(uid)||/^0+$/.test(server)) throw new Error('INVALID_ACCOUNT');
 return {uid,zone:server};
}
export function demoLookup(input,zone) {
 const a=parseAccount(input,zone);
 if(a.uid!==DEMO_ACCOUNT.uid||a.zone!==DEMO_ACCOUNT.zone) throw new Error('LOOKUP_NOT_CONNECTED');
 return {...DEMO_ACCOUNT};
}
export function total(draft) {
 const p=product(draft?.productId);
 if(!p||!Number.isInteger(draft.quantity)||draft.quantity<1||draft.quantity>p.max) throw new Error('INVALID_SELECTION');
 return p.price*draft.quantity;
}
export function createOrder(orders,draft,now=Date.now()) {
 if(!draft||typeof draft.id!=='string'||!/^[A-Za-z0-9-]{8,80}$/.test(draft.id)||!Number.isSafeInteger(now)||now<0) throw new Error('INVALID_DRAFT');
 const existing=orders.find(o=>o.draftId===draft.id);
 if(existing) return {orders,order:existing};
 const amount=total(draft);
 if(!draft.account||draft.confirmed!==true) throw new Error('ACCOUNT_NOT_CONFIRMED');
 const account=demoLookup(draft.account.uid,draft.account.zone);
 if(draft.region!=='global') throw new Error('REGION_UNAVAILABLE');
 const order={id:'DEMO-'+draft.id,draftId:draft.id,productId:draft.productId,quantity:draft.quantity,account:{...account},amount,currency:'KZT',status:'pending',createdAt:now,expiresAt:now+15*60*1000,demo:true};
 return {orders:[order,...orders],order};
}
export function transition(order,event,now=Date.now()) {
 if(order?.demo!==true) throw new Error('DEMO_ONLY');
 if(order.status==='pending'&&now>=order.expiresAt) return {...order,status:'expired'};
 const next={pending:{pay:'paid',cancel:'cancelled'},paid:{deliver:'delivered'}};
 const events=Object.hasOwn(next,order.status)?next[order.status]:null;
 const status=events&&Object.hasOwn(events,event)?events[event]:null;
 return status?{...order,status}:order;
}
export function expireOrders(orders,now=Date.now()) {return orders.map(o=>o.status==='pending'&&now>=o.expiresAt?{...o,status:'expired'}:o);}
export function freshDraft(id) {return {id,productId:null,quantity:1,account:null,confirmed:false,region:'global'};}
export function loadSnapshot(raw) {
 try {const s=JSON.parse(raw);if(!s||s.version!==1||!Array.isArray(s.orders)||!Array.isArray(s.accounts))return null;
 const seen=new Set();
 const orders=s.orders.filter(o=>{
  if(!o||o.demo!==true||typeof o.draftId!=='string'||!/^[A-Za-z0-9-]{8,80}$/.test(o.draftId)||o.id!=='DEMO-'+o.draftId||seen.has(o.draftId)||!product(o.productId)||o.currency!=='KZT'||!Number.isInteger(o.amount)||o.amount<=0||!Number.isSafeInteger(o.createdAt)||o.createdAt<0||!Number.isSafeInteger(o.expiresAt)||o.expiresAt!==o.createdAt+15*60*1000||!['pending','paid','delivered','cancelled','expired'].includes(o.status)||o.account?.uid!==DEMO_ACCOUNT.uid||o.account?.zone!==DEMO_ACCOUNT.zone||!Number.isInteger(o.quantity)||o.quantity<1||o.quantity>product(o.productId).max||o.amount!==product(o.productId).price*o.quantity)return false;
  seen.add(o.draftId);return true;
 }).map(o=>({id:o.id,draftId:o.draftId,productId:o.productId,quantity:o.quantity,account:{...DEMO_ACCOUNT},amount:o.amount,currency:'KZT',status:o.status,createdAt:o.createdAt,expiresAt:o.expiresAt,demo:true}));
 const accounts=s.accounts.filter(a=>a&&a.uid===DEMO_ACCOUNT.uid&&a.zone===DEMO_ACCOUNT.zone&&typeof a.label==='string').slice(0,1).map(a=>({...DEMO_ACCOUNT,label:a.label.trim().slice(0,30)||DEMO_ACCOUNT.label}));
 return {orders:expireOrders(orders),accounts};}catch{return null;}
}
