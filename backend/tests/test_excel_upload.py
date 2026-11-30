"""An Excel sheet attached in Ask Vidhura is read (text, numbers, dates) and turned into drafts for the right table."""

import io
import zipfile

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from ai import sheets

from .test_ai import Block, model, reply  # noqa: F401
from .test_sales import shop  # noqa: F401

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def workbook(rows: list[list], sheet_name: str = "Menu") -> bytes:
    """A real, minimal .xlsx: shared strings for text, numbers as numbers, and style 1 marking a date cell."""
    strings: list[str] = []

    def cell(ref, value):
        if isinstance(value, tuple):  # ("date", excel serial)
            return f'<c r="{ref}" s="1"><v>{value[1]}</v></c>'
        if isinstance(value, (int, float)):
            return f'<c r="{ref}"><v>{value}</v></c>'
        if value not in strings:
            strings.append(value)
        return f'<c r="{ref}" t="s"><v>{strings.index(value)}</v></c>'

    body = "".join(
        f'<row r="{i}">' + "".join(cell(f"{chr(65 + j)}{i}", v) for j, v in enumerate(r) if v != "") + "</row>"
        for i, r in enumerate(rows, start=1))
    main = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    rel = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
    parts = {
        "[Content_Types].xml": '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>',
        "xl/workbook.xml": f'<workbook {main} {rel}><sheets><sheet name="{sheet_name}" sheetId="1" r:id="rId1"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels": '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                                      '<Relationship Id="rId1" Target="worksheets/sheet1.xml" Type="worksheet"/></Relationships>',
        "xl/worksheets/sheet1.xml": f"<worksheet {main}><sheetData>{body}</sheetData></worksheet>",
        "xl/sharedStrings.xml": f"<sst {main}>" + "".join(f"<si><t>{s}</t></si>" for s in strings) + "</sst>",
        "xl/styles.xml": f'<styleSheet {main}><cellXfs count="2"><xf numFmtId="0"/><xf numFmtId="14"/></cellXfs></styleSheet>',
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, xml in parts.items():
            z.writestr(name, xml)
    return buf.getvalue()


def test_a_workbook_reads_as_rows_with_numbers_and_dates():
    data = workbook([["Item", "Price", "Since"], ["Cold brew", 180, ("date", 46000)], ["Filter coffee", 45.5, ""]])
    [(name, rows, total)] = sheets.read_xlsx(data)
    assert name == "Menu" and total == 3
    assert rows[1] == ["Cold brew", "180", "2025-12-09"] and rows[2][:2] == ["Filter coffee", "45.5"]
    text = sheets.as_text("menu.xlsx", data)
    assert "Sheet Menu (3 rows):" in text and "Cold brew | 180 | 2025-12-09" in text


def test_a_long_sheet_says_how_much_was_read():
    data = workbook([["Name", "Phone"]] + [[f"Guest {i}", 9000000000 + i] for i in range(10)])
    assert "11 rows, first 5 shown" in sheets.as_text("guests.xlsx", data, max_rows=5)


def test_not_a_workbook_is_refused_plainly():
    with pytest.raises(sheets.SheetError, match="Excel"):
        sheets.read_xlsx(b"not a zip")


@pytest.mark.django_db
def test_an_attached_excel_menu_becomes_menu_item_drafts(shop, api, model):  # noqa: F811
    script, calls = model
    owner = api(shop["owner"], shop["tenant"])
    script.append(reply([Block(type="tool_use", id="t1", name="prepare_records", input={"records": [
        {"kind": "menu_item", "values": {"name": "Cold brew", "price_paise": 180, "category": "Beverages"}},
        {"kind": "menu_item", "values": {"name": "Filter coffee", "price_paise": 45, "category": "Beverages"}},
    ]})], "tool_use"))
    upload = SimpleUploadedFile("new-menu.xlsx", workbook([["Item", "Price"], ["Cold brew", 180], ["Filter coffee", 45]]),
                                content_type=XLSX)
    r = owner.post("/api/ai/entries/read/", {"text": "", "files": [upload]}, format="multipart")
    assert r.status_code == 201, r.json()
    assert [d["kind"] for d in r.json()] == ["menu_item", "menu_item"]
    sent = " ".join(b.get("text", "") for b in calls[0]["messages"][0]["content"] if isinstance(b, dict))
    assert "Cold brew | 180" in sent and "Sheet Menu" in sent  # the model saw the rows, not a binary blob

    old = SimpleUploadedFile("menu.xls", b"\xd0\xcf\x11\xe0 old excel", content_type="application/vnd.ms-excel")
    r = owner.post("/api/ai/entries/read/", {"text": "", "files": [old]}, format="multipart")
    assert r.status_code == 400 and "Save it as .xlsx or CSV" in str(r.json())
