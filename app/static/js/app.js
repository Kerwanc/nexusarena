// Theme toggle (dark / light), remembered per browser.
(function () {
  var btn = document.getElementById('themeToggle');
  if (!btn) return;
  btn.addEventListener('click', function () {
    var root = document.documentElement;
    var next = root.getAttribute('data-bs-theme') === 'dark' ? 'light' : 'dark';
    root.setAttribute('data-bs-theme', next);
    try { localStorage.setItem('nx-theme', next); } catch (e) {}
  });
  // Show/hide subtype fieldsets (discipline kind, venue kind) in admin forms.
  document.querySelectorAll('[data-subtype-switch]').forEach(function (sel) {
    var apply = function () {
      document.querySelectorAll('[data-subtype]').forEach(function (el) {
        if (el.dataset.subtypeGroup === sel.dataset.subtypeSwitch) {
          el.hidden = el.dataset.subtype !== sel.value;
        }
      });
    };
    sel.addEventListener('change', apply);
    apply();
  });
})();
