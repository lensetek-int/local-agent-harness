"""
Zero-dependency Multi-Sheet Excel (.xlsx) & CSV Export/Import for Lensetek Accounting Ledger.
"""

from __future__ import annotations

import csv
import io
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List, Tuple
from xml.sax.saxutils import escape

import ledger_db


def _col_letter(idx: int) -> str:
    res = ""
    n = idx + 1
    while n > 0:
        n, rem = divmod(n - 1, 26)
        res = chr(65 + rem) + res
    return res


def _sanitize_sheet_name(name: str) -> str:
    cleaned = "".join(ch for ch in str(name) if ch not in r'[]:*?/\\')
    return (cleaned or "Sheet")[:31]


def build_multisheet_xlsx(sheets: List[Tuple[str, List[List[Any]]]]) -> bytes:
    """Build a valid multi-sheet .xlsx workbook using pure Python zipfile + XML."""
    buf = io.BytesIO()
    safe_sheets = [(_sanitize_sheet_name(name), rows) for name, rows in sheets]

    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        ct_overrides = "\n".join(
            f'  <Override PartName="/xl/worksheets/sheet{i}.xml" '
            f'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            for i in range(1, len(safe_sheets) + 1)
        )
        zf.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">\n'
            '  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>\n'
            '  <Default Extension="xml" ContentType="application/xml"/>\n'
            '  <Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>\n'
            '  <Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>\n'
            f"{ct_overrides}\n</Types>",
        )

        zf.writestr(
            "_rels/.rels",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
            '  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>\n'
            '</Relationships>',
        )

        zf.writestr(
            "xl/styles.xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">\n'
            '  <fonts count="2"><font><sz val="11"/><name val="Calibri"/></font><font><b/><sz val="11"/><name val="Calibri"/></font></fonts>\n'
            '  <fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills>\n'
            '  <borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>\n'
            '  <cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>\n'
            '  <cellXfs count="2"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/><xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1"/></cellXfs>\n'
            '</styleSheet>',
        )

        wb_sheets = "\n".join(
            f'    <sheet name="{escape(name)}" sheetId="{i}" r:id="rId{i}"/>'
            for i, (name, _) in enumerate(safe_sheets, start=1)
        )
        zf.writestr(
            "xl/workbook.xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">\n'
            f'  <sheets>\n{wb_sheets}\n  </sheets>\n</workbook>',
        )

        wb_rels = "\n".join(
            f'  <Relationship Id="rId{i}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{i}.xml"/>'
            for i in range(1, len(safe_sheets) + 1)
        )
        zf.writestr(
            "xl/_rels/workbook.xml.rels",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
            f"{wb_rels}\n"
            f'  <Relationship Id="rId{len(safe_sheets) + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>\n'
            '</Relationships>',
        )

        for i, (_, rows) in enumerate(safe_sheets, start=1):
            row_xml_parts = []
            for r_idx, row in enumerate(rows, start=1):
                cells_xml = []
                style_attr = ' s="1"' if r_idx == 1 else ""
                for c_idx, val in enumerate(row):
                    ref = f"{_col_letter(c_idx)}{r_idx}"
                    if isinstance(val, (int, float)) and not isinstance(val, bool):
                        cells_xml.append(f'<c r="{ref}"{style_attr}><v>{val}</v></c>')
                    else:
                        txt = escape("" if val is None else str(val))
                        cells_xml.append(f'<c r="{ref}" t="inlineStr"{style_attr}><is><t>{txt}</t></is></c>')
                row_xml_parts.append(f'    <row r="{r_idx}">{"".join(cells_xml)}</row>')
            sheet_xml = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">\n'
                f'  <sheetData>\n{chr(10).join(row_xml_parts)}\n  </sheetData>\n</worksheet>'
            )
            zf.writestr(f"xl/worksheets/sheet{i}.xml", sheet_xml)

    return buf.getvalue()


def export_accounting_workbook(workspace_root: Path) -> bytes:
    """Export all journal types, financial reports, and CoA into one multi-sheet .xlsx."""
    journals = ledger_db.list_journals(workspace_root)
    accounts = ledger_db.list_accounts(workspace_root)
    reports = ledger_db.get_financial_statements(workspace_root)

    j_headers = ["entry_id", "entry_date", "journal_type", "ref_no", "description", "account_code", "account_name", "debit", "credit", "memo"]
    journal_buckets = {
        "general": "General_Journal",
        "sales": "Sales_Journal",
        "purchase": "Purchase_Journal",
        "cash_in": "Cash_In_Journal",
        "cash_out": "Cash_Out_Journal",
        "adjusting": "Adjusting_Journal",
    }
    sheets: List[Tuple[str, List[List[Any]]]] = []

    for j_type, tab_name in journal_buckets.items():
        rows: List[List[Any]] = [j_headers]
        for j in journals:
            if (j.get("journal_type") or "general").lower() != j_type:
                continue
            for ln in j.get("lines", []):
                rows.append([
                    j.get("id"),
                    j.get("entry_date"),
                    j.get("journal_type"),
                    j.get("ref_no") or "",
                    j.get("description") or "",
                    ln.get("account_code") or "",
                    ln.get("account_name") or "",
                    float(ln.get("debit") or 0),
                    float(ln.get("credit") or 0),
                    ln.get("memo") or "",
                ])
        sheets.append((tab_name, rows))

    tb_rows: List[List[Any]] = [["Code", "Account Name", "Type", "Debit", "Credit"]]
    for r in reports["trial_balance"]["rows"]:
        tb_rows.append([r["code"], r["name"], r["type"], r["debit"], r["credit"]])
    tb_rows.append(["", "TOTAL", "", reports["trial_balance"]["total_debit"], reports["trial_balance"]["total_credit"]])
    sheets.append(("Trial_Balance", tb_rows))

    is_data = reports["income_statement"]
    is_rows: List[List[Any]] = [["Section", "Code", "Account", "Amount"]]
    for r in is_data.get("revenues", []):
        is_rows.append(["Revenue", r["code"], r["name"], r["amount"]])
    is_rows.append(["Total Revenue", "", "", is_data["total_revenue"]])
    for e in is_data.get("expenses", []):
        is_rows.append(["Expense", e["code"], e["name"], e["amount"]])
    is_rows.append(["Total Expense", "", "", is_data["total_expense"]])
    is_rows.append(["NET INCOME", "", "", is_data["net_income"]])
    sheets.append(("Income_Statement", is_rows))

    bs_data = reports["balance_sheet"]
    bs_rows: List[List[Any]] = [["Section", "Code", "Account", "Amount"]]
    for a in bs_data.get("assets", []):
        bs_rows.append(["Asset", a["code"], a["name"], a["amount"]])
    bs_rows.append(["Total Assets", "", "", bs_data["total_assets"]])
    for l in bs_data.get("liabilities", []):
        bs_rows.append(["Liability", l["code"], l["name"], l["amount"]])
    bs_rows.append(["Total Liabilities", "", "", bs_data["total_liabilities"]])
    for q in bs_data.get("equity", []):
        bs_rows.append(["Equity", q["code"], q["name"], q["amount"]])
    bs_rows.append(["Current Net Income", "", "", bs_data["current_net_income"]])
    bs_rows.append(["Total Liab & Equity", "", "", bs_data["total_liab_and_equity"]])
    sheets.append(("Balance_Sheet", bs_rows))

    coa_rows: List[List[Any]] = [["Code", "Name", "Type", "Normal Balance"]]
    for a in accounts:
        coa_rows.append([a["code"], a["name"], a["type"], a["normal_balance"]])
    sheets.append(("Chart_of_Accounts", coa_rows))

    return build_multisheet_xlsx(sheets)


def build_import_template_xlsx(workspace_root: Path) -> bytes:
    """Build a ready-to-fill .xlsx journal import template with sample balanced entries and CoA reference."""
    accounts = ledger_db.list_accounts(workspace_root)
    tpl_rows: List[List[Any]] = [
        ["entry_date", "journal_type", "ref_no", "description", "account_code", "debit", "credit", "memo"],
        ["2026-11-28", "sales", "INV-001", "Penjualan tunai produk", "1-101", 1500000, 0, "Kas masuk"],
        ["2026-11-28", "sales", "INV-001", "Penjualan tunai produk", "4-101", 0, 1500000, "Pendapatan penjualan"],
        ["2026-11-28", "cash_out", "EXP-001", "Bayar beban listrik", "5-103", 350000, 0, "Beban utilitas"],
        ["2026-11-28", "cash_out", "EXP-001", "Bayar beban listrik", "1-101", 0, 350000, "Kas keluar"],
    ]
    coa_rows: List[List[Any]] = [["account_code", "account_name", "type", "normal_balance"]]
    for a in accounts:
        coa_rows.append([a["code"], a["name"], a["type"], a["normal_balance"]])
    return build_multisheet_xlsx([("Journal_Import", tpl_rows), ("Account_Codes", coa_rows)])


def _read_xlsx_first_sheet(raw_bytes: bytes) -> List[List[str]]:
    with zipfile.ZipFile(io.BytesIO(raw_bytes), "r") as zf:
        shared: List[str] = []
        if "xl/sharedStrings.xml" in zf.namelist():
            sroot = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
            for si in sroot.iter(f"{ns}si"):
                shared.append("".join(t.text or "" for t in si.iter(f"{ns}t")))

        sheet_name = next((n for n in sorted(zf.namelist()) if n.startswith("xl/worksheets/sheet") and n.endswith(".xml")), None)
        if not sheet_name:
            return []
        root = ET.fromstring(zf.read(sheet_name))
        ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
        rows: List[List[str]] = []
        for row_el in root.iter(f"{ns}row"):
            row_vals: List[str] = []
            for c in row_el.iter(f"{ns}c"):
                ctype = c.attrib.get("t", "")
                val = ""
                if ctype == "inlineStr":
                    val = "".join(t.text or "" for t in c.iter(f"{ns}t"))
                else:
                    v_el = c.find(f"{ns}v")
                    if v_el is not None and v_el.text is not None:
                        if ctype == "s":
                            idx = int(v_el.text)
                            val = shared[idx] if 0 <= idx < len(shared) else ""
                        else:
                            val = v_el.text
                row_vals.append(val)
            if any(str(x).strip() for x in row_vals):
                rows.append(row_vals)
        return rows


def import_journals_from_bytes(workspace_root: Path, filename: str, raw_bytes: bytes) -> Dict[str, Any]:
    """Import balanced journal entries from uploaded .xlsx or .csv matching the template."""
    ext = Path(filename).suffix.lower()
    records: List[Dict[str, str]] = []

    if ext == ".csv":
        text = raw_bytes.decode("utf-8-sig", errors="replace")
        reader = csv.DictReader(io.StringIO(text))
        for r in reader:
            records.append({str(k).strip().lower(): str(v or "").strip() for k, v in r.items() if k})
    elif ext == ".xlsx":
        matrix = _read_xlsx_first_sheet(raw_bytes)
        if len(matrix) < 2:
            raise ValueError("Excel sheet is empty.")
        headers = [str(h).strip().lower() for h in matrix[0]]
        for row in matrix[1:]:
            rec = {}
            for idx, h in enumerate(headers):
                rec[h] = str(row[idx]).strip() if idx < len(row) else ""
            records.append(rec)
    else:
        raise ValueError("Unsupported file format. Please upload .xlsx or .csv.")

    grouped: Dict[Tuple[str, str, str, str], List[Dict[str, Any]]] = {}
    for rec in records:
        acc_code = rec.get("account_code", "").strip()
        if not acc_code:
            continue
        key = (
            rec.get("entry_date", "").strip(),
            rec.get("journal_type", "general").strip() or "general",
            rec.get("ref_no", "").strip(),
            rec.get("description", "").strip() or "Imported Entry",
        )
        grouped.setdefault(key, []).append({
            "account_code": acc_code,
            "debit": float(rec.get("debit") or 0),
            "credit": float(rec.get("credit") or 0),
            "memo": rec.get("memo", "").strip(),
        })

    imported = 0
    errors: List[str] = []
    for (entry_date, j_type, ref_no, desc), lines in grouped.items():
        try:
            ledger_db.create_journal_entry(
                workspace_root,
                entry_date=entry_date,
                description=desc,
                lines=lines,
                journal_type=j_type,
                ref_no=ref_no,
            )
            imported += 1
        except Exception as exc:
            errors.append(f"{ref_no or desc}: {exc}")

    return {"imported_count": imported, "errors": errors}
