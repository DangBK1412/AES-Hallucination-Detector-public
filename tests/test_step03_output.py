"""A quick test of step03_claim_extraction.py -- runs step02 (feedback) then step03
(atomic-claim splitting) on 1 sections.json file (a self-authored sample report in test_reports/)."""
import json

from step02_feedback_generation import generate_feedback, mock_generate_feedback, _client as fb_client
from step03_claim_extraction import decompose_claims, call_llm_ollama, mock_llm_call, _client as claim_client

JSON_PATH = "test_reports/report_01_good_match_sections.json"  # release/1.0: a self-authored sample report (was output/ -- real data); point at another file if you like
SECTION_KEYWORD = "concurrent"  # keyword used to pick a section; change it if nothing matches

with open(JSON_PATH, encoding="utf-8") as f:
    sections = json.load(f)

content_sections = [s for s in sections if s["section_type"] == "content"]
target = next(
    (s for s in content_sections if SECTION_KEYWORD.lower() in s["title"].lower()),
    content_sections[0],
)
essay_excerpt = target["full_text"] or target["text"]

criterion = "System design quality -- does the solution address scalability challenges?"

try:
    fb_client.list()
    use_ollama = True
except Exception:
    use_ollama = False

fb_fn = generate_feedback if use_ollama else mock_generate_feedback
claim_fn = call_llm_ollama if use_ollama else mock_llm_call

print(f"File: {JSON_PATH}")
print(f"Section: {target['title']!r} (page {target['page_start']})")
print(f"Using {'local Ollama' if use_ollama else 'MOCK (Ollama not reachable)'}\n")

feedback = fb_fn(criterion, essay_excerpt)
print("=" * 60)
print("STAGE 2 -- Feedback (sinh ra o buoc truoc):")
print("=" * 60)
print(feedback)

claims = decompose_claims(feedback, llm_call_fn=claim_fn)
print("\n" + "=" * 60)
print(f"STAGE 3 -- Extracted {len(claims)} atomic claim(s):")
print("=" * 60)
for i, c in enumerate(claims, 1):
    print(f"  {i}. {c}")
