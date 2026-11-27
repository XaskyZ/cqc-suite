/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
'use strict';
// Organizer bracket editing: drag a team onto another one and they swap places.
// The swap is sent in the background and the bracket is redrawn from the server — no page reload.
(() => {
  const form = document.querySelector('form[data-bracket-edit]');
  if (!form) return;
  const toast = form.querySelector('[data-bt-toast]');
  const toastText = form.querySelector('[data-bt-toast-text]');
  const undo = form.querySelector('[data-bt-undo]');
  let dragged = null;
  let ghost = null;
  let target = null;
  let lastX = 0;
  let scrollTimer = null;
  let toastTimer = null;
  let busy = false;
  let lastSwap = null;
  let downX = 0;
  let downY = 0;
  let moved = false;

  const scroller = () => document.getElementById('bt-tree');
  const svg = () => document.querySelector('svg.bt');

  const showToast = (text, kind, canUndo) => {
    clearTimeout(toastTimer);
    toastText.textContent = text;
    toast.className = `bt-toast bt-toast-${kind}`;
    undo.hidden = !canUndo;
    toast.hidden = false;
    toastTimer = setTimeout(() => { toast.hidden = true; }, canUndo ? 9000 : 4500);
  };

  const rowAt = (x, y) => {
    const el = document.elementFromPoint(x, y);
    return el && el.closest('.bt-move, .bt-locked');
  };
  const stopScroll = () => { clearInterval(scrollTimer); scrollTimer = null; };
  const autoScroll = () => {
    const box = scroller();
    if (!box || scrollTimer) return;
    scrollTimer = setInterval(() => {
      const rect = box.getBoundingClientRect();
      if (lastX > rect.right - 70) box.scrollLeft += 18;
      else if (lastX < rect.left + 70) box.scrollLeft -= 18;
      else stopScroll();
    }, 16);
  };
  const finish = () => {
    stopScroll();
    if (ghost) ghost.remove();
    document.querySelectorAll('.bt-picked,.bt-target,.bt-deny').forEach((g) => g.classList.remove('bt-picked', 'bt-target', 'bt-deny'));
    const tree = svg();
    if (tree) tree.classList.remove('bt-drag-on');
    document.body.classList.remove('bt-dragging');
    dragged = ghost = target = null;
  };

  const flash = (ids) => {
    document.querySelectorAll('.bt-move').forEach((g) => {
      if (ids.includes(g.dataset.team)) {
        g.classList.add('bt-flash');
        g.addEventListener('animationend', () => g.classList.remove('bt-flash'), {once: true});
      }
    });
  };

  const refresh = async (ids) => {
    const keepLeft = scroller() ? scroller().scrollLeft : 0;
    const response = await fetch(location.href, {headers: {'X-Requested-With': 'fetch'}, credentials: 'same-origin'});
    if (!response.ok) throw new Error('refresh');
    const doc = new DOMParser().parseFromString(await response.text(), 'text/html');
    ['bt-tree', 'bt-list'].forEach((id) => {
      const fresh = doc.getElementById(id);
      const old = document.getElementById(id);
      if (fresh && old) {
        if (id === 'bt-list') fresh.open = old.open;
        old.replaceWith(fresh);
      }
    });
    if (scroller()) scroller().scrollLeft = keepLeft;
    bind();
    flash(ids);
  };

  const swap = async (first, second, label, isUndo) => {
    if (busy) return;
    busy = true;
    const tree = svg();
    if (tree) tree.classList.add('bt-busy');
    showToast(`Меняю местами: ${label}…`, 'wait', false);
    const data = new FormData();
    data.append('csrfmiddlewaretoken', form.elements.csrfmiddlewaretoken.value);
    data.append('first', first);
    data.append('second', second);
    try {
      const response = await fetch(form.action, {method: 'POST', body: data, credentials: 'same-origin', headers: {'X-Requested-With': 'fetch'}});
      const result = await response.json().catch(() => ({ok: false, message: 'Сервер не ответил. Обновите страницу.'}));
      if (!response.ok || !result.ok) {
        showToast(result.message || 'Не получилось поменять команды.', 'error', false);
        return;
      }
      await refresh([String(first), String(second)]);
      lastSwap = isUndo ? null : {first, second, label};
      showToast(isUndo ? `Отменено: ${label}` : `✓ ${result.message}`, 'ok', !isUndo);
    } catch (_) {
      showToast('Нет связи с сайтом. Проверьте интернет и попробуйте ещё раз.', 'error', false);
    } finally {
      busy = false;
      const now = svg();
      if (now) now.classList.remove('bt-busy');
    }
  };

  undo.addEventListener('click', () => {
    if (lastSwap) swap(lastSwap.first, lastSwap.second, lastSwap.label, true);
  });

  const toggleStream = async (g) => {
    if (busy) return;
    busy = true;
    const on = g.dataset.on !== '1';
    g.classList.add('bt-stream-wait');
    const data = new FormData();
    data.append('csrfmiddlewaretoken', form.elements.csrfmiddlewaretoken.value);
    data.append('match', g.dataset.match);
    data.append('on', on ? '1' : '0');
    try {
      const response = await fetch(form.dataset.streamAction, {method: 'POST', body: data, credentials: 'same-origin', headers: {'X-Requested-With': 'fetch'}});
      const result = await response.json().catch(() => ({ok: false, message: 'Сервер не ответил. Обновите страницу.'}));
      if (!response.ok || !result.ok) {
        showToast(result.message || 'Не получилось изменить стрим.', 'error', false);
        return;
      }
      await refresh([]);
      const fresh = document.querySelector(`.bt-stream-toggle[data-match="${g.dataset.match}"]`);
      if (fresh) {
        fresh.classList.add('bt-flash-stream');
        fresh.addEventListener('animationend', () => fresh.classList.remove('bt-flash-stream'), {once: true});
      }
      lastSwap = null;
      showToast(on ? `📺 ${result.message}` : result.message, 'ok', false);
    } catch (_) {
      showToast('Нет связи с сайтом. Проверьте интернет и попробуйте ещё раз.', 'error', false);
    } finally {
      busy = false;
      g.classList.remove('bt-stream-wait');
    }
  };

  function bind() {
    document.querySelectorAll('.bt-stream-toggle').forEach((g) => {
      g.addEventListener('pointerdown', (event) => event.stopPropagation());
      g.addEventListener('click', (event) => {
        event.preventDefault();
        event.stopPropagation();
        toggleStream(g);
      });
    });
    document.querySelectorAll('.bt-move').forEach((g) => {
      g.addEventListener('click', (event) => event.preventDefault());
    });
    document.querySelectorAll('.bt-move').forEach((g) => {
      g.addEventListener('pointerdown', (event) => {
        if (event.button !== 0 || busy) return;
        event.preventDefault();
        dragged = g;
        downX = event.clientX;
        downY = event.clientY;
        moved = false;
        g.classList.add('bt-picked');
        svg().classList.add('bt-drag-on');
        ghost = document.createElement('div');
        ghost.className = 'bt-ghost';
        ghost.textContent = `↔ ${g.dataset.name}`;
        document.body.appendChild(ghost);
        document.body.classList.add('bt-dragging');
        ghost.style.transform = `translate(${event.clientX + 14}px, ${event.clientY + 14}px)`;
      });
    });
  }

  document.addEventListener('pointermove', (event) => {
    if (!dragged) return;
    if (Math.abs(event.clientX - downX) + Math.abs(event.clientY - downY) > 6) moved = true;
    lastX = event.clientX;
    ghost.style.transform = `translate(${event.clientX + 14}px, ${event.clientY + 14}px)`;
    let over = rowAt(event.clientX, event.clientY);
    if (over && over.dataset.team === dragged.dataset.team) over = null;
    if (over !== target) {
      if (target) target.classList.remove('bt-target', 'bt-deny');
      target = over;
      if (target) target.classList.add(target.classList.contains('bt-locked') ? 'bt-deny' : 'bt-target');
    }
    if (!target) ghost.textContent = `↔ ${dragged.dataset.name}`;
    else if (target.classList.contains('bt-locked')) ghost.textContent = '🔒 Эта команда уже играла';
    else ghost.textContent = `${dragged.dataset.name} ↔ ${target.dataset.name}`;
    ghost.classList.toggle('bt-ghost-ok', Boolean(target) && !target.classList.contains('bt-locked'));
    ghost.classList.toggle('bt-ghost-deny', Boolean(target) && target.classList.contains('bt-locked'));
    autoScroll();
  });
  document.addEventListener('pointerup', () => {
    if (!dragged) return;
    const from = dragged;
    const over = target;
    const wasMoved = moved;
    finish();
    if (!wasMoved) {  // a plain click: open the match (score, technical loss)
      const link = from.closest('a');
      if (link) location.href = link.getAttribute('href');
      return;
    }
    if (!over || over.classList.contains('bt-locked')) return;
    const fromLink = from.closest('a');
    const overLink = over.closest('a');
    if (fromLink && overLink && fromLink.getAttribute('href') === overLink.getAttribute('href')) {
      showToast('Команды уже в одном матче.', 'error', false);
      return;
    }
    swap(from.dataset.team, over.dataset.team, `${from.dataset.name} ↔ ${over.dataset.name}`, false);
  });
  document.addEventListener('pointercancel', finish);
  document.addEventListener('keydown', (event) => { if (event.key === 'Escape') finish(); });
  bind();
})();
