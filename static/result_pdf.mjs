// 3C, version 3: the result page's essay pane — pdf.js (static/vendor/pdfjs, bundled in the repo) renders the
// annotated PDF with annotationMode DISABLE (not drawing any highlights already in the file), then overlays an HTML
// highlight layer from citations[].pdf_boxes (3F round 2: + the citing sentences of the matched in-text citations),
// with a round badge = the entry's number in the reference list. A page
// is rendered once scrolled to (IntersectionObserver); the page frame keeps the right aspect ratio from the start so
// scrolling to a highlight works even before the page is rendered. Loads nothing from outside.
const box = document.getElementById("essay-pages");
const ds = box.dataset;
const marks = JSON.parse(document.getElementById("highlight-data").textContent);
const pdfjs = await import(ds.pdfjs + "pdf.min.mjs");
pdfjs.GlobalWorkerOptions.workerSrc = ds.pdfjs + "pdf.worker.min.mjs";

const pages = new Map();          // page number -> {el, page, done}
let pending = null;               // the source to scroll to once the essay finishes opening

function pct(v, of) { return (v / of * 100).toFixed(3) + "%"; }

function overlay(el, view, list) {
  const [, , w, h] = view;
  const used = new Map();
  const seen = new Set();
  for (const m of list) {
    const [x0, y0, x1, y1] = m.bbox;
    const s = document.createElement("span");
    s.className = "hl hl-" + m.cls;
    s.dataset.kind = m.kind;
    if (m.sid !== undefined) s.dataset.sid = m.sid;           // 3F round 2: a citing sentence of a matched citation
    if (m.look !== undefined) s.dataset.look = m.look ? "1" : "0";
    Object.assign(s.style, {left: pct(x0, w), top: pct(y0, h), width: pct(x1 - x0, w), height: pct(y1 - y0, h)});
    if (m.n !== null) {
      s.dataset.n = m.n;
      s.title = ds.entryLabel.replace("{n}", m.n);
      s.addEventListener("click", () => window.ResultPage.fromEssay(m.n));
    } else {
      s.title = m.kind === "cite" ? ds.cite : ds.ai;
    }
    el.appendChild(s);
    const key = m.n + "|" + m.kind;
    if (m.n !== null && !seen.has(key)) {          // a round badge in the left margin, level with the first line of each highlight (entry / citing sentence)
      seen.add(key);
      const row = Math.round(y0);
      const slot = used.get(row) || 0;
      used.set(row, slot + 1);
      const b = document.createElement("span");
      b.className = "num-badge " + m.cls;
      b.dataset.n = m.n;
      b.dataset.kind = m.kind;
      if (m.look !== undefined) b.dataset.look = m.look ? "1" : "0";
      b.setAttribute("role", "button");
      b.tabIndex = 0;
      b.setAttribute("aria-label", ds.entryLabel.replace("{n}", m.n));
      b.textContent = m.n;
      // 1.2.0: two columns in the margin, then the next badges go one row down (a sentence citing 3+ sources stays
      // inside the page instead of spilling past its left edge)
      Object.assign(b.style, {left: `var(--badge-col${slot % 2})`, top: pct(y0, h),
                              marginTop: `calc(${Math.floor(slot / 2)} * (var(--badge-h) + 2px))`});
      b.addEventListener("click", () => window.ResultPage.fromEssay(m.n));
      b.addEventListener("keydown", (ev) => { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); window.ResultPage.fromEssay(m.n); } });
      el.appendChild(b);
    }
  }
}

async function draw(p) {
  const info = pages.get(p);
  if (info.done) return;
  info.done = true;
  const width = info.el.clientWidth;
  const base = info.page.getViewport({scale: 1});
  const ratio = window.devicePixelRatio || 1;
  const vp = info.page.getViewport({scale: width / base.width * ratio});
  const c = document.createElement("canvas");
  c.width = Math.floor(vp.width);
  c.height = Math.floor(vp.height);
  info.el.prepend(c);
  await info.page.render({canvas: c, canvasContext: c.getContext("2d"), viewport: vp,
                          annotationMode: pdfjs.AnnotationMode.DISABLE}).promise;
  info.el.dataset.drawn = "1";
}

const shown = (e) => e.getClientRects().length > 0;   // not hidden by the citing-sentence mode
const motion = () => (matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth");

function scrollTo(n) {
  // prefer the in-body citing sentence; fall back to the reference-list entry
  const all = (sel) => [...document.querySelectorAll(sel)].filter(shown);
  const target = all(`#essay-pages .num-badge[data-n="${n}"][data-kind="sentence"]`)[0]
    || all(`#essay-pages .num-badge[data-n="${n}"][data-kind="cite"]`)[0]
    || all(`#essay-pages .num-badge[data-n="${n}"]`)[0];
  if (!target) return false;
  target.scrollIntoView({block: "center", behavior: motion()});
  return true;
}

// 3F round 2: a citing sentence clicked in a source's details -> scroll to that sentence's first highlight
let pendingCite = null;
function scrollToCite(sid, n) {
  const hl = document.querySelector(`#essay-pages .hl[data-sid="${sid}"]`);
  if (!hl) { pendingCite = {sid, n}; return; }
  document.querySelectorAll("#essay-pages .hl.current").forEach((t) => t.classList.remove("current"));
  document.querySelectorAll(`#essay-pages .hl[data-sid="${sid}"]`).forEach((t) => t.classList.add("current"));
  hl.scrollIntoView({block: "center", behavior: motion()});
}
document.addEventListener("result:cite", (ev) => scrollToCite(ev.detail.sid, ev.detail.n));

function select(n, scroll) {
  document.querySelectorAll("#essay-pages .hl, #essay-pages .num-badge").forEach((t) => t.classList.toggle("selected", t.dataset.n === String(n)));
  if (scroll && !scrollTo(n)) pending = n;
}
document.addEventListener("result:select", (ev) => select(ev.detail.n, ev.detail.scroll));

try {
  const doc = await pdfjs.getDocument({
    url: ds.pdf, cMapUrl: ds.pdfjs + "cmaps/", cMapPacked: true, standardFontDataUrl: ds.pdfjs + "standard_fonts/",
    wasmUrl: ds.pdfjs + "wasm/", iccUrl: ds.pdfjs + "iccs/", isEvalSupported: false, enableXfa: false,
  }).promise;
  document.getElementById("essay-loading").remove();
  const io = new IntersectionObserver((entries) => {
    for (const e of entries) if (e.isIntersecting) draw(Number(e.target.dataset.page));
  }, {root: document.getElementById("essay"), rootMargin: "600px 0px"});
  for (let p = 1; p <= doc.numPages; p++) {
    const page = await doc.getPage(p);
    const view = page.view;
    const el = document.createElement("div");
    el.className = "pdf-page";
    el.id = "page-" + p;
    el.dataset.page = p;
    el.style.aspectRatio = `${view[2] - view[0]} / ${view[3] - view[1]}`;
    const lab = document.createElement("span");
    lab.className = "page-number";
    lab.textContent = ds.pageLabel.replace("{n}", p);
    el.appendChild(lab);
    box.appendChild(el);
    pages.set(p, {el, page, done: false});
    overlay(el, view, marks.filter((m) => m.page === p));
    io.observe(el);
  }
  box.dataset.pageCount = String(doc.numPages);
  const open = document.querySelector('.row[aria-expanded="true"]');
  if (pendingCite !== null) { const c = pendingCite; pendingCite = null; scrollToCite(c.sid, c.n); }
  else if (pending !== null) { const n = pending; pending = null; select(n, true); }
  else if (open) select(open.dataset.n, false);
} catch (e) {
  const p = document.getElementById("essay-loading");
  if (p) p.textContent = (p.dataset.error || "") + " " + e;
  box.dataset.error = String(e);
}
