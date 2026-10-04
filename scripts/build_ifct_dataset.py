"""Build ``data/ifct2017.json`` from the Indian Food Composition Tables 2017.

Source: Longvah T, Ananthan R, Bhaskarachary K, Venkaiah K. Indian Food
Composition Tables 2017. National Institute of Nutrition (ICMR), Hyderabad.

The PDF is not redistributed (``data/*.pdf`` is gitignored). To regenerate
the dataset, convert it to text with xpdf's ``pdftotext`` in *table* mode and
UTF-8 encoding, then run this script on the text file::

    pdftotext -table -enc UTF-8 data/IFCT2017.pdf ifct_table.txt
    python scripts/build_ifct_dataset.py ifct_table.txt            # writes data/ifct2017.json
    python scripts/build_ifct_dataset.py ifct_table.txt -o out.json --report

Alternatively pass ``--pdf data/IFCT2017.pdf`` (and optionally
``--pdftotext /path/to/pdftotext``) and the script runs the conversion itself.

``-table`` mode matters: it keeps each food's code, name, region count and
values on one line. The poppler/xpdf ``-layout`` mode interleaves the food
name column with value rows from other foods on many pages and is not usable.

How the parse works
-------------------
Tables 1, 2, 3 and 5 are read. Every table page carries a header row of
INFOODS tagnames (``WATER PROTCNT ASH ...``, ``THIA RIBF ...``, ``AL AS CD ...``)
that sits directly above left-aligned value columns. Values are assigned to a
column by the horizontal character position of the value relative to that
tagname header row (nearest column start, within a tolerance) -- never by
counting whitespace-separated tokens, because blank cells (below detection
limit) are common. Values are printed as ``mean±SD``; only the mean is kept.

Units are fixed per tagname from the book's column headers (see ``TAGS``); the
unit row printed on each page is checked against them and a mismatch aborts
the build.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

# ---------------------------------------------------------------------------
# Book metadata
# ---------------------------------------------------------------------------

# Food-group names, as printed in the tables (title-cased).
GROUPS = {
    "A": "Cereals and Millets",
    "B": "Grain Legumes",
    "C": "Green Leafy Vegetables",
    "D": "Other Vegetables",
    "E": "Fruits",
    "F": "Roots and Tubers",
    "G": "Condiments and Spices",
    "H": "Nuts and Oil Seeds",
    "I": "Sugars",
    "J": "Mushrooms",
    "K": "Miscellaneous Foods",
    "L": "Milk and Milk Products",
    "M": "Egg and Egg Products",
    "N": "Poultry",
    "O": "Animal Meat",
    "P": "Marine Fish",
    "Q": "Marine Shellfish",
    "R": "Marine Mollusks",
    "S": "Freshwater Fish and Shellfish",
    "T": "Edible Oils and Fats",
}

# Tagname -> (output key, unit as printed in the book). The key carries the
# unit suffix. The unit is the one printed in the column header.
TAGS: dict[str, tuple[str, str]] = {
    # Table 1 -- proximate principles and dietary fibre
    "WATER": ("moisture_g", "g"),
    "PROTCNT": ("protein_g", "g"),
    "ASH": ("ash_g", "g"),
    "FATCE": ("fat_g", "g"),
    "FIBTG": ("fibre_total_g", "g"),
    "FIBINS": ("fibre_insoluble_g", "g"),
    "FIBSOL": ("fibre_soluble_g", "g"),
    "CHOAVLDF": ("carbohydrate_g", "g"),
    "ENERC": ("energy_kj", "kj"),
    # Table 2 -- water-soluble vitamins
    "THIA": ("thiamine_mg", "mg"),
    "RIBF": ("riboflavin_mg", "mg"),
    "NIA": ("niacin_mg", "mg"),
    "PANTAC": ("pantothenic_acid_mg", "mg"),
    "VITB6A": ("vitamin_b6_mg", "mg"),
    "BIOT": ("biotin_ug", "ug"),
    "FOLSUM": ("folate_total_ug", "ug"),
    "VITC": ("vitamin_c_mg", "mg"),
    # Table 3 -- fat-soluble vitamins
    "ERGCAL": ("vitamin_d2_ug", "ug"),
    "RETOL": ("retinol_ug", "ug"),
    "CHOCAL": ("vitamin_d3_ug", "ug"),
    "25OHD3": ("vitamin_d3_25_hydroxy_ug", "ug"),  # untagged column in the book
    "TOCPHA": ("tocopherol_alpha_mg", "mg"),
    "TOCPHB": ("tocopherol_beta_mg", "mg"),
    "TOCPHG": ("tocopherol_gamma_mg", "mg"),
    "TOCPHD": ("tocopherol_delta_mg", "mg"),
    "TOCTRA": ("tocotrienol_alpha_mg", "mg"),
    "TOCTRB": ("tocotrienol_beta_mg", "mg"),
    "TOCTRG": ("tocotrienol_gamma_mg", "mg"),
    "TOCTRD": ("tocotrienol_delta_mg", "mg"),
    "VITE": ("vitamin_e_mg", "mg"),  # alpha-tocopherol equivalents
    "VITK1": ("vitamin_k1_ug", "ug"),
    "VITK2": ("vitamin_k2_ug", "ug"),
    # Table 5 -- minerals and trace elements
    "AL": ("aluminium_mg", "mg"),
    "AS": ("arsenic_ug", "ug"),
    "CD": ("cadmium_mg", "mg"),
    "CA": ("calcium_mg", "mg"),
    "CR": ("chromium_mg", "mg"),
    "CO": ("cobalt_mg", "mg"),
    "CU": ("copper_mg", "mg"),
    "FE": ("iron_mg", "mg"),
    "PB": ("lead_mg", "mg"),
    "LI": ("lithium_mg", "mg"),
    "MG": ("magnesium_mg", "mg"),
    "MN": ("manganese_mg", "mg"),
    "HG": ("mercury_ug", "ug"),
    "MO": ("molybdenum_mg", "mg"),
    "NI": ("nickel_mg", "mg"),
    "P": ("phosphorus_mg", "mg"),
    "K": ("potassium_mg", "mg"),
    "SE": ("selenium_ug", "ug"),
    "NA": ("sodium_mg", "mg"),
    "ZN": ("zinc_mg", "mg"),
}

TABLES_WANTED = {1: "proximate", 2: "water_soluble_vitamins", 3: "fat_soluble_vitamins", 5: "minerals"}
TABLE_TAGS = {
    1: {"WATER", "PROTCNT", "ASH", "FATCE", "FIBTG", "FIBINS", "FIBSOL", "CHOAVLDF", "ENERC"},
    2: {"THIA", "RIBF", "NIA", "PANTAC", "VITB6A", "BIOT", "FOLSUM", "VITC"},
    3: {"ERGCAL", "RETOL", "CHOCAL", "TOCPHA", "TOCPHB", "TOCPHG", "TOCPHD", "TOCTRA",
        "TOCTRB", "TOCTRG", "TOCTRD", "VITE", "VITK1", "VITK2"},
    5: {"AL", "AS", "CD", "CA", "CR", "CO", "CU", "FE", "PB", "LI",
        "MG", "MN", "HG", "MO", "NI", "P", "K", "SE", "NA", "ZN"},
}

# Maximum distance (characters) between a value's first character and the
# start of the column header it is assigned to.
COL_TOLERANCE = 4

# ---------------------------------------------------------------------------
# Regexes
# ---------------------------------------------------------------------------

TABLE_TITLE_RE = re.compile(r"^\s*Table (\d+)\. [A-Z][A-Z ,]+$")
# Running sidebar title printed in the left margin of table pages.
SIDEBAR_RE = re.compile(r"^(Table \d+\. [A-Za-z ,]+?)(?=\s{2,}|$)")
# Book page number in the left margin.
PAGENUM_RE = re.compile(r"^(\d{1,3})(?=\s{3,}|\s{2,}[A-T]\d{3}\s|\s*$)")
# "Eggs, Cat fish" (P092) is printed with a stray "Z." glyph overlapping the
# "E" ("Z.Eggs", "EZ.ggs", "ZE.ggs" depending on the page).
NAME_ARTEFACT_RE = re.compile(r"^(?:Z\.\s*E|EZ\.\s*|ZE\.\s*)ggs\b")
FOOD_RE = re.compile(r"^(\s*)([A-T]\d{3})(\s+)(\S.*)$")
GROUP_RE = re.compile(r"^\s*([A-T])\s{3,}([A-Z][A-Z ,&-]+?)\s*$")
VALUE_RE = re.compile(r"^(\d+(?:\.\d+)?)(?:±(\d+(?:\.\d+)?))?$")
UNIT_TOKENS = {"g": "g", "mg": "mg", "µg": "ug", "μg": "ug", "kj": "kj"}


def _blank(line: str, start: int, end: int) -> str:
    return line[:start] + " " * (end - start) + line[end:]


def clean_margin(line: str) -> str:
    """Blank out the sidebar title and page number in the left margin,
    preserving the character positions of everything else."""
    m = SIDEBAR_RE.match(line)
    if m:
        line = _blank(line, 0, m.end(1))
    m = PAGENUM_RE.match(line)
    if m:
        line = _blank(line, 0, m.end(1))
    return line


def tokens_with_pos(s: str) -> list[tuple[int, str]]:
    return [(m.start(), m.group()) for m in re.finditer(r"\S+", s)]


def parse_tag_line(line: str, table: int) -> list[tuple[int, str]] | None:
    """Return [(column_start, tag), ...] if ``line`` is a tagname header row."""
    toks = tokens_with_pos(line.replace("Food Name", " " * 9))
    if len(toks) < 3:
        return None
    if all(t in TABLE_TAGS[table] for _, t in toks):
        return toks
    return None


def split_pages(text: str) -> list[str]:
    return text.split("\f")


def table_page_ranges(pages: list[str]) -> dict[int, tuple[int, int]]:
    """Map table number -> (first page index, last page index) inclusive."""
    starts: list[tuple[int, int]] = []
    for i, page in enumerate(pages):
        for ln in page.split("\n"):
            m = TABLE_TITLE_RE.match(ln)
            if m:
                n = int(m.group(1))
                if not starts or starts[-1][0] != n:
                    starts.append((n, i))
                break
    # keep only the first start per table number, ordered
    first: dict[int, int] = {}
    for n, i in starts:
        first.setdefault(n, i)
    ordered = sorted(first.items(), key=lambda kv: kv[1])
    ranges = {}
    for k, (n, i) in enumerate(ordered):
        end = ordered[k + 1][1] - 1 if k + 1 < len(ordered) else len(pages) - 1
        ranges[n] = (i, end)
    return ranges


class Issues:
    def __init__(self) -> None:
        self.items: list[str] = []

    def add(self, msg: str) -> None:
        self.items.append(msg)


def parse_table(pages: list[str], table: int, first: int, last: int, issues: Issues):
    """Parse one table. Returns {code: {"name": str, "regions": int|None,
    "values": {tag: float}}}."""
    rows: dict[str, dict] = {}
    for pidx in range(first, last + 1):
        cols: list[tuple[int, str]] | None = None
        header_lines: list[str] = []
        current: dict | None = None
        pending: list[str] = []
        for raw in pages[pidx].split("\n"):
            line = clean_margin(raw.rstrip())
            if not line.strip():
                continue
            tl = parse_tag_line(line, table)
            if tl is not None:
                cols = list(tl)
                # Table 3 (animal foods): the 25-OH-D3 column has no tagname.
                for h in header_lines:
                    pos = h.find("25-OH-D3")
                    if pos >= 0:
                        cols.append((pos, "25OHD3"))
                        cols.sort()
                _check_units(header_lines, cols, table, pidx, issues)
                header_lines = []
                current = None
                continue
            if cols is None:
                header_lines.append(line)
                continue
            first_col = cols[0][0]
            if GROUP_RE.match(line) and not FOOD_RE.match(line):
                _flush_pending(pending, current, table, pidx, issues)
                current = None
                continue
            fm = FOOD_RE.match(line)
            if fm:
                code = fm.group(2)
                name_start = fm.end(3)
                left = line[name_start:first_col - 2] if len(line) > first_col - 2 else line[name_start:]
                right_start = max(first_col - 2, name_start)
                right = line[right_start:] if len(line) > right_start else ""
                name, regions = _split_name_regions(left)
                if pending:
                    # Name-only lines just above a code line: wrapped cells are
                    # vertically centred, so the first part of a long name can
                    # be printed above the line that carries the code. Treat
                    # them as a prefix when this row's name is visibly a tail
                    # (empty, starts lower-case, or closes a bracket it never
                    # opened); otherwise they continue the previous row.
                    if (not name or name[0].islower() or name.count(")") > name.count("(")):
                        name = " ".join(pending + [name]).strip()
                        pending.clear()
                    else:
                        _flush_pending(pending, current, table, pidx, issues)
                values, na = _assign(right, right_start, cols, code, table, pidx, issues)
                # Columns this food's page actually prints, minus "NA" cells:
                # a blank cell in one of these means "below detectable limit".
                reported = {t for _, t in cols} - na
                if code in rows:
                    # Table 5 is printed in two halves (Al..Li, then Mg..Zn),
                    # so each food appears twice with disjoint columns.
                    prev = rows[code]
                    overlap = set(prev["values"]) & set(values)
                    if overlap:
                        issues.add(f"T{table} p{pidx + 1} {code}: repeated row overlaps columns "
                                   f"{sorted(overlap)}; keeping first")
                    for k, v in values.items():
                        prev["values"].setdefault(k, v)
                    prev["reported"] |= reported
                    if prev["regions"] is None:
                        prev["regions"] = regions
                    # absorb this repeat's wrapped-name lines without using them
                    current = {"name": name, "regions": regions, "values": {}, "reported": set(),
                               "page": pidx + 1}
                    continue
                current = {"name": name, "regions": regions, "values": values, "reported": reported,
                           "page": pidx + 1}
                rows[code] = current
                continue
            if table == 3 and _footnote(line, rows, issues, pidx):
                _flush_pending(pending, current, table, pidx, issues)
                current = None
                continue
            if line.strip() == "NA-Not Analysed":  # Table 2 footnote
                continue
            # A line without a food code: name continuation, or stray values.
            if line[first_col - 2:].strip() if len(line) > first_col - 2 else False:
                issues.add(f"T{table} p{pidx + 1}: values on a line without a food code: {line.strip()!r}")
                current = None
                continue
            text = " ".join(line.split())
            if current is not None and not pending and current["name"].count("(") > current["name"].count(")"):
                # previous name has an unclosed bracket: this line continues it
                current["name"] = f"{current['name']} {text}"
            else:
                pending.append(text)
        _flush_pending(pending, current, table, pidx, issues)
    return rows


def _flush_pending(pending: list[str], current: dict | None, table, pidx, issues) -> None:
    """Attach leftover name-only lines to the row above them."""
    if not pending:
        return
    if current is not None:
        current["name"] = " ".join([current["name"]] + pending)
    else:
        issues.add(f"T{table} p{pidx + 1}: orphan name text {pending!r}")
    pending.clear()


def _split_name_regions(left: str) -> tuple[str, int | None]:
    parts = re.split(r"\s{2,}", left.strip())
    regions = None
    if parts and re.fullmatch(r"\d{1,2}", parts[-1]):
        regions = int(parts[-1])
        parts = parts[:-1]
    name = " ".join(" ".join(parts).split())
    return name, regions


FOOTNOTE_TAGS = {"Retinol": "RETOL", "Cholecalciferol": "CHOCAL", "25-OH-D3": "25OHD3"}
FOOTNOTE_RE = re.compile(r"(Retinol|Cholecalciferol|25-OH-D3)\s*\(µg\):\s*(.*?)(?=\s+[a-z]\.\s|$)")
FOOTNOTE_ITEM_RE = re.compile(r"([A-T]\d{3})\s*-\s*(\d+(?:\.\d+)?)(?:±\d+(?:\.\d+)?)?")


def _footnote(line: str, rows: dict, issues: Issues, pidx: int) -> bool:
    """Table 3 prints retinol / vitamin D for milk products (L001-L004) as a
    footnote, e.g. ``a. Retinol (µg): L001- 49.78±4.42; L002-58.25±4.09; ...``.
    Returns True if the line was such a footnote."""
    found = False
    for m in FOOTNOTE_RE.finditer(line):
        tag = FOOTNOTE_TAGS[m.group(1)]
        for code, val in FOOTNOTE_ITEM_RE.findall(m.group(2)):
            if code in rows:
                rows[code]["values"].setdefault(tag, float(val))
                rows[code]["reported"].add(tag)
                found = True
            else:
                issues.add(f"T3 p{pidx + 1}: footnote value for unknown food {code}")
    return found


def _assign(right: str, offset: int, cols, code, table, pidx, issues) -> tuple[dict[str, float], set[str]]:
    """Assign value tokens to columns by horizontal position.

    Pass 1: a token goes to the nearest column start within COL_TOLERANCE.
    Pass 2: a token outside tolerance is placed only if column order makes it
    unambiguous -- exactly one still-empty column lies between the columns
    assigned to its left and right neighbours. Everything else is reported.

    Returns (values by tag, tags whose cell reads "NA" = not analysed).
    """
    toks = []
    na: set[str] = set()
    for pos, tok in tokens_with_pos(right):
        pos += offset
        if tok == "NA":  # "NA - Not Analysed": leave the cell null
            na.add(min(cols, key=lambda c: abs(c[0] - pos))[1])
            continue
        m = VALUE_RE.match(tok)
        if not m:
            issues.add(f"T{table} p{pidx + 1} {code}: unparseable value token {tok!r} at col {pos}")
            continue
        toks.append((pos, tok, float(m.group(1))))
    col_index = {tag: i for i, (_, tag) in enumerate(cols)}
    placed: list[int | None] = []
    for pos, tok, _ in toks:
        best = min(cols, key=lambda c: abs(c[0] - pos))
        placed.append(col_index[best[1]] if abs(best[0] - pos) <= COL_TOLERANCE else None)
    for i, (pos, tok, _) in enumerate(toks):
        if placed[i] is not None:
            continue
        lo = max([p for p in placed[:i] if p is not None], default=-1)
        hi = min([p for p in placed[i + 1:] if p is not None], default=len(cols))
        free = [j for j in range(lo + 1, hi) if j not in placed]
        if len(free) == 1:
            placed[i] = free[0]
            issues.add(f"T{table} p{pidx + 1} {code}: value {tok!r} at col {pos} is off-column; "
                       f"assigned to {cols[free[0]][1]} by column order")
        else:
            near = min(cols, key=lambda c: abs(c[0] - pos))
            issues.add(f"T{table} p{pidx + 1} {code}: value {tok!r} at col {pos} dropped -- "
                       f"{abs(near[0] - pos)} chars from nearest column {near[1]} and ambiguous")
    out: dict[str, float] = {}
    for (pos, tok, val), j in zip(toks, placed):
        if j is None:
            continue
        tag = cols[j][1]
        if tag in out:
            issues.add(f"T{table} p{pidx + 1} {code}: two values for column {tag}; keeping first")
            continue
        out[tag] = val
    if placed and any(a is not None and b is not None and a >= b for a, b in zip(placed, placed[1:])):
        issues.add(f"T{table} p{pidx + 1} {code}: column order violated: {placed}")
    return out, na


def _check_units(header_lines: list[str], cols, table, pidx, issues) -> None:
    """Each unit printed in the header must match the expected unit of the
    nearest column. Raises if a unit contradicts ``TAGS``."""
    unit_rows = 0
    for h in header_lines:
        toks = [(p, t) for p, t in tokens_with_pos(h)
                if t not in ("Food", "Fish", "Name", "No.", "of", "Regions")]
        if not toks or not all(t.lower() in UNIT_TOKENS for _, t in toks):
            continue  # not a unit row
        unit_rows += 1
        for p, u in toks:
            nearest = min(cols, key=lambda c: abs(c[0] - p))
            expected = TAGS[nearest[1]][1]
            got = UNIT_TOKENS[u.lower()]
            if expected != got:
                # Tables 1-3 print one unit centred over a span of same-unit
                # columns, so it can sit nearest to the edge of the span: accept
                # it if an adjacent column has that unit. Table 5 prints a unit
                # over every column and is checked strictly.
                idx = cols.index(nearest)
                neigh = {TAGS[c[1]][1] for c in cols[max(0, idx - 1): idx + 2]}
                if table == 5 or got not in neigh:
                    raise SystemExit(f"Unit mismatch T{table} p{pidx + 1}: header unit {u!r} at col {p} "
                                     f"but nearest column {nearest[1]} is expected in {expected}")
    if unit_rows == 0:
        issues.add(f"T{table} p{pidx + 1}: no unit row found above the tagname row")


# ---------------------------------------------------------------------------
# Assembly
# ---------------------------------------------------------------------------

SCI_RE = re.compile(r"^(.*?)\s*\(([A-Z][a-z]+(?:\s+[^()]*)?)\)\s*$")


# Trailing parentheticals that are common names, not binomials.
NOT_SCIENTIFIC = {"Pink perch", "Kolkata"}


def split_scientific(name: str) -> tuple[str, str | None]:
    name = NAME_ARTEFACT_RE.sub("Eggs", " ".join(name.split()))
    name = name.replace("((", "(")  # D075 is printed "hybrid ((Solanum ..."
    m = SCI_RE.match(name)
    if m and m.group(1) and m.group(2) not in NOT_SCIENTIFIC:
        sci = " ".join(m.group(2).split())
        return m.group(1).strip().rstrip(","), sci
    return name, None


def build(text: str) -> tuple[list[dict], dict]:
    pages = split_pages(text)
    ranges = table_page_ranges(pages)
    issues = Issues()
    parsed: dict[int, dict] = {}
    for t in TABLES_WANTED:
        if t not in ranges:
            raise SystemExit(f"Table {t} not found in text")
        parsed[t] = parse_table(pages, t, *ranges[t], issues)

    codes = sorted(set().union(*[set(p) for p in parsed.values()]))
    foods = []
    for code in codes:
        base = next(parsed[t][code] for t in (1, 2, 3, 5) if code in parsed[t])
        raw_name = parsed[1][code]["name"] if code in parsed[1] else base["name"]
        name, sci = split_scientific(raw_name)
        regions = parsed[1].get(code, base)["regions"]
        for t in (2, 3, 5):
            r = parsed[t].get(code)
            if r and r["regions"] is not None and regions is not None and r["regions"] != regions:
                issues.add(f"{code}: regions differ, T1={regions} T{t}={r['regions']}")
        kj = parsed[1][code]["values"].get("ENERC") if code in parsed[1] else None
        per100: dict[str, float | None] = {
            "energy_kcal": round(kj / 4.184, 1) if kj is not None else None,
        }
        not_reported: list[str] = []
        for t in (1, 2, 3, 5):
            r = parsed[t].get(code)
            for tag in TAGS:  # fixed key order
                if tag not in TABLE_TAGS[t] and not (t == 3 and tag == "25OHD3"):
                    continue
                key = TAGS[tag][0]
                val = r["values"].get(tag) if r else None
                per100[key] = val
                if val is None and (r is None or tag not in r["reported"]):
                    not_reported.append(key)
        # energy first
        per100 = {"energy_kcal": per100.pop("energy_kcal"), "energy_kj": per100.pop("energy_kj"), **per100}
        foods.append({
            "code": code,
            "name": name,
            "scientific_name": sci,
            "group": GROUPS.get(code[0]),
            "regions": regions,
            "per_100g": per100,
            # Nutrients with no column on this food's table page, or marked
            # "NA" (not analysed). Any other null means "below detectable limit".
            "not_reported": not_reported,
        })
    report = {
        "counts": {f"table_{t}": len(parsed[t]) for t in parsed},
        "total_foods": len(foods),
        "missing": {f"table_{t}": [c for c in codes if c not in parsed[t]] for t in parsed},
        "issues": issues.items,
    }
    return foods, report


def run_pdftotext(pdf: Path, exe: str) -> str:
    with tempfile.TemporaryDirectory() as d:
        out = Path(d) / "ifct.txt"
        subprocess.run([exe, "-q", "-table", "-enc", "UTF-8", str(pdf), str(out)], check=True)
        return out.read_text(encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("text", nargs="?", help="output of `pdftotext -table -enc UTF-8 IFCT2017.pdf`")
    ap.add_argument("--pdf", help="run pdftotext on this PDF instead of reading a text file")
    ap.add_argument("--pdftotext", default="pdftotext", help="pdftotext executable (xpdf 4.x)")
    ap.add_argument("-o", "--output", default=str(Path(__file__).resolve().parents[1] / "data" / "ifct2017.json"))
    ap.add_argument("--report", action="store_true", help="print parse counts and issues")
    args = ap.parse_args(argv)
    if args.pdf:
        text = run_pdftotext(Path(args.pdf), args.pdftotext)
    elif args.text:
        text = Path(args.text).read_text(encoding="utf-8")
    else:
        ap.error("give a text file or --pdf")
    if "±" not in text:
        raise SystemExit("No '±' found: run pdftotext with `-table -enc UTF-8`.")
    foods, report = build(text)
    Path(args.output).write_text(json.dumps(foods, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {len(foods)} foods to {args.output}")
    print("rows per table:", report["counts"])
    if args.report:
        for k, v in report["missing"].items():
            if v:
                print(f"not in {k} ({len(v)}): {' '.join(v)}")
        print(f"{len(report['issues'])} parse issues")
        for i in report["issues"]:
            print("  -", i)
    return 0


if __name__ == "__main__":
    sys.exit(main())
