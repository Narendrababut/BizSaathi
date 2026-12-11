// No inline scripts (CSP). Asks "are you sure?" on buttons with data-confirm; installs the offline shell.
document.addEventListener("click", function (e) {
  var b = e.target.closest("[data-confirm]");
  if (b && !window.confirm(b.getAttribute("data-confirm"))) { e.preventDefault(); }
});
if ("serviceWorker" in navigator) { navigator.serviceWorker.register("/sw.js").catch(function () {}); }
