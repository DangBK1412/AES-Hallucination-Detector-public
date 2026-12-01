"""CLI result printers -- moved verbatim out of run_pipeline_5.py (pure
file-split, no logic changes)."""

from .lecturer_summary import _print_lecturer_summary
from .taxonomy import CLAIM_TYPE_VI, SEVERITY_VI


def _print_unsupported_only_result(result: dict, lang: str = "en") -> None:
    """Prints the --unsupported-only mode result: counts by severity at the top, grouped
    HIGH -> MEDIUM -> LOW, within each level grouped by claim_type, and finally
    the "Excluded" section (system specs removed by the pre-filter). lang: 'en'
    (default) or 'vi' -- only switches the displayed field."""
    vi = lang == "vi"
    sc = result.get("severity_counts", {"high": 0, "medium": 0, "low": 0, "excluded": 0})
    n_cand = result.get("n_candidates", len(result["claims"]) + sc.get("excluded", 0))

    print(f"\nLLM backend: {result.get('backend', 'ollama')}")
    if vi:
        print(f"{n_cand} claim ứng viên → {sc['high']} nghiêm trọng cao, {sc['medium']} trung bình, "
              f"{sc['low']} thấp, {sc['excluded']} bị loại (đặc tả hệ thống). (lang=vi)")
    else:
        print(f"Found {n_cand} candidate claims → {sc['high']} high severity, {sc['medium']} medium, "
              f"{sc['low']} low, {sc['excluded']} excluded as design spec. (lang=en)")

    # Issue 4: funnel raw -> dedupe -> candidates -> excluded/kept
    fn = result.get("funnel")
    if fn:
        print(f"Funnel: {fn['raw_claims']} raw LLM claims -> -{fn['dedupe_dropped']} dedupe "
              f"-> {fn['candidates']} candidates -> -{fn['excluded']} excluded -> {fn['kept']} kept")
    nrf = result.get("n_review_flagged", 0)
    if nrf:
        print(f"⚠ {nrf} claim(s) flagged for review (reason vs claim_type inconsistent) -- see [R] marks")
    print()

    # Issue 4: per-section trace (verifying the Actor table / 5.1.1 etc. went through the whole pipeline)
    trace = result.get("per_section_trace") or []
    if trace:
        print("=" * 70)
        print("PER-SECTION TRACE (chunks -> raw claims -> kept / excluded)" if not vi
              else "TRACE THEO SECTION (chunk -> claim raw -> kept / excluded)")
        print("=" * 70)
        for row in trace:
            print(f"  {row['section'][:48]:48}  chunks={row['chunks']:>2}  raw={row['raw_claims']:>3}  "
                  f"kept={row['kept']:>3}  excluded={row['excluded']:>2}")
        snc = result.get("sections_no_chunk") or []
        if snc:
            print(f"\n  ({len(snc)} content section(s) had NO chunk -- dropped at chunking as parent "
                  f"section, not lost later):")
            for t in snc:
                print(f"    - {t}")
        print()

    for sev in ("high", "medium", "low"):
        rows = [c for c in result["claims"] if c["severity"] == sev]
        if not rows:
            continue
        sev_label = SEVERITY_VI[sev] if vi else sev.upper()
        print("=" * 70)
        print(f"{sev_label} SEVERITY ({len(rows)})" if not vi else f"MỨC {sev_label} ({len(rows)})")
        print("=" * 70)
        by_type: dict[str, list[dict]] = {}
        for c in rows:
            by_type.setdefault(c["claim_type"], []).append(c)
        for ctype, claims in by_type.items():
            tlabel = CLAIM_TYPE_VI[ctype] if vi else ctype
            print(f"\n## {tlabel} ({len(claims)})")
            for c in claims:
                claim_txt = c.get("claim_vi", c["claim"]) if vi else c["claim"]
                reason_txt = c.get("reason_vi", c["reason"]) if vi else c["reason"]
                cnote = c.get("confidence_note", "")
                rmark = " [R]" if c.get("review_flag") else ""
                print(f'  "{claim_txt}" [{c["section_title"]}]{rmark}')
                print(f"      type={c['claim_type']}  action={c['suggested_action']}  "
                      f"confidence={c['confidence']}" + (f" ({cnote})" if cnote else ""))
                if c.get("review_flag"):
                    print(f"      ⚠ REVIEW: {c['review_reason']}")
                print(f"      {'Lý do' if vi else 'Reason'}: {reason_txt}")

    excluded = result.get("excluded", [])
    if excluded:
        print("\n" + "=" * 70)
        title = ("BỊ LOẠI - đặc tả hệ thống, không audit" if vi
                 else "EXCLUDED - design spec, not audited")
        print(f"{title} ({len(excluded)})")
        print("=" * 70)
        for e in excluded:
            claim_txt = e.get("claim_vi", e["claim"]) if vi else e["claim"]
            print(f'  "{claim_txt}" [{e["section_title"]}]')
            print(f"      {'Loại vì' if vi else 'Excluded'}: {e['exclude_reason']}")

    print("\n" + "=" * 70)
    print("PROCESSING TIME")
    print("=" * 70)
    _calls = "2 calls/chunk incl. factual_error" if result.get("check_factual_errors") else "1 call/chunk"
    labels = {
        "parsing": "Essay parsing + chunking",
        "backend_check": "LLM backend check",
        "claim_extraction_and_support_check": f"Find unsupported claims (LLM, {_calls})",
    }
    if result.get("check_contradictions"):
        labels["contradiction_check"] = "Cross-section contradiction pass (Step 3)"
    for key, label in labels.items():
        print(f"  {label:<45} {result['stage_times'].get(key, 0):>8.2f}s")
    print(f"  {'Total':<45} {result['elapsed_seconds']:>8.2f}s")
    print("=" * 70)


def _print_pipeline5_result(result: dict, lang: str = "en", mode: str = "detailed",
                            json_path: str = "", backend: str = "openai") -> None:
    if result.get("unsupported_only"):
        if mode == "lecturer":
            _print_lecturer_summary(result, lang=lang, json_path=json_path, backend=backend)
        else:
            _print_unsupported_only_result(result, lang=lang)
        return

    print(f"\nLLM backend: {result.get('backend', 'ollama')}")
    print(f"Processed {result['n_chunks']} chunk(s), extracted {len(result['claims'])} claim(s) total.\n")

    print("=" * 70)
    print("ALL CLAIMS, GROUPED BY SECTION")
    print("=" * 70)
    by_section: dict[str, list[dict]] = {}
    for c in result["claims"]:
        by_section.setdefault(c["section_title"], []).append(c)
    for title, claims in by_section.items():
        print(f"\n[{title}]")
        for c in claims:
            tag = "OK" if c["supported"] else "KHONG HO TRO"
            print(f"  ({tag}) {c['claim']}")

    unsupported = [c for c in result["claims"] if not c["supported"]]
    print("\n" + "=" * 70)
    print(f"UNSUPPORTED CLAIMS ({len(unsupported)}/{len(result['claims'])})")
    print("=" * 70)
    if not unsupported:
        print("No claim was flagged -- every claim has a reason/mechanism/figure alongside it in its own passage.")
    for c in unsupported:
        print(f"  - [{c['section_title']}] \"{c['claim']}\"")
        print(f"      Reason: {c['reason']}")

    print("\n" + "=" * 70)
    print("THOI GIAN XU LY")
    print("=" * 70)
    labels = {
        "parsing": "Essay Parsing + chunking",
        "backend_check": "LLM backend check",
        "claim_extraction_and_support_check": "Claim extraction + support check (LLM, 1 call/chunk)",
    }
    for key, label in labels.items():
        print(f"  {label:<45} {result['stage_times'].get(key, 0):>8.2f}s")
    print(f"  {'Total':<45} {result['elapsed_seconds']:>8.2f}s")
    print("=" * 70)
