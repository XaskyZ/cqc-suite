/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
(function () {
  function fallback(text) {
    var t = document.createElement("textarea");
    t.value = text; t.setAttribute("readonly", ""); t.className = "desk-hidden";
    document.body.appendChild(t); t.select();
    var ok = false;
    try { ok = document.execCommand("copy"); } catch (e) {}
    document.body.removeChild(t);
    return ok;
  }
  function done(btn) {
    var old = btn.getAttribute("data-label") || btn.textContent;
    btn.setAttribute("data-label", old);
    btn.textContent = "Скопировано"; btn.classList.add("is-copied");
    setTimeout(function () { btn.textContent = old; btn.classList.remove("is-copied"); }, 1200);
  }
  document.addEventListener("click", function (e) {
    var btn = e.target.closest("[data-copy]");
    if (!btn) return;
    var text = btn.getAttribute("data-copy");
    if (navigator.clipboard && window.isSecureContext) {
      navigator.clipboard.writeText(text).then(function () { done(btn); }, function () { if (fallback(text)) done(btn); });
    } else if (fallback(text)) { done(btn); }
  });
})();
