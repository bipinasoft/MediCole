"""Distributor bill reader (CSV / Excel / PDF / text) – pure functions, no server needed."""
import io

import pytest

from app import importers as I


CSV = """M/S SHREE PHARMA DISTRIBUTORS,,,,,,,,,,,,,
Invoice No: SP/2627/1182,,,,,,,,,,,,,
Sr,Item Name,Pack,Mfr,HSN,Batch No.,Exp.,Qty,Free,MRP,PTR,Disc%,GST%,Amount
1,DOLO 650 TAB,15'S,MICRO,30049099,DL2401,11/27,10,1,33.00,22.10,0,5,232.05
2,AUGMENTIN 625 DUO,1x10,GSK,30042019,AG5521,Mar-27,5,0,223.50,160.00,2,5,823.20
3,BENADRYL SYRUP,100ML,J&J,30049099,BN778,2027-01-31,3,0,125,90,0,5,283.50
,Total,,,,,,,,,,,,1338.75
"""


def test_csv_header_detection_and_rows():
    rows = I.read_csv_bytes(CSV.encode())
    assert [r["name"] for r in rows] == ["DOLO 650 TAB", "AUGMENTIN 625 DUO", "BENADRYL SYRUP"]
    d = rows[0]
    assert (d["batch_no"], d["expiry"], d["qty"], d["free"], d["mrp"], d["ptr"], d["gst"], d["hsn"]) == \
        ("DL2401", "2027-11-30", 10, 1, 33.0, 22.1, 5.0, "30049099")
    assert rows[1]["disc"] == 2 and rows[1]["expiry"] == "2027-03-31"


def test_semicolon_csv_and_split_cgst_sgst():
    data = "Product;Batch;Expiry;Qty;MRP;Rate;CGST%;SGST%\nPan 40;PN1;08/28;20;155;110;2.5;2.5\n"
    r = I.read_csv_bytes(data.encode())
    assert r[0]["gst"] == 5 and r[0]["ptr"] == 110


def test_xlsx():
    openpyxl = pytest.importorskip("openpyxl")
    wb = openpyxl.Workbook()
    ws = wb.active
    for line in CSV.strip().splitlines():
        ws.append(line.split(","))
    buf = io.BytesIO()
    wb.save(buf)
    assert len(I.read_xlsx_bytes(buf.getvalue())) == 3


@pytest.mark.parametrize("raw,expected", [
    ("11/27", "2027-11-30"), ("11-2027", "2027-11-30"), ("Nov-27", "2027-11-30"), ("NOV 2027", "2027-11-30"),
    ("2027-11-30", "2027-11-30"), ("1127", "2027-11-30"), ("02/28", "2028-02-29"), ("", None), ("13/27", None),
])
def test_parse_expiry(raw, expected):
    assert I.parse_expiry(raw) == expected


def test_units_from_pack():
    assert [I.units_from_pack(p) for p in ["15'S", "1x10", "100ML", "10 TAB", None, "1*15", "30GM"]] == [15, 10, 1, 10, 1, 15, 1]


def test_text_bill_lines_and_header():
    txt = ("SHREE PHARMA  GSTIN 27AAAAA0000A1Z5\nInvoice No: SP/1182   Date: 03/12/2026\n"
           "DOLO 650 TAB 15's DL2401 11/27 10 1 33.00 22.10 5 232.05\n"
           "PAN 40 TAB PN4410 08/28 20 155.00 110.00 5 2310.00\n")
    rows = I.rows_from_text(txt)
    assert [(r["name"], r["qty"], r["free"], r["mrp"], r["ptr"]) for r in rows] == [
        ("DOLO 650 TAB", 10, 1, 33.0, 22.1), ("PAN 40 TAB", 20, 0, 155.0, 110.0)]
    h = I.header_info(txt)
    assert h == {"invoice_no": "SP/1182", "invoice_date": "2026-12-03", "gstins": ["27AAAAA0000A1Z5"]}


def test_pdf_table():
    pytest.importorskip("pdfplumber")
    rl = pytest.importorskip("reportlab.platypus")
    from reportlab.lib.pagesizes import A4
    buf = io.BytesIO()
    doc = rl.SimpleDocTemplate(buf, pagesize=A4)
    data = [["Item Name", "Pack", "Batch", "Exp", "Qty", "Free", "MRP", "PTR", "GST%"],
            ["DOLO 650 TAB", "15's", "DL2401", "11/27", "10", "1", "33.00", "22.10", "5"]]
    doc.build([rl.Table(data, style=[("GRID", (0, 0), (-1, -1), 0.5, "black")])])
    res = I.read_any("bill.pdf", "application/pdf", buf.getvalue())
    assert res["source"] == "pdf" and res["rows"][0]["batch_no"] == "DL2401"


def test_read_any_rejects_unknown_and_xls():
    with pytest.raises(ValueError):
        I.read_any("bill.doc", "application/msword", b"x")
    with pytest.raises(ValueError):
        I.read_any("bill.xls", "application/vnd.ms-excel", b"x")


def test_photo_without_ai_or_ocr(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(I, "ocr_text", lambda raw: "")
    with pytest.raises(ValueError, match="AI"):
        I.read_any("bill.jpg", "image/jpeg", b"\xff\xd8")


def test_best_match():
    cands = [("a", "Dolo 650", None), ("b", "Pan 40", "8901"), ("c", "Augmentin 625 Duo", None)]
    assert I.best_match("DOLO-650", None, cands)[0] == "a"
    assert I.best_match("anything", "8901", cands) == ("b", "Pan 40", 1.0)
    assert I.best_match("Augmentin 625", None, cands)[0] == "c"
    assert I.best_match("Completely different", None, cands) is None
