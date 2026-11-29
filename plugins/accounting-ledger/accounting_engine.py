"""
Principled Double-Entry Accounting Engine (Plugin-Scoped, Zero Hardcoded Account Codes).
Enforces universal accounting invariants, type-based journal contracts, dynamic
per-company account mapping, deterministic draft parsing, and full-ledger auditing.
"""

from __future__ import annotations

import re
import time
from typing import Any, Dict, List, Optional, Tuple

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

_ROLE_SPECS: Dict[str, Tuple[Tuple[str, ...], Tuple[str, ...]]] = {
    "cash": (("asset",), ("kas", "cash", "tunai", "petty")),
    "bank": (("asset",), ("bank", "rekening", "bca", "bri", "mandiri", "bni", "qris")),
    "receivable": (("asset",), ("piutang", "receivable")),
    "inventory": (("asset",), ("persediaan", "inventory", "stok", "barang dagang")),
    "input_tax": (("asset",), ("ppn masukan", "input tax", "input vat", "pajak masukan")),
    "fixed_asset": (("asset",), ("peralatan", "aset tetap", "equipment", "fixed asset", "mesin")),
    "payable": (("liability",), ("utang usaha", "hutang usaha", "payable")),
    "output_tax": (("liability",), ("ppn keluaran", "utang pajak", "tax payable", "output tax", "vat")),
    "equity": (("equity",), ("modal", "equity", "capital")),
    "drawing": (("equity",), ("prive", "drawing", "penarikan")),
    "revenue": (("revenue",), ("pendapatan usaha", "penjualan", "revenue", "sales")),
    "purchase_expense": (("expense", "asset"), ("hpp", "pembelian", "beban operasional", "cogs", "operational", "expense")),
    "salary_expense": (("expense",), ("gaji", "salary", "upah")),
    "rent_expense": (("expense",), ("sewa", "utilitas", "listrik", "rent", "utilities")),
}


def is_question_intent(prompt: str) -> bool:
    return bool(_QUESTION_RE.search(prompt) or _CORRECTION_OR_QUOTE_RE.search(prompt)) and not bool(_MUTATION_CMD_RE.search(prompt))


def detect_response_language(prompt: str, state_lang: str) -> str:
    if (not state_lang or state_lang == "en") and _ID_HINT_RE.search(prompt):
        return "id"
    return state_lang or "en"


def resolve_account_mapping(
    accounts: List[Dict[str, Any]],
    saved_mapping: Optional[Dict[str, str]] = None,
) -> Dict[str, str]:
    """Resolve semantic accounting roles to active company CoA codes without hardcoding numbers."""
    acc_by_code = {str(a["code"]): a for a in accounts}
    saved = saved_mapping or {}
    resolved: Dict[str, str] = {}

    for role, (allowed_types, keywords) in _ROLE_SPECS.items():
        cand = str(saved.get(role) or "").strip()
        if cand and cand in acc_by_code and acc_by_code[cand]["type"] in allowed_types:
            resolved[role] = cand
            continue
        match_code = ""
        for a in accounts:
            if a["type"] not in allowed_types:
                continue
            nm = str(a.get("name") or "").lower()
            if any(kw in nm for kw in keywords):
                match_code = str(a["code"])
                break
        if not match_code:
            for t in allowed_types:
                for a in accounts:
                    if a["type"] == t:
                        match_code = str(a["code"])
                        break
                if match_code:
                    break
        if match_code:
            resolved[role] = match_code
    return resolved


def _is_cash_or_bank(acc: Dict[str, Any], mapping: Dict[str, str]) -> bool:
    code = str(acc.get("code") or "")
    if code and code in (mapping.get("cash"), mapping.get("bank")):
        return True
    if acc.get("type") != "asset":
        return False
    nm = str(acc.get("name") or "").lower()
    return any(k in nm for k in ("kas", "cash", "bank", "tunai", "qris"))


def validate_journal_entry(
    accounts: List[Dict[str, Any]],
    entry_date: str,
    journal_type: str,
    lines: List[Dict[str, Any]],
    mapping: Optional[Dict[str, str]] = None,
) -> List[str]:
    """Validate universal double-entry invariants & journal-type contracts. Returns list of errors."""
    errors: List[str] = []
    acc_by_code = {str(a["code"]): a for a in accounts}
    mmap = mapping or resolve_account_mapping(accounts)

    e_date = str(entry_date or "").strip()
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", e_date):
        errors.append(f"Invalid entry_date '{e_date}' (must be YYYY-MM-DD).")

    if not lines or len(lines) < 2:
        errors.append("A double-entry journal requires at least 2 lines.")
        return errors

    active_lines: List[Tuple[str, float, float]] = []
    debit_codes: set[str] = set()
    credit_codes: set[str] = set()
    tot_d = 0.0
    tot_c = 0.0

    for ln in lines:
        code = str(ln.get("account_code") or "").strip()
        d = round(float(ln.get("debit") or 0), 2)
        c = round(float(ln.get("credit") or 0), 2)
        if not code:
            errors.append("Each journal line must specify an account_code.")
            continue
        if code not in acc_by_code:
            errors.append(f"Unknown account_code '{code}'.")
        if d < 0 or c < 0:
            errors.append(f"Negative Debit/Credit on '{code}' is not allowed.")
        if d > 0 and c > 0:
            errors.append(f"Line '{code}' cannot have both Debit and Credit > 0.")
        if d == 0 and c == 0:
            continue
        if d > 0:
            debit_codes.add(code)
        if c > 0:
            credit_codes.add(code)
        tot_d = round(tot_d + d, 2)
        tot_c = round(tot_c + c, 2)
        active_lines.append((code, d, c))

    if len(active_lines) < 2 or tot_d <= 0:
        errors.append("Journal must have valid non-zero debit and credit lines.")
        return errors
    if abs(tot_d - tot_c) > 0.009:
        errors.append(f"Unbalanced journal entry: Debit ({tot_d:,.2f}) != Credit ({tot_c:,.2f}).")

    overlap = debit_codes & credit_codes
    if overlap:
        errors.append(f"Self-offsetting account(s) in same journal: {', '.join(sorted(overlap))}.")

    jt = str(journal_type or "general").strip().lower()
    d_types = {acc_by_code[c]["type"] for c in debit_codes if c in acc_by_code}
    c_types = {acc_by_code[c]["type"] for c in credit_codes if c in acc_by_code}

    if jt == "sales":
        if "revenue" not in c_types:
            errors.append("Sales journal must credit a revenue account.")
        if "asset" not in d_types:
            errors.append("Sales journal must debit an asset account (Cash/Bank/Receivable).")
    elif jt == "purchase":
        if not (d_types & {"expense", "asset"}):
            errors.append("Purchase journal must debit an expense or asset (inventory/equipment) account.")
        if not (c_types & {"asset", "liability"}):
            errors.append("Purchase journal must credit an asset (Cash/Bank) or liability (Payable) account.")
        cash_debited = any(c in acc_by_code and _is_cash_or_bank(acc_by_code[c], mmap) for c in debit_codes)
        exp_credited = "expense" in c_types
        if cash_debited and exp_credited:
            errors.append("Purchase journal has reversed Cash Debit / Expense Credit.")
    elif jt == "cash_in":
        if not any(c in acc_by_code and _is_cash_or_bank(acc_by_code[c], mmap) for c in debit_codes):
            errors.append("Cash In journal must debit a Cash or Bank asset account.")
    elif jt == "cash_out":
        if not any(c in acc_by_code and _is_cash_or_bank(acc_by_code[c], mmap) for c in credit_codes):
            errors.append("Cash Out journal must credit a Cash or Bank asset account.")

    return errors


def normalize_journal_for_autofix(
    journal: Dict[str, Any],
    accounts: List[Dict[str, Any]],
    mapping: Dict[str, str],
    today_str: str,
) -> Dict[str, Any]:
    """Repair date, journal_type, and reversed Debit/Credit direction using CoA types & mapping."""
    acc_by_code = {str(a["code"]): a for a in accounts}
    e_date = str(journal.get("entry_date") or "").strip()
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", e_date):
        e_date = today_str

    desc = str(journal.get("description") or "").strip() or "AI Journal"
    desc_low = desc.lower()
    jt = str(journal.get("journal_type") or "general").strip().lower()
    raw_lines = [
        {
            "account_code": str(l.get("account_code") or "").strip(),
            "debit": round(float(l.get("debit") or 0), 2),
            "credit": round(float(l.get("credit") or 0), 2),
            "memo": str(l.get("memo") or "").strip(),
        }
        for l in (journal.get("lines") or [])
        if isinstance(l, dict)
    ]

    line_types = {acc_by_code[l["account_code"]]["type"] for l in raw_lines if l["account_code"] in acc_by_code}
    if jt in ("general", ""):
        if any(k in desc_low for k in ("jual", "penjualan", "omzet", "sale")) or "revenue" in line_types:
            jt = "sales"
        elif any(k in desc_low for k in ("beli", "pembelian", "kulakan", "purchase")):
            jt = "purchase"
        elif "expense" in line_types:
            jt = "cash_out"
    elif jt == "cash_in" and any(k in desc_low for k in ("jual", "penjualan", "omzet", "sale")):
        jt = "sales"
    elif jt == "cash_out" and any(k in desc_low for k in ("beli", "pembelian", "kulakan", "purchase")):
        jt = "purchase"

    cash_code = mapping.get("cash") or mapping.get("bank") or ""
    rev_code = mapping.get("revenue") or ""

    if jt in ("purchase", "cash_out"):
        cash_debited = any(l["account_code"] in acc_by_code and _is_cash_or_bank(acc_by_code[l["account_code"]], mapping) and l["debit"] > 0 for l in raw_lines)
        exp_credited = any(l["account_code"] in acc_by_code and acc_by_code[l["account_code"]]["type"] in ("expense", "asset") and not _is_cash_or_bank(acc_by_code[l["account_code"]], mapping) and l["credit"] > 0 for l in raw_lines)
        if cash_debited and exp_credited:
            for l in raw_lines:
                l["debit"], l["credit"] = l["credit"], l["debit"]
    elif jt in ("sales", "cash_in"):
        cash_credited = any(l["account_code"] in acc_by_code and _is_cash_or_bank(acc_by_code[l["account_code"]], mapping) and l["credit"] > 0 for l in raw_lines)
        rev_debited = any(l["account_code"] in acc_by_code and acc_by_code[l["account_code"]]["type"] in ("revenue", "equity") and l["debit"] > 0 for l in raw_lines)
        asset_debited = any(l["account_code"] in acc_by_code and acc_by_code[l["account_code"]]["type"] == "asset" and l["debit"] > 0 for l in raw_lines)
        if cash_credited and rev_debited:
            for l in raw_lines:
                l["debit"], l["credit"] = l["credit"], l["debit"]
        elif jt == "sales" and rev_debited and not asset_debited and cash_code:
            for l in raw_lines:
                ac = l["account_code"]
                at = acc_by_code.get(ac, {}).get("type")
                if at == "revenue" and l["debit"] > 0:
                    l["credit"], l["debit"] = l["debit"], 0.0
                elif at == "equity" and l["credit"] > 0:
                    l["account_code"] = cash_code
                    l["debit"], l["credit"] = l["credit"], 0.0
                    l["memo"] = f"Cash ({desc})"

    tot_d = round(sum(l["debit"] for l in raw_lines), 2)
    tot_c = round(sum(l["credit"] for l in raw_lines), 2)
    diff = round(tot_d - tot_c, 2)
    if abs(diff) > 0.01 and cash_code:
        has_cash_debit = any(l["account_code"] in acc_by_code and _is_cash_or_bank(acc_by_code[l["account_code"]], mapping) and l["debit"] > 0 for l in raw_lines)
        bal_acc = (rev_code or cash_code) if (diff > 0 and has_cash_debit) else cash_code
        raw_lines.append({
            "account_code": bal_acc,
            "debit": abs(diff) if diff < 0 else 0.0,
            "credit": diff if diff > 0 else 0.0,
            "memo": f"Auto-balance ({desc})",
        })

    return {
        "entry_date": e_date,
        "journal_type": jt,
        "ref_no": str(journal.get("ref_no") or "").strip(),
        "description": desc,
        "lines": raw_lines,
    }


def parse_amount(num_str: str, suffix: str = "") -> float:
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


def parse_text_to_drafts(
    prompt: str,
    today_str: str,
    accounts: List[Dict[str, Any]],
    mapping: Optional[Dict[str, str]] = None,
) -> List[Dict[str, Any]]:
    """Deterministically parse transaction clauses into validated journal drafts using company mapping."""
    low = prompt.lower()
    if _CORRECTION_OR_QUOTE_RE.search(prompt) or is_question_intent(prompt):
        return []
    if any(k in low for k in ("hapus jurnal", "delete journal", "edit jurnal", "edit journal", "ubah jurnal", "export", "ekspor", "baca file", "read file", "analisa", "analisis", "analyze")):
        return []

    mmap = mapping or resolve_account_mapping(accounts)
    raw_chunks = re.split(r"[,;\n]+|\b(?:dan|lalu|kemudian|serta|and|then)\b", prompt, flags=re.IGNORECASE)
    clauses: List[str] = []
    for ch in raw_chunks:
        parts = re.split(
            r"(?<=\d)\s+(?=(?:beli|pembelian|kulakan|jual|penjualan|bayar|terima|masuk|keluar|pengeluaran|pendapatan|gaji|sewa|prive|tarik|modal|pelunasan|buy|bought|sell|sold|paid|received)\b)",
            ch.strip(),
            flags=re.IGNORECASE,
        )
        clauses.extend(p.strip() for p in parts if p.strip())

    qty_price_re = re.compile(
        r"(\d[\d.,]*)\s*(?:(pcs|buah|unit|kodi|lusin|box|dus|kg|gr|gram|liter|botol|pack|bungkus|item|ekor|biji|pasang|set|roll|meter|lembar|rim)\b\s*)?(?:@|x|×|\*|per|seharga|harga(?:\s+satuan)?)\s*(?:rp\.?\s*)?(\d[\d.,]*)\s*(rb|ribu|jt|juta|k|m)?\b",
        re.IGNORECASE,
    )
    amt_re = re.compile(r"(?:rp\.?\s*)?(\d[\d.,]*)\s*(rb|ribu|jt|juta|k|m)?\b", re.IGNORECASE)

    drafts: List[Dict[str, Any]] = []
    for cl in clauses:
        qm = qty_price_re.search(cl)
        amt = 0.0
        qty_note = ""
        if qm:
            try:
                qty = parse_amount(qm.group(1))
                unit_p = parse_amount(qm.group(3), qm.group(4) or "")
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
                amt = parse_amount(m.group(1), m.group(2) or "")
            except Exception:
                continue
        if amt <= 0:
            continue

        cl_low = cl.lower()
        use_bank = any(k in cl_low for k in ("bank", "transfer", "qris", "bca", "bri", "mandiri", "bni"))
        is_credit_terms = any(k in cl_low for k in ("kredit", "tempo", "hutang", "utang", "piutang", "belum dibayar", "belum bayar"))
        settle_acc = (mmap.get("bank") if use_bank else mmap.get("cash")) or mmap.get("cash") or mmap.get("bank")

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
        is_ar_collect = any(k in cl_low for k in ("pelunasan piutang", "terima piutang", "tagih piutang"))
        is_ap_pay = any(k in cl_low for k in ("bayar utang", "bayar hutang", "pelunasan utang", "pelunasan hutang"))
        is_drawing = any(k in cl_low for k in ("prive", "tarik pribadi", "drawing"))
        is_capital = any(k in cl_low for k in ("modal", "investasi", "setor", "equity", "saldo awal"))
        is_purchase = any(k in cl_low for k in ("beli", "pembelian", "kulakan", "purchase", "buy", "bought"))
        is_cash_in = is_sale or is_ar_collect or is_capital or any(k in cl_low for k in ("uang masuk", "masuk uang", "pendapatan", "terima", "income", "cash in", "received"))
        is_cash_out = is_purchase or is_ap_pay or is_drawing or any(k in cl_low for k in ("pengeluaran", "keluar", "bayar", "biaya", "beban", "gaji", "sewa", "listrik", "air", "internet", "expense", "paid", "cash out"))

        draft: Optional[Dict[str, Any]] = None
        if is_ar_collect and settle_acc and mmap.get("receivable"):
            draft = {
                "entry_date": today_str, "journal_type": "cash_in", "ref_no": "", "description": desc,
                "lines": [
                    {"account_code": settle_acc, "debit": amt, "credit": 0, "memo": desc},
                    {"account_code": mmap["receivable"], "debit": 0, "credit": amt, "memo": desc},
                ],
            }
        elif is_ap_pay and settle_acc and mmap.get("payable"):
            draft = {
                "entry_date": today_str, "journal_type": "cash_out", "ref_no": "", "description": desc,
                "lines": [
                    {"account_code": mmap["payable"], "debit": amt, "credit": 0, "memo": desc},
                    {"account_code": settle_acc, "debit": 0, "credit": amt, "memo": desc},
                ],
            }
        elif is_drawing and settle_acc and (mmap.get("drawing") or mmap.get("equity")):
            draft = {
                "entry_date": today_str, "journal_type": "cash_out", "ref_no": "", "description": desc,
                "lines": [
                    {"account_code": mmap.get("drawing") or mmap["equity"], "debit": amt, "credit": 0, "memo": desc},
                    {"account_code": settle_acc, "debit": 0, "credit": amt, "memo": desc},
                ],
            }
        elif is_sale or (is_cash_in and not is_cash_out):
            debit_acc = (mmap.get("receivable") if (is_sale and is_credit_terms and mmap.get("receivable")) else settle_acc)
            credit_acc = mmap.get("equity") if is_capital else mmap.get("revenue")
            jt = "sales" if is_sale else "cash_in"
            if debit_acc and credit_acc:
                draft = {
                    "entry_date": today_str, "journal_type": jt, "ref_no": "", "description": desc,
                    "lines": [
                        {"account_code": debit_acc, "debit": amt, "credit": 0, "memo": desc},
                        {"account_code": credit_acc, "debit": 0, "credit": amt, "memo": desc},
                    ],
                }
        elif is_cash_out:
            jt = "purchase" if is_purchase else "cash_out"
            if any(k in cl_low for k in ("gaji", "salary", "upah")) and mmap.get("salary_expense"):
                debit_acc = mmap["salary_expense"]
            elif any(k in cl_low for k in ("sewa", "listrik", "air", "internet", "rent", "utilit")) and mmap.get("rent_expense"):
                debit_acc = mmap["rent_expense"]
            elif any(k in cl_low for k in ("peralatan", "aset", "mesin", "laptop", "komputer", "equipment")) and mmap.get("fixed_asset"):
                debit_acc = mmap["fixed_asset"]
            elif any(k in cl_low for k in ("persediaan", "stok", "inventory")) and mmap.get("inventory"):
                debit_acc = mmap["inventory"]
            else:
                debit_acc = mmap.get("purchase_expense")
            credit_acc = (mmap.get("payable") if (is_purchase and is_credit_terms and mmap.get("payable")) else settle_acc)
            if debit_acc and credit_acc:
                draft = {
                    "entry_date": today_str, "journal_type": jt, "ref_no": "", "description": desc,
                    "lines": [
                        {"account_code": debit_acc, "debit": amt, "credit": 0, "memo": desc},
                        {"account_code": credit_acc, "debit": 0, "credit": amt, "memo": desc},
                    ],
                }

        if draft and not validate_journal_entry(accounts, draft["entry_date"], draft["journal_type"], draft["lines"], mmap):
            drafts.append(draft)

    return drafts


def audit_ledger(
    journals: List[Dict[str, Any]],
    accounts: List[Dict[str, Any]],
    mapping: Dict[str, str],
    reports: Dict[str, Any],
    today_str: Optional[str] = None,
) -> Dict[str, Any]:
    """Audit all stored journals against universal invariants and detect report anomalies."""
    t_str = today_str or time.strftime("%Y-%m-%d")
    issues: List[Dict[str, Any]] = []

    for j in journals:
        raw_lines = [
            {
                "account_code": str(l.get("account_code") or ""),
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
        inv_errors = validate_journal_entry(accounts, before["entry_date"], before["journal_type"], raw_lines, mapping)
        after = normalize_journal_for_autofix(before, accounts, mapping, t_str)

        b_pairs = [(l["account_code"], l["debit"], l["credit"]) for l in before["lines"]]
        a_pairs = [(l["account_code"], l["debit"], l["credit"]) for l in after["lines"]]
        changed = (before["entry_date"] != after["entry_date"]) or (before["journal_type"] != after["journal_type"]) or (b_pairs != a_pairs)

        suggest_delete = bool(_CORRECTION_OR_QUOTE_RE.search(before["description"]))
        reasons = list(inv_errors)
        if changed and not inv_errors:
            reasons.append(f"Journal type '{before['journal_type']}' → '{after['journal_type']}'")
        if suggest_delete:
            reasons.append("Suspicious accidental post (contains account code or correction phrase)")

        if reasons:
            after_ok = not validate_journal_entry(accounts, after["entry_date"], after["journal_type"], after["lines"], mapping)
            issues.append({
                "id": j["id"],
                "description": before["description"],
                "reasons": reasons,
                "can_autofix": bool(changed and after_ok),
                "suggest_delete": suggest_delete,
                "before": before,
                "after": after,
            })

    warnings: List[str] = []
    inc = reports.get("income_statement") or {}
    bs = reports.get("balance_sheet") or {}
    if (inc.get("total_revenue") or 0) < 0:
        warnings.append("Total Revenue is negative — check Revenue accounts posted on Debit.")
    if (bs.get("total_assets") or 0) < 0:
        warnings.append("Total Assets / Cash is negative — consider recording Opening Balance / Capital Injection.")

    return {
        "total_scanned": len(journals),
        "issues": issues,
        "fixable_count": sum(1 for x in issues if x["can_autofix"]),
        "warnings": warnings,
    }
