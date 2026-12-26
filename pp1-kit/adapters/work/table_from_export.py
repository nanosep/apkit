"""Turn a file exported from SAP into one contract table, using a small mapping file.

    python adapters/work/table_from_export.py --mapping M.json --export FILE [--join NAME=FILE ...] --dry-run
    python adapters/work/table_from_export.py --mapping M.json --export FILE [--join NAME=FILE ...] --out TABLE.json [--append]

Reads .xlsx, .csv, tab-separated text and the fixed-width "unconverted" list with | borders. The mapping format is in
adapters/work/README.md. Nothing is guessed silently: anything not understood is a problem that names file, row and
column, and while there is a problem no table is written. Needs only the standard library, plus openpyxl for .xlsx.
"""
import argparse
import csv
import datetime as dt
import io
import json
import re
import sys
import unicodedata
from collections import Counter
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from contracts.validate import SPEC, validate_table  # noqa: E402

TOTAL_WORD = re.compile(r"^(\*+|(sub-?\s?)?total(es)?|grand total|sum|suma|summe|gesamt(summe)?|zwischensumme|"
                        r"endsumme|importe total)\b[\s:]*", re.I)
STARS = re.compile(r"^\*+(\s|$)")
TRUE_WORDS = {"x", "true", "wahr", "verdadero", "1", "yes", "y", "si", "ja", "j"}
FALSE_WORDS = {"", "false", "falsch", "falso", "0", "no", "n", "nein", "-"}
MAPPING_KEYS = {"table", "status", "format", "delimiter", "encoding", "sheet", "header_search_rows", "number_format",
                "date_format", "row_key", "joins", "keep_rows", "skip_rows", "merge_rows_by", "merge_pick", "fields"}
FIELD_KEYS = {"from", "constant", "transform", "optional", "if_missing", "rules", "else", "lookup", "lookup_default",
              "concat", "separator", "split", "signed_by", "multiply_by", "divide_by", "null_when",
              "null_when_same_as", "collect", "pick"}
COND_KEYS = {"from", "in", "not_in", "empty", "negative", "optional"}
JOIN_KEYS = {"on", "optional", "unmatched", "mode", "group_by", "sum", "sheet", "format", "delimiter", "encoding",
             "number_format", "date_format"}


class LoadError(Exception):
    """The file or the mapping cannot be used at all."""


class CellError(Exception):
    """One cell cannot be understood."""


# ---------------------------------------------------------------- cells

def norm(value):
    """Header text reduced to letters and digits, so 'Purch.Doc.' equals 'purch doc'."""
    s = unicodedata.normalize("NFKD", str(value if value is not None else ""))
    return "".join(c for c in s.casefold() if c.isalnum())


def to_text(value):
    if value is None:
        return ""
    if isinstance(value, bool):
        return "X" if value else ""
    if isinstance(value, float) and value == int(value):
        return str(int(value))
    if isinstance(value, float):
        return format(Decimal(repr(value)), "f")
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, dt.datetime):
        return value.date().isoformat()
    if isinstance(value, dt.date):
        return value.isoformat()
    return re.sub(r"[\u00a0\u202f]", " ", str(value)).strip()


def strip_zeros(text):
    if re.match(r"^\d+([.,]\d+)?E\+?\d+$", text, re.I):
        raise CellError(f"{text!r} is a number Excel has shortened; export the column as text")
    return (text.lstrip("0") or "0") if text.isdigit() else text


EU = re.compile(r"^([1-9]\d{0,2}(\.\d{3})+(,\d*)?|\d*,\d+|\d+,)$")
US = re.compile(r"^([1-9]\d{0,2}(,\d{3})+(\.\d*)?|\d*\.\d+|\d+\.)$")


def _bare_number(text):
    """-> (negative, digits and separators) with sign and space or apostrophe grouping removed."""
    s, negative = text.strip(), False
    if s.endswith("-"):
        s, negative = s[:-1].strip(), True
    elif s[:1] in "+-" and s:
        s, negative = s[1:].strip(), s[0] == "-"
    if re.match(r"^\d{1,3}([ '\u2019]\d{3})+([.,]\d*)?$", s):
        s = re.sub(r"[ '\u2019]", "", s)
    return negative, s


def number_style(text):
    """'eu' (1.234,56), 'us' (1,234.56), 'both' when it could be either, None when it says nothing."""
    s = _bare_number(text)[1]
    eu, us = bool(EU.match(s)), bool(US.match(s))
    return "both" if eu and us else "eu" if eu else "us" if us else None


def parse_number(value, style):
    if isinstance(value, bool):
        raise CellError(f"expected a number, got {value!r}")
    if isinstance(value, (int, float, Decimal)):
        return Decimal(repr(value)) if isinstance(value, float) else Decimal(value)
    text = to_text(value)
    if not text:
        return None
    negative, s = _bare_number(text)
    if not s.isdigit() or not s.isascii():
        found = number_style(text)
        if found is None:
            raise CellError(f"expected a number, got {text!r}")
        if style not in ("eu", "us"):
            raise CellError(f"{text!r} can be read in two ways; set number_format to \"eu\" or \"us\" in the mapping")
        if found not in (style, "both"):
            raise CellError(f"{text!r} is not written in number format {style!r}")
        s = s.replace(".", "").replace(",", ".") if style == "eu" else s.replace(",", "")
    number = Decimal(s)
    return -number if negative else number


def decimal_text(number):
    s = format(number, "f")
    if "." in s:
        s = s.rstrip("0").rstrip(".")
        whole, _, part = s.partition(".")
        s = f"{whole}.{part.ljust(2, '0')}" if part else whole
    return "0" if Decimal(s) == 0 else s


DAY_FIRST_OR_NOT = re.compile(r"^(\d{1,2})([./-])(\d{1,2})\2(\d{4})$")
YEAR_FIRST = re.compile(r"^(\d{4})([./-]?)(\d{2})\2(\d{2})([T ].*)?$")


def date_style(text):
    m = DAY_FIRST_OR_NOT.match(text)
    if not m or not int(m[1]) or not int(m[3]):
        return None
    a, b = int(m[1]), int(m[3])
    if m[2] == ".":
        return "dmy"
    return "dmy" if a > 12 else "mdy" if b > 12 else "both"


def parse_date(value, style):
    if isinstance(value, dt.datetime):
        return value.date().isoformat()
    if isinstance(value, dt.date):
        return value.isoformat()
    text = to_text(value)
    if not text or not text.strip("0./-"):
        return None
    try:
        if re.match(r"^\d{5}$", text):  # Excel serial day
            return (dt.date(1899, 12, 30) + dt.timedelta(days=int(text))).isoformat()
        if re.match(r"^\d{5}\.\d+$", text):  # Excel serial day with a time
            return (dt.date(1899, 12, 30) + dt.timedelta(days=int(text.split(".")[0]))).isoformat()
        m = YEAR_FIRST.match(text)
        if m:
            return dt.date(int(m[1]), int(m[3]), int(m[4])).isoformat()
        m = DAY_FIRST_OR_NOT.match(text)
        if m:
            order = style if style in ("dmy", "mdy") else ("dmy" if m[2] == "." else None)
            if order is None:
                raise CellError(f"{text!r} can be read in two ways; set date_format to \"dmy\" or \"mdy\" in the mapping")
            day, month = (m[1], m[3]) if order == "dmy" else (m[3], m[1])
            return dt.date(int(m[4]), int(month), int(day)).isoformat()
    except ValueError:
        raise CellError(f"{text!r} is not a real date (date format {style!r})") from None
    raise CellError(f"expected a date, got {text!r}")


def parse_flag(value):
    word = norm(value) if not isinstance(value, bool) else ("x" if value else "")
    if word in TRUE_WORDS:
        return True
    if word in FALSE_WORDS:
        return False
    raise CellError(f"expected X or empty, got {to_text(value)!r}")


# ---------------------------------------------------------------- reading files

def _decode(data, encoding):
    if encoding:
        return data.decode(encoding)
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def _read_xlsx(path, sheet, notes):
    try:
        import openpyxl
    except ImportError:
        raise LoadError(f"{path.name}: openpyxl is not installed; save the export as tab-separated text") from None
    book = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        if sheet and sheet not in book.sheetnames:
            raise LoadError(f"{path.name}: no sheet {sheet!r}; sheets are {book.sheetnames}")
        page = book[sheet] if sheet else book.worksheets[0]
        if len(book.sheetnames) > 1:
            notes.append(f"workbook has sheets {book.sheetnames}; read {page.title!r}")
        page.reset_dimensions()  # some exports state a wrong size
        return [(i, list(r)) for i, r in enumerate(page.iter_rows(values_only=True), 1)]
    finally:
        book.close()


def _read_bordered(lines, notes):
    bordered = [(i, s.rstrip()) for i, s in enumerate(lines, 1) if s.lstrip().startswith("|")]
    if len(bordered) < len([s for s in lines if s.strip()]):
        notes.append("lines without | borders (titles, rulers, page headers) were ignored")
    # The usual border positions, so that a | inside a text does not shift the columns.
    common = Counter(tuple(k for k, c in enumerate(s) if c == "|") for _, s in bordered).most_common(1)[0][0]
    rows = []
    for i, s in bordered:
        if not s.strip("|-+ "):
            continue
        if len(common) > 1 and len(s) > common[-1] and all(s[k] == "|" for k in common):
            cells = [s[a + 1:b] for a, b in zip(common, common[1:])]
        else:
            cells = s.strip()[1:].removesuffix("|").split("|")
        rows.append((i, [c.strip() for c in cells]))
    return rows


def read_export(path, options=None):
    """-> (kind, [(row number in the file, [cells])], notes)"""
    path, options, notes = Path(path), options or {}, []
    if not path.is_file():
        raise LoadError(f"{path}: file not found")
    data = path.read_bytes()
    if data[:2] == b"PK":
        return "xlsx", _read_xlsx(path, options.get("sheet"), notes), notes
    if data[:4] == b"\xd0\xcf\x11\xe0":
        raise LoadError(f"{path.name}: old binary Excel file (.xls); open it in Excel and save it as .xlsx")
    if re.match(rb"\s*(<|MIME-Version)", data[:200], re.I):
        raise LoadError(f"{path.name}: a web page saved with an Excel name; open it in Excel and save it as .xlsx")
    try:
        text = _decode(data, options.get("encoding"))
    except (UnicodeDecodeError, LookupError) as e:
        raise LoadError(f"{path.name}: cannot decode as {options.get('encoding')!r}: {e}") from None
    if "\ufffd" in text:
        notes.append("some characters could not be decoded; set encoding in the mapping")
    lines = re.split(r"\r\n|\n|\r", text)
    kind, delimiter = options.get("format"), options.get("delimiter")
    if not kind:
        filled = [s for s in lines if s.strip()]
        if sum(s.lstrip().startswith("|") for s in filled) >= 2 and not delimiter:
            kind = "bordered"
        elif delimiter == "\t" or (not delimiter and sum("\t" in s for s in filled) * 2 >= len(filled) > 0):
            kind = "tab"
        else:
            kind = "csv"
    if kind == "bordered":
        if not any(s.lstrip().startswith("|") for s in lines):
            raise LoadError(f"{path.name}: format is \"bordered\" but no line starts with |")
        return kind, _read_bordered(lines, notes), notes
    if kind == "tab":
        # SAP does not quote; a lone inch mark must not swallow the following lines.
        def bare(c):
            c = c.strip()
            return c[1:-1].replace('""', '"') if len(c) > 1 and c[0] == c[-1] == '"' else c
        return kind, [(i, [bare(c) for c in s.split("\t")]) for i, s in enumerate(lines, 1)], notes
    if kind != "csv":
        raise LoadError(f"unknown format {kind!r}; use \"bordered\", \"tab\" or \"csv\"")
    if not delimiter:
        delimiter = max(";,", key=lambda d: sum(s.count(d) > 0 for s in lines) * 1000 + sum(s.count(d) for s in lines))
        if any(";" in s for s in lines) and any("," in s for s in lines):
            notes.append(f"both ; and , appear; took {delimiter!r} as separator (set delimiter in the mapping if wrong)")
    reader, rows, last = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter), [], 0
    for cells in reader:
        rows.append((last + 1, [c.strip() for c in cells]))
        last = reader.line_num
    return kind, rows, notes


# ---------------------------------------------------------------- the mapping

def _as_list(x):
    return x if isinstance(x, list) else [x]


def _owner(alternative):
    """'ekko:LIFNR' -> ('ekko', 'LIFNR'); 'LIFNR' -> ('main', 'LIFNR')"""
    m = re.match(r"^([a-z][a-z0-9_]*):(.+)$", alternative)
    return (m[1], m[2]) if m else ("main", alternative)


def _check_keys(obj, allowed, where):
    if not isinstance(obj, dict):
        raise LoadError(f"mapping: {where} must be an object")
    unknown = [k for k in obj if not k.startswith("_") and k not in allowed]
    if unknown:
        raise LoadError(f"mapping: {where} has unknown setting(s) {unknown}; known: {sorted(allowed)}")


def load_mapping(source):
    mapping = source
    if not isinstance(source, dict):
        try:
            mapping = json.loads(Path(source).read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as e:
            raise LoadError(f"mapping {source}: {e}") from None
    _check_keys(mapping, MAPPING_KEYS, "the file")
    table = mapping.get("table")
    if table not in SPEC or table.startswith("_"):
        raise LoadError(f"mapping: unknown table {table!r}")
    fields = mapping.get("fields") or {}
    known = [f["name"] for f in SPEC[table]["fields"]]
    missing, extra = [n for n in known if n not in fields], [n for n in fields if n not in known]
    if missing or extra:
        raise LoadError(f"mapping: fields of {table} not mapped: {missing}; fields that do not exist: {extra}")
    for n, spec in fields.items():
        _check_keys(spec, FIELD_KEYS, f"field {n}")
        if not any(k in spec for k in ("from", "constant", "rules", "concat", "collect")):
            raise LoadError(f"mapping: field {n} needs one of from, constant, rules, concat, collect")
        if "rules" in spec and "else" not in spec:
            raise LoadError(f"mapping: field {n} has rules but no else (use \"else\": \"!error\" to refuse the rest)")
    for n, join in (mapping.get("joins") or {}).items():
        _check_keys(join, JOIN_KEYS, f"join {n}")
    for n in _as_list(mapping.get("row_key") or []) + _as_list(mapping.get("merge_rows_by") or []):
        if n not in fields:
            raise LoadError(f"mapping: {n!r} in row_key or merge_rows_by is not a field")
    for key, option in (("number_format", ("auto", "eu", "us")), ("date_format", ("auto", "dmy", "mdy"))):
        for block in [mapping, *(mapping.get("joins") or {}).values()]:
            if block.get(key, "auto") not in option:
                raise LoadError(f"mapping: {key} must be one of {option}")
    return mapping


def _sources(mapping):
    """Every list of alternative column names the mapping uses -> (used for, alternatives, optional, kind)."""
    types = {f["name"]: f["type"] for f in SPEC[mapping["table"]]["fields"]}

    def conditions(conds, label):
        for c in _as_list(conds):
            _check_keys(c, COND_KEYS, f"a condition of {label}")
            if "from" not in c:
                raise LoadError(f"mapping: a condition of {label} has no from")
            yield label, _as_list(c["from"]), c.get("optional", False), "number" if c.get("negative") else "text"

    def factors(items, label):
        for f in _as_list(items):
            yield label, _as_list(f["from"]), f.get("optional", False), "number"

    def sign(s, label):
        yield label + " (sign)", _as_list(s["from"]), False, "text"

    for name, spec in mapping["fields"].items():
        optional = spec.get("optional", False)
        steps = _as_list(spec.get("transform", []))
        kind = {"decimal": "number", "date": "date"}.get(types[name], "text")
        if "text" in steps or "lookup" in spec:
            kind = "text"
        if "from" in spec:
            yield name, _as_list(spec["from"]), optional, kind
        for group in spec.get("concat", []) + spec.get("collect", []):
            yield name, _as_list(group), optional, "text"
        for rule in spec.get("rules", []):
            yield from conditions(rule["when"], name)
        if "null_when" in spec:
            yield from conditions(spec["null_when"], name)
        if "null_when_same_as" in spec:
            yield name, _as_list(spec["null_when_same_as"]), False, "text"
        yield from factors(spec.get("multiply_by", []), name)
        yield from factors(spec.get("divide_by", []), name)
        if "signed_by" in spec:
            yield from sign(spec["signed_by"], name)
    for key in ("keep_rows", "skip_rows"):
        for rule in mapping.get(key, []):
            yield from conditions(rule["when"], key)
    for name, join in (mapping.get("joins") or {}).items():
        for pair in join["on"]:
            yield f"join {name}", _as_list(pair["main"]), False, "text"
            yield f"join {name}", [f"{name}:{a}" for a in _as_list(pair["join"])], False, "text"
        for group in join.get("group_by", []):
            yield f"join {name}", [f"{name}:{a}" for a in _as_list(group)], False, "text"
        for item in join.get("sum", []):
            yield f"join {name}", [f"{name}:{a}" for a in _as_list(item["from"])], False, "number"
            if "signed_by" in item:
                yield f"join {name} (sign)", [f"{name}:{a}" for a in _as_list(item["signed_by"]["from"])], False, "text"


class Sheet:
    """One export file with its header row found."""

    def __init__(self, name, path, options, groups, search_rows):
        self.name, self.path = name, Path(path)
        self.kind, rows, self.notes = read_export(path, options)
        best, best_score = None, 0
        for k, (_, cells) in enumerate(rows[:search_rows]):
            have = {norm(c) for c in cells if isinstance(c, str)}
            score = sum(any(norm(a) in have for a in g) for g in groups)
            if score > best_score:
                best, best_score = k, score
        if best is None or best_score < min(2, len(groups)):
            shown = "\n".join(f"  row {i}: {[to_text(c) for c in cells][:12]}"
                              for i, cells in rows[:8] if any(to_text(c) for c in cells))
            raise LoadError(f"{self.path.name}: no header row found in the first {search_rows} rows (looked for "
                            f"{[g[0] for g in groups][:8]} and their alternatives). First rows:\n{shown}")
        self.header_row, header = rows[best]
        self.header = [to_text(c) for c in header]
        self.rows = rows[best + 1:]
        self.by_name = {}
        for k, h in enumerate(self.header):
            if norm(h):
                self.by_name.setdefault(norm(h), []).append(k)
        self.styles = {}

    def find(self, name):
        """Column index of one header text; 'Currency#2' is the second column with that title."""
        m = re.match(r"^(.*)#(\d+)$", name)
        base, nth = (m[1], int(m[2])) if m else (name, None)
        cols = self.by_name.get(norm(base), [])
        if nth:
            return cols[nth - 1] if len(cols) >= nth else None
        if len(cols) > 1 and any(to_text(self.cell(r, cols[0])) != to_text(self.cell(r, c))
                                 for r in self.rows for c in cols[1:]):
            raise LoadError(f"{self.path.name}: {len(cols)} columns are called {base!r} and differ; "
                            f"write {base}#1 or {base}#2 in the mapping")
        return cols[0] if cols else None

    @staticmethod
    def cell(row, col):
        return row[1][col] if col < len(row[1]) else None

    def label(self, row, col):
        title = self.header[col] if col is not None and col < len(self.header) else "?"
        return f"{self.path.name}, row {row[0]}, column {title!r}"


class Loader:
    def __init__(self, mapping, export, joins=None):
        self.m = load_mapping(mapping)
        self.table = self.m["table"]
        self.types = {f["name"]: f for f in SPEC[self.table]["fields"]}
        self.problems, self.warnings, self.skipped = [], [], Counter()
        self.rows, self.origin, self.matched = [], [], {}
        self.sheets, self.columns, self.missing = {}, {}, set()
        joins = joins or {}
        declared = self.m.get("joins") or {}
        for name in joins:
            if name not in declared:
                raise LoadError(f"the mapping has no join called {name!r}; it has {list(declared)}")
        for name, join in declared.items():
            if name not in joins and not join.get("optional"):
                raise LoadError(f"the mapping needs a second file: --join {name}=FILE")
        absent = {f"join {n}" for n in declared if n not in joins}
        self.sources = [s for s in _sources(self.m) if s[0].removesuffix(" (sign)") not in absent]
        self.warnings += [f"{n}: optional second file not given" for n in sorted(absent)]
        for name, path in {"main": export, **joins}.items():
            groups = []
            for _, alts, _, _ in self.sources:
                mine = [c for o, c in map(_owner, alts) if o == name and not c.startswith("=")]
                if mine and mine not in groups:
                    groups.append(mine)
            self.sheets[name] = Sheet(name, path, self.m if name == "main" else declared[name], groups,
                                      self.m.get("header_search_rows", 50))
        self._resolve_columns()

    # ---- columns
    def _resolve_columns(self):
        kinds = {}
        for used_for, alts, optional, kind in self.sources:
            hit = None
            for owner, column in map(_owner, alts):
                if owner != "main" and owner not in (self.m.get("joins") or {}):
                    raise LoadError(f"mapping: {used_for} uses {owner}:{column} but there is no join {owner!r}")
                sheet = self.sheets.get(owner)
                if sheet is None:
                    continue
                col = column if column.startswith("=") else sheet.find(column)
                if col is not None:
                    hit = (owner, col)
                    break
            self.columns[tuple(alts)] = hit
            title = hit and (hit[1] if isinstance(hit[1], str) else self.sheets[hit[0]].header[hit[1]])
            self.matched.setdefault(used_for, []).append((alts, hit and hit[0], title, optional))
            if hit:
                if isinstance(hit[1], int):
                    kinds.setdefault((hit[0], kind), set()).add(hit[1])
            elif optional:
                self.warnings.append(f"{used_for}: optional column {alts[0]!r} not in the export")
            else:
                self.missing.add(used_for)
                owner = _owner(alts[0])[0]
                file = self.sheets[owner].path.name if owner in self.sheets else f"join {owner} (not given)"
                self.problems.append(f"{file}: no column for {used_for}; looked for {alts}")
        for name, sheet in self.sheets.items():
            options = self.m if name == "main" else self.m["joins"][name]
            for kind, key, guess in (("number", "number_format", number_style), ("date", "date_format", date_style)):
                style = options.get(key, "auto")
                if style == "auto":
                    seen = {guess(to_text(sheet.cell(r, c))) for r in sheet.rows for c in kinds.get((name, kind), ())
                            if isinstance(sheet.cell(r, c), str)} - {None}
                    sure = seen - {"both"}
                    if len(sure) > 1:
                        self.problems.append(f"{sheet.path.name}: {kind}s are written in more than one way "
                                             f"({sorted(sure)}); set {key} in the mapping or repair the export")
                    style = sure.pop() if len(sure) == 1 else None
                sheet.styles[kind] = style

    def raw(self, alts, ctx, pick=None):
        """-> (cell, sheet, row, column) for the first alternative that exists in the export."""
        hit = self.columns.get(tuple(_as_list(alts)))
        if hit is None:
            return None, None, None, None
        name, col = hit
        sheet, rows = self.sheets[name], ctx.get(name) or []
        found = [(row, row[2][col] if isinstance(col, str) else sheet.cell(row, col)) for row in rows]
        if not found:
            return None, sheet, None, col
        distinct = {to_text(v) for _, v in found}
        if len(distinct) > 1:
            if not pick:
                raise CellError(f"{len(distinct)} different values in the joined file {sheet.path.name}, column "
                                f"{self._title(sheet, col)!r}: {sorted(distinct)[:4]}; use pick or collect")
            if pick != "first":
                dated = [(parse_date(v, sheet.styles["date"]), row, v) for row, v in found]
                dated = [d for d in dated if d[0]]
                if not dated:
                    return None, sheet, found[0][0], col
                best = (min if pick == "min" else max)(dated, key=lambda d: d[0])
                return best[2], sheet, best[1], col
        return found[0][1], sheet, found[0][0], col

    @staticmethod
    def _title(sheet, col):
        return col if isinstance(col, str) else sheet.header[col]

    def text(self, alts, ctx):
        return to_text(self.raw(alts, ctx)[0])

    def number(self, alts, ctx):
        value, sheet, _, _ = self.raw(alts, ctx)
        return None if sheet is None else parse_number(value, sheet.styles["number"])

    # ---- conditions and signs
    def holds(self, conds, ctx):
        for c in _as_list(conds):
            if self.columns.get(tuple(_as_list(c["from"]))) is None:
                return False  # optional and absent (a required one is already a problem)
            text = self.text(c["from"], ctx)
            if "in" in c and text.casefold() not in [str(x).casefold() for x in c["in"]]:
                return False
            if "not_in" in c and text.casefold() in [str(x).casefold() for x in c["not_in"]]:
                return False
            if "empty" in c and (not text.strip("0./-")) != c["empty"]:
                return False
            if "negative" in c and ((self.number(c["from"], ctx) or 0) < 0) != c["negative"]:
                return False
        return True

    def signed(self, number, rule, ctx):
        code = self.text(rule["from"], ctx).casefold()
        if code in [str(x).casefold() for x in rule["negative"]]:
            return -abs(number)
        if code in [str(x).casefold() for x in rule["positive"]]:
            if number < 0:
                raise CellError(f"amount {number} is already negative although its sign code is {code.upper()!r}; "
                                "check how this list writes signs")
            return number
        raise CellError(f"unknown sign code {code!r} (known: {rule['positive']} plus, {rule['negative']} minus)")

    # ---- one field
    def value(self, name, spec, ctx):
        kind = self.types[name]["type"]
        if "constant" in spec:
            return spec["constant"]
        if "rules" in spec:
            for rule in spec["rules"]:
                if self.holds(rule["when"], ctx):
                    return rule["then"]
            if spec["else"] == "!error":
                seen = {a[0]: self.text(a, ctx) for r in spec["rules"]
                        for a in (_as_list(c["from"]) for c in _as_list(r["when"]))}
                raise CellError(f"no rule fits these values: {seen}")
            return spec["else"]
        if "null_when" in spec and self.holds(spec["null_when"], ctx):
            return None
        steps = _as_list(spec.get("transform", []))
        if "collect" in spec:
            out = []
            for group in spec["collect"]:
                hit = self.columns.get(tuple(_as_list(group)))
                if hit is None:
                    continue
                for row in ctx.get(hit[0]) or []:
                    t = to_text(self.sheets[hit[0]].cell(row, hit[1]))
                    for step in steps:
                        t = self.step(step, t)
                    if t and t not in out:
                        out.append(t)
            return out
        if "concat" in spec:
            parts = [self.text(g, ctx) for g in spec["concat"]]
            value, sheet = spec.get("separator", " ").join(p for p in parts if p), self.sheets["main"]
        else:
            if self.columns.get(tuple(_as_list(spec["from"]))) is None:
                return spec.get("if_missing", [] if kind == "list[str]" else None)
            value, sheet, _, _ = self.raw(spec["from"], ctx, spec.get("pick"))
        if "split" in spec:
            s, text = spec["split"], to_text(value)
            if "regex" in s:
                m = re.search(s["regex"], text)
                value = (m[s.get("part", 1)] if m else "") or ""
            else:
                parts = [p.strip() for p in text.split(s["separator"])]
                value = parts[s["part"]] if -len(parts) <= s["part"] < len(parts) else ""
        if "lookup" in spec:
            table, text = {str(k).casefold(): v for k, v in spec["lookup"].items()}, to_text(value)
            if text.casefold() in table:
                return table[text.casefold()]
            if "lookup_default" in spec:
                return spec["lookup_default"]
            raise CellError(f"value {text!r} is not in the lookup {list(spec['lookup'])}")
        for step in steps:
            if step not in ("abs", "negate", "invert"):
                value = self.step(step, to_text(value))
        if kind == "decimal":
            number = parse_number(value, sheet.styles["number"])
            if number is None:
                return None
            if "signed_by" in spec:
                number = self.signed(number, spec["signed_by"], ctx)
            for key in ("multiply_by", "divide_by"):
                for f in _as_list(spec.get(key, [])):
                    factor = self.number(f["from"], ctx)
                    if factor is None and f.get("optional"):
                        factor = Decimal(1)
                    if not factor:
                        raise CellError(f"{key} {_as_list(f['from'])[0]} is empty or zero")
                    number = number * factor if key == "multiply_by" else number / factor
            if "divide_by" in spec:
                number = round(number, 10)
            if "abs" in steps:
                number = abs(number)
            if "negate" in steps:
                number = -number
            return decimal_text(number)
        if kind == "date":
            return parse_date(value, sheet.styles["date"])
        if kind == "bool":
            flag = parse_flag(value)
            return not flag if "invert" in steps else flag
        text = to_text(value)
        if kind == "list[str]":
            return [text] if text else []
        if "null_when_same_as" in spec:
            other = self.text(spec["null_when_same_as"], ctx)
            for step in steps:
                other = self.step(step, other)
            if other == text:
                return None
        return text or None

    @staticmethod
    def step(step, text):
        if step == "text":
            return text
        if step == "upper":
            return text.upper()
        if step == "strip_zeros":
            return strip_zeros(text)
        raise LoadError(f"mapping: unknown transform {step!r}; known: text, upper, strip_zeros, abs, negate, invert")

    # ---- rows
    def data_rows(self, name, key_columns):
        """Rows of one file without blank lines, repeated headers, totals; anything doubtful becomes a problem."""
        sheet, used = self.sheets[name], sorted({h[1] for h in self.columns.values()
                                                 if h and h[0] == name and isinstance(h[1], int)})
        width = len(sheet.header)
        for row in sheet.rows:
            cells = [to_text(c) for c in row[1]]
            filled = [k for k, c in enumerate(cells) if c]
            if not filled or all(not c.strip("-_= ") and len(c) > 2 for c in cells if c):
                continue
            titles = [k for k in used if k < len(cells) and cells[k]]
            if titles and all(norm(cells[k]) == norm(sheet.header[k]) for k in titles) and \
                    (len(titles) > 1 or len(used) == 1):
                self.skipped[f"{sheet.path.name}: repeated header"] += 1
                continue
            keys = [cells[k] if k < len(cells) else "" for k in key_columns]
            words = [k for k in filled if TOTAL_WORD.match(cells[k])]
            blank_key = any(not k for k in keys)
            starred = bool(STARS.match(cells[filled[0]]))
            if starred or any(TOTAL_WORD.fullmatch(k) or STARS.match(k) for k in keys) or (blank_key and (words or all(
                    number_style(cells[k]) or _bare_number(cells[k])[1].isdigit() or re.fullmatch(r"[A-Z]{2,3}", cells[k])
                    for k in filled if k not in key_columns))):
                self.skipped[f"{sheet.path.name}: total or subtotal"] += 1
                continue
            if blank_key:
                titles = [sheet.header[k] for k, v in zip(key_columns, keys) if not v]
                self.problems.append(f"{sheet.path.name}, row {row[0]}, column {titles[0]!r}: empty, but the row has "
                                     f"other content ({cells[filled[0]]!r} ...); not a data row and not a total")
                continue
            if any(k >= width for k in filled):
                self.problems.append(f"{sheet.path.name}, row {row[0]}: {max(filled) + 1} cells but the header has "
                                     f"{width}; a separator inside a text has probably shifted the columns")
                continue
            yield row

    def index_join(self, name, join):
        sheet = self.sheets[name]
        prefixed = lambda alts: tuple(f"{name}:{a}" for a in _as_list(alts))
        keys = [self.columns[prefixed(p["join"])] for p in join["on"]]
        groups = [self.columns[prefixed(g)] for g in join.get("group_by", [])]
        if None in keys or None in groups:
            return {}
        index, merged = {}, {}
        for row in self.data_rows(name, [k[1] for k in keys]):
            row = (row[0], row[1], {})
            try:
                key = tuple(strip_zeros(to_text(sheet.cell(row, k[1]))) for k in keys)
                if groups:
                    group = key + tuple(strip_zeros(to_text(sheet.cell(row, g[1]))) for g in groups)
                    first = merged.get(group)
                    target = first or row
                    for item in join.get("sum", []):
                        ctx = {name: [row]}
                        amount = self.number([*prefixed(item["from"])], ctx) or Decimal(0)
                        if "signed_by" in item:
                            rule = {**item["signed_by"], "from": [*prefixed(item["signed_by"]["from"])]}
                            amount = self.signed(amount, rule, ctx)
                        target[2]["=" + item["as"]] = target[2].get("=" + item["as"], Decimal(0)) + amount
                    if first:
                        continue
                    merged[group] = row
            except CellError as e:
                self.problems.append(f"{sheet.path.name}, row {row[0]}: {e}")
                continue
            index.setdefault(key, []).append(row)
        return index

    def contexts(self, row, indexes):
        """The main row together with its joined rows; more than one when a join expands."""
        out = [{"main": [row]}]
        for name, join in (self.m.get("joins") or {}).items():
            if name not in self.sheets:
                continue
            key = tuple(strip_zeros(self.text(p["main"], out[0])) for p in join["on"])
            found = indexes[name].get(key, [])
            if not found and join.get("unmatched", "error") != "null":
                raise CellError(f"no row in {self.sheets[name].path.name} for {'/'.join(key)}")
            if join.get("mode") == "expand" and found:
                out = [{**ctx, name: [f]} for ctx in out for f in found]
            else:
                out = [{**ctx, name: found} for ctx in out]
        return out

    def run(self):
        main = self.sheets["main"]
        key_columns = []
        for field in _as_list(self.m.get("row_key") or []):
            hit = self.columns.get(tuple(_as_list(self.m["fields"][field].get("from", []))))
            if hit and hit[0] == "main":
                key_columns.append(hit[1])
        bad_joins = {u for u in self.missing if u.startswith("join ")}
        indexes = {n: self.index_join(n, j) for n, j in (self.m.get("joins") or {}).items() if n in self.sheets}
        for row in self.data_rows("main", key_columns):
            row = (row[0], row[1], {})
            where = f"{main.path.name}, row {row[0]}"
            try:
                first = {"main": [row]}
                dropped = None
                for key, wanted in (("keep_rows", False), ("skip_rows", True)):
                    for rule in self.m.get(key, []):
                        if key in self.missing:
                            continue
                        if self.holds(rule["when"], first) == wanted:
                            codes = [self.text(c["from"], first) for c in _as_list(rule["when"])]
                            dropped = f"{main.path.name}: {rule.get('why', key)} (value {'/'.join(codes)!r})"
                            break
                    if dropped:
                        break
                if dropped:
                    self.skipped[dropped] += 1
                    continue
                contexts = [first] if bad_joins else self.contexts(row, indexes)
            except CellError as e:
                self.problems.append(f"{where}: {e}")
                continue
            for ctx in contexts:
                out = {}
                for name in self.types:
                    spec = self.m["fields"][name]
                    out[name] = None
                    if name in self.missing or f"{name} (sign)" in self.missing:
                        continue
                    alts = _as_list(spec.get("from") or (spec.get("concat") or spec.get("collect") or [[]])[0])
                    hit = self.columns.get(tuple(alts))
                    place = where
                    if hit:
                        sheet = self.sheets[hit[0]]
                        near = (ctx.get(hit[0]) or [None])[0]
                        place = (f"{sheet.path.name}, row {near[0] if near else '-'}, "
                                 f"column {self._title(sheet, hit[1])!r}")
                    try:
                        out[name] = self.value(name, spec, ctx)
                        if out[name] is None and not self.types[name].get("null"):
                            raise CellError("empty, but the contract needs a value")
                    except CellError as e:
                        self.problems.append(f"{place} (field {name}): {e}")
                self.rows.append(out)
                self.origin.append(row[0])
        self._merge()
        if self.table == "po_items":
            self._check_prices()
        if not self.problems:
            for p in validate_table(self.table, self.rows):
                self.problems.append(re.sub(r"\[(\d+)\]", lambda m: f"[{m[1]}] (row {self.origin[int(m[1])]} of "
                                            f"{main.path.name})", p, count=1))
        if not self.rows:
            self.problems.append(f"{main.path.name}: no data rows")
        return self

    def _check_prices(self):
        """Quantity x price must give the item value; when it does not, the price unit was misread."""
        off = [(o, r) for o, r in zip(self.origin, self.rows) if r["quantity"] and r["net_price"] and r["net_value"]
               and abs(Decimal(r["quantity"]) * Decimal(r["net_price"]) - Decimal(r["net_value"]))
               > max(Decimal("0.05"), abs(Decimal(r["net_value"])) / 1000)]
        if off:
            o, r = off[0]
            self.warnings.append(f"net_price: in {len(off)} rows quantity x price is not the item value, e.g. row {o}: "
                                 f"{r['quantity']} x {r['net_price']} against {r['net_value']} (price unit, or order "
                                 "price unit different from order unit)")

    def _merge(self):
        by = _as_list(self.m.get("merge_rows_by") or [])
        if not by or self.missing.intersection(by):
            return
        kept, origin, seen, pick = [], [], {}, self.m.get("merge_pick", {})
        for row, number in zip(self.rows, self.origin):
            first = seen.get(tuple(row[k] for k in by))
            if first is None:
                seen[tuple(row[k] for k in by)] = row
                kept.append(row)
                origin.append(number)
                continue
            self.skipped["rows merged into an earlier row with the same " + "+".join(by)] += 1
            for name, value in row.items():
                old = first[name]
                if isinstance(value, list):
                    first[name] = old + [v for v in value if v not in old]
                elif old is None or value is None or old == value:
                    first[name] = value if old is None else old
                elif pick.get(name) in ("min", "max"):
                    first[name] = (min if pick[name] == "min" else max)(old, value)
                elif pick.get(name) != "first":
                    self.problems.append(f"{self.sheets['main'].path.name}, row {number} (field {name}): {value!r} but "
                                         f"an earlier row with the same {'+'.join(by)} says {old!r}")
        self.rows, self.origin = kept, origin

    # ---- what was understood
    def report(self, sample=5):
        out = [f"Table {self.table}   mapping status: {self.m.get('status', '(none)')}"]
        for name, s in self.sheets.items():
            out.append(f"\nFile [{name}] {s.path.name}: read as {s.kind}, header in row {s.header_row}, "
                       f"{len(s.rows)} lines below it")
            out.append(f"  numbers: {s.styles['number'] or 'no separator that tells the format'}; "
                       f"dates: {s.styles['date'] or 'no text date that tells day from month'}")
            out += [f"  note: {n}" for n in s.notes]
            used = {h[1] for h in self.columns.values() if h and h[0] == name}
            unused = [h for k, h in enumerate(s.header) if h and k not in used]
            out.append(f"  columns in the file that the mapping does not use: {unused or 'none'}")
        out.append("\nColumns:")
        for used_for, items in self.matched.items():
            for alts, owner, title, optional in items:
                found = f"{owner}: {title}" if owner else ("not found (optional)" if optional else "NOT FOUND")
                out.append(f"  {used_for:<24} <- {found}" + ("" if owner else f"   looked for {alts}"))
        for name, spec in self.m["fields"].items():
            if "constant" in spec:
                out.append(f"  {name:<24} <- constant {spec['constant']!r}")
        out.append("\nLines left out:" + ("" if self.skipped else " none"))
        out += [f"  {n} x {why}" for why, n in self.skipped.most_common()]
        if sample:
            out.append(f"\nFirst {min(sample, len(self.rows))} of {len(self.rows)} rows after transformation:")
            out += ["  " + json.dumps(r, ensure_ascii=False) for r in self.rows[:sample]]
        else:
            out.append(f"\n{len(self.rows)} rows after transformation (sample not shown)")
        if self.warnings:
            out.append("\nWarnings:")
            out += [f"  {w}" for w in dict.fromkeys(self.warnings)]
        out.append(f"\nProblems: {len(self.problems) or 'none'}")
        out += [f"  {p}" for p in self.problems[:40]]
        if len(self.problems) > 40:
            out.append(f"  ... and {len(self.problems) - 40} more")
        return "\n".join(out)


def load_table(mapping, export, joins=None):
    """-> Loader after its run: .rows, .problems, .warnings, .skipped, .report()"""
    return Loader(mapping, export, joins).run()


def write_table(loader, out, append=False):
    """Write the table; refuses when there is any problem. With append, adds to a table already there."""
    if loader.problems:
        raise LoadError(f"{len(loader.problems)} problem(s); nothing written")
    out, rows = Path(out), loader.rows
    if append and out.exists():
        old = json.loads(out.read_text(encoding="utf-8"))
        have = {json.dumps(r, sort_keys=True) for r in old}
        again = sum(json.dumps(r, sort_keys=True) in have for r in rows)
        if again:
            raise LoadError(f"{again} of {len(rows)} rows are already in {out.name}: the same export was probably "
                            "loaded before, or the selections overlap. Nothing written")
        rows = old + rows
        problems = validate_table(loader.table, rows)
        if problems:
            raise LoadError("the combined table is not valid; nothing written:\n" + "\n".join(problems[:20]))
    out.parent.mkdir(parents=True, exist_ok=True)
    part = out.with_name(out.name + ".part")
    part.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    part.replace(out)
    return len(rows)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--mapping", required=True)
    p.add_argument("--export", required=True)
    p.add_argument("--join", action="append", default=[], metavar="NAME=FILE")
    p.add_argument("--out", help="table file to write")
    p.add_argument("--append", action="store_true", help="add to the table in --out instead of replacing it")
    p.add_argument("--dry-run", action="store_true", help="show what was understood; write nothing")
    p.add_argument("--rows", type=int, default=5, help="sample rows to show in the dry run (0: none)")
    a = p.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    if not a.dry_run and not a.out:
        p.error("give --out FILE or --dry-run")
    if any("=" not in j for j in a.join):
        p.error("--join is written NAME=FILE")
    try:
        loader = load_table(a.mapping, a.export, dict(j.split("=", 1) for j in a.join))
        if a.dry_run:
            print(loader.report(a.rows))
            return 1 if loader.problems else 0
        if loader.problems:
            print(loader.report(0))
            print("\nNothing written.")
            return 1
        if str(loader.m.get("status", "")).upper().startswith("TEMPLATE"):
            raise LoadError("this mapping is still a TEMPLATE. Compare the dry run with the real export, then set "
                            "\"status\" to \"CONFIRMED <date>, against <export file>\". Nothing written")
        n = write_table(loader, a.out, a.append)
        print(f"{a.out}: {n} rows, VALID as table {loader.table}")
        for why, count in loader.skipped.most_common():
            print(f"  left out: {count} x {why}")
        for w in dict.fromkeys(loader.warnings):
            print(f"  warning: {w}")
        return 0
    except LoadError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
