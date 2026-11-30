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
