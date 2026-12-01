# -*- coding: utf-8 -*-
"""
Tests SOURCE-TYPE recognition (compliance_checks_v1._ref_type, CAP-REFLIST-TYPE) -- TRK-004.
The test set = the VERBATIM APA examples from the regulation (docs/huong_dan_extracted_text.txt, section 2.6), NOT taken
from any thesis (not tuned specifically for bai_B: n=1). The gold type = the type that regulation section assigns to the
example; Scheinin is the regulation's "conference proceedings" example but its structure is identical to a "book chapter"
(In ... (Eds.), ... (pp.)) -> both are accepted, since the 2 types have the SAME set of required fields.

    python eval/test_ref_type.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from checker.compliance_checks_v1 import _ref_type

CASES = [
    ("Smith, R. (2010). Rethinking teacher education: Teacher education in the knowledge age. Sydney, Australia: AACLM Press.", {"book"}),
    ("Dempsey, I. (2012). The use of individual education programs for children in Australian Schools. Australasian Journal of Special Education, 36(1), 21-31. DOI: 10.1017/jse.2012.5", {"journal"}),
    ("Richards, K. C. (1997). Views on globalization. In H. L. Vivaldi (Ed.), Australia in a global world (pp. 29-43). Sydney, Australia: Century.", {"chapter"}),
    ("Scheinin, P. (2009). Using student assessment to improve teaching and educational policy. In M. O'Keefe, E. Webb, & K. Hoad (Eds.), Assessment and student learning: Collecting, interpreting and using data to inform teaching (pp. 12-14). Melbourne, Australia: ACER.", {"chapter", "conference"}),
    ("Duddle, M. (2009). Intraprofessional relations in nursing: A case study (Unpublished doctoral thesis). University of Sydney, Australia.", {"thesis"}),
    ("Department of Finance and Administration. (2006). Delivering Australian Government services: Managing multiple channels. Canberra, Australia: Author.", {"org"}),
    ("Simon, J., Smith, K., & West, T. (2009). Price incentives and consumer payment behaviour. Retrieved March 21, 2011, from the Reserve Bank of Australia website: http://www.rba.gov.au/PublicationsAndResearch/RDP/RDP2009-04.html", {"internet"}),
    ("Bộ nông nghiệp & PTNT (1996). Báo cáo tổng kết 5 năm (1992-1996) phát triển lúa lai. Hà Nội, Việt Nam.", {"org"}),
    ("Hương, N. T. L., & Quân, T. T. (2017). Nhận thức của du khách về hình ảnh điểm đến du lịch Huế. Tạp chí Khoa học Đại học Huế: Kinh tế và Phát triển, 126(5D), 79–94. DOI: 10.26459/hueuni-jed.v126i5D.4555.", {"journal"}),
    ("Mỹ, L. V. (2007). Ngoại giao Cộng hòa Nhân dân Trung Hoa 30 năm cải cách mở cửa (1978-2008). Hà Nội, Việt Nam: Nxb Khoa học Xã hội.", {"book"}),
    ("Trí, N. C. (2011). Nâng cao năng lực cạnh tranh của các doanh nghiệp du lịch thành phố Hồ Chí Minh đến năm 2020 (Luận án Tiến sĩ kinh tế), Trường Đại học Kinh tế Tp. HCM, Việt Nam.", {"thesis"}),
    ("Carr, W., & Kemmis, S. (1986). Becoming critical: Education knowledge and action research. London,United Kingdom: Falmer Press.", {"book"}),
    ("Tử, D. (2015). Nuôi tôm thẻ chân trắng trải bạt nền đáy. Truy cập 21/7/2016, từ http://thuysanvietnam.com.vn/nuoi-tom-the-chan-trang-trai-bat-nen-day-article-6651.tsvn.", {"internet"}),
]
# COMPOSITE common forms (written for this test, not taken from any real thesis): a conference paper with no (Ed.), a Chicago-style journal article
CASES += [
    ("Nguyen, A. (2019). A study of parsing. In Proceedings of the 5th International Conference on Software (pp. 1-10). IEEE.", {"conference"}),
    ('Lee, K. (2015). "A study of things." Journal of Things 25, no. 6: 11-20.', {"journal"}),
]
# Other COMMON forms (not from any thesis) to make sure nothing is misrecognized as another type -- "not recognized" is still None
NEGATIVE = [
    "Chodorow, C. (2010). Some unlabeled talk title without any venue marker.",
    "Le, H. (2022, March 5). Short title. Blog.",
]


def main():
    bad = 0
    for text, want in CASES:
        got = _ref_type(text)
        ok = got in want
        bad += not ok
        print(f"[{'PASS' if ok else 'FAIL'}] {sorted(want)} <- {got}: {text[:70]}")
    for text in NEGATIVE:
        got = _ref_type(text)
        ok = got is None
        bad += not ok
        print(f"[{'PASS' if ok else 'FAIL'}] None <- {got}: {text[:70]}")
    print(f"\n{len(CASES) + len(NEGATIVE) - bad}/{len(CASES) + len(NEGATIVE)} correct")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
