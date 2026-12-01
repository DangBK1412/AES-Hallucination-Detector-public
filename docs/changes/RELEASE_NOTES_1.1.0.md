# citation-checker 1.1.0 — release notes

Released on top of 1.0.1 (tag `v1.0.1`). Source checking ("does this cited source exist?") is more accurate on real
reference lists: far fewer real sources are flagged as fabricated or not found. Scores and thresholds from the thesis are
unchanged. Work item 3A-7 (change logs: `docs/changes/2026-11-19_v2_round2.md`; the measurement is on the `eval/v2`
branch, `eval/changes/2026-11-25_3A-7_round3.md`).

## What changed
- **Entries without a title** (physics / chemistry / astrophysics style: authors, journal, volume, page) are now
  recognized. They are checked by their DOI, or by a structured Crossref lookup (journal, volume, first page, year,
  first author). If neither works, the entry is "Unverifiable", never "Not found" or "Fabricated".
- **Titles taken from the right place** in more styles: an italic title right after the authors; ACM style
  ("Authors. 2026. Title."); IEEE style without quotes ("A. Doe, Title, *Journal*, vol.").
- **More reference-list headings**: Vietnamese variants («Danh mục / Danh sách (các) tài liệu tham khảo», «Nguồn tham
  khảo»), accents stored decomposed in the PDF, numbered headings («6. Tài liệu tham khảo», "VI. References"), and
  French, German, Spanish and Portuguese headings.
- **Gentler, more robust arXiv use**: one connection at a time, at least 3 s between calls, a wait after a 429 / 503,
  https only; a limited number of retries after an outage, and one final retry pass before an entry is left
  "Unverifiable".
- **A record with no author is not enough for "Verified"**: when the matching record lists no author, the entry is
  "Doubtful" (year matches) or "Needs verification" (no year either).

## Measured (3A-7 round 3, a test set of 10 arXiv papers not used during development; 261 real sources)
- Real sources wrongly flagged (strict: "Fabricated" / "Not found"): **8.8% → 1.9%** (lenient, adding "Doubtful" /
  "Needs verification": 19.2% → 11.9%). Paired over the same sources (the 154 both versions concluded on): strict 17
  fewer, none new; lenient 19 fewer, 1 new.
- Known limit: in 4 of the 10 papers the reference list is not cut into entries (unnumbered NeurIPS style, alphabetic
  keys like [BY09], Chicago author-date, no list heading), so about 40% of the test sources get no verdict at all —
  the same as in 1.0.1 (backlog item 12).
- On the set of AI-written essays (D) and the synthetic lists (B), detection of fabricated sources is about the same as
  1.0.1 (B identical; D strict recall 30% → 35%, mostly from the two Vietnamese-headed essays 1.0.1 could not read).
- On D at the lenient level v2 wrongly flags 2 more real sources than 1.0.1 (paired: 2 new, none fewer; p = 0.5), and
  lenient precision drops from 77.2% to 72.6%.

## Compatibility
- The thesis thresholds and score weights are unchanged (85 / 60 / 90 / ±1; 0.35 / 0.20 / 0.15 / 0.30).
- `config_hash` changes to `b68fb5c614a144c9` because of one new rule key (`verdict_rules.record_missing_author`);
  without the new keys it is still the thesis value `c90492ca9d4a96d3`.
- New config keys: `lookup.breaker_reopen_after_s`, `lookup.breaker_max_trials`, `lookup.final_retry`,
  `verdict_rules.record_missing_author`; `lookup.arxiv_api` is now https.
- The self-authored demo gives the same result as 1.0.1 (S̄ 65, the same 10 statuses).
