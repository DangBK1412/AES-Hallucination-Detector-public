# -*- coding: utf-8 -*-
"""3F round 2: builds the self-authored IN-TEXT DEMO (tests/fixtures/demo_in_text.pdf) for the result-page UI test and the
docs/img/in_text_*.png screenshots. Uses no real essay's content. The same 10-entry reference list as the demo essay
(tests/build_demo_essay.py), so the recorded lookups (demo_essay_responses.json) replay the same verdicts, plus:
  - several sources cited in more than one sentence (the «+N more» list of a source's details);
  - three citations of works that are NOT in the list (`missing_in_list`: the hidden «Not matched» group);
  - one citation with a wrong year («Breiman, 2003»: a `mismatch`, kept in the JSON, never shown);
  - the body cites a textbook that is not in the list either (Manning et al., 2008).
(No `matched_raw` here: a second list after the main one is read as part of it; the UI test marks one item as
`matched_raw` in the JSON instead.)
    python tests/build_in_text_demo.py [path.pdf]
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tests.build_demo_essay import REFERENCES, _Writer  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "tests" / "fixtures" / "demo_in_text.pdf"
TITLE = "Representing and Ranking Text: A Demo Review"
BODY = [
    ("1. Introduction", [
        "This demo essay reviews neural methods that represent text and rank documents. Deep learning allows "
        "computational models that are composed of multiple processing layers to learn representations of data with "
        "multiple levels of abstraction (LeCun et al., 2015).",
        "The Transformer is a network architecture based solely on attention mechanisms, dispensing with recurrence "
        "and convolutions entirely (Vaswani et al., 2017). Recurrent networks with long short-term memory learn to "
        "bridge long time intervals by enforcing constant error flow through special units (Martinez & Okafor, 2008).",
    ]),
    ("2. Retrieval and ranking", [
        "PageRank is a method for rating web pages objectively and mechanically, effectively measuring the human "
        "interest and attention devoted to them (Page et al., 1999). Random forests are combinations of tree "
        "predictors such that each tree depends on the values of a random vector sampled independently (Breiman, 2001).",
        "Sentence-BERT modifies the pretrained BERT network to use siamese and triplet network structures that derive "
        "semantically meaningful sentence embeddings compared using cosine similarity (Reimers & Gurevych, 2019).",
        "Dense passage retrieval later improved open-domain question answering over sparse baselines (Karpukhin et "
        "al., 2020). A benchmark for zero-shot retrieval compared many of these models side by side (Thakur et al., "
        "2021).",
    ]),
    ("3. Discussion", [
        "Attention layers are now the default building block for text encoders (Vaswani et al., 2017). Classic "
        "evaluation measures for ranked lists are described in textbooks on retrieval (Manning et al., 2008).",
        "Siamese encoders are cheap at query time because document vectors can be computed in advance (Reimers & "
        "Gurevych, 2019). Link analysis remains a strong baseline when queries are short (Page et al., 1999).",
        "Ensembles of trees are still used to combine ranking features (Breiman, 2003). Intelligent agents perceive "
        "their environment through sensors and act upon it rationally (Russell & Norvig, 2010).",
        "Recursive lattice embeddings were proposed for multilingual citation graphs (Quellmore & Varnish, 2021), "
        "adaptive tensor pruning for verifiable scholarly retrieval (Halvorsen-Pike, 2019), and a unified theory of "
        "reference hallucination in low-resource writing (Okonkwo-Lindqvist et al., 2023). Representation learning "
        "keeps changing how documents are ranked (LeCun et al., 2015).",
    ]),
]

def build(path=OUT):
    w = _Writer()
    w.heading(TITLE, size=16)
    w.line("Example Student - In-text demo for the citation checker (all content written for this demo)", size=10)
    w.y += 10
    for head, paras in BODY:
        w.heading(head)
        for p in paras:
            w.para(p)
    w.new_page()
    w.heading("REFERENCES")
    for ref in REFERENCES:
        w.para(ref, width=84, indent=24)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    w.doc.save(str(path))
    w.doc.close()
    return Path(path)


if __name__ == "__main__":
    print(build(Path(sys.argv[1]) if len(sys.argv) > 1 else OUT))
