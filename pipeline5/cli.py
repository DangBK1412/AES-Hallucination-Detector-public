"""Command-line entry point -- moved out of run_pipeline_5.py's
argparse/__main__ block (pure file-split, no logic changes). Wrapped in a
main() function so run_pipeline_5.py (repo root) can invoke it when run
directly, while this module keeps its own `python -m pipeline5.cli ...`
entry point too."""

import argparse

from step01_parse_sections import attach_full_text, parse_file, sections_to_json

from .collect import run_pipeline5_collect
from .reporting import _print_pipeline5_result


def run_pipeline5(json_path: str, chunk_words: int, max_chunks: int | None, unsupported_only: bool,
                   backend: str = "ollama", max_workers: int = 1, lang: str = "en",
                   mode: str = "detailed", check_factual_errors: bool = False,
                   check_contradictions: bool = False, use_cache: bool = True) -> None:
    # Che do 'lecturer' can cac claim da phan loai + Tier 1 factual_error +
    # contradicted_by_evidence -> luon --unsupported-only VA bat ca 2 check.
    if mode == "lecturer":
        unsupported_only = True
        check_factual_errors = True
        check_contradictions = True
    result = run_pipeline5_collect(json_path, chunk_words=chunk_words, max_chunks=max_chunks,
                                    unsupported_only=unsupported_only, backend=backend,
                                    max_workers=max_workers, check_factual_errors=check_factual_errors,
                                    check_contradictions=check_contradictions, use_cache=use_cache)
    _print_pipeline5_result(result, lang=lang, mode=mode, json_path=json_path, backend=backend)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("json_path", help="Path to *_sections.json (output of parse_sections.py)")
    parser.add_argument("--raw", action="store_true", help="Treat input as a raw .md file and parse it first")
    parser.add_argument("--chunk-words", type=int, default=400,
                         help="Words per chunk for claim extraction (default 400 -- bigger than AES Stage 4's chunks, "
                              "since more context is needed to find arguments/evidence).")
    parser.add_argument("--max-chunks", type=int, default=None,
                         help="Limit the number of chunks processed (for quick tests on long documents, each chunk = 2 LLM calls).")
    parser.add_argument("--unsupported-only", action="store_true",
                         help="ONLY find and print claims LACKING evidence (skip listing claims with enough evidence) -- "
                              "English output, grouped by TYPE of missing evidence instead of by section. "
                              "Fewer output tokens, so usually faster than the full mode.")
    parser.add_argument("--backend", choices=["ollama", "openai"], default="ollama",
                         help="LLM backend: 'ollama' (local qwen3:4b, default) or 'openai' "
                              "(OpenAI API, model gpt-4o-mini -- faster, costs tokens, needs OPENAI_API_KEY).")
    parser.add_argument("--workers", type=int, default=1,
                         help="Number of chunks run IN PARALLEL (only >1 with --backend openai, e.g. 8). "
                              "Keep 1 with local Ollama.")
    parser.add_argument("--lang", choices=["en", "vi"], default="en",
                         help="Display language for --unsupported-only results: 'en' (default) or 'vi'. "
                              "NO extra model calls -- the translation already comes in the same audit call.")
    parser.add_argument("--mode", choices=["detailed", "lecturer"], default="detailed",
                         help="'detailed' (default) = the old report, listing each sentence for the STUDENT to fix. "
                              "'lecturer' = a SUMMARY for the grading INSTRUCTOR (grouped by impact on the "
                              "assessment, merged by chapter, no score). 'lecturer' automatically enables "
                              "--unsupported-only, --check-factual-errors AND --check-contradictions.")
    parser.add_argument("--check-factual-errors", action="store_true",
                         help="Adds 1 SEPARATE LLM CALL per chunk checking for 'misattributing technology "
                              "features A<->B' (claim_type=factual_error, the highest severity). Roughly doubles "
                              "the number of calls (cost/time slightly up, see experiment_factual_error.py). "
                              "OFF by default -- lecturer mode turns it on.")
    parser.add_argument("--check-contradictions", action="store_true",
                         help="Adds 1 cross-section PASS AFTER the audit: compares positive self-assessment sentences in "
                              "the Conclusion/Significance with the Testing chapter's figures (claim_type="
                              "contradicted_by_evidence, the highest severity). ~+$0.002/+17s. "
                              "OFF by default -- lecturer mode turns it on.")
    parser.add_argument("--no-cache", action="store_true",
                         help="SKIP the on-disk LLM result cache (.audit_cache/) -- forces calling the LLM "
                              "again for EVERY chunk/candidate even if the content is unchanged. Use when debugging "
                              "or to see the model's real variance. Default: the cache is used.")
    args = parser.parse_args()

    json_path = args.json_path
    if args.raw:
        sections = parse_file(json_path)
        attach_full_text(sections)
        json_path = json_path.rsplit(".", 1)[0] + "_sections.json"
        with open(json_path, "w", encoding="utf-8") as f:
            f.write(sections_to_json(sections))
        print(f"Parsed raw file -> {json_path}\n")

    run_pipeline5(json_path, args.chunk_words, args.max_chunks, args.unsupported_only,
                  backend=args.backend, max_workers=args.workers, lang=args.lang, mode=args.mode,
                  check_factual_errors=args.check_factual_errors,
                  check_contradictions=args.check_contradictions,
                  use_cache=not args.no_cache)


if __name__ == "__main__":
    main()
