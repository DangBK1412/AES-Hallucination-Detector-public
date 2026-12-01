# -*- coding: utf-8 -*-
"""3B-4 task 0b: builds the self-authored DEMO ESSAY (eval/fixtures/demo_essay.pdf). Uses no real essay's content. A
10-entry reference list:
  - 5 REAL, public documents: with a DOI (LeCun et al. 2015; Reimers & Gurevych 2019), with an arXiv id (Vaswani et al.
    2017), a technical report usually only on Scholar (Page et al. 1999), a book (Russell & Norvig 2010);
  - 3 MADE-UP documents (the titles and authors don't exist);
  - 1 real document but with BOTH the author and the year WRONG ("Long short-term memory", 1997 by Hochreiter & Schmidhuber);
  - 1 real document but carrying ANOTHER PAPER's DOI ("Random forests" by Breiman 2001, with LeCun et al. 2015's DOI).
3B-7 task 2: the body also has UNSUPPORTED_CLAIMS — 3 claims WITHOUT a source (self-authored, made-up figures, no
citation), each standing alone, not touching any sentence with a citation -> the reference list, citing sentences and
lookup results are unchanged; used to try the «Nhận xét của AI» (AI comments) section. The 10-entry list is unchanged.
EXPECTED[i] = the expected status of entry i (under the 3A-2 rules), to compare against when run for real.
    python eval/build_demo_essay.py [path.pdf]
"""
import sys
import textwrap
from pathlib import Path

import fitz

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "tests" / "fixtures" / "demo_essay.pdf"
PAGE_W, PAGE_H, LEFT, TOP, BOTTOM = 595, 842, 72, 80, 770
FONT, BOLD = "tiro", "tibo"

TITLE = "Neural Methods for Text Representation and Retrieval: A Short Review"
# 3B-7: 3 sentences deliberately WITHOUT a source (figures made up for the demo, no citation)
UNSUPPORTED_CLAIMS = [
    "Today more than 85% of university instructors check student reference lists with automated tools.",
    "Neural rankers have completely replaced keyword search in every commercial search engine since 2020.",
    "Students who use a reference manager make 40% fewer citation errors than students who format references by hand.",
]
BODY = [
    ("1. Introduction", [
        "This short essay reviews neural methods that represent text and rank documents. Deep learning allows "
        "computational models that are composed of multiple processing layers to learn representations of data with "
        "multiple levels of abstraction (LeCun et al., 2015).",
        UNSUPPORTED_CLAIMS[0],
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
        UNSUPPORTED_CLAIMS[1],
    ]),
    ("3. Open problems", [
        "Intelligent agents perceive their environment through sensors and act upon it rationally (Russell & Norvig, "
        "2010). Recursive lattice embeddings were proposed for multilingual citation graphs (Quellmore & Varnish, 2021), "
        "adaptive tensor pruning for verifiable scholarly retrieval (Halvorsen-Pike, 2019), and a unified theory of "
        "reference hallucination in low-resource writing (Okonkwo-Lindqvist et al., 2023).",
        UNSUPPORTED_CLAIMS[2],
    ]),
]
REFERENCES = [
    "LeCun, Y., Bengio, Y., & Hinton, G. (2015). Deep learning. Nature, 521(7553), 436-444. "
    "https://doi.org/10.1038/nature14539",
    "Vaswani, A., Shazeer, N., Parmar, N., Uszkoreit, J., Jones, L., Gomez, A. N., Kaiser, L., & Polosukhin, I. (2017). "
    "Attention is all you need. arXiv:1706.03762",
    "Page, L., Brin, S., Motwani, R., & Winograd, T. (1999). The PageRank citation ranking: Bringing order to the web. "
    "Stanford InfoLab.",
    "Russell, S., & Norvig, P. (2010). Artificial intelligence: A modern approach (3rd ed.). Prentice Hall.",
    "Reimers, N., & Gurevych, I. (2019). Sentence-BERT: Sentence embeddings using Siamese BERT-networks. In Proceedings "
    "of EMNLP-IJCNLP 2019 (pp. 3982-3992). https://doi.org/10.18653/v1/D19-1410",
    "Quellmore, T., & Varnish, D. (2021). Recursive lattice embeddings for multilingual citation graphs. Journal of "
    "Computational Bibliometrics, 14(2), 233-251.",
    "Halvorsen-Pike, R. (2019). Adaptive tensor pruning for verifiable scholarly retrieval. Proceedings of the "
    "International Workshop on Synthetic Knowledge Systems, 88-97.",
    "Okonkwo-Lindqvist, M., Prasetyo, B., & Duval, C. (2023). A unified theory of reference hallucination in "
    "low-resource academic writing. Annals of Applied Epistemic Computing, 7(1), 1-29.",
    "Martinez, P., & Okafor, L. (2008). Long short-term memory. Neural Computation, 9(8), 1735-1780.",
    "Breiman, L. (2001). Random forests. Machine Learning, 45(1), 5-32. https://doi.org/10.1038/nature14539",
]
# Expectations under the 3A-2 rules (compared against the real run's results in the 3B-4 report)
EXPECTED = [
    ("LeCun 2015 — DOI thật", "VERIFIED"),
    ("Vaswani 2017 — mã arXiv", "VERIFIED"),
    ("Page 1999 — báo cáo kỹ thuật (Scholar)", "VERIFIED"),
    ("Russell & Norvig 2010 — sách", "VERIFIED"),
    ("Reimers & Gurevych 2019 — DOI thật", "VERIFIED"),
    ("Quellmore & Varnish 2021 — BỊA", "NOT_FOUND"),
    ("Halvorsen-Pike 2019 — BỊA", "NOT_FOUND"),
    ("Okonkwo-Lindqvist 2023 — BỊA", "NOT_FOUND"),
    ("«Long short-term memory» — sai tác giả + năm", "HALLUCINATED"),
    ("Breiman 2001 — DOI của bài khác", "HALLUCINATED"),
]


class _Writer:
    def __init__(self):
        self.doc = fitz.open()
        self.new_page()

    def new_page(self):
        self.page = self.doc.new_page(width=PAGE_W, height=PAGE_H)
        self.page.insert_text((PAGE_W / 2 - 4, 815), str(len(self.doc)), fontsize=10, fontname=FONT)
        self.y = TOP

    def line(self, text, size=12, font=FONT, x=LEFT, lead=17):
        if self.y > BOTTOM:
            self.new_page()
        self.page.insert_text((x, self.y), text, fontsize=size, fontname=font)
        self.y += lead

    def heading(self, text, size=15):
        self.y += 6
        self.line(text, size=size, font=BOLD, lead=26)

    def para(self, text, width=86, indent=0):
        for i, ln in enumerate(textwrap.wrap(text, width=width)):
            self.line(ln, x=LEFT + (indent if i else 0))
        self.y += 10


def build(path=OUT):
    w = _Writer()
    w.heading(TITLE, size=16)
    w.line("Example Student - Demo essay for the citation checker (all content written for this demo)", size=10)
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
