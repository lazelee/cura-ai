/* Auto-refresh countdown */
(function () {
  "use strict";
  var INTERVAL = 10;  // seconds
  var timer = document.getElementById("refresh-timer");
  if (!timer) return;
  var auto = document.getElementById("auto-refresh-toggle");
  if (auto && auto.dataset.auto !== "1") return;

  var remaining = INTERVAL;
  function tick() {
    remaining--;
    if (timer) timer.textContent = remaining + " s";
    if (remaining <= 0) {
      location.reload();
    }
  }
  setInterval(tick, 1000);

  // Allow the user to pause auto-refresh
  if (auto) {
    auto.addEventListener("click", function (e) {
      e.preventDefault();
      var url = new URL(location.href);
      var current = url.searchParams.get("auto") || "1";
      url.searchParams.set("auto", current === "1" ? "0" : "1");
      location.href = url.toString();
    });
  }
}());

/* Confirm dangerous actions */
document.addEventListener("DOMContentLoaded", function () {
  document.querySelectorAll("form[data-confirm]").forEach(function (form) {
    form.addEventListener("submit", function (e) {
      if (!confirm(form.dataset.confirm)) {
        e.preventDefault();
      }
    });
  });
});
