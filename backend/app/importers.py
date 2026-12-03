"""Read distributor purchase bills (CSV / Excel / PDF / photo) into rows for review.

No FastAPI imports here so the parsers can be tested on their own.
* CSV / TSV / XLSX : header row is found automatically using common Indian distributor column names
                     (Marg, Busy, Tally exports and most stockist software).
* PDF              : tables are read with pdfplumber (if installed), else the text with pypdf;
                     if an AI key is set, the PDF is read by AI for best accuracy.
* Photo            : read by AI (ANTHROPIC_API_KEY) – or Tesseract OCR if it is installed.
Every result goes to a review screen before stock is saved.
"""
import base64
import csv
import difflib
import io
import json
import os
import re
import urllib.request
from datetime import date, datetime, timedelta

FIELDS = {
    "name": ["item name", "item", "product name", "product", "description", "item description", "particulars",
             "medicine", "medicine name", "name of product", "product description", "itemname", "goods"],
    "batch_no": ["batch", "batch no", "batch no.", "batchno", "b.no", "batch number", "lot", "lot no"],
    "expiry": ["exp", "expiry", "exp date", "expiry date", "exp.dt", "exp dt", "exp.", "expdate", "expiry dt"],
    "qty": ["qty", "quantity", "billed qty", "qnty", "qty.", "sale qty", "bill qty", "pur qty", "units"],
    "free": ["free", "free qty", "sch qty", "scheme", "bonus", "fqty", "free qty.", "sch", "scheme qty", "f.qty"],
    "ptr": ["ptr", "rate", "purchase rate", "p.rate", "pur rate", "net rate", "rate/unit", "trade price",
            "price", "unit rate", "pur. rate", "pts"],
    "mrp": ["mrp", "m.r.p", "m.r.p.", "mrp/unit", "max retail price"],
    "gst": ["gst", "gst%", "gst %", "tax%", "tax %", "igst%", "igst %", "gst rate", "tax rate", "gst(%)"],
    "cgst": ["cgst%", "cgst %", "cgst rate", "cgst"],
    "sgst": ["sgst%", "sgst %", "sgst rate", "sgst"],
    "disc": ["disc", "disc%", "disc %", "discount", "discount%", "cd%", "cd", "dis%", "td%"],
    "hsn": ["hsn", "hsn code", "hsn/sac", "hsncode", "hsn no"],
    "barcode": ["barcode", "ean", "gtin", "bar code", "ean code"],
    "pack": ["pack", "packing", "pack size", "pkg", "unit", "packing size", "pack."],
    "mfr": ["mfr", "mfg", "company", "manufacturer", "mfg.", "comp", "mfr."],
    "amount": ["amount", "net amount", "total", "value", "net amt", "amt", "taxable value", "taxable amt"],
}
_SYN = {syn: key for key, syns in FIELDS.items() for syn in syns}
MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


def _norm(h) -> str:
    return re.sub(r"\s+", " ", str(h or "").strip().lower().replace("_", " "))


def _num(v):
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).replace(",", "").replace("₹", "").replace("Rs.", "").replace("%", "").strip()
    m = re.search(r"-?\d+(?:\.\d+)?", s)
    return float(m.group()) if m else None


def _month_end(y: int, m: int) -> date:
    if y < 100:
        y += 2000
    nxt = date(y + (m == 12), (m % 12) + 1, 1)
    return nxt - timedelta(days=1)


def parse_expiry(v):
    """'11/27', '11-2027', 'Nov-27', 'NOV 2027', '2027-11-30', Excel date -> ISO date (month end)."""
    if v is None or v == "":
        return None
    if isinstance(v, datetime):
        return _month_end(v.year, v.month).isoformat()
    if isinstance(v, date):
        return _month_end(v.year, v.month).isoformat()
    if isinstance(v, (int, float)) and 20000 < v < 80000:  # Excel serial date
        d = date(1899, 12, 30) + timedelta(days=int(v))
        return _month_end(d.year, d.month).isoformat()
    s = str(v).strip().lower()
    m = re.match(r"^(\d{4})-(\d{1,2})(?:-(\d{1,2}))?", s)
    if m:
        return _month_end(int(m.group(1)), int(m.group(2))).isoformat()
    m = re.match(r"^(?:\d{1,2}[/\-.])?(\d{1,2})[/\-. ](\d{2}|\d{4})$", s)
    if m and 1 <= int(m.group(1)) <= 12:
        return _month_end(int(m.group(2)), int(m.group(1))).isoformat()
    m = re.match(r"^([a-z]{3})[a-z]*[\-/ .']*(\d{2}|\d{4})$", s)
    if m and m.group(1) in MONTHS:
        return _month_end(int(m.group(2)), MONTHS[m.group(1)]).isoformat()
    m = re.match(r"^(\d{2})(\d{2})$", s)  # 1127
    if m and 1 <= int(m.group(1)) <= 12:
        return _month_end(int(m.group(2)), int(m.group(1))).isoformat()
    return None


def units_from_pack(pack) -> int:
    """'10's' / '1x10' / '15 TAB' / '1*15' -> 10 / 10 / 15 / 15; bottles/tubes ('100ML', '30GM') -> 1."""
    if not pack:
        return 1
    s = str(pack).lower().replace(" ", "")
    if re.search(r"\d+(ml|gm|g|mg|kg|l|ltr)$", s):
        return 1
    m = re.search(r"\d+[x*](\d+)", s)
    if m:
        return max(int(m.group(1)), 1)
    m = re.search(r"(\d+)", s)
    return max(int(m.group(1)), 1) if m else 1


# ----------------------------------------------------------------- tabular (CSV / Excel / PDF tables)
def _find_header(rows):
    best, best_i = None, -1
    for i, row in enumerate(rows[:40]):
        mapping = {}
        for j, cell in enumerate(row):
            key = _SYN.get(_norm(cell))
            if key is None:
                n = _norm(cell)
                for syn, k in _SYN.items():  # tolerate "Batch No." / "Exp. Date" etc.
                    if len(syn) > 3 and n.startswith(syn):
                        key = k
                        break
            if key and key not in mapping:
                mapping[key] = j
        score = len(mapping)
        if "name" in mapping and score >= 3 and (best is None or score > len(best)):
            best, best_i = mapping, i
    return best, best_i


def rows_from_table(rows):
    mapping, hi = _find_header(rows)
    if not mapping:
        return []
    out = []
    for row in rows[hi + 1:]:
        def g(k):
            j = mapping.get(k)
            return row[j] if j is not None and j < len(row) else None
        name = str(g("name") or "").strip()
        if not name or _norm(name) in ("total", "grand total", "sub total", "subtotal") or name.lower().startswith("total"):
            continue
        qty = _num(g("qty"))
        if qty is None and _num(g("mrp")) is None:
            continue
        gst = _num(g("gst"))
        if gst is None and (_num(g("cgst")) is not None or _num(g("sgst")) is not None):
            gst = (_num(g("cgst")) or 0) + (_num(g("sgst")) or 0)
        out.append({
            "name": name, "batch_no": str(g("batch_no") or "").strip().upper(), "expiry": parse_expiry(g("expiry")),
            "qty": int(qty or 0), "free": int(_num(g("free")) or 0), "ptr": _num(g("ptr")), "mrp": _num(g("mrp")),
            "gst": gst, "disc": _num(g("disc")) or 0, "hsn": str(g("hsn") or "").strip() or None,
            "barcode": re.sub(r"\D", "", str(g("barcode") or "")) or None, "pack": str(g("pack") or "").strip() or None,
            "manufacturer": str(g("mfr") or "").strip() or None, "amount": _num(g("amount")),
        })
    return out


def read_csv_bytes(raw: bytes):
    text = raw.decode("utf-8-sig", errors="replace")
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    return rows_from_table(list(csv.reader(io.StringIO(text), dialect)))


def read_xlsx_bytes(raw: bytes):
    import openpyxl
    wb = openpyxl.load_workbook(io.BytesIO(raw), data_only=True, read_only=True)
    best = []
    for ws in wb.worksheets:
        rows = [list(r) for r in ws.iter_rows(values_only=True)]
        got = rows_from_table(rows)
        if len(got) > len(best):
            best = got
    return best


def pdf_text(raw: bytes) -> str:
    try:
        from pypdf import PdfReader
        return "\n".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(raw)).pages)
    except Exception:
        return ""


def read_pdf_tables(raw: bytes):
    try:
        import pdfplumber
    except ImportError:
        return []
    rows = []
    with pdfplumber.open(io.BytesIO(raw)) as pdf:
        for page in pdf.pages:
            for t in page.extract_tables() or []:
                rows.extend([[c if c is not None else "" for c in r] for r in t])
    return rows_from_table(rows)


_LINE = re.compile(
    r"^(?P<name>[A-Za-z][A-Za-z0-9 .+\-/&%()']{2,60}?)\s+"
    r"(?:(?P<pack>\d+\s?(?:'?s|x\d+|ml|gm|tab|cap)\b)\s+)?"
    r"(?P<batch>[A-Z0-9\-]{3,15})\s+"
    r"(?P<exp>\d{1,2}[/\-]\d{2,4}|[A-Za-z]{3}[\-/ ]?\d{2,4})\s+"
    r"(?P<nums>[\d.,\s]+)$")


def rows_from_text(text: str):
    """Best-effort reading of text bills: NAME [PACK] BATCH EXPIRY QTY [FREE] MRP RATE ... per line."""
    out = []
    for line in text.splitlines():
        line = re.sub(r"\s{2,}", " ", line.strip())
        m = _LINE.match(line)
        if not m:
            continue
        nums = [_num(x) for x in m.group("nums").split() if _num(x) is not None]
        if len(nums) < 3:
            continue
        qty = int(nums[0])
        free = 0
        rest = nums[1:]
        if len(rest) >= 4 and rest[0] < qty and float(rest[0]).is_integer():
            free, rest = int(rest[0]), rest[1:]
        mrp, ptr = (rest[0], rest[1]) if len(rest) >= 2 else (rest[0], None)
        if ptr and ptr > mrp:
            mrp, ptr = ptr, mrp
        gst = next((x for x in rest[2:] if x in (0, 5, 12, 18, 28)), None)
        out.append({"name": m.group("name").strip(), "batch_no": m.group("batch").upper(),
                    "expiry": parse_expiry(m.group("exp")), "qty": qty, "free": free, "mrp": mrp, "ptr": ptr,
                    "gst": gst, "disc": 0, "hsn": None, "barcode": None, "pack": m.group("pack"),
                    "manufacturer": None, "amount": None})
    return out


def header_info(text: str) -> dict:
    info = {}
    m = re.search(r"(?:invoice|inv|bill)\s*(?:no|number|#)\.?\s*[:\-]?\s*([A-Z0-9/\-]{3,25})", text, re.I)
    if m:
        info["invoice_no"] = m.group(1)
    m = re.search(r"(?:invoice|inv|bill)?\s*date\s*[:\-]?\s*(\d{1,2}[/\-.]\d{1,2}[/\-.]\d{2,4})", text, re.I)
    if m:
        d, mo, y = re.split(r"[/\-.]", m.group(1))
        y = int(y) + (2000 if len(y) == 2 else 0)
        try:
            info["invoice_date"] = date(y, int(mo), int(d)).isoformat()
        except ValueError:
            pass
    g = re.findall(r"\b\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]\b", text)
    if g:
        info["gstins"] = list(dict.fromkeys(g))
    return info


# ----------------------------------------------------------------- AI reading (photo / difficult PDFs)
AI_PROMPT = """You are reading an Indian pharmaceutical distributor purchase invoice.
Return ONLY JSON (no markdown) with this shape:
{"supplier_name": str|null, "supplier_gstin": str|null, "invoice_no": str|null, "invoice_date": "YYYY-MM-DD"|null,
 "items": [{"name": str, "pack": str|null, "manufacturer": str|null, "hsn": str|null, "batch_no": str|null,
            "expiry": "MM/YYYY"|null, "qty": number, "free": number, "mrp": number|null, "ptr": number|null,
            "disc": number|null, "gst": number|null, "amount": number|null}]}
Rules: qty = billed quantity in packs; free = scheme/free quantity; ptr = rate per pack before GST;
gst = total GST percent (CGST+SGST or IGST). Copy batch numbers exactly. Skip totals and non-medicine lines."""


def ai_available() -> bool:
    return bool(os.getenv("ANTHROPIC_API_KEY"))


def ai_read(raw: bytes, mime: str) -> dict:
    key = os.getenv("ANTHROPIC_API_KEY")
    if not key:
        raise RuntimeError("AI bill reading is not set up. Add ANTHROPIC_API_KEY in backend/.env (or use CSV/Excel).")
    b64 = base64.b64encode(raw).decode()
    if mime == "application/pdf":
        block = {"type": "document", "source": {"type": "base64", "media_type": "application/pdf", "data": b64}}
    else:
        block = {"type": "image", "source": {"type": "base64", "media_type": mime, "data": b64}}
    body = {"model": os.getenv("AI_MODEL", "claude-sonnet-5-5"), "max_tokens": 8000,
            "messages": [{"role": "user", "content": [block, {"type": "text", "text": AI_PROMPT}]}]}
    req = urllib.request.Request("https://api.anthropic.com/v1/messages", data=json.dumps(body).encode(), method="POST",
                                 headers={"x-api-key": key, "anthropic-version": "2023-06-01",
                                          "content-type": "application/json"})
    with urllib.request.urlopen(req, timeout=120) as resp:
        data = json.loads(resp.read().decode())
    text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise RuntimeError("AI could not read this bill. Try a clearer photo or the CSV/PDF from your distributor.")
    parsed = json.loads(m.group())
    rows = []
    for it in parsed.get("items") or []:
        rows.append({"name": (it.get("name") or "").strip(), "batch_no": (it.get("batch_no") or "").strip().upper(),
                     "expiry": parse_expiry(it.get("expiry")), "qty": int(_num(it.get("qty")) or 0),
                     "free": int(_num(it.get("free")) or 0), "mrp": _num(it.get("mrp")), "ptr": _num(it.get("ptr")),
                     "gst": _num(it.get("gst")), "disc": _num(it.get("disc")) or 0, "hsn": it.get("hsn"),
                     "barcode": None, "pack": it.get("pack"), "manufacturer": it.get("manufacturer"),
                     "amount": _num(it.get("amount"))})
    return {"rows": [r for r in rows if r["name"]],
            "header": {"invoice_no": parsed.get("invoice_no"), "invoice_date": parsed.get("invoice_date"),
                       "supplier_name": parsed.get("supplier_name"),
                       "gstins": [parsed["supplier_gstin"]] if parsed.get("supplier_gstin") else []}}


def ocr_text(raw: bytes) -> str:
    try:
        import pytesseract
        from PIL import Image
        return pytesseract.image_to_string(Image.open(io.BytesIO(raw)))
    except Exception:
        return ""


def read_any(filename: str, mime: str, raw: bytes) -> dict:
    """Returns {"rows": [...], "header": {...}, "source": str, "warnings": [...]}"""
    name = (filename or "").lower()
    warnings = []
    if name.endswith((".csv", ".tsv", ".txt")) or mime in ("text/csv", "text/plain"):
        return {"rows": read_csv_bytes(raw), "header": {}, "source": "csv", "warnings": warnings}
    if name.endswith((".xlsx", ".xlsm")) or "spreadsheet" in (mime or ""):
        return {"rows": read_xlsx_bytes(raw), "header": {}, "source": "excel", "warnings": warnings}
    if name.endswith(".xls"):
        raise ValueError("Old .xls format: please save it as .xlsx or CSV and upload again")
    if name.endswith(".pdf") or mime == "application/pdf":
        if ai_available():
            try:
                res = ai_read(raw, "application/pdf")
                if res["rows"]:
                    return {**res, "source": "pdf-ai", "warnings": warnings}
            except Exception as e:
                warnings.append(f"AI reading failed ({e}); used text reading instead")
        text = pdf_text(raw)
        rows = read_pdf_tables(raw) or rows_from_text(text)
        if not rows:
            warnings.append("Could not find item lines in this PDF. It may be a scanned image – "
                            "set up AI reading or ask your distributor for the CSV/Excel file.")
        return {"rows": rows, "header": header_info(text), "source": "pdf", "warnings": warnings}
    if (mime or "").startswith("image/") or name.endswith((".jpg", ".jpeg", ".png", ".webp")):
        if ai_available():
            res = ai_read(raw, mime if mime in ("image/jpeg", "image/png", "image/webp") else "image/jpeg")
            return {**res, "source": "photo-ai", "warnings": warnings}
        text = ocr_text(raw)
        if text:
            rows = rows_from_text(text)
            warnings.append("Read with OCR – please check every line carefully.")
            return {"rows": rows, "header": header_info(text), "source": "photo-ocr", "warnings": warnings}
        raise ValueError("Reading bill photos needs AI. Ask your administrator to add ANTHROPIC_API_KEY, "
                         "or upload the PDF/CSV/Excel bill instead.")
    raise ValueError("Unsupported file. Upload CSV, Excel (.xlsx), PDF or a photo (JPG/PNG).")


def best_match(name: str, barcode, candidates):
    """candidates: list of (id, name, barcode). Returns (id, name, score) or None."""
    if barcode:
        for cid, cname, cbar in candidates:
            if cbar and cbar == barcode:
                return cid, cname, 1.0
    key = re.sub(r"[^a-z0-9]", "", (name or "").lower())
    if not key:
        return None
    index = {re.sub(r"[^a-z0-9]", "", (c[1] or "").lower()): c for c in candidates}
    if key in index:
        c = index[key]
        return c[0], c[1], 1.0
    close = difflib.get_close_matches(key, list(index.keys()), n=1, cutoff=0.72)
    if close:
        c = index[close[0]]
        return c[0], c[1], round(difflib.SequenceMatcher(None, key, close[0]).ratio(), 2)
    return None
