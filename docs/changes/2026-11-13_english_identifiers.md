# 2026-11-13 — English identifiers in the main UI (3E, decision 6)

**Scope:**
- the main-flow pages only: upload (`/`), wait (`/r/<job>` while running) and result;
- their files: `templates/_unified_base.html`, `templates/unified_index.html`, `templates/unified_wait.html`,
  `templates/unified_result.html`, `static/unified.css`, `static/ket_qua_v3.js`, `static/ket_qua_v3_pdf.mjs` (renamed
  in round 3, see "File names" below);
- the Python that emits these names: `ui_view.py`, `unified_web.py`;
- their tests: `tests/test_ui_playwright.py`, `tests/test_unified_web.py`, `tests/test_config.py`,
  `tests/test_end_to_end.py`.

LAB templates are untouched. One separate commit, so it can be reverted on its own.

**Not renamed** (stated so the reader doesn't expect them):
- i18n dictionary keys (`ui('v3.trang')`, `kq.*`, `cho.*`, …). They are data keys in `static/i18n/vi.json` /
  `en.json`, not CSS/HTML/JS identifiers.
- Internal state and value strings, which are part of stored state or i18n keys: the step states `chờ`/`đang chạy`/…
  in state.json, and the collation states `trung`/`khac`/`khong_so` (i18n key suffixes `dc.*`). Only the CSS classes
  derived from them change.
- Form field names (`pdf`, `rubric`, `online_lookup`, `external_ai`, `ai_consent`). They were already English.
- (File names were renamed later, in round 3: see "File names" at the end.)

## Verdict codes (CSS class, `data-verdict`, highlight class, SVG symbol)

| status | old code | new code | old SVG id | new SVG id |
|---|---|---|---|---|
| HALLUCINATED | `bia` | `fabricated` | `i-bia` | `i-fabricated` |
| NOT_FOUND | `ktt` | `not-found` | `i-ktt` | `i-not-found` |
| SUSPICIOUS | `nv` | `suspicious` | `i-nv` | `i-suspicious` |
| NEEDS_VERIFICATION | `cxm` | `needs-check` | `i-cxm` | `i-needs-check` |
| UNVERIFIABLE | `kkd` | `unverifiable` | `i-kkd` | `i-unverifiable` |
| VERIFIED | `dxm` | `verified` | `i-dxm` | `i-verified` |
| (upload icon) | | | `i-tai-len` | `i-upload` |

Derived classes follow the code: `to-<code>` → `hl-<code>` (also `to-ai` → `hl-ai`), `kl-kkd` → `pill-unverifiable`.

## CSS custom properties

| old | new | | old | new |
|---|---|---|---|---|
| `--giay` | `--paper` | | `--doi-chieu` | `--compare-bg` |
| `--trang` | `--white` | | `--<code>-nen` | `--<new code>-bg` |
| `--muc` | `--ink` | | `--<code>-vien` | `--<new code>-border` |
| `--chi` | `--ink-muted` | | `--<code>-chu` | `--<new code>-text` |
| `--ke` | `--rule` | | `--thanh` | `--bar-h` |
| `--ke-nhat` | `--rule-light` | | `--bang` | `--table-w` |
| `--muc-xanh` | `--ink-blue` | | | |

## CSS classes

| old | new | | old | new |
|---|---|---|---|---|
| `trang` | `page` | | `kq-v3` (body) | `result-v3` |
| `dau-trang` | `page-header` | | `thanh` | `topbar` |
| `ten-cong-cu` | `tool-name` | | `can-xem` | `to-review` |
| `ngon-ngu` | `lang-switch` | | `diem` | `score` |
| `thong-bao` | `notice` | | `chua-tra` | `not-looked-up` |
| `loi` | `error` | | `phai` | `right` |
| `phu` | `secondary` | | `quay-lai` | `back` |
| `nut` | `btn` | | `menu-ds` | `menu-list` |
| `chinh` | `primary` | | `ghi-chu` | `note` |
| `xoa` | `danger` | | `so-cho-to` | `highlight-count` |
| `nhap` | `upload-page` | | `phien-ban-menu` | `version-menu` |
| `dan` | `lead` | | `phien-ban` | `version` |
| `vung-tha` | `drop-zone` | | `chia` | `split` |
| `keo-vao` | `drag-over` | | `bai` | `essay` |
| `co-tep` | `has-file` | | `bao` | `message` |
| `cham` / `chuot` | `touch` / `mouse` | | `trang-pdf` | `pdf-page` |
| `ten-tep` | `file-name` | | `so-trang` | `page-number` |
| `du-lieu` | `privacy-note` | | `to` | `hl` |
| `nang-cao` | `advanced` | | `chon` | `selected` |
| `tuy-chon` | `option` | | `so-tron` | `num-badge` |
| `tep-phu` | `file-extra` | | `bang` | `sources` |
| `dong-y` | `consent` | | `bao-bang` | `sources-note` |
| `lien-ket-phu` | `footer-links` | | `ve-diem` | `about-score` |
| `cho` (wait page) | `wait-page` | | `nhom` | `group` |
| `tep` | `file` | | `dem` | `count` |
| `buoc` | `steps` | | `ds` | `list` |
| `ten-buoc` | `step-name` | | `nguon` | `source` |
| `trang-thai` | `state` | | `dong` | `row` |
| `bo-qua` | `skipped` | | `nhan` | `verdict` |
| state `cho` | `waiting` | | `ten` | `title` |
| state `dang-chay` | `running` | | `chi-tiet` | `details` |
| state `xong` | `done` | | `ly-do` | `reason` |
| state `bo-qua` | `skipped` | | `dc` | `collation` |
| state `dang-tat` | `off` | | `truong` | `field` |
| state `loi` | `error` | | `tt` | `field-label` |
| `xac-nhan` (dialog) | `confirm` | | `lech` | `mismatch` |
| `hang` | `actions` | | `gt` | `field-values` |
| `trang-rong` | `empty-page` | | `v` | `value` |
| `xem-bai` (body) | `viewing-essay` | | `trong` | `empty` |
| `xem-trong-bai` | `view-in-essay` | | `mark.khac` | `mark.diff` |
| `khac-noi-dung` | `other-content` | | `kiem` | `check-links` |
| `kl` | `pill` | | `diem-nguon` | `source-score` |
| `cau-trich` | `citing-sentence` | | `khong-tinh` | `not-counted` |

Unchanged (already English or neutral): `sr`, `ok`, `bad`, `muted`, `extra`, `menu`, `content-row`, `ai-*`.

## IDs

| page | old | new |
|---|---|---|
| upload | `form-nhap`, `vung-tha`, `tep-pdf`, `ten-tep`, `goi-y-tep` | `upload-form`, `drop-zone`, `pdf-file`, `file-name`, `file-hint` |
| upload | `du-lieu-gui-di`, `nang-cao`, `tra-cuu`, `tra-cuu-mo-ta` | `privacy-info`, `advanced`, `online-lookup`, `online-lookup-desc` |
| upload | `scholar-tat`, `tep-rubric`, `rubric-mo-ta`, `ai-tat` | `scholar-off`, `rubric-file`, `rubric-desc`, `ai-off` |
| wait | `cho-h1`, `buoc-hien-tai`, `bo-qua`, `loi-job`, `ui-cho` | `wait-h1`, `current-step`, `skipped`, `job-error`, `wait-ui` |
| result | `khong-co-ket-qua`, `nut-xoa`, `hop-xoa`, `hop-xoa-td` | `no-results`, `delete-btn`, `delete-dialog`, `delete-dialog-title` |
| result | `xoa-xac-nhan`, `xoa-huy`, `quay-lai`, `can-xem` | `delete-confirm`, `delete-cancel`, `back`, `to-review` |
| result | `nut-menu`, `menu-ds`, `nut-in`, `bai`, `trang-bai` | `menu-btn`, `menu-list`, `print-btn`, `essay`, `essay-pages` |
| result | `dang-tai-bai`, `khong-bai`, `du-lieu-to` | `essay-loading`, `no-essay`, `highlight-data` |
| result | `dong-<n>`, `ct-<n>`, `trang-<p>` | `row-<n>`, `detail-<n>`, `page-<p>` |

Unchanged: `download-pdf`, `download-json`, `delete-form`, `annotated`, `refs`, `overview`, `content`, `citation-score`,
`in-body-rate`, `ttl-note`, `no-pdf`, `unchecked-note`, `ai-*`, `external-ai`, `steps`, `msg`.

## data-* attributes

| old | new | note |
|---|---|---|
| `data-nhom` (value `khac`) | `data-group` (value `other`) | the other group keys `look` / `review` / `ok` were already English |
| `data-ket-luan` | `data-verdict` | |
| `data-buoc` | `data-step` | same name the wait page already uses |
| `data-xem` | `data-view` | |
| `data-trang` (on `#essay-pages`, the "Trang {n}" label) | `data-page-label` | |
| `data-muc` (the "Mục {n}" label) | `data-entry-label` | |
| `data-trang` (on each rendered page, the page number) | `data-page` | |
| `data-loi` | `data-error` | |
| `data-so-trang` | `data-page-count` | |
| `data-da-ve` | `data-drawn` | |

## JavaScript names

| old | new |
|---|---|
| `window.KQ`, `KQ.chon`, `KQ.tuBai` | `window.ResultPage`, `ResultPage.select`, `ResultPage.fromEssay` |
| event `kq:chon` | `result:select` |
| `chon(n, cuon, giuMo)` | `select(n, scroll, keepOpen)` |
| event detail `{n, cuon}` | `{n, scroll}` |
| `dongMenu`, `nm`, `cho` (pending form), `la`, `mo`, `nx` | `closeMenu`, `menuBtn`, `pendingForm`, `isThis`, `open`, `next` |
| wait page: `cls()` (strips diacritics from the state name) | a `css` map sent in the page's embedded dictionary (`STATE_CSS`) |

## File names (round 3, separate commit)

| old | new |
|---|---|
| `static/ket_qua_v3.js` | `static/result.js` |
| `static/ket_qua_v3_pdf.mjs` | `static/result_pdf.mjs` |

References updated: `templates/unified_result.html` (both `<script>` tags), `static/vendor/pdfjs/README.md`.
