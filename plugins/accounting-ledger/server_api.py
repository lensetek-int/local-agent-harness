"""
WebUI HTTP API Router for Lensetek Accounting & Ledger Plugin (/api/plugin/accounting-ledger/*).
"""

from __future__ import annotations

import base64
import json
import re
import urllib.request
from pathlib import Path
from typing import Any, Dict, Tuple

import excel_io
import ledger_db

_QUESTION_RE = re.compile(
    r"(\?|\b(?:kenapa|mengapa|apa|bagaimana|gimana|jelaskan|penjelasan|explain|why|how|which\s+account|pos\s+apa|masuk\s+(?:pos|akun|debit|kredit|credit|mana)|apakah)\b)",
    re.IGNORECASE,
)
_CORRECTION_OR_QUOTE_RE = re.compile(
    r"(\b[1-5]-\d{3}\b|#\d+|\bjurnal\s*#?\d+\b|\b(?:masih\s+masuk|kok|salah|keliru|padahal|bukan|seharusnya|harusnya|maksudnya|kebalik|terbalik)\b)",
    re.IGNORECASE,
)
_MUTATION_CMD_RE = re.compile(
    r"\b(?:catat|posting|post|buatkan\s+jurnal|tambah\s+jurnal|hapus\s+jurnal|delete\s+journal|delete\s+jurnal|edit\s+jurnal|edit\s+journal|ubah\s+jurnal|export\s+excel)\b",
    re.IGNORECASE,
)
_ID_HINT_RE = re.compile(
    r"\b(?:beli|pembelian|jual|penjualan|kenapa|mengapa|jelaskan|pos|uang|masuk|keluar|catat|beban|kas|rupiah|jurnal|akun)\b",
    re.IGNORECASE,
)


def _is_question_intent(prompt: str) -> bool:
    return bool(_QUESTION_RE.search(prompt) or _CORRECTION_OR_QUOTE_RE.search(prompt)) and not bool(_MUTATION_CMD_RE.search(prompt))


def _detect_response_language(prompt: str, state_lang: str) -> str:
    if (not state_lang or state_lang == "en") and _ID_HINT_RE.search(prompt):
        return "id"
    return state_lang or "en"


def _parse_amount(num_str: str, suffix: str = "") -> float:
    s = num_str.strip().replace(" ", "")
    if re.match(r"^\d{1,3}(?:\.\d{3})+$", s):
        s = s.replace(".", "")
    elif re.match(r"^\d{1,3}(?:,\d{3})+$", s):
        s = s.replace(",", "")
    else:
        s = s.replace(",", ".")
    val = float(s)
    suf = (suffix or "").lower()
    if suf in ("rb", "ribu", "k"):
        val *= 1000
    elif suf in ("jt", "juta", "m"):
        val *= 1_000_000
    return round(val, 2)


def _parse_transactions_deterministic(prompt: str, today_str: str) -> list[Dict[str, Any]]:
    """Deterministically split & classify cash-in/sales vs cash-out/purchase clauses."""
    low = prompt.lower()
    if _CORRECTION_OR_QUOTE_RE.search(prompt):
        return []
    if any(k in low for k in ("hapus jurnal", "delete journal", "edit jurnal", "edit journal", "ubah jurnal", "export", "ekspor", "baca file", "read file", "analisa", "analisis", "analyze")):
        return []

    raw_chunks = re.split(r"[,;\n]+|\b(?:dan|lalu|kemudian|serta|and|then)\b", prompt, flags=re.IGNORECASE)
    clauses: list[str] = []
    for ch in raw_chunks:
        parts = re.split(
            r"(?<=\d)\s+(?=(?:beli|pembelian|kulakan|jual|penjualan|bayar|terima|masuk|keluar|pengeluaran|pendapatan|gaji|sewa|buy|bought|sell|sold|paid|received)\b)",
            ch.strip(),
            flags=re.IGNORECASE,
        )
        clauses.extend(p.strip() for p in parts if p.strip())

    actions: list[Dict[str, Any]] = []
    qty_price_re = re.compile(
        r"(\d[\d.,]*)\s*(?:(pcs|buah|unit|kodi|lusin|box|dus|kg|gr|gram|liter|botol|pack|bungkus|item|ekor|biji|pasang|set|roll|meter|lembar|rim)\b\s*)?(?:@|x|×|\*|per|seharga|harga(?:\s+satuan)?)\s*(?:rp\.?\s*)?(\d[\d.,]*)\s*(rb|ribu|jt|juta|k|m)?\b",
        re.IGNORECASE,
    )
    amt_re = re.compile(r"(?:rp\.?\s*)?(\d[\d.,]*)\s*(rb|ribu|jt|juta|k|m)?\b", re.IGNORECASE)
    for cl in clauses:
        qm = qty_price_re.search(cl)
        amt = 0.0
        qty_note = ""
        if qm:
            try:
                qty = _parse_amount(qm.group(1))
                unit_p = _parse_amount(qm.group(3), qm.group(4) or "")
                amt = round(qty * unit_p, 2)
                unit_lbl = f" {qm.group(2)}" if qm.group(2) else ""
                qty_note = f" ({qm.group(1)}{unit_lbl} @ {unit_p:,.0f})"
            except Exception:
                amt = 0.0
        if amt <= 0:
            matches = list(amt_re.finditer(cl))
            if not matches:
                continue
            m = matches[-1]
            try:
                amt = _parse_amount(m.group(1), m.group(2) or "")
            except Exception:
                continue
        if amt <= 0:
            continue

        cl_low = cl.lower()
        cash_acc = "1-102" if any(k in cl_low for k in ("bank", "transfer", "qris", "bca", "bri", "mandiri", "bni")) else "1-101"
        desc = re.sub(r"^\s*(?:ada|catat|tolong|mohon|input|buat)\s+", "", cl, flags=re.IGNORECASE).strip()
        if qm:
            qm_desc = qty_price_re.search(desc)
            if qm_desc:
                desc = (desc[:qm_desc.start()] + desc[qm_desc.end():]).strip()
            desc = re.sub(r"\b(?:sebanyak|sejumlah|senilai|seharga)\s*$", "", desc, flags=re.IGNORECASE).strip(" :-@x×*")
            desc = (desc + qty_note).strip()
        else:
            desc = re.sub(r"(?:rp\.?\s*)?\d[\d.,]*\s*(?:rb|ribu|jt|juta|k|m)?\s*$", "", desc, flags=re.IGNORECASE).strip(" :-")
        if not desc:
            desc = cl[:60]
        desc = desc[0].upper() + desc[1:]

        is_sale = any(k in cl_low for k in ("jual", "penjualan", "omzet", "sale", "sold", "revenue"))
        is_cash_in = is_sale or any(k in cl_low for k in ("uang masuk", "masuk uang", "pendapatan", "terima", "modal", "investasi", "income", "cash in", "received"))
        is_purchase = any(k in cl_low for k in ("beli", "pembelian", "kulakan", "purchase", "buy", "bought"))
        is_cash_out = is_purchase or any(k in cl_low for k in ("pengeluaran", "keluar", "bayar", "biaya", "beban", "gaji", "sewa", "listrik", "air", "internet", "expense", "paid", "cash out"))

        if is_sale or (is_cash_in and not is_cash_out):
            j_type = "sales" if is_sale else "cash_in"
            credit_acc = "3-101" if any(k in cl_low for k in ("modal", "investasi", "equity")) else "4-101"
            actions.append({
                "action": "add_journal",
                "entry_date": today_str,
                "journal_type": j_type,
                "ref_no": "",
                "description": desc,
                "lines": [
                    {"account_code": cash_acc, "debit": amt, "credit": 0, "memo": desc},
                    {"account_code": credit_acc, "debit": 0, "credit": amt, "memo": desc},
                ],
            })
        elif is_cash_out:
            j_type = "purchase" if is_purchase else "cash_out"
            if any(k in cl_low for k in ("gaji", "salary", "upah")):
                debit_acc = "5-102"
            elif any(k in cl_low for k in ("sewa", "listrik", "air", "internet", "rent", "utilit")):
                debit_acc = "5-103"
            elif any(k in cl_low for k in ("peralatan", "aset", "mesin", "laptop", "komputer", "equipment")):
                debit_acc = "1-201"
            else:
                debit_acc = "5-101"
            actions.append({
                "action": "add_journal",
                "entry_date": today_str,
                "journal_type": j_type,
                "ref_no": "",
                "description": desc,
                "lines": [
                    {"account_code": debit_acc, "debit": amt, "credit": 0, "memo": desc},
                    {"account_code": cash_acc, "debit": 0, "credit": amt, "memo": desc},
                ],
            })
    return actions


def _enforce_accounting_rules(act: Dict[str, Any], today_str: str) -> Dict[str, Any]:
    """Enforce date, journal_type (sales/purchase), Debit/Credit direction, and balance."""
    out = dict(act)
    e_date = str(out.get("entry_date", "")).strip()
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", e_date):
        e_date = today_str
    out["entry_date"] = e_date

    desc = str(out.get("description") or "").strip() or "AI Journal"
    out["description"] = desc
    desc_low = desc.lower()
    j_type = str(out.get("journal_type", "general") or "general").strip().lower()
    raw_lines = [dict(l) for l in (out.get("lines") or []) if isinstance(l, dict)]

    codes = {str(l.get("account_code", "")) for l in raw_lines}
    if j_type in ("general", ""):
        if any(k in desc_low for k in ("jual", "penjualan", "omzet", "sale")) or any(c.startswith("4-") for c in codes):
            j_type = "sales"
        elif any(k in desc_low for k in ("beli", "pembelian", "kulakan", "purchase")):
            j_type = "purchase"
        elif any(c.startswith("5-") for c in codes):
            j_type = "cash_out"
    elif j_type == "cash_in" and any(k in desc_low for k in ("jual", "penjualan", "omzet", "sale")):
        j_type = "sales"
    elif j_type == "cash_out" and any(k in desc_low for k in ("beli", "pembelian", "kulakan", "purchase")):
        j_type = "purchase"
    out["journal_type"] = j_type

    # Direction guardrail: prevent Cash Debit on purchase/cash_out or Cash Credit on sales/cash_in
    if j_type in ("purchase", "cash_out"):
        cash_debited = any(str(l.get("account_code", "")) in ("1-101", "1-102") and float(l.get("debit") or 0) > 0 for l in raw_lines)
        exp_credited = any(str(l.get("account_code", "")).startswith(("5-", "1-201")) and float(l.get("credit") or 0) > 0 for l in raw_lines)
        if cash_debited and exp_credited:
            for l in raw_lines:
                l["debit"], l["credit"] = float(l.get("credit") or 0), float(l.get("debit") or 0)
    elif j_type in ("sales", "cash_in"):
        cash_credited = any(str(l.get("account_code", "")) in ("1-101", "1-102") and float(l.get("credit") or 0) > 0 for l in raw_lines)
        rev_debited = any(str(l.get("account_code", "")).startswith(("4-", "3-")) and float(l.get("debit") or 0) > 0 for l in raw_lines)
        if cash_credited and rev_debited:
            for l in raw_lines:
                l["debit"], l["credit"] = float(l.get("credit") or 0), float(l.get("debit") or 0)

    tot_d = sum(float(l.get("debit") or 0) for l in raw_lines)
    tot_c = sum(float(l.get("credit") or 0) for l in raw_lines)
    diff = round(tot_d - tot_c, 2)
    if abs(diff) > 0.01:
        has_cash_debit = any(str(l.get("account_code", "")) in ("1-101", "1-102") and float(l.get("debit") or 0) > 0 for l in raw_lines)
        if diff > 0 and has_cash_debit:
            bal_acc, bal_memo = "4-101", "Auto-balanced Revenue"
        else:
            bal_acc, bal_memo = "1-101", f"Kas ({desc})"
        raw_lines.append({
            "account_code": bal_acc,
            "debit": abs(diff) if diff < 0 else 0,
            "credit": diff if diff > 0 else 0,
            "memo": bal_memo,
        })
    out["lines"] = raw_lines
    return out


def _build_compact_financial_context(
    all_journals: list[Dict[str, Any]],
    reports: Dict[str, Any],
    ws_files: list[str],
) -> str:
    """Build a token-efficient context with 100% SQLite-aggregated totals + 5 recent journals."""
    inc = reports.get("income_statement") or {}
    bs = reports.get("balance_sheet") or {}
    tb_rows = (reports.get("trial_balance") or {}).get("rows") or []

    non_zero_tb = [
        f"{r.get('code')} {r.get('name')}: D={r.get('debit', 0):,.0f} C={r.get('credit', 0):,.0f}"
        for r in tb_rows
        if (r.get("debit") or 0) > 0 or (r.get("credit") or 0) > 0
    ]
    type_counts: Dict[str, int] = {}
    for j in all_journals:
        jt = str(j.get("journal_type", "general"))
        type_counts[jt] = type_counts.get(jt, 0) + 1
    counts_str = ", ".join(f"{k}:{v}" for k, v in sorted(type_counts.items())) or "none"

    recent_lines = []
    for j in all_journals[:5]:
        lns = ", ".join(
            f"{l.get('account_code')} {'D' if (l.get('debit') or 0) > 0 else 'C'}:{(l.get('debit') or l.get('credit') or 0):,.0f}"
            for l in (j.get("lines") or [])
        )
        recent_lines.append(f"#{j.get('id')} [{j.get('journal_type')}] {j.get('entry_date')} {j.get('description')} | {lns}")

    return (
        f"Full Ledger Summary ({len(all_journals)} journals; types: {counts_str}):\n"
        f"- Income Statement: Revenue={inc.get('total_revenue', 0):,.0f}, Expense={inc.get('total_expense', 0):,.0f}, NetIncome={inc.get('net_income', 0):,.0f}\n"
        f"- Balance Sheet: Assets={bs.get('total_assets', 0):,.0f}, Liabilities={bs.get('total_liabilities', 0):,.0f}, Equity={bs.get('total_equity', 0):,.0f}\n"
        f"- Trial Balance (non-zero): {' | '.join(non_zero_tb) if non_zero_tb else 'empty'}\n"
        f"Last 5 Journals:\n" + ("\n".join(recent_lines) if recent_lines else "none") + "\n"
        f"Workspace files: {', '.join(ws_files[:15])}"
    )


def _audit_journals(ws: Path, today_str: str) -> Dict[str, Any]:
    """Scan all posted journals against deterministic accounting rules without mutating."""
    journals = ledger_db.list_journals(ws)
    issues: list[Dict[str, Any]] = []
    for j in journals:
        raw_lines = [
            {
                "account_code": str(l.get("account_code", "")),
                "debit": round(float(l.get("debit") or 0), 2),
                "credit": round(float(l.get("credit") or 0), 2),
                "memo": str(l.get("memo") or ""),
            }
            for l in (j.get("lines") or [])
        ]
        before = {
            "entry_date": str(j.get("entry_date") or ""),
            "journal_type": str(j.get("journal_type") or "general"),
            "ref_no": str(j.get("ref_no") or ""),
            "description": str(j.get("description") or ""),
            "lines": raw_lines,
        }
        after = _enforce_accounting_rules(before, today_str)
        reasons: list[str] = []
        if before["entry_date"] != after["entry_date"]:
            reasons.append(f"Invalid date '{before['entry_date']}' → '{after['entry_date']}'")
        if before["journal_type"] != after["journal_type"]:
            reasons.append(f"Journal type '{before['journal_type']}' → '{after['journal_type']}'")

        b_pairs = [(l["account_code"], l["debit"], l["credit"]) for l in before["lines"]]
        a_pairs = [(l["account_code"], round(float(l.get("debit") or 0), 2), round(float(l.get("credit") or 0), 2)) for l in after["lines"]]
        if b_pairs != a_pairs:
            if len(b_pairs) == len(a_pairs):
                reasons.append("Reversed Debit/Credit direction (Cash vs Expense/Revenue)")
            else:
                reasons.append("Unbalanced Debit/Credit lines (auto-balanced)")

        suggest_delete = bool(_CORRECTION_OR_QUOTE_RE.search(before["description"]))
        if suggest_delete:
            reasons.append("Suspicious accidental post (contains account code / correction phrase)")

        if reasons:
            can_autofix = (before["entry_date"] != after["entry_date"]) or (before["journal_type"] != after["journal_type"]) or (b_pairs != a_pairs)
            issues.append({
                "id": j["id"],
                "description": before["description"],
                "reasons": reasons,
                "can_autofix": can_autofix,
                "suggest_delete": suggest_delete,
                "before": before,
                "after": after,
            })
    return {
        "total_scanned": len(journals),
        "issues": issues,
        "fixable_count": sum(1 for x in issues if x["can_autofix"]),
    }


def handle_request(
    method: str,
    sub_path: str,
    query: Dict[str, Any],
    body: Dict[str, Any],
    state: Any,
) -> Tuple[int, Dict[str, Any]]:
    ws = Path(state.workspace_root).resolve()
    sub = sub_path.strip("/").lower()

    if method == "GET":
        if sub in ("", "summary"):
            return 200, {
                "language": str(getattr(state, "language", "en") or "en"),
                "company": ledger_db.get_active_company(ws),
                "companies": ledger_db.list_companies(ws),
                "accounts": ledger_db.list_accounts(ws),
                "journals": ledger_db.list_journals(ws),
                "reports": ledger_db.get_financial_statements(ws),
            }

        if sub == "accounts":
            return 200, {"accounts": ledger_db.list_accounts(ws)}

        if sub == "journals":
            j_type = (query.get("type") or [""])[0].strip()
            return 200, {"journals": ledger_db.list_journals(ws, journal_type=j_type)}

        if sub == "journals/audit":
            import time as _time
            return 200, {"ok": True, **_audit_journals(ws, _time.strftime("%Y-%m-%d"))}

        if sub == "ledger":
            code = (query.get("code") or [""])[0].strip()
            if not code:
                return 400, {"error": "Missing account code"}
            try:
                return 200, ledger_db.get_general_ledger(ws, code)
            except Exception as exc:
                return 404, {"error": str(exc)}

        if sub == "reports":
            return 200, {"reports": ledger_db.get_financial_statements(ws)}

        if sub == "export/xlsx":
            raw = excel_io.export_accounting_workbook(ws)
            return 200, {
                "ok": True,
                "filename": "accounting_export.xlsx",
                "content_base64": base64.b64encode(raw).decode("ascii"),
            }

        if sub == "template/xlsx":
            raw = excel_io.build_import_template_xlsx(ws)
            return 200, {
                "ok": True,
                "filename": "journal_import_template.xlsx",
                "content_base64": base64.b64encode(raw).decode("ascii"),
            }

        return 404, {"error": f"Unknown GET endpoint: {sub}"}

    if method == "POST":
        if sub == "accounts/add":
            try:
                acc = ledger_db.add_account(
                    ws,
                    code=str(body.get("code", "")),
                    name=str(body.get("name", "")),
                    acc_type=str(body.get("type", "")),
                )
                return 200, {"ok": True, "account": acc}
            except Exception as exc:
                return 400, {"error": str(exc)}

        if sub == "journals/add":
            try:
                entry = ledger_db.create_journal_entry(
                    ws,
                    entry_date=str(body.get("entry_date", "")),
                    description=str(body.get("description", "")),
                    lines=body.get("lines", []),
                    journal_type=str(body.get("journal_type", "general")),
                    ref_no=str(body.get("ref_no", "")),
                )
                return 200, {"ok": True, "entry": entry}
            except Exception as exc:
                return 400, {"error": str(exc)}

        if sub == "journals/delete":
            eid = int(body.get("entry_id", 0) or 0)
            ok = ledger_db.delete_journal_entry(ws, eid)
            return 200, {"ok": ok}

        if sub == "journals/update":
            try:
                eid = int(body.get("entry_id", 0) or 0)
                entry = ledger_db.update_journal_entry(
                    ws,
                    entry_id=eid,
                    entry_date=str(body.get("entry_date", "")),
                    description=str(body.get("description", "")),
                    lines=body.get("lines", []),
                    journal_type=str(body.get("journal_type", "general")),
                    ref_no=str(body.get("ref_no", "")),
                )
                return 200, {"ok": True, "entry": entry}
            except Exception as exc:
                return 400, {"error": str(exc)}

        if sub == "journals/autofix":
            try:
                import time as _time
                today_str = _time.strftime("%Y-%m-%d")
                audit = _audit_journals(ws, today_str)
                req_ids = body.get("ids")
                allow_ids = {int(x) for x in req_ids} if isinstance(req_ids, list) and req_ids else None
                fixed_ids: list[int] = []
                for iss in audit["issues"]:
                    if not iss["can_autofix"]:
                        continue
                    if allow_ids is not None and iss["id"] not in allow_ids:
                        continue
                    aft = iss["after"]
                    ledger_db.update_journal_entry(
                        ws,
                        entry_id=int(iss["id"]),
                        entry_date=aft["entry_date"],
                        description=aft["description"],
                        lines=aft["lines"],
                        journal_type=aft["journal_type"],
                        ref_no=aft.get("ref_no", ""),
                    )
                    fixed_ids.append(int(iss["id"]))
                return 200, {"ok": True, "fixed_count": len(fixed_ids), "fixed_ids": fixed_ids}
            except Exception as exc:
                return 400, {"error": str(exc)}

        if sub == "accounts/update":
            try:
                acc = ledger_db.update_account(
                    ws,
                    code=str(body.get("code", "")),
                    name=str(body.get("name", "")),
                    acc_type=str(body.get("type", "")),
                )
                return 200, {"ok": True, "account": acc}
            except Exception as exc:
                return 400, {"error": str(exc)}

        if sub == "accounts/delete":
            try:
                ok = ledger_db.delete_account(ws, str(body.get("code", "")))
                return 200, {"ok": ok}
            except Exception as exc:
                return 400, {"error": str(exc)}

        if sub == "company/create":
            try:
                c = ledger_db.create_company(
                    ws,
                    name=str(body.get("name", "")),
                    currency=str(body.get("currency", "IDR")),
                    tax_rate=float(body.get("tax_rate", 11.0) or 0),
                    tax_name=str(body.get("tax_name", "PPN")),
                )
                return 200, {"ok": True, "company": c}
            except Exception as exc:
                return 400, {"error": str(exc)}

        if sub == "company/update":
            try:
                c = ledger_db.update_company(
                    ws,
                    company_id=str(body.get("id", "")),
                    name=str(body.get("name", "")),
                    currency=str(body.get("currency", "IDR")),
                    tax_rate=float(body.get("tax_rate", 0) if body.get("tax_rate") is not None else 0),
                    tax_name=str(body.get("tax_name", "PPN")),
                )
                return 200, {"ok": True, "company": c}
            except Exception as exc:
                return 400, {"error": str(exc)}

        if sub == "company/switch":
            try:
                c = ledger_db.switch_company(ws, str(body.get("id", "")))
                return 200, {"ok": True, "company": c}
            except Exception as exc:
                return 400, {"error": str(exc)}

        if sub == "import":
            fname = str(body.get("filename", "")).strip()
            b64 = str(body.get("content_base64", "")).strip()
            if not fname or not b64:
                return 400, {"error": "Missing filename or content_base64"}
            try:
                raw = base64.b64decode(b64)
                res = excel_io.import_journals_from_bytes(ws, fname, raw)
                return 200, {"ok": True, **res}
            except Exception as exc:
                return 400, {"error": str(exc)}

        if sub == "ai/chat":
            prompt = str(body.get("prompt", "")).strip()
            mode = str(body.get("mode", "auto") or "auto").strip().lower()
            if mode not in ("auto", "explain", "execute"):
                mode = "auto"
            if mode == "auto" and _is_question_intent(prompt):
                mode = "explain"
            history = body.get("history") or []
            if not prompt:
                return 400, {"error": "Prompt is required"}
            try:
                if not state.server_mgr.is_healthy() and state.model_name:
                    import config
                    state.server_mgr.start(state.model_name, loras=config.get_active_loras())
                base_url = f"http://127.0.0.1:{state.llama_port}"
                model_name = Path(state.model_name).name if state.model_name else "local-model"
                lang = _detect_response_language(prompt, str(getattr(state, "language", "en") or "en"))
                lang_map = {
                    "id": "Indonesian (Bahasa Indonesia)", "cn": "Simplified Chinese",
                    "ja": "Japanese", "ko": "Korean", "es": "Spanish",
                    "fr": "French", "de": "German", "ar": "Arabic", "en": "English",
                }
                lang_name = lang_map.get(lang, "English")

                import time as _time
                today_str = _time.strftime("%Y-%m-%d")
                accounts = ledger_db.list_accounts(ws)
                all_journals = ledger_db.list_journals(ws)
                reports = ledger_db.get_financial_statements(ws)
                coa_summary = ", ".join(f"{a['code']}:{a['name']}({a['type']})" for a in accounts)
                ws_files = [
                    str(p.relative_to(ws)).replace("\\", "/")
                    for p in sorted(ws.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower()))
                    if not p.name.startswith(".")
                ][:40]

                if mode == "explain":
                    sys_prompt = (
                        f"You are an expert Double-Entry Accounting Teacher & Explainer integrated with the user's SQLite ledger.\n"
                        f"Today's date is {today_str}. Chart of Accounts: {coa_summary}\n"
                        f"MODE: EXPLAIN ONLY.\n"
                        f"STRICT RULES:\n"
                        f"1. Do NOT output any ```json``` blocks or action JSON (no add_journal, edit_journal, delete_journal) and do NOT modify any data.\n"
                        f"2. Always follow standard Double-Entry Accounting truth:\n"
                        f"   - Cash / Bank (1-101, 1-102) are ASSETS: increase on DEBIT, decrease on CREDIT.\n"
                        f"   - Buying goods / paying expenses (e.g. Beban Operasional 5-101): Expense INCREASES on DEBIT (5-101 Debit), Cash DECREASES on CREDIT (1-101 Credit). NEVER say Cash is debited when spending money.\n"
                        f"   - Sales / Revenue (4-101): Cash INCREASES on DEBIT (1-101 Debit), Revenue INCREASES on CREDIT (4-101 Credit).\n"
                        f"3. Explain clearly in {lang_name} using simple, beginner-friendly language and reference the user's actual journals/accounts when relevant."
                    )
                else:
                    mode_note = (
                        "\nMODE: EXECUTE — Focus on outputting the exact balanced JSON action block(s) requested."
                        if mode == "execute" else ""
                    )
                    sys_prompt = (
                        f"You are an expert Double-Entry Accountant AI integrated with SQLite ledger and workspace files.\n"
                        f"Today's date is {today_str}. Always use '{today_str}' when no date is specified.\n"
                        f"Chart of Accounts: {coa_summary}\n"
                        f"CRITICAL ACCOUNTING RULES:\n"
                        f"1. Create ONE separate `add_journal` object per transaction (NEVER mix cash-in and cash-out in the same journal entry!).\n"
                        f"2. Put the exact transaction item in `description` AND `memo` (e.g. 'Beli minyak', 'Masuk uang').\n"
                        f"3. Every journal MUST have balanced Debit == Credit:\n"
                        f"   - Cash In / Uang Masuk (no expense): Debit 1-101 Kas, Credit 4-101 Pendapatan Usaha (or 3-101 Modal).\n"
                        f"   - Cash Out / Beli barang / Pengeluaran: Debit 5-101 Beban Operasional (with item in memo/description), Credit 1-101 Kas.\n"
                        f"Example for 'masuk uang 100000 dan pengeluaran minyak 20000':\n"
                        f"```json\n[\n"
                        f"  {{\"action\": \"add_journal\", \"entry_date\": \"{today_str}\", \"journal_type\": \"cash_in\", \"ref_no\": \"\", \"description\": \"Penerimaan uang masuk\", \"lines\": [{{\"account_code\": \"1-101\", \"debit\": 100000, \"credit\": 0, \"memo\": \"Uang masuk\"}}, {{\"account_code\": \"4-101\", \"debit\": 0, \"credit\": 100000, \"memo\": \"Pendapatan\"}}]}},\n"
                        f"  {{\"action\": \"add_journal\", \"entry_date\": \"{today_str}\", \"journal_type\": \"cash_out\", \"ref_no\": \"\", \"description\": \"Pembelian minyak\", \"lines\": [{{\"account_code\": \"5-101\", \"debit\": 20000, \"credit\": 0, \"memo\": \"Beli minyak\"}}, {{\"account_code\": \"1-101\", \"debit\": 0, \"credit\": 20000, \"memo\": \"Kas keluar beli minyak\"}}]}}\n"
                        f"]\n```\n"
                        f"Other supported actions: `edit_journal`, `delete_journal`, `add_account`, `read_file`, `write_file`, `append_file`, `edit_file`, `export_excel`."
                        f"{mode_note}\n"
                        f"Respond clearly in {lang_name}."
                    )
                ctx_msg = _build_compact_financial_context(all_journals, reports, ws_files)
                messages = [{"role": "system", "content": sys_prompt}, {"role": "user", "content": ctx_msg}]
                for h in history[-4:]:
                    if isinstance(h, dict) and h.get("role") in ("user", "assistant") and h.get("content"):
                        messages.append({"role": h["role"], "content": str(h["content"])[:500]})
                messages.append({"role": "user", "content": prompt})

                def _call_llm(msgs):
                    payload = {"model": model_name, "messages": msgs, "temperature": 0.2, "max_tokens": 700}
                    req = urllib.request.Request(
                        f"{base_url}/v1/chat/completions",
                        data=json.dumps(payload).encode("utf-8"),
                        headers={"Content-Type": "application/json"},
                        method="POST",
                    )
                    with urllib.request.urlopen(req, timeout=180) as resp:
                        d = json.loads(resp.read().decode("utf-8"))
                        return d["choices"][0]["message"]["content"]

                def _extract_actions(text: str):
                    acts = []
                    blocks = re.findall(r"```(?:json)?\s*([\s\S]*?)```", text, re.IGNORECASE)
                    if not blocks:
                        blocks = [text]
                    dec = json.JSONDecoder()
                    for blk in blocks:
                        s = blk.strip()
                        pos = 0
                        while pos < len(s):
                            while pos < len(s) and s[pos] not in "{[":
                                pos += 1
                            if pos >= len(s):
                                break
                            try:
                                obj, end = dec.raw_decode(s, pos)
                                pos = end
                                if isinstance(obj, list):
                                    acts.extend(x for x in obj if isinstance(x, dict))
                                elif isinstance(obj, dict):
                                    acts.append(obj)
                            except Exception:
                                pos += 1
                    return acts

                det_actions = [] if mode == "explain" else _parse_transactions_deterministic(prompt, today_str)
                if det_actions:
                    actions = det_actions
                    reply = (
                        f"Dicatat {len(det_actions)} transaksi secara terpisah sesuai aturan akuntansi:"
                        if lang == "id"
                        else f"Recorded {len(det_actions)} separate journal entries using accounting business rules:"
                    )
                else:
                    reply = _call_llm(messages)
                    allow_llm_actions = (mode == "execute") or bool(_MUTATION_CMD_RE.search(prompt))
                    actions = _extract_actions(reply) if (mode != "explain" and allow_llm_actions) else []
                mutated = False
                notes = []
                read_contents = []

                for act in actions:
                    aname = act.get("action")
                    try:
                        if aname == "add_journal":
                            norm = _enforce_accounting_rules(act, today_str)
                            entry = ledger_db.create_journal_entry(
                                ws,
                                entry_date=norm["entry_date"],
                                description=norm["description"],
                                lines=norm["lines"],
                                journal_type=norm["journal_type"],
                                ref_no=str(norm.get("ref_no", "")),
                            )
                            mutated = True
                            line_bd = " | ".join(
                                f"{'Debit' if (l.get('debit') or 0) > 0 else 'Credit'} {l.get('account_code')}: {(l.get('debit') or l.get('credit') or 0):,.0f}"
                                for l in norm["lines"]
                            )
                            notes.append(f"✓ Posted Journal #{entry.get('id')} [{norm['journal_type']}] ({norm['description']}) — {line_bd}")
                        elif aname == "edit_journal":
                            eid = int(act.get("entry_id", 0) or 0)
                            norm = _enforce_accounting_rules(act, today_str)
                            entry = ledger_db.update_journal_entry(
                                ws,
                                entry_id=eid,
                                entry_date=norm["entry_date"],
                                description=norm["description"],
                                lines=norm["lines"],
                                journal_type=norm["journal_type"],
                                ref_no=str(norm.get("ref_no", "")),
                            )
                            mutated = True
                            notes.append(f"✓ Updated Journal #{entry.get('id')} ({norm['description']})")
                        elif aname == "delete_journal":
                            ok = ledger_db.delete_journal_entry(ws, int(act.get("entry_id", 0) or 0))
                            mutated = mutated or ok
                            notes.append("✓ Journal deleted" if ok else "Journal not found")
                        elif aname == "add_account":
                            acc = ledger_db.add_account(
                                ws,
                                code=str(act.get("code", "")),
                                name=str(act.get("name", "")),
                                acc_type=str(act.get("type", "")),
                            )
                            mutated = True
                            notes.append(f"✓ Account {acc.get('code')} added")
                        elif aname == "read_file":
                            rel = str(act.get("path", "")).strip()
                            tp = (ws / rel).resolve()
                            tp.relative_to(ws)
                            if tp.exists() and tp.is_file():
                                read_contents.append(f"[File: {rel}]\n{tp.read_text(encoding='utf-8', errors='replace')[:4000]}")
                                notes.append(f"✓ Read {rel}")
                        elif aname in ("write_file", "append_file", "edit_file"):
                            rel = str(act.get("path", "")).strip()
                            tp = (ws / rel).resolve()
                            tp.relative_to(ws)
                            tp.parent.mkdir(parents=True, exist_ok=True)
                            if aname == "write_file":
                                tp.write_text(str(act.get("content", "")), encoding="utf-8")
                                notes.append(f"✓ Wrote {rel}")
                            elif aname == "append_file":
                                prev = tp.read_text(encoding="utf-8", errors="replace") if tp.exists() else ""
                                tp.write_text(prev + ("\n" if prev and not prev.endswith("\n") else "") + str(act.get("content", "")), encoding="utf-8")
                                notes.append(f"✓ Appended to {rel}")
                            elif aname == "edit_file":
                                prev = tp.read_text(encoding="utf-8", errors="replace")
                                tgt = str(act.get("target", ""))
                                if tgt in prev:
                                    tp.write_text(prev.replace(tgt, str(act.get("replacement", "")), 1), encoding="utf-8")
                                    notes.append(f"✓ Edited {rel}")
                                else:
                                    notes.append(f"Target not found in {rel}")
                        elif aname == "export_excel":
                            rel = str(act.get("path", "accounting_export.xlsx")).strip() or "accounting_export.xlsx"
                            tp = (ws / rel).resolve()
                            tp.relative_to(ws)
                            tp.parent.mkdir(parents=True, exist_ok=True)
                            tp.write_bytes(excel_io.export_accounting_workbook(ws))
                            notes.append(f"✓ Exported Excel to {rel}")
                    except Exception as act_exc:
                        notes.append(f"Action error ({aname}): {act_exc}")

                if read_contents and not mutated:
                    # Second pass with file contents so AI can summarize or post journals from the file
                    follow_msgs = messages + [
                        {"role": "assistant", "content": reply},
                        {"role": "user", "content": "File contents loaded:\n\n" + "\n\n".join(read_contents) + "\n\nNow complete the user's request based on these file contents."},
                    ]
                    reply = _call_llm(follow_msgs)
                    for act2 in _extract_actions(reply):
                        if act2.get("action") == "add_journal":
                            raw_lines = list(act2.get("lines") or [])
                            tot_d = sum(float(l.get("debit") or 0) for l in raw_lines)
                            tot_c = sum(float(l.get("credit") or 0) for l in raw_lines)
                            diff = round(tot_d - tot_c, 2)
                            if abs(diff) > 0.01:
                                raw_lines.append({"account_code": "1-101", "debit": abs(diff) if diff < 0 else 0, "credit": diff if diff > 0 else 0, "memo": "Auto-balanced Cash"})
                            entry = ledger_db.create_journal_entry(ws, entry_date=str(act2.get("entry_date", "")), description=str(act2.get("description", "AI Journal")), lines=raw_lines, journal_type=str(act2.get("journal_type", "general")), ref_no=str(act2.get("ref_no", "")))
                            mutated = True
                            notes.append(f"✓ Posted Journal #{entry.get('id')} ({entry.get('description')})")

                action_note = " | ".join(notes)
                return 200, {"ok": True, "reply": reply, "mutated": mutated, "action_note": action_note}
            except Exception as exc:
                return 500, {"error": f"Accounting AI error: {exc}"}

    return 404, {"error": f"Unknown endpoint: {method} {sub}"}
