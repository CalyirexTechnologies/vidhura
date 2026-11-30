"""Read an Excel workbook (.xlsx) into rows of text, with the standard library only.

An .xlsx file is a zip of XML parts: the workbook lists the sheets, `sharedStrings.xml` holds the text cells, and
`styles.xml` says which number formats are dates. That is all Vidhura needs to turn a spreadsheet someone attaches in
Ask Vidhura into drafts (menu items, customers, expenses, stock...). Old binary .xls files are not read: save as .xlsx
or CSV.
"""

import posixpath
import re
import zipfile
from datetime import datetime, timedelta
from io import BytesIO
from xml.etree import ElementTree as ET

NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
      "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
      "rel": "http://schemas.openxmlformats.org/package/2006/relationships"}
XLSX_TYPES = ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",)
DATE_FORMAT_IDS = set(range(14, 23)) | {45, 46, 47}  # Excel's built-in date and time formats
EXCEL_EPOCH = datetime(1899, 12, 30)


class SheetError(ValueError):
    pass


def is_xlsx(name: str, content_type: str) -> bool:
    return name.lower().endswith(".xlsx") or content_type in XLSX_TYPES


def _col(ref: str) -> int:
    """'C7' -> 2 (zero-based column)."""
    n = 0
    for ch in re.match(r"[A-Z]+", ref).group(0):
        n = n * 26 + ord(ch) - 64
    return n - 1


def _text(node) -> str:
    return "".join(t.text or "" for t in node.iter(f"{{{NS['m']}}}t"))


def _date_styles(z: zipfile.ZipFile) -> set[int]:
    """Cell style indexes whose number format is a date or time."""
    try:
        root = ET.fromstring(z.read("xl/styles.xml"))
    except KeyError:
        return set()
    custom = {int(f.get("numFmtId")) for f in root.iterfind("m:numFmts/m:numFmt", NS)
              if re.search(r"[dmyh]", re.sub(r'"[^"]*"|\[[^\]]*\]', "", f.get("formatCode", "").lower()))}
    dates = DATE_FORMAT_IDS | custom
    return {i for i, xf in enumerate(root.iterfind("m:cellXfs/m:xf", NS)) if int(xf.get("numFmtId", 0)) in dates}


def _value(cell, shared: list[str], date_styles: set[int]) -> str:
    kind, v = cell.get("t"), cell.find("m:v", NS)
    if kind == "inlineStr":
        return _text(cell)
    if v is None or v.text is None:
        return ""
    if kind == "s":
        return shared[int(v.text)]
    if kind == "b":
        return "TRUE" if v.text == "1" else "FALSE"
    if kind in ("str", "e"):
        return v.text
    number = float(v.text)
    if int(cell.get("s", 0)) in date_styles and 0 < number < 2958466:
        moment = EXCEL_EPOCH + timedelta(days=number)
        return moment.strftime("%Y-%m-%d %H:%M") if number % 1 else moment.strftime("%Y-%m-%d")
    return str(int(number)) if number.is_integer() else f"{number:.10g}"


def read_xlsx(data: bytes, max_rows: int = 300) -> list[tuple[str, list[list[str]], int]]:
    """[(sheet name, rows, total rows)] for each sheet that has anything in it; rows are capped at max_rows."""
    try:
        z = zipfile.ZipFile(BytesIO(data))
        book = ET.fromstring(z.read("xl/workbook.xml"))
        rels = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
    except (zipfile.BadZipFile, KeyError, ET.ParseError) as exc:
        raise SheetError("That doesn't look like an Excel .xlsx file. Save it as .xlsx or CSV and try again.") from exc
    targets = {r.get("Id"): r.get("Target") for r in rels.iterfind("rel:Relationship", NS)}
    try:
        shared = [_text(si) for si in ET.fromstring(z.read("xl/sharedStrings.xml")).iterfind("m:si", NS)]
    except KeyError:
        shared = []
    date_styles = _date_styles(z)
    out = []
    for sheet in book.iterfind("m:sheets/m:sheet", NS):
        target = targets.get(sheet.get(f"{{{NS['r']}}}id"), "")
        path = target.lstrip("/") if target.startswith("/") else posixpath.normpath(posixpath.join("xl", target))
        try:
            root = ET.fromstring(z.read(path))
        except KeyError:
            continue
        rows, total = [], 0
        for row in root.iterfind("m:sheetData/m:row", NS):
            cells = {}
            for c in row.iterfind("m:c", NS):
                value = _value(c, shared, date_styles).strip()
                if value:
                    cells[_col(c.get("r", "A1"))] = value
            if not cells:
                continue
            total += 1
            if len(rows) < max_rows:
                rows.append([cells.get(i, "") for i in range(max(cells) + 1)])
        if rows:
            out.append((sheet.get("name", "Sheet"), rows, total))
    if not out:
        raise SheetError("That spreadsheet is empty.")
    return out


def as_text(name: str, data: bytes, max_rows: int = 300, max_chars: int = 30000) -> str:
    """The workbook as plain text for the model: each sheet's rows as `a | b | c`, saying when rows were left out."""
    parts = []
    for sheet, rows, total in read_xlsx(data, max_rows):
        head = f"Sheet {sheet} ({total} rows" + (f", first {len(rows)} shown" if total > len(rows) else "") + "):"
        parts.append(head + "\n" + "\n".join(" | ".join(r) for r in rows))
    text = f"File {name}:\n" + "\n\n".join(parts)
    return text if len(text) <= max_chars else text[:max_chars] + "\n(The file goes on; only the start was read.)"
