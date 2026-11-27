/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
(function () {
  'use strict';
  var tg = window.Telegram && window.Telegram.WebApp;
  var app = document.getElementById('app');
  var state = { view: 'catalog', products: [], cart: {}, bonus: {}, useWallet: false, nickChecked: false, qty: 1, game: '', zone: '', order: null, kaspi: '',
    trust: {}, token: '', busy: false, confirmed: false, detailId: '', nick: '' };
  var onMain = null, onBack = null, pollTimer = null, cdTimer = null;
  if (tg) {
    tg.ready(); tg.expand();
    try {
      var light = tg.colorScheme === 'light';
      if (light) document.documentElement.classList.add('light');
      if (tg.setHeaderColor) tg.setHeaderColor(light ? '#f3f3f6' : '#0b0b0d');
      if (tg.setBackgroundColor) tg.setBackgroundColor(light ? '#f3f3f6' : '#0b0b0d');
    } catch (e) {}
  }

  function esc(s) { var d = document.createElement('div'); d.textContent = s == null ? '' : s; return d.innerHTML; }
  function haptic(kind) {
    try {
      if (!tg || !tg.HapticFeedback) return;
      if (kind === 'ok') tg.HapticFeedback.notificationOccurred('success');
      else if (kind === 'err') tg.HapticFeedback.notificationOccurred('error');
      else tg.HapticFeedback.impactOccurred('light');
    } catch (e) {}
  }
  function toast(msg) {
    var t = document.getElementById('toast');
    t.textContent = msg; t.hidden = false;
    setTimeout(function () { t.hidden = true; }, 3000);
  }
  function api(url, body) {
    var o = { method: body === undefined ? 'GET' : 'POST', headers: { 'X-Telegram-Init-Data': tg ? tg.initData : '', 'Content-Type': 'application/json' } };
    if (body !== undefined) o.body = JSON.stringify(body);
    return fetch(url, o).then(function (r) {
      return r.json().then(function (j) {
        if (!r.ok || !j.ok) { var er = new Error(j.error || 'Ошибка'); er.code = j.code || ''; er.status = r.status; throw er; }
        return j;
      });
    });
  }
  function setMain(text, fn) {
    if (!tg) return;
    if (onMain) tg.MainButton.offClick(onMain);
    onMain = fn;
    if (!text) { tg.MainButton.hide(); return; }
    tg.MainButton.setText(text); tg.MainButton.show(); tg.MainButton.onClick(fn);
  }
  function setBack(fn) {
    if (!tg) return;
    if (onBack) tg.BackButton.offClick(onBack);
    onBack = fn;
    if (!fn) { tg.BackButton.hide(); return; }
    tg.BackButton.show(); tg.BackButton.onClick(fn);
  }
  function fail(e) { haptic('err'); toast(e.message || 'Ошибка'); }
  function clearTimers() { clearInterval(pollTimer); clearInterval(cdTimer); pollTimer = cdTimer = null; }
  function go(v) { state.view = v; render(); }
  function uuid() {
    if (window.crypto && crypto.randomUUID) return crypto.randomUUID();
    return 't' + Date.now().toString(36) + Math.random().toString(36).slice(2, 12);
  }
  function splitAccount(gEl, zEl) {
    var m = gEl.value.match(/^\s*(\d+)\s*(?:\(\s*(\d+)\s*\)|[\s:\/|,-]+(\d+))\s*$/);
    if (m) { gEl.value = m[1]; zEl.value = m[2] || m[3]; }
  }
  function trustHtml() {
    var t = state.trust || {};
    var rows = (t.eta ? '<div><b>Срок выдачи:</b> ' + esc(t.eta) + '</div>' : '') +
      (t.refund ? '<div><b>Возврат:</b> ' + esc(t.refund) + '</div>' : '') +
      (t.support ? '<div><b>Поддержка:</b> ' + esc(t.support) + '</div>' : '');
    return rows ? '<div class="card trust">' + rows + '</div>' : '';
  }
  function errorView(e) {
    clearTimers(); setMain(null); setBack(null);
    var h = '<h1>CQC Store</h1><p class="err">' + esc(e.message) + '</p>';
    if (e.code === 'not_linked') h += '<a class="btn" href="/login/" id="lnk">Войти на сайте и привязать Telegram</a>';
    else if (e.code === 'product_unavailable') h += '<button id="retry">Обновить каталог</button>';
    else if (e.code === 'closed') h += '<p class="muted">Магазин пока закрыт. Загляните позже.</p><button id="retry">Обновить</button>';
    else if (e.code === 'no_telegram' || (!tg || !tg.initData) && e.status === 401) h = '<h1>CQC Store</h1><p class="err">Откройте магазин через Telegram-бота</p><a class="btn" href="/store/">Перейти в веб-магазин</a>';
    else if (e.code === 'session' || e.status === 401) h += '<p class="muted">Сессия устарела: закройте и откройте мини‑приложение заново.</p><button id="close">Закрыть</button>';
    else h += '<button id="retry">Повторить</button>';
    app.innerHTML = h;
    var l = document.getElementById('lnk');
    if (l && tg) l.onclick = function (ev) { ev.preventDefault(); tg.openLink(location.origin + '/login/'); };
    var r = document.getElementById('retry'); if (r) r.onclick = function () { location.reload(); };
    var c = document.getElementById('close'); if (c) c.onclick = function () { if (tg) tg.close(); };
  }
  function guarded(btn, fn) {
    if (state.busy) return Promise.reject(new Error('Подождите…'));
    state.busy = true; if (btn) btn.disabled = true;
    var done = function () { state.busy = false; if (btn) btn.disabled = false; };
    return fn().then(function (x) { done(); return x; }, function (e) { done(); throw e; });
  }
  function render() {
    clearTimers();
    var v = state.view;
    if (v === 'catalog') catalog();
    else if (v === 'checkout') checkout();
    else if (v === 'pay') pay();
    else if (v === 'orders') orders();
    else if (v === 'detail') detail();
    else if (v === 'league') league();
    else if (v === 'bonus') bonus();
    else if (v === 'profile') profile();
    drawTabs();
  }
  var TABS = [['catalog', '💎', 'Магазин'], ['orders', '🧾', 'Заказы'], ['league', '🏆', 'Лига'], ['bonus', '🎁', 'Бонусы'], ['profile', '👤', 'Профиль']];
  function tabs() { return ''; }
  function drawTabs() {
    var el = document.getElementById('tabbar');
    if (!el) { el = document.createElement('nav'); el.id = 'tabbar'; document.body.appendChild(el); }
    var main = TABS.some(function (t) { return t[0] === state.view; });
    document.body.classList.toggle('notabs', !main);
    el.innerHTML = TABS.map(function (t) { return '<button class="' + (state.view === t[0] ? 'on' : '') + '" data-go="' + t[0] + '"><i>' + t[1] + '</i>' + t[2] + '</button>'; }).join('');
    el.querySelectorAll('[data-go]').forEach(function (b) { b.onclick = function () { haptic(); go(b.dataset.go); }; });
  }
  function copy(text, msg) {
    if (navigator.clipboard) navigator.clipboard.writeText(text).then(function () { toast(msg); }, function () { toast(text); });
    else toast(text);
  }
  function money(n) { return String(n).replace(/\B(?=(\d{3})+(?!\d))/g, ' ') + ' ₸'; }
  function bindGo() {
    document.querySelectorAll('.bar i[data-w]').forEach(function (e) { e.style.width = e.getAttribute('data-w') + '%'; });  // CSP: no inline style attributes
    app.querySelectorAll('[data-go]').forEach(function (b) { b.onclick = function () { haptic(); go(b.dataset.go); }; });
  }
  function countdown(iso) {
    var el = document.getElementById('cd');
    if (!el || !iso) return;
    var end = Date.parse(iso);
    var tick = function () {
      var sec = Math.max(0, Math.floor((end - Date.now()) / 1000));
      el.textContent = sec === 0 ? 'время истекло' : Math.floor(sec / 60) + ':' + ('0' + (sec % 60)).slice(-2);
      if (sec === 0) clearInterval(cdTimer);
    };
    clearInterval(cdTimer);
    cdTimer = setInterval(tick, 1000); tick();
  }
  function openOrder(id) { state.detailId = id; go('detail'); }

  function cartLines() {
    return state.products.filter(function (p) { return state.cart[p.id]; }).map(function (p) { return { p: p, q: state.cart[p.id] }; });
  }
  function cartTotal() { return cartLines().reduce(function (t, l) { return t + l.p.price * l.q; }, 0); }
  function cartCount() { return cartLines().reduce(function (t, l) { return t + l.q; }, 0); }
  function bonusOf(s) { return { wallet: s.wallet, coupon: s.coupon, referral: s.referral, tier: s.tier, accounts: s.accounts }; }
  function refreshBonus() {
    api('/store/app/api/session/').then(function (s) { state.bonus = bonusOf(s); }).catch(function () {});
  }
  var SECTIONS = [['passes', 'Пропуски и наборы'], ['bonus', 'Двойные алмазы'], ['diamonds', 'Алмазы']];
  function tile(p) {
    var q = state.cart[p.id] || 0;
    var big = p.kind === 'passes' ? esc(p.title) : String(p.base + p.bonus);
    return '<div class="tile' + (q ? ' sel' : '') + '" data-p="' + p.id + '">' +
      (q ? '<button class="minus" data-m="' + p.id + '">−</button><span class="cnt">' + q + '</span>' : '') +
      (p.tag ? '<div class="tg">' + esc(p.tag) + '</div>' : '') +
      '<div class="n">' + (p.kind === 'passes' ? '' : '💎 ') + big + '</div>' +
      '<div class="bn">' + (p.bonus ? p.base + ' + ' + p.bonus + ' бонус' : (p.kind === 'passes' ? '' : 'алмазов')) + '</div>' +
      '<div class="pr">' + money(p.price) + '</div>' +
      (p.detail ? '<button class="ghost info" data-i="' + p.id + '">ⓘ</button><div class="dt hidden" id="dt' + p.id + '">' + esc(p.detail) + '</div>' : '') + '</div>';
  }
  function catalog() {
    setBack(null); setMain(null);
    var total = cartTotal(), n = cartCount(), h = '<h1>CQC Store</h1>';
    SECTIONS.forEach(function (sec) {
      var list = state.products.filter(function (p) { return p.kind === sec[0]; });
      if (list.length) h += '<h2>' + sec[1] + '</h2><div class="grid">' + list.map(tile).join('') + '</div>';
    });
    if (!state.products.length) h += '<p class="muted">Каталог пуст.</p>';
    app.innerHTML = h + trustHtml() +
      (n ? '<div class="cartbar"><button class="ghost" id="reset">Сбросить</button><button id="checkout">🛒 ' + n + ' · Оформить ' + money(total) + '</button></div>' : '');
    bindGo();
    app.querySelectorAll('[data-i]').forEach(function (b) {
      b.onclick = function (ev) { ev.stopPropagation(); document.getElementById('dt' + b.dataset.i).classList.toggle('hidden'); };
    });
    app.querySelectorAll('[data-m]').forEach(function (b) {
      b.onclick = function (ev) {
        ev.stopPropagation(); var id = +b.dataset.m;
        state.cart[id] = (state.cart[id] || 1) - 1; if (!state.cart[id]) delete state.cart[id];
        haptic(); var y = window.scrollY; catalog(); window.scrollTo(0, y);
      };
    });
    app.querySelectorAll('[data-p]').forEach(function (el) {
      el.onclick = function () {
        var p = state.products.filter(function (x) { return String(x.id) === el.dataset.p; })[0];
        var q = state.cart[p.id] || 0;
        if (q >= p.max_qty) { toast('Максимум ' + p.max_qty + ' шт.'); return; }
        haptic(); state.cart[p.id] = q + 1; var y = window.scrollY; catalog(); window.scrollTo(0, y);
      };
    });
    var rs = document.getElementById('reset'); if (rs) rs.onclick = function () { state.cart = {}; catalog(); };
    var co = document.getElementById('checkout'); if (co) co.onclick = function () { state.token = ''; state.confirmed = false; state.nick = ''; state.nickChecked = false; go('checkout'); };
  }
  function league() {
    setBack(null); setMain(null);
    app.innerHTML = '<h1>Лига</h1><p class="muted">Загрузка…</p>';
    api('/store/app/api/league/').then(function (j) {
      var h = '<h1>Лига · ' + esc(j.season) + '</h1><div class="card rank"><div class="em">🏆</div><div class="rn">' + esc(j.rank) + '</div>' +
        '<div class="muted small">ваш ранг в сезоне</div></div>' +
        '<div class="stats"><div class="card"><div class="big">' + (j.place ? '#' + j.place : '—') + '</div><div class="muted small">место</div></div>' +
        '<div class="card"><div class="big">' + money(j.spent) + '</div><div class="muted small">за месяц</div></div></div>' +
        '<h2>Топ-10 месяца</h2><div class="card">' + (j.top.length ? j.top.map(function (t) {
          return '<div class="lb' + (t.me ? ' me' : '') + '"><span class="pl">' + t.place + '</span><span class="nm">' + esc(t.name) + '</span><span><b>' + money(t.spent) + '</b>' +
            (t.prize ? '<div class="pz">приз ' + money(t.prize) + '</div>' : '') + '</span></div>';
        }).join('') : '<span class="muted">Пока никого. Станьте первым!</span>') + '</div>' +
        '<h2>Ранги</h2><div class="card">' + j.ladder.map(function (r) {
          return '<div class="lb' + (r.name === j.rank ? ' me' : '') + '"><span class="nm">' + esc(r.name) + '</span><span class="muted">' + esc(r.range) + ' место</span></div>';
        }).join('') + '</div>' + (j.prizes_enabled ? '<p class="muted small">Призы зачисляются на кошелёк в конце месяца.</p>' : '');
      app.innerHTML = h; bindGo();
    }).catch(errorView);
  }
  function bonus() {
    setBack(null); setMain(null);
    app.innerHTML = '<h1>Бонусы</h1><p class="muted">Загрузка…</p>';
    api('/store/app/api/session/').then(function (s) {
      state.bonus = bonusOf(s);
      var spent = (s.tier || {}).spent || 0, h = '<h1>Бонусы</h1><div class="card rank"><div class="muted small">Кошелёк</div><div class="big">' + money(s.wallet) + '</div>' +
        '<div class="muted small">можно оплатить часть заказа</div></div>';
      h += '<h2>Купоны</h2><div class="card">' + ((s.coupons || []).length ? s.coupons.map(function (c) {
        return '<div class="row"><span>' + esc(c.label) + '</span><b class="pos">−' + c.percent + '%</b></div>';
      }).join('') : '<span class="muted">Нет доступных купонов</span>') + '</div>';
      if ((s.tiers || []).length) {
        h += '<h2>Скидки за покупки</h2><div class="card">' + s.tiers.map(function (t) {
          var left = Math.max(0, t.amount - spent), pc = Math.min(100, Math.round(spent * 100 / t.amount));
          return '<div class="row"><span>от ' + money(t.amount) + '</span><b>−' + t.percent + '%</b></div><div class="bar"><i data-w="' + pc + '"></i></div>' +
            '<div class="muted small">' + (left ? 'ещё ' + money(left) : 'получено') + '</div>';
        }).join('') + '</div>';
      }
      h += '<h2>Пригласить друга</h2><div class="card"><div class="muted small">Приглашено: <b>' + s.referral.count + '</b> · кешбэк: <b>' + money(s.referral.earned) + '</b></div>' +
        '<button id="cpref" class="ghost">Скопировать ссылку</button></div>';
      h += '<h2>История кошелька</h2><div class="card">' + ((s.history || []).length ? s.history.map(function (e) {
        return '<div class="row"><span>' + esc(e.kind) + '<div class="muted small">' + new Date(e.at).toLocaleDateString('ru-RU') + '</div></span><b class="' + (e.amount >= 0 ? 'pos' : 'neg') + '">' +
          (e.amount > 0 ? '+' : '') + money(e.amount) + '</b></div>';
      }).join('') : '<span class="muted">Операций пока нет</span>') + '</div>';
      app.innerHTML = h; bindGo();
      document.getElementById('cpref').onclick = function () { copy(s.referral.link, 'Ссылка скопирована'); };
    }).catch(errorView);
  }
  function profile() {
    setBack(null); setMain(null);
    app.innerHTML = '<h1>Профиль</h1><p class="muted">Загрузка…</p>';
    api('/store/app/api/session/').then(function (s) {
      state.bonus = bonusOf(s);
      var tgu = tg && tg.initDataUnsafe && tg.initDataUnsafe.user;
      var h = '<h1>Профиль</h1><div class="card"><div class="big">' + esc((tgu && tgu.first_name) || s.user.name) + '</div>' +
        (tgu && tgu.username ? '<div class="muted">@' + esc(tgu.username) + '</div>' : '') + '</div>';
      h += '<h2>Сохранённые аккаунты</h2><div class="card">' + ((s.accounts || []).length ? s.accounts.map(function (a) {
        return '<div class="row"><span>' + esc(a.nickname || 'Аккаунт') + '<div class="muted small">' + esc(a.game_id) + ' (' + esc(a.zone_id) + ')</div></span><button class="ghost chip" data-del="' + a.id + '">Удалить</button></div>';
      }).join('') : '<span class="muted">Аккаунты сохраняются после первого заказа</span>') + '</div>';
      h += '<h2>Язык</h2><div class="card muted small">Мини-приложение на русском. Язык бота можно сменить в чате с ботом.</div>';
      if (s.support || s.reviews_url) {
        h += '<h2>Связь</h2><div class="card">' + (s.support ? '<div class="row"><span>Поддержка</span><b>' + esc(s.support) + '</b></div>' : '') +
          (s.reviews_url ? '<div class="row"><span>Отзывы</span><a class="ghostlink" id="rev" href="' + esc(s.reviews_url) + '" target="_blank" rel="noopener">Читать</a></div>' : '') + '</div>';
      }
      app.innerHTML = h + trustHtml(); bindGo();
      var rv = document.getElementById('rev'); if (rv && tg) rv.onclick = function (e) { e.preventDefault(); tg.openLink(s.reviews_url); };
      app.querySelectorAll('[data-del]').forEach(function (b) {
        b.onclick = function () {
          if (!confirm('Удалить аккаунт?')) return;
          api('/store/app/api/accounts/delete/', { id: +b.dataset.del }).then(function () { haptic('ok'); toast('Аккаунт удалён'); profile(); }).catch(fail);
        };
      });
    }).catch(errorView);
  }
  function checkout() {
    var lines = cartLines();
    if (!lines.length) return go('catalog');
    if (!state.token) state.token = uuid();
    setBack(function () { go('catalog'); });
    var b = state.bonus || {}, total = cartTotal();
    var disc = b.coupon ? Math.floor(total * b.coupon.percent / 100) : 0;
    var after = total - disc;
    var wal = state.useWallet ? Math.min(b.wallet || 0, after) : 0;
    app.innerHTML = '<h1>Оформление</h1><div class="card">' + lines.map(function (l) {
      return '<div class="row"><span>' + esc(l.p.title) + ' × ' + l.q + '</span><b>' + (l.p.price * l.q) + ' ₸</b></div>';
    }).join('') + '</div>' +
      ((b.accounts || []).length ? '<label>Сохранённые аккаунты</label><div class="chips">' + b.accounts.map(function (a, i) {
        return '<button class="ghost chip" data-a="' + i + '">' + esc(a.nickname || a.game_id) + ' (' + esc(a.zone_id) + ')</button>';
      }).join('') + '</div>' : '') +
      '<label>Game ID</label><input id="g" inputmode="numeric" placeholder="123456789" value="' + esc(state.game) +
      '"><label>Zone ID</label><input id="z" inputmode="numeric" placeholder="1234" value="' + esc(state.zone) +
      '"><p class="muted small">' + esc((state.trust || {}).idHelp || '') + ' Можно вставить всё целиком: 123456789 (1234).</p>' +
      '<div id="nick" class="small">' + (state.nickChecked ? (state.nick ? 'Это ваш аккаунт? Ник: <b>' + esc(state.nick) + '</b>' : '<span class="muted">' + esc((state.trust || {}).nickUnchecked || '') + '</span>') : '') + '</div>' +
      '<div class="card">' + (disc ? '<div class="row"><span>Скидка ' + b.coupon.percent + '%</span><b>−' + disc + ' ₸</b></div>' : '') +
      (b.wallet ? '<label class="chk"><input type="checkbox" id="uw"' + (state.useWallet ? ' checked' : '') + '> Оплатить с кошелька (баланс ' + b.wallet + ' ₸)</label>' : '') +
      (wal ? '<div class="row"><span>С кошелька</span><b>−' + wal + ' ₸</b></div>' : '') +
      '<div class="row"><span>К оплате</span><b>' + (after - wal) + ' ₸</b></div></div>' +
      '<label class="chk"><input type="checkbox" id="ok"' + (state.confirmed ? ' checked' : '') + '> Данные верны</label>' + trustHtml();
    var gEl = document.getElementById('g'), zEl = document.getElementById('z');
    gEl.addEventListener('input', function () { splitAccount(gEl, zEl); state.nickChecked = false; });
    app.querySelectorAll('[data-a]').forEach(function (el) {
      el.onclick = function () {
        var a = b.accounts[+el.dataset.a]; state.game = a.game_id; state.zone = a.zone_id; state.nick = a.nickname || ''; state.nickChecked = !!a.nickname; checkout();
      };
    });
    var uw = document.getElementById('uw'); if (uw) uw.onchange = function () { state.useWallet = uw.checked; state.game = gEl.value; state.zone = zEl.value; checkout(); };
    var ok = document.getElementById('ok'); ok.onchange = function () { state.confirmed = ok.checked; };
    setMain('Оформить заказ', function () {
      splitAccount(gEl, zEl); state.game = gEl.value.trim(); state.zone = zEl.value.trim();
      if (!state.game || !state.zone) return fail(new Error('Укажите Game ID и Zone ID'));
      if (!ok.checked) return fail(new Error('Подтвердите, что данные верны'));
      if (tg) tg.MainButton.showProgress();
      guarded(null, function () {
        return api('/store/app/api/check/', { product: lines[0].p.id, game_id: state.game, zone_id: state.zone }).then(function (c) {
          state.game = c.game_id; state.zone = c.zone_id; state.nick = c.nickname || ''; state.nickChecked = true;
          return api('/store/app/api/order/', { items: lines.map(function (l) { return { id: l.p.id, qty: l.q }; }),
            game_id: state.game, zone_id: state.zone, use_wallet: !!state.useWallet, client_token: state.token });
        });
      }).then(function (j) {
        if (tg) tg.MainButton.hideProgress();
        haptic('ok'); state.order = j.order; state.kaspi = j.kaspi_url || state.kaspi; state.token = ''; state.confirmed = false; state.cart = {}; state.useWallet = false;
        refreshBonus();
        if (j.order.status === 'awaiting') go('pay'); else { toast('Заказ оплачен с кошелька'); openOrder(j.order.id); }
      }).catch(function (e) {
        if (tg) tg.MainButton.hideProgress();
        if (e.status === 401 || e.status === 403) return errorView(e);
        fail(e); if (e.code === 'too_many_open') go('orders');
      });
    });
  }
  function pay() {
    var o = state.order;
    setBack(function () { go('orders'); });
    var support = (state.trust || {}).support;
    app.innerHTML = '<h1>Оплата ' + esc(o.code) + '</h1><div class="card"><div class="row"><span>К оплате</span><b>' + o.amount + ' ₸</b></div>' + (o.discount ? '<div class="muted">Скидка −' + o.discount + ' ₸</div>' : '') + (o.wallet ? '<div class="muted">С кошелька −' + o.wallet + ' ₸</div>' : '') +
      '<div>' + esc(o.product) + '</div><div class="muted">ID ' + esc(o.game_id) + ' (' + esc(o.zone_id) + ')' +
      (o.nickname ? ' · ' + esc(o.nickname) : '') + '</div></div>' +
      '<p class="muted">Осталось на оплату: <b id="cd"></b></p>' +
      '<ol class="steps">' + (o.pay_steps || []).map(function (s) { return '<li>' + esc(s) + '</li>'; }).join('') + '</ol>' +
      (state.kaspi ? '<a class="btn" id="kaspi" href="' + esc(state.kaspi) + '" target="_blank" rel="noopener">Оплатить через Kaspi</a>' :
        '<p class="err">Оплата временно недоступна.' + (support ? ' Напишите в поддержку: ' + esc(support) : '') + '</p>') +
      '<label>№ квитанции из чека Kaspi, если под рукой</label><input id="ref" placeholder="Необязательно" autocomplete="off">' + trustHtml();
    countdown(o.expires_at);
    var k = document.getElementById('kaspi');
    if (k && tg) k.onclick = function (e) { e.preventDefault(); tg.openLink(state.kaspi); };
    setMain('Я оплатил', function () {
      var ref = document.getElementById('ref').value.trim();
      guarded(null, function () { return api('/store/app/api/order/' + o.id + '/pay/', { reference: ref }); })
        .then(function () { haptic('ok'); toast('Оплата отправлена на проверку'); openOrder(o.id); })
        .catch(fail);
    });
  }
  function detail() {
    setBack(function () { go('orders'); }); setMain(null);
    var id = state.detailId;
    var load = function () {
      return api('/store/app/api/order/' + id + '/').then(function (j) {
        var o = j.order, st = o.status;
        state.kaspi = j.kaspi_url || state.kaspi;
        var h = '<h1>' + esc(o.code) + '</h1><div class="card"><div class="row"><span class="badge">' + esc(o.status_label) + '</span><b>' + o.amount + ' ₸</b></div>' +
          '<div>' + esc(o.product) + ' × ' + o.quantity + '</div><div class="muted">ID ' + esc(o.game_id) + ' (' + esc(o.zone_id) + ')' +
          (o.nickname ? ' · ' + esc(o.nickname) : '') + '</div></div><ol class="timeline">' + o.events.map(function (e) {
            return '<li><b>' + esc(e.label) + '</b> <span class="muted">' + new Date(e.at).toLocaleString('ru-RU', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' }) +
              '</span>' + (e.note ? '<div class="muted">' + esc(e.note) + '</div>' : '') + '</li>';
          }).join('') + '</ol>';
        if (o.next) h += '<div class="card"><b>Что дальше:</b> ' + esc(o.next) + '</div>';
        if (o.bonus_note) h += '<p class="muted small">' + esc(o.bonus_note) + '</p>';
        if (st === 'awaiting') h += '<p class="muted">Осталось: <b id="cd"></b></p><button id="topay">Оплатить</button><button class="ghost" id="cancel">Отменить заказ</button>';
        app.innerHTML = h + trustHtml();
        var tp = document.getElementById('topay');
        if (tp) tp.onclick = function () { state.order = o; go('pay'); };
        var cn = document.getElementById('cancel');
        if (cn) cn.onclick = function () {
          if (!confirm('Отменить заказ?')) return;
          guarded(cn, function () { return api('/store/app/api/order/' + id + '/cancel/', {}); })
            .then(function () { haptic('ok'); toast('Заказ отменён'); detail(); }).catch(fail);
        };
        if (st === 'awaiting') countdown(o.expires_at);
      });
    };
    load().then(function () {
      pollTimer = setInterval(function () {
        if (state.view !== 'detail' || document.hidden || state.busy) return;
        load().catch(function () {});
      }, 20000);
    }).catch(errorView);
  }
  function orders() {
    setBack(null); setMain(null);
    app.innerHTML = '<h1>Заказы</h1><p class="muted">Загрузка…</p>';
    api('/store/app/api/orders/').then(function (j) {
      app.innerHTML = '<h1>Заказы</h1>' + (j.orders.length ? j.orders.map(function (o) {
        return '<div class="card" data-o="' + o.id + '"><div class="row"><b>' + esc(o.code) + '</b><span class="badge st-' + esc(o.status) + '">' + esc(o.status_label) +
          '</span></div><div class="row"><span>' + esc(o.product) + '</span><b>' + money(o.amount) + '</b></div><button class="ghost" data-re="' + o.id + '">🔁 Купить снова</button></div>';
      }).join('') : '<p class="muted">Заказов пока нет.</p>');
      bindGo();
      app.querySelectorAll('[data-o]').forEach(function (el) { el.onclick = function () { openOrder(el.dataset.o); }; });
      app.querySelectorAll('[data-re]').forEach(function (el) {
        el.onclick = function (ev) {
          ev.stopPropagation();
          api('/store/app/api/reorder/', { order_id: el.dataset.re }).then(function (r) {
            state.cart = {};
            r.items.forEach(function (i) { if (i.active && state.products.some(function (p) { return p.id === i.id; })) state.cart[i.id] = i.qty; });
            if (!cartCount()) return toast('Эти пакеты сейчас недоступны');
            state.game = r.account.game_id; state.zone = r.account.zone_id; state.nick = r.account.nickname || ''; state.nickChecked = !!state.nick;
            state.token = ''; state.confirmed = false; go('checkout');
          }).catch(fail);
        };
      });
    }).catch(errorView);
  }

  api('/store/app/api/session/').then(function (s) {
    state.kaspi = s.kaspi_url || '';
    state.bonus = bonusOf(s);
    state.trust = { eta: s.eta, refund: s.refund, support: s.support, idHelp: s.id_help, nickUnchecked: s.nick_unchecked };
    return api('/store/app/api/catalog/');
  }).then(function (c) { state.products = c.products; render(); }).catch(errorView);
})();
