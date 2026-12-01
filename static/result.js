// 3C, version 3: the result page's source table — select/open a source, arrow keys, the "⋯" menu, printing, the
// delete-confirmation dialog, phone mode.
// Still works even if pdf.js fails to load (the table stays usable). Loads nothing from outside.
(function () {
  "use strict";
  var $ = function (s) { return document.querySelector(s); };
  var $$ = function (s) { return Array.prototype.slice.call(document.querySelectorAll(s)); };

  // select a source: open its details in the table (closing the others), and notify the essay pane (scrolls to the highlight if scroll = true)
  function select(n, scroll, keepOpen) {
    n = String(n);
    $$(".row[data-n]").forEach(function (b) {
      var isThis = b.dataset.n === n;
      var open = isThis && (keepOpen || b.getAttribute("aria-expanded") !== "true");
      b.setAttribute("aria-expanded", String(open));
      var ct = document.getElementById("detail-" + b.dataset.n);
      if (ct) ct.hidden = !open;
      if (open) { var d = b.closest("details"); if (d) d.open = true; }
    });
    document.dispatchEvent(new CustomEvent("result:select", {detail: {n: n, scroll: !!scroll}}));
  }
  window.ResultPage = {
    select: select,
    // clicking a highlight in the essay -> opens the matching source in the table and scrolls the table to it
    fromEssay: function (n) {
      select(n, false, true);
      var b = document.getElementById("row-" + n);
      if (b) { b.scrollIntoView({block: "nearest"}); b.focus({preventScroll: true}); }
    }
  };

  $$(".row[data-n]").forEach(function (b) {
    b.addEventListener("click", function () { select(b.dataset.n, true); });
    b.addEventListener("keydown", function (ev) {
      if (ev.key !== "ArrowDown" && ev.key !== "ArrowUp") return;
      var all = $$(".row[data-n]").filter(function (x) { return x.offsetParent !== null; });
      var next = all[all.indexOf(b) + (ev.key === "ArrowDown" ? 1 : -1)];
      if (next) { ev.preventDefault(); next.focus(); }
    });
  });

  // phone: "View in essay" opens the essay full-screen and scrolls to the highlight; "Source list" goes back
  $$("[data-view]").forEach(function (b) {
    b.addEventListener("click", function () {
      document.body.classList.add("viewing-essay");
      document.dispatchEvent(new CustomEvent("result:select", {detail: {n: b.dataset.view, scroll: true}}));
      var q = $("#back"); if (q) q.focus();
    });
  });
  var q = $("#back");
  if (q) q.addEventListener("click", function () {
    document.body.classList.remove("viewing-essay");
    var open = $('.row[aria-expanded="true"]'); if (open) open.focus();
  });

  // 3F round 2: the citing-sentence mode («only sentences to review» / «show every citing sentence») on the essay
  var split = $(".split");
  function setMode(mode) {
    if (!split) return;
    split.dataset.citeMode = mode;
    var r = $('input[name="cite-mode"][value="' + mode + '"]'); if (r) r.checked = true;
  }
  $$('input[name="cite-mode"]').forEach(function (r) {
    r.addEventListener("change", function () { if (r.checked) setMode(r.value); });
  });
  // a source's citing sentences: «+N more» opens the rest; clicking a sentence scrolls the essay to it
  $$(".cite-more").forEach(function (b) {
    var more = b.textContent;
    b.addEventListener("click", function () {
      var open = b.getAttribute("aria-expanded") !== "true";
      var list = document.getElementById(b.getAttribute("aria-controls"));
      list.querySelectorAll("li.more").forEach(function (li) { li.hidden = !open; });
      b.setAttribute("aria-expanded", String(open));
      b.textContent = open ? b.dataset.less : more;
      if (open) { var f = list.querySelector("li.more .cite-link"); if (f) f.focus(); }
    });
  });
  $$(".cite-link[data-sid]").forEach(function (b) {
    b.addEventListener("click", function () {
      var sid = b.dataset.sid;
      var hl = document.querySelector('#essay-pages .hl[data-sid="' + sid + '"]');
      if (hl && hl.dataset.look === "0" && split && split.dataset.citeMode === "look") setMode("all");
      if (matchMedia("(max-width: 760px)").matches) { document.body.classList.add("viewing-essay"); }
      document.dispatchEvent(new CustomEvent("result:cite", {detail: {sid: sid, n: b.dataset.n}}));
    });
  });
  // the neutral «not yet matched» group: hidden until its own switch is on
  var um = $("#show-unmatched"), ug = $("#unmatched");
  if (um && ug) um.addEventListener("change", function () { ug.hidden = !um.checked; });

  // the "⋯" menu
  var menuBtn = $("#menu-btn"), menu = $("#menu-list");
  function closeMenu() { if (menu && !menu.hidden) { menu.hidden = true; menuBtn.setAttribute("aria-expanded", "false"); } }
  if (menuBtn && menu) {
    menuBtn.addEventListener("click", function (ev) {
      ev.stopPropagation(); menu.hidden = !menu.hidden; menuBtn.setAttribute("aria-expanded", String(!menu.hidden));
      if (!menu.hidden) { var f = menu.querySelector("a, button"); if (f) f.focus(); }
    });
    document.addEventListener("click", function (ev) { if (!menu.contains(ev.target)) closeMenu(); });
    document.addEventListener("keydown", function (ev) { if (ev.key === "Escape" && !menu.hidden) { closeMenu(); menuBtn.focus(); } });
  }
  var pr = $("#print-btn");
  if (pr) pr.addEventListener("click", function () { closeMenu(); window.print(); });
  window.addEventListener("beforeprint", function () { $$("details.group").forEach(function (d) { d.open = true; }); });

  // delete: a confirmation <dialog>; without JS / <dialog> support, it submits directly as before
  var dlg = $("#delete-dialog"), pendingForm = null;
  $$("form#delete-form").forEach(function (f) {
    f.addEventListener("submit", function (ev) {
      if (f.dataset.ok || !dlg || !dlg.showModal) return;
      ev.preventDefault(); pendingForm = f; closeMenu(); dlg.showModal(); $("#delete-cancel").focus();
    });
  });
  if (dlg) {
    $("#delete-confirm").addEventListener("click", function () { if (pendingForm) { pendingForm.dataset.ok = "1"; dlg.close(); pendingForm.submit(); } });
    $("#delete-cancel").addEventListener("click", function () { dlg.close(); pendingForm = null; });
  }
})();
