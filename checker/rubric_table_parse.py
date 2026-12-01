# -*- coding: utf-8 -*-
"""
Splits a TABLE rubric (a scoring sheet: 1 row per criterion, plus a score-level row + a level-description row) by STRUCTURE,
NO LLM (round "2A-3", task 2). Recognized by the SHAPE of 3 consecutive rows, NOT hard-coded to the real file's Vietnamese
labels ("Điểm =", "Tiêu chí =") -- the labels are ONLY an auxiliary hint (see _label_hint()), the MAIN signal is:

    row N   : column A has text (the criterion sentence), the level columns (e.g. C..G) hold GRADED VALUES (bool/number/
              empty) -- NOT a required signal, rows N+1/N+2 just need the right shape below.
    row N+1 : the SAME column set (as row N) holding ONLY NUMBERS (not bool) -- each level's score value.
    row N+2 : the SAME column set holding ONLY TEXT -- each level's description.

Rows not matching this shape (e.g. a GROUP row like "Điểm thái độ" -- level columns as headers 1..5, the FOLLOWING row
not all numbers) are treated as GROUP ROWS, attached as the `group` of the criteria below until the next group row.

Checked on the faculty's real rubric file (see eval/test_rubric_table_parse.py) AND on 1 self-authored fixture using
COMPLETELY different labels ("Score:"/"Level description") to prove nothing is hard-coded to the Vietnamese labels.
"""
import re

_BOOL = bool  # a Python bool is a subclass of int -- must be excluded separately, NOT treated as a "number"


def _is_number(v):
    return isinstance(v, (int, float)) and not isinstance(v, _BOOL)


def _is_text(v):
    return isinstance(v, str) and v.strip() != ""


def _row_values(ws, row_idx, cols):
    return [ws.cell(row=row_idx, column=c).value for c in cols]


def _label_hint(cell_a_value):
    """-> True if this row's column A LOOKS LIKE 1 common level-row label -- ONLY used as an auxiliary hint (e.g. log/debug),
    NOT a required condition for recognition (see the module docstring)."""
    if not _is_text(cell_a_value):
        return False
    t = cell_a_value.strip().lower()
    return bool(re.match(r"^(điểm|point|score)\s*=?\s*$", t) or re.match(r"^(tiêu chí|criteri[ao]n?|level)\s*=?\s*$", t))


def _col_letter(idx):
    from openpyxl.utils import get_column_letter
    return get_column_letter(idx)


def parse_xlsx_table_rubric(path, sheet_name):
    """-> list[{'quote','group','weight','grader','levels':{col_letter:{'value','desc'}},'source','admin_note'}].
    Read DIRECTLY with openpyxl (keeping the 2D grid structure, NOT via checker/rubric_office_reader.py -- that module
    flattens each row into 1 text unit, losing the column structure needed to recognize the score/description rows)."""
    import openpyxl
    wb = openpyxl.load_workbook(str(path), data_only=True)
    ws = wb[sheet_name]
    max_row, max_col = ws.max_row, ws.max_column
    all_cols = list(range(3, max_col + 1))  # column A=1 (criterion), B=2 (weight/grader), levels start at C=3

    criteria = []
    current_group = None
    r = 1
    while r <= max_row:
        a_val = ws.cell(row=r, column=1).value
        if not _is_text(a_val):
            r += 1
            continue
        matched = False
        if r + 2 <= max_row:
            # The "level" columns are DECIDED by row N+1 (the SCORE VALUE row): only columns that are NUMBERS on that row are
            # real level columns -- avoiding noise from note/comment columns (e.g. column I) that may have VALUES on ALL 3 rows
            # (the criterion row, the "Điểm=" row, the "Tiêu chí=" row) but DIFFERENT content, not the same level structure.
            level_cols = [c for c in all_cols if _is_number(ws.cell(row=r + 1, column=c).value)]
            # Requires >=2 level columns -- 1 single column too easily collides by chance with unrelated administrative data
            # (e.g. a total-score cell/other figures outside the real criteria table area), as measured on the real file.
            if len(level_cols) >= 2:
                row2 = _row_values(ws, r + 2, level_cols)
                if all(v is None or _is_text(v) for v in row2) and any(_is_text(v) for v in row2):
                    row1 = _row_values(ws, r + 1, level_cols)
                    levels = {}
                    for c, val, desc in zip(level_cols, row1, row2):
                        if val is None and not _is_text(desc):
                            continue
                        levels[_col_letter(c)] = {"value": val, "desc": desc}
                    b_val = ws.cell(row=r, column=2).value
                    weight = b_val if _is_number(b_val) else None
                    grader = b_val.strip() if _is_text(b_val) else None
                    last_col = max(level_cols)
                    criteria.append({
                        "quote": a_val.strip(), "group": current_group, "weight": weight, "grader": grader,
                        "levels": levels, "source": f"{sheet_name}!A{r}:{_col_letter(last_col)}{r + 2}",
                        "admin_note": None,
                    })
                    # a note column (the last column with text on the criterion row ITSELF, outside the level-column area) --
                    # taken as admin_note for display, NOT fed to the LLM rewrite (see the task 3 docstring)
                    for c in range(max_col, last_col, -1):
                        note_val = ws.cell(row=r, column=c).value
                        if _is_text(note_val):
                            criteria[-1]["admin_note"] = note_val.strip()
                            break
                    matched = True
                    r += 3
        if not matched:
            # doesn't match the criterion+level shape -- treated as a GROUP ROW (or a title row, header...), updating group
            if not _label_hint(a_val):
                current_group = a_val.strip()
            r += 1
    return criteria


# --- 2C-3, task 4: the "one criterion per row" RUBRIC TEMPLATE (static/rubric_template.xlsx) -----------------------------------
# A header row (within the first 10 rows) has 1 cell "Tiêu chí"/"Criterion"/"Criteria" (the criterion column); optional columns:
# "Mô tả"/"Description", "Mức ..."/"Level ...", "Ghi chú"/"Note". Each following row with text in the criterion column = 1 criterion.
# ONLY used when the 3-row splitter above yields NO criteria (parse_xlsx_rubric_any) -- a 3-row table rubric (e.g. the
# faculty's scoring sheet) takes exactly the old path, results unchanged.
_HDR_CRIT = ("tiêu chí", "criterion", "criteria")
_HDR_DESC = ("mô tả", "description")
_HDR_NOTE = ("ghi chú", "note", "notes")
_HDR_LEVEL = ("mức", "level")


def parse_xlsx_template_rubric(path, sheet_name):
    """-> a list in the same form as parse_xlsx_table_rubric (levels: {column: {'value': None, 'desc': level description}})."""
    import openpyxl
    wb = openpyxl.load_workbook(str(path), data_only=True)
    ws = wb[sheet_name]
    header_row, cols = None, {}
    for r in range(1, min(ws.max_row, 10) + 1):
        vals = {c: str(ws.cell(row=r, column=c).value).strip().lower() for c in range(1, ws.max_column + 1)
                if _is_text(ws.cell(row=r, column=c).value)}
        crit = next((c for c, v in vals.items() if v in _HDR_CRIT), None)
        if crit is not None:
            header_row = r
            cols = {"crit": crit,
                    "desc": next((c for c, v in vals.items() if v in _HDR_DESC), None),
                    "note": next((c for c, v in vals.items() if v in _HDR_NOTE), None),
                    "levels": [c for c, v in sorted(vals.items()) if v.startswith(_HDR_LEVEL)]}
            break
    if header_row is None:
        return []
    last_col = max([cols["crit"]] + [c for c in (cols["desc"], cols["note"]) if c] + cols["levels"])
    out = []
    for r in range(header_row + 1, ws.max_row + 1):
        crit = ws.cell(row=r, column=cols["crit"]).value
        if not _is_text(crit):
            continue
        desc = ws.cell(row=r, column=cols["desc"]).value if cols["desc"] else None
        quote = crit.strip() + (f": {desc.strip()}" if _is_text(desc) else "")
        levels = {}
        for c in cols["levels"]:
            v = ws.cell(row=r, column=c).value
            if _is_text(v):
                levels[_col_letter(c)] = {"value": None, "desc": v.strip()}
        note = ws.cell(row=r, column=cols["note"]).value if cols["note"] else None
        out.append({"quote": quote, "group": None, "weight": None, "grader": None, "levels": levels,
                    "source": f"{sheet_name}!{_col_letter(cols['crit'])}{r}:{_col_letter(last_col)}{r}",
                    "admin_note": note.strip() if _is_text(note) else None})
    return out


def parse_xlsx_rubric_any(path, sheet_name):
    """The 3-row table splitter (scoring sheet) first; if it yields NO criteria, try the "one criterion per row" template."""
    found = parse_xlsx_table_rubric(path, sheet_name)
    return found if found else parse_xlsx_template_rubric(path, sheet_name)
