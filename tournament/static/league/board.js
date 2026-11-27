/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
(function () {
  var root = document.querySelector('[data-board]');
  if (!root) return;
  var msg = document.querySelector('[data-board-msg]');
  var filters = document.querySelector('[data-board-filters]');
  var tokenEl = document.querySelector('input[name="csrfmiddlewaretoken"]');
  var picked = null;   // player id chosen by tap/keyboard, waiting for a target
  var dragging = null; // player id being dragged
  var busy = false;

  function say(text, bad) {
    msg.textContent = text || '';
    msg.classList.toggle('is-bad', !!bad);
  }

  function targets() { return root.querySelectorAll('[data-drop-role]'); }

  function setPicked(id) {
    picked = id;
    root.querySelectorAll('[data-pick]').forEach(function (b) {
      var on = id && b.closest('[data-player]').getAttribute('data-player') === id;
      b.setAttribute('aria-pressed', on ? 'true' : 'false');
    });
    root.classList.toggle('is-picking', !!id);
    targets().forEach(function (t) {
      if (id) { t.setAttribute('tabindex', '0'); t.setAttribute('role', 'button'); t.setAttribute('aria-label', 'Переместить сюда'); }
      else { t.removeAttribute('tabindex'); t.removeAttribute('role'); t.removeAttribute('aria-label'); }
    });
  }

  function applyFilters() {
    if (!filters) return;
    var q = (filters.q.value || '').trim().toLowerCase();
    var lane = filters.lane.value;
    var rank = parseInt(filters.rank.value, 10) || 0;
    var fa = filters.fa.checked;
    var shown = 0, total = 0;
    root.querySelectorAll('.board-pool .bp').forEach(function (card) {
      var ok = (!q || card.getAttribute('data-nick').indexOf(q) !== -1) &&
        (!lane || (' ' + card.getAttribute('data-lanes') + ' ').indexOf(' ' + lane + ' ') !== -1) &&
        (parseInt(card.getAttribute('data-rank'), 10) || 0) >= rank &&
        (!fa || card.getAttribute('data-fa') === '1');
      card.parentNode.hidden = !ok;
      total += 1;
      if (ok) shown += 1;
    });
    var empty = root.querySelector('[data-pool-empty]');
    if (empty) empty.hidden = !(total && !shown);
  }

  function replace(html) {
    root.innerHTML = html;
    applyFilters();
    setPicked(null);
  }

  function send(data) {
    if (busy) return;
    busy = true;
    say('Сохраняю…');
    var body = new FormData();
    Object.keys(data).forEach(function (k) { body.append(k, data[k]); });
    fetch(root.getAttribute('data-action'), {
      method: 'POST', body: body, credentials: 'same-origin',
      headers: { 'X-CSRFToken': tokenEl ? tokenEl.value : '', 'X-Requested-With': 'fetch' }
    }).then(function (r) {
      return r.json().catch(function () { return { ok: false, error: 'Сервер не ответил, обновите страницу.' }; });
    }).then(function (res) {
      if (res.ok) { replace(res.html); say('Сохранено.'); }
      else { say(res.error || 'Не получилось.', true); setPicked(null); }
    }).catch(function () {
      say('Нет связи с сайтом. Попробуйте ещё раз.', true);
    }).then(function () { busy = false; });
  }

  function moveTo(target, player) {
    send({ action: 'move', player: player, team: target.getAttribute('data-drop-team'), role: target.getAttribute('data-drop-role') });
  }

  root.addEventListener('click', function (e) {
    var cap = e.target.closest('[data-captain]');
    if (cap) {
      send({ action: 'captain', team: cap.getAttribute('data-team'), player: cap.getAttribute('data-captain') });
      return;
    }
    var pick = e.target.closest('[data-pick]');
    if (pick) {
      var id = pick.closest('[data-player]').getAttribute('data-player');
      if (picked && picked !== id) {
        var slot = pick.closest('[data-drop-role]');
        var pickedInPool = !!root.querySelector('.board-pool [data-player="' + picked + '"]');
        // a pool card while a pool player is chosen only changes the choice
        if (slot && !(pickedInPool && slot.getAttribute('data-drop-team') === '')) { moveTo(slot, picked); return; }
      }
      setPicked(picked === id ? null : id);
      say(picked ? 'Выберите слот команды или список свободных игроков.' : '');
      return;
    }
    var target = e.target.closest('[data-drop-role]');
    if (picked && target && !e.target.closest('summary, form, details')) moveTo(target, picked);
  });

  root.addEventListener('keydown', function (e) {
    if (e.key === 'Escape' && picked) { setPicked(null); say(''); }
    if ((e.key === 'Enter' || e.key === ' ') && picked && e.target.matches('[data-drop-role]')) {
      e.preventDefault();
      moveTo(e.target, picked);
    }
  });

  root.addEventListener('dragstart', function (e) {
    var card = e.target.closest && e.target.closest('.bp[draggable="true"]');
    if (!card) return;
    dragging = card.getAttribute('data-player');
    e.dataTransfer.effectAllowed = 'move';
    e.dataTransfer.setData('text/plain', dragging);
    root.classList.add('is-dragging');
  });
  root.addEventListener('dragend', function () {
    dragging = null;
    root.classList.remove('is-dragging');
    root.querySelectorAll('.is-over').forEach(function (t) { t.classList.remove('is-over'); });
  });
  root.addEventListener('dragover', function (e) {
    var target = dragging && e.target.closest('[data-drop-role]');
    if (!target) return;
    e.preventDefault();
    e.dataTransfer.dropEffect = 'move';
    root.querySelectorAll('.is-over').forEach(function (t) { if (t !== target) t.classList.remove('is-over'); });
    target.classList.add('is-over');
  });
  root.addEventListener('drop', function (e) {
    var target = dragging && e.target.closest('[data-drop-role]');
    if (!target) return;
    e.preventDefault();
    var player = dragging;
    target.classList.remove('is-over');
    moveTo(target, player);
  });

  root.addEventListener('submit', function (e) {
    var form = e.target.closest('[data-board-add]');
    if (!form) return;
    e.preventDefault();
    send({ action: 'add', team: form.team.value, nick: form.nick.value, discord_id: form.discord_id.value });
  });

  var nickForm = document.querySelector('[data-board-nick]');
  if (nickForm) nickForm.addEventListener('submit', function (e) {
    e.preventDefault();
    send({ action: 'nick', nick: nickForm.nick.value });
  });

  if (filters) {
    filters.addEventListener('input', applyFilters);
    filters.addEventListener('change', applyFilters);
    filters.addEventListener('submit', function (e) { e.preventDefault(); });
  }
  applyFilters();

  // other editors change the board too: refresh it while nobody is in the middle of a move or typing
  setInterval(function () {
    if (document.hidden || busy || picked || dragging) return;
    if (root.contains(document.activeElement) && document.activeElement.matches('input, select, textarea')) return;
    if (root.querySelector('details[open]')) return;
    fetch(root.getAttribute('data-refresh'), { credentials: 'same-origin' })
      .then(function (r) { return r.ok ? r.text() : null; })
      .then(function (html) { if (html && !busy && !picked && !dragging) { root.innerHTML = html; applyFilters(); } })
      .catch(function () {});
  }, 30000);
})();
