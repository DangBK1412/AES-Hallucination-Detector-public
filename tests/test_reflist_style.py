# -*- coding: utf-8 -*-
"""
A test set for classify_reference_style() (REFLIST-APA-STYLE-01,
checker/compliance_checks_v1.py). The APA examples are taken VERBATIM from sections
2.6.2-2.6.3 of the regulation (docs/huong_dan_extracted_text.txt, with the line noted
next to each example) -- ground truth provided by the university. The IEEE examples
are taken verbatim from baocao2's reference list (hand-checked). The "none" examples
are taken verbatim from P2P's reference list.

Run before changing APA_ENTRY_SIGNAL / _IEEE_SIGNALS:
    python eval/test_reflist_style.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from checker.compliance_checks_v1 import classify_reference_style, _is_merged

APA = [
    "Smith, R. (2010). Rethinking teacher education: Teacher education in the knowledge age. Sydney, Australia: AACLM Press.",  # line 90
    "Dempsey, I. (2012). The use of individual education programs for children in Australian Schools. Australasian Journal of Special Education, 36(1), 21-31. DOI: 10.1017/jse.2012.5",  # line 100
    "Richards, K. C. (1997). Views on globalization. In H. L. Vivaldi (Ed.), Australia in a global world (pp. 29-43). Sydney, Australia: Century.",  # line 111 -- has "(pp. ...)" but is still APA
    "Scheinin, P. (2009). Using student assessment to improve teaching and educational policy. In M. O'Keefe, E. Webb, & K. Hoad (Eds.), Assessment and student learning: Collecting, interpreting and using data to inform teaching (pp. 12-14). Melbourne, Australia: Australian Council for Educational Research.",  # line 121
    "Duddle, M. (2009). Intraprofessional relations in nursing: A case study (Unpublished doctoral thesis). University of Sydney, Australia.",  # line 129
    "Department of Finance and Administration. (2006). Delivering Australian Government services: Managing multiple channels. Canberra, Australia: Author.",  # line 136
    "Simon, J., Smith, K., & West, T. (2009). Price incentives and consumer payment behaviour. Retrieved March 21, 2011, from the Reserve Bank of Australia website: http://www.rba.gov.au/ PublicationsAndResearch/RDP/RDP2009-04.html",  # line 144 -- 2 years (2009, 2011) but NOT a merged entry
    "Bộ nông nghiệp & PTNT (1996). Báo cáo tổng kết 5 năm (1992-1996) phát triển lúa lai. Hà Nội, Việt Nam.",  # line 151 -- several years inside the title
    "Hương, N. T. L., & Quân, T. T. (2017). Nhận thức của du khách về hình ảnh điểm đến du lịch Huế.",  # line 152
    "Carr, W., & Kemmis, S. (1986). Becoming critical: Education knowledge and action research. London,United Kingdom: Falmer Press.",  # line 164
    "Tử, D. (2015). Nuôi tôm thẻ chân trắng trải bạt nền đáy. Truy cập 21/7/2016, từ http://thuysanvietnam.com.vn/nuoi-tom-the-chan-trang-trai-bat-nen-day-article-6651.tsvn.",  # line 161
]
IEEE = [  # baocao2, Danh muc tham khao (nguyen van)
    'P. Lewis et al., "Retrieval-Augmented Generation for Knowledge-Intensive NLP Tasks," in Advances in Neural Information Processing Systems (NeurIPS), vol. 33, 2020. [Online].',
    'J. Devlin, M.-W. Chang, K. Lee, and K. Toutanova, "BERT: Pre-training of Deep Bidirectional Transformers for Language Understanding," in Proc. NAACL-HLT, Minneapolis, MN, USA, 2019, pp. 4171–4186. [Online].',
    'Farenas, "Building a RAG Pipeline," Medium, Feb. 10, 2024. [Online].',
]
NONE = [  # P2P, Danh muc tham khao (nguyen van) -- ten tai lieu tran
    "Bigtable: A Distributed Storage System for Structured Data",
    "Database System Concepts – Abraham Silberschatz",
]


def run():
    failures = []
    for e in APA:
        if classify_reference_style(e) != "apa":
            failures.append(f"APA nhưng phân loại {classify_reference_style(e)}: {e[:70]}")
    for e in IEEE:
        if classify_reference_style(e) != "ieee":
            failures.append(f"IEEE nhưng phân loại {classify_reference_style(e)}: {e[:70]}")
    for e in NONE:
        if classify_reference_style(e) != "none":
            failures.append(f"'none' nhưng phân loại {classify_reference_style(e)}: {e[:70]}")
    total = len(APA) + len(IEEE) + len(NONE)
    # _is_merged(): the regulation's VALID APA examples must not be suspected of being merged
    merged_false_pos = [e[:60] for e in APA if _is_merged(e)]
    if failures or merged_false_pos:
        print(f"FAILED: {len(failures)}/{total} misclassified; {len(merged_false_pos)} valid APA examples suspected of being 'merged'")
        for f in failures:
            print("  -", f)
        for m in merged_false_pos:
            print("  - wrongly suspected merged:", m)
        sys.exit(1)
    print(f"OK: {total}/{total} classified correctly; 0 valid examples suspected of being merged.")


if __name__ == "__main__":
    run()
