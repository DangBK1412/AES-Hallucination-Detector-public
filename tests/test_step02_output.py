"""A quick test of step02_feedback_generation.py on 1 sections.json file (a self-authored sample report in test_reports/)."""
import json

from step02_feedback_generation import generate_feedback, mock_generate_feedback, _client

JSON_PATH = "test_reports/report_01_good_match_sections.json"  # release/1.0: a self-authored sample report (was output/ — real data, untracked); point at another file if you like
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
    _client.list()
    use_ollama = True
except Exception:
    use_ollama = False

fn = generate_feedback if use_ollama else mock_generate_feedback
print(f"File: {JSON_PATH}")
print(f"Section: {target['title']!r} (page {target['page_start']})")
print(f"Using {'local Ollama' if use_ollama else 'MOCK (Ollama not reachable)'}\n")

feedback = fn(criterion, essay_excerpt)
print("Generated feedback:\n")
print(feedback)
