/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
(function () {
  var sel = document.querySelector('form[data-team-form] select[name="team"]');
  if (sel) sel.addEventListener('change', function () { sel.form.submit(); });
  document.querySelectorAll('input[data-select-all]').forEach(function (el) {
    el.addEventListener('click', function () { el.select(); });
  });
})();
