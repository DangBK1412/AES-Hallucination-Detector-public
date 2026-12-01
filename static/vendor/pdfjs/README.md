# pdf.js (bundled in the repo)

The result page (3C, version 3) uses pdf.js to render the essay on a canvas right on the page. The library lives in
the repo, so the page **loads nothing from a CDN or the network** at runtime.

| | |
|---|---|
| package | `pdfjs-dist` **6.5.438** (version pinned) |
| source | https://registry.npmjs.org/pdfjs-dist/-/pdfjs-dist-6.5.438.tgz (downloaded 2026-11-05) |
| verification | shasum `e7f8986ec4ea04057b5d9d2f0e5b63ea94d2303f`, matches the `dist.shasum` npm publishes |
| project | https://github.com/mozilla/pdf.js |
| license | **Apache License 2.0**: `LICENSE`. The image decoders in `wasm/` ship with their own licenses (`LICENSE_*`) |

## Files taken from the package

| file in this repo | file in the package | used for |
|---|---|---|
| `pdf.min.mjs` | `build/pdf.min.mjs` | the main library (ES module) |
| `pdf.worker.min.mjs` | `build/pdf.worker.min.mjs` | the PDF-parsing worker |
| `pdf.renderer.min.mjs` | `build/pdf.renderer.min.mjs` | the rendering part, shipped with 6.x |
| `cmaps/` | `cmaps/` | character maps for CJK fonts / non-embedded fonts |
| `standard_fonts/` | `standard_fonts/` | standard fonts substituted for non-embedded PDF fonts, so text (including Vietnamese) renders correctly |
| `iccs/` | `iccs/` | color profiles |
| `wasm/` | `wasm/jbig2*`, `wasm/openjpeg*`, `wasm/qcms_bg.wasm` + `LICENSE_*` | JBIG2 / JPEG 2000 decoding, color management |

**Not included:**
- `wasm/quickjs-eval.*`: runs JavaScript embedded in a PDF. The page disables this: `isEvalSupported: false`, `enableXfa: false`.
- `legacy/`, `web/`, `types/`, `.map` source maps.

## How the page uses it

`static/result_pdf.mjs`:
- opens `/r/<job>/xem.pdf` (the job's annotated PDF) with `cMapUrl`, `standardFontDataUrl`, `wasmUrl`, `iccUrl`
  pointing into this folder;
- renders each page with `annotationMode: AnnotationMode.DISABLE`, so any highlight already baked into the file
  (a Highlight annotation) is **not** drawn;
- the UI overlays its own HTML highlight layer on top of the page.

The server declares `.mjs` as `text/javascript` (`unified_web.register`), since Windows can report `.mjs` as
`text/plain`, which the browser then refuses to load as a module.

## Bumping the version

1. Download the new version's tarball from the npm registry; compare `dist.shasum`.
2. Copy over exactly the files listed in the table above.
3. Update the version, shasum, and download date in this README.
4. Run `python eval/test_ui_playwright.py`: checks that pdf.js loads from this folder, renders pages, and doesn't
   draw over the app's own highlights.
