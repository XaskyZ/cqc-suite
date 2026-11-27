/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
(function () {
  var form = document.querySelector('[data-catalog-form]');
  var grid = document.querySelector('[data-catalog-grid]');
  if (!form || !grid) return;
  var search = form.querySelector('[data-catalog-search]');
  var tabs = form.querySelectorAll('.shop-tab');
  var cards = grid.querySelectorAll('.shop-card');
  var empty = document.querySelector('[data-catalog-empty]');
  var kind = (new URLSearchParams(location.search)).get('kind') || '';
  var btn = form.querySelector('.shop-search-btn');
  if (btn) btn.hidden = true;
  function apply() {
    var q = search.value.trim().toLowerCase(), n = 0;
    cards.forEach(function (c) {
      var ok = (!kind || c.dataset.kind === kind) && (!q || c.dataset.text.indexOf(q) !== -1);
      c.hidden = !ok; if (ok) n++;
    });
    tabs.forEach(function (t) { t.classList.toggle('is-active', t.dataset.kind === kind); });
    if (empty) empty.hidden = n > 0;
  }
  tabs.forEach(function (t) {
    t.addEventListener('click', function (e) {
      e.preventDefault(); kind = t.dataset.kind;
      var u = new URL(location.href);
      if (kind) u.searchParams.set('kind', kind); else u.searchParams.delete('kind');
      history.replaceState(null, '', u); apply();
    });
  });
  search.addEventListener('input', apply);
  form.addEventListener('submit', function (e) { e.preventDefault(); apply(); });
  apply();
})();
