# 3F measurement samples (arXiv ids only)

- `sample3_ids.txt` — the author-year sample measured on 2026-11-26 (seed 20261125); development data for round 1f.
- `sample4_ids.txt` — the FINAL measurement sample (seed 20261127), chosen and downloaded on 2026-11-27 with the same
  procedure (`C:\Users\anhem\citation_eval_scripts\3F\sample3_select_download.py --seed 20261127 --out …/sample4
  --exclude-ids …/sample3_ids.txt`): same window 2026-11-01 .. 2026-11-20, econ / stat / q-bio / astro-ph by primary
  category, minus the 20 dev2, the 10 test2 (`ids.txt` only) and the 10 sample-3 papers; only the download and the
  citation-style check were run (no matcher). Committed BEFORE the 1f matcher is run on it; to be measured after the
  owner tags the 1f code (`in-text-1f`). 12 downloads: econ 3/3, stat 3/3, q-bio 3/2 (1 too few markers), astro-ph 3/2
  (1 no reference heading); no HTTP 429.
