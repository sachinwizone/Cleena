// Cleena — shared JS utilities

// Auto-init flatpickr on any .date-picker not already initialized
document.addEventListener('DOMContentLoaded', function () {
  document.querySelectorAll('.date-picker:not([data-fp-init])').forEach(function (el) {
    flatpickr(el, { dateFormat: 'Y-m-d', allowInput: true });
    el.setAttribute('data-fp-init', '1');
  });

  // Animate KPI values on page load
  document.querySelectorAll('.kpi-value, .mini-kpi-value, .flow-value').forEach(function (el) {
    el.style.opacity = '0';
    el.style.transform = 'translateY(8px)';
    el.style.transition = 'opacity .4s ease, transform .4s ease';
  });
  requestAnimationFrame(function () {
    setTimeout(function () {
      document.querySelectorAll('.kpi-value, .mini-kpi-value, .flow-value').forEach(function (el) {
        el.style.opacity = '1';
        el.style.transform = 'translateY(0)';
      });
    }, 80);
  });

  // Tooltip init
  var tooltips = document.querySelectorAll('[data-bs-toggle="tooltip"]');
  tooltips.forEach(function (el) { new bootstrap.Tooltip(el); });
});
