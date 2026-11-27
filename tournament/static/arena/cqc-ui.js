/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
'use strict';
/* CQC UI v2: team crests, one-tap copy, smart scroll hints. No dependencies, progressive (pages work without it). */
(function () {
  // ---- team crests: <span class="cqc-crest" data-team-name="Rize Esports"></span> ----
  function hash(text) {
    let h = 2166136261;
    for (let i = 0; i < text.length; i += 1) { h ^= text.charCodeAt(i); h = Math.imul(h, 16777619); }
    return h >>> 0;
  }
  function monogram(name) {
    const words = name.replace(/[^\p{L}\p{N}\s]/gu, ' ').trim().split(/\s+/).filter(Boolean);
    if (!words.length) return '?';
    if (words.length === 1) return Array.from(words[0]).slice(0, 2).join('');
    return Array.from(words[0])[0] + Array.from(words[1])[0];
  }
  function paintCrests(root) {
    root.querySelectorAll('.cqc-crest[data-team-name]:not([data-cqc-done])').forEach((crest) => {
      const name = (crest.dataset.teamName || '').trim();
      crest.dataset.cqcDone = '1';
      crest.style.setProperty('--crest-h', String(hash(name.toLowerCase()) % 360));
      if (!crest.querySelector('img') && !crest.textContent.trim()) crest.textContent = monogram(name || '?');
      if (!crest.hasAttribute('aria-hidden') && !crest.hasAttribute('aria-label')) crest.setAttribute('aria-hidden', 'true');
    });
  }

  // ---- one-tap copy: <button data-copy="text">…</button> ----
  async function copyText(text) {
    try {
      if (navigator.clipboard && window.isSecureContext) { await navigator.clipboard.writeText(text); return true; }
    } catch (_) { /* fall through */ }
    const field = document.createElement('textarea');
    field.value = text;
    field.setAttribute('readonly', '');
    field.className = 'cqc-copy-buffer';
    field.style.position = 'fixed';
    field.style.opacity = '0';
    document.body.appendChild(field);
    field.select();
    let ok = false;
    try { ok = document.execCommand('copy'); } catch (_) { ok = false; }
    field.remove();
    return ok;
  }
  document.addEventListener('click', async (event) => {
    const button = event.target.closest('[data-copy]');
    if (!button) return;
    event.preventDefault();
    const text = button.dataset.copy;
    if (!text) return;
    const ok = await copyText(text);
    if (!button.dataset.copyLabel) button.dataset.copyLabel = button.innerHTML;
    button.textContent = ok ? (button.dataset.copyDone || 'Скопировано ✓') : 'Скопируйте вручную';
    button.classList.toggle('is-copied', ok);
    window.clearTimeout(button.cqcCopyTimer);
    button.cqcCopyTimer = window.setTimeout(() => {
      button.innerHTML = button.dataset.copyLabel;
      button.classList.remove('is-copied');
    }, 2200);
  });

  // ---- scroll hints: fade the edge only when a strip really overflows ----
  const SCROLLERS = '.cqc-scroll, [data-cqc-scroll], .console-tabs, .shop-tabs, .navigation-sections';
  function updateScroller(el) {
    const overflow = el.scrollWidth - el.clientWidth > 2;
    el.classList.toggle('is-cqc-overflow', overflow);
    el.classList.toggle('is-cqc-scrolled', overflow && el.scrollLeft > 2);
    el.classList.toggle('is-cqc-end', overflow && el.scrollLeft + el.clientWidth >= el.scrollWidth - 2);
  }
  function bindScrollers(root) {
    root.querySelectorAll(SCROLLERS).forEach((el) => {
      if (el.dataset.cqcScrollBound) { updateScroller(el); return; }
      el.dataset.cqcScrollBound = '1';
      const current = el.querySelector('[aria-current], .is-active');
      if (current && el.scrollWidth > el.clientWidth) {
        const left = current.offsetLeft - el.offsetLeft;
        if (left + current.offsetWidth > el.clientWidth) el.scrollLeft = left - 24;
      }
      el.addEventListener('scroll', () => updateScroller(el), { passive: true });
      updateScroller(el);
    });
  }

  function init() {
    paintCrests(document);
    bindScrollers(document);
    let resizeTimer = 0;
    window.addEventListener('resize', () => {
      window.clearTimeout(resizeTimer);
      resizeTimer = window.setTimeout(() => bindScrollers(document), 120);
    }, { passive: true });
    if ('MutationObserver' in window) {
      let pending = 0;
      new MutationObserver((records) => {
        if (pending || !records.some((r) => Array.from(r.addedNodes).some((n) => n.nodeType === 1))) return;
        pending = window.setTimeout(() => { pending = 0; paintCrests(document); bindScrollers(document); }, 150);
      }).observe(document.body, { childList: true, subtree: true });
    }
  }
  window.CQC = { paintCrests, bindScrollers, copyText };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init); else init();
}());
