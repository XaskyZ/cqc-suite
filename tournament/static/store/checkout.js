/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
(function () {
  var game = document.querySelector('[data-game-id]');
  var zone = document.querySelector('[data-zone-id]');
  function split() {
    if (!game || !zone) return;
    var m = game.value.match(/^\s*(\d+)\s*(?:\(\s*(\d+)\s*\)|[\s:\/|,-]+(\d+))\s*$/);
    if (m) { game.value = m[1]; zone.value = m[2] || m[3]; }
  }
  if (game) {
    game.addEventListener('input', split);
    game.addEventListener('paste', function () { setTimeout(split, 0); });
  }
  var picker = document.querySelector('[data-account-picker]');
  if (picker && game && zone) {
    picker.addEventListener('change', function () {
      var p = picker.value.split('|');
      if (p.length === 2) { game.value = p[0]; zone.value = p[1]; }
    });
  }
  document.querySelectorAll('form').forEach(function (f) {
    f.addEventListener('submit', function () {
      f.querySelectorAll('button[type=submit]').forEach(function (b) { setTimeout(function () { b.disabled = true; }, 0); });
    });
  });
  window.addEventListener('pageshow', function () {
    document.querySelectorAll('button[type=submit]').forEach(function (b) { b.disabled = false; });
  });
  var form = document.querySelector('[data-checkout]');
  if (form) {
    var out = form.querySelector('[data-live-total]');
    var qty = form.querySelector('[name=quantity]');
    var price = parseInt(form.getAttribute('data-price'), 10) || 0;
    var dia = parseInt(form.getAttribute('data-diamonds'), 10) || 0;
    var upd = function () {
      var q = parseInt(qty.value, 10) || 1;
      out.textContent = 'Итого: ' + (price * q) + ' ₸' + (dia ? ' · ' + (dia * q) + ' алмазов' : '');
    };
    if (qty && out) { qty.addEventListener('change', upd); qty.addEventListener('input', upd); upd(); }
  }
  var cd = document.querySelector('[data-countdown]');
  if (cd && cd.hasAttribute('data-remaining-seconds')) {
    // server-provided remaining time + monotonic clock: a wrong client clock cannot loop reloads
    var left = parseInt(cd.getAttribute('data-remaining-seconds'), 10) || 0;
    var t0 = performance.now();
    var key = 'store_reloaded_' + (cd.getAttribute('data-order-id') || '');
    var t;
    var tick = function () {
      var s = Math.max(0, left - Math.floor((performance.now() - t0) / 1000));
      cd.textContent = Math.floor(s / 60) + ':' + ('0' + (s % 60)).slice(-2);
      if (s === 0) {
        clearInterval(t);
        var done = false;
        try { done = sessionStorage.getItem(key) === '1'; sessionStorage.setItem(key, '1'); } catch (e) {}
        if (!done) location.reload();
      }
    };
    t = setInterval(tick, 1000);
    tick();
  }
})();
