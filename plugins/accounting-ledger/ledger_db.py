"""
SQLite Double-Entry Bookkeeping Engine for Lensetek Accounting Plugin.
Strictly enforces Debit == Credit on every journal entry. Zero dummy transactions.
"""

from __future__ import annotations

import json
import re
import sqlite3
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import accounting_engine

DEFAULT_COA = [
    ("1-101", "Kas (Cash)", "asset", "debit"),
    ("1-102", "Bank", "asset", "debit"),
    ("1-103", "Piutang Usaha (Accounts Receivable)", "asset", "debit"),
    ("1-201", "Peralatan & Aset Tetap", "asset", "debit"),
    ("2-101", "Utang Usaha (Accounts Payable)", "liability", "credit"),
    ("2-102", "Utang Pajak", "liability", "credit"),
    ("3-101", "Modal Pemilik (Owner Equity)", "equity", "credit"),
    ("3-102", "Laba Ditahan (Retained Earnings)", "equity", "credit"),
    ("4-101", "Pendapatan Usaha (Revenue)", "revenue", "credit"),
    ("4-102", "Pendapatan Lain-lain", "revenue", "credit"),
    ("5-101", "Beban Operasional", "expense", "debit"),
    ("5-102", "Beban Gaji", "expense", "debit"),
    ("5-103", "Beban Sewa & Utilitas", "expense", "debit"),
]

COA_PROFILES: Dict[str, List[tuple[str, str, str, str]]] = {
    "service": DEFAULT_COA,
    "trading": [
        ("1-101", "Kas (Cash)", "asset", "debit"),
        ("1-102", "Bank", "asset", "debit"),
        ("1-103", "Piutang Usaha (Accounts Receivable)", "asset", "debit"),
        ("1-104", "Persediaan Barang Dagang (Inventory)", "asset", "debit"),
        ("1-105", "PPN Masukan (Input VAT)", "asset", "debit"),
        ("1-201", "Peralatan & Aset Tetap", "asset", "debit"),
        ("2-101", "Utang Usaha (Accounts Payable)", "liability", "credit"),
        ("2-102", "PPN Keluaran / Utang Pajak", "liability", "credit"),
        ("3-101", "Modal Pemilik (Owner Equity)", "equity", "credit"),
        ("3-102", "Laba Ditahan (Retained Earnings)", "equity", "credit"),
        ("3-103", "Prive (Owner Drawing)", "equity", "credit"),
        ("4-101", "Penjualan / Pendapatan Usaha", "revenue", "credit"),
        ("4-102", "Pendapatan Lain-lain", "revenue", "credit"),
        ("5-100", "HPP / Pembelian Barang Dagang", "expense", "debit"),
        ("5-101", "Beban Operasional", "expense", "debit"),
        ("5-102", "Beban Gaji", "expense", "debit"),
        ("5-103", "Beban Sewa & Utilitas", "expense", "debit"),
    ],
    "minimal": [
        ("1-101", "Kas (Cash)", "asset", "debit"),
        ("2-101", "Utang Usaha", "liability", "credit"),
        ("3-101", "Modal Pemilik", "equity", "credit"),
        ("4-101", "Pendapatan Usaha", "revenue", "credit"),
        ("5-101", "Beban Operasional", "expense", "debit"),
    ],
}


def _base_dir(workspace_root: Path) -> Path:
    d = Path(workspace_root).resolve() / ".lensetek-accounting"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _companies_meta_path(workspace_root: Path) -> Path:
    return _base_dir(workspace_root) / "companies.json"


def _load_companies_meta(workspace_root: Path) -> Dict[str, Any]:
    mp = _companies_meta_path(workspace_root)
    if mp.exists():
        try:
            data = json.loads(mp.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("companies"):
                return data
        except Exception:
            pass
    default_meta = {
        "active_id": "default",
        "companies": [
            {
                "id": "default",
                "name": "Perusahaan Utama",
                "currency": "IDR",
                "tax_name": "PPN",
                "tax_rate": 11.0,
                "tax_account_code": "2-102",
                "db_file": "ledger.db",
            }
        ],
    }
    mp.write_text(json.dumps(default_meta, indent=2, ensure_ascii=False), encoding="utf-8")
    return default_meta


def _save_companies_meta(workspace_root: Path, meta: Dict[str, Any]):
    _companies_meta_path(workspace_root).write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")


def list_companies(workspace_root: Path) -> List[Dict[str, Any]]:
    return list(_load_companies_meta(workspace_root).get("companies") or [])


def get_active_company(workspace_root: Path) -> Dict[str, Any]:
    meta = _load_companies_meta(workspace_root)
    aid = meta.get("active_id", "default")
    for c in meta.get("companies") or []:
        if c.get("id") == aid:
            return dict(c)
    return dict(meta["companies"][0])


def create_company(workspace_root: Path, name: str, currency: str = "IDR", tax_rate: float = 11.0, tax_name: str = "PPN", coa_profile: str = "service") -> Dict[str, Any]:
    clean_name = name.strip()
    if not clean_name:
        raise ValueError("Company name is required.")
    prof = coa_profile.strip().lower()
    if prof not in COA_PROFILES:
        prof = "service"
    meta = _load_companies_meta(workspace_root)
    slug = re.sub(r"[^a-z0-9]+", "_", clean_name.lower()).strip("_") or "company"
    cid = f"{slug}_{int(time.time()) % 100000}"
    comp = {
        "id": cid,
        "name": clean_name,
        "currency": (currency or "IDR").strip().upper()[:6],
        "tax_name": (tax_name or "PPN").strip()[:20],
        "tax_rate": max(0.0, float(tax_rate or 0.0)),
        "coa_profile": prof,
        "account_mapping": {},
        "db_file": f"companies/{cid}.db",
    }
    meta["companies"].append(comp)
    meta["active_id"] = cid
    _save_companies_meta(workspace_root, meta)
    conn = get_conn(workspace_root)
    conn.close()
    return comp


def update_company(
    workspace_root: Path,
    company_id: str,
    name: str,
    currency: str,
    tax_rate: float,
    tax_name: str = "PPN",
    account_mapping: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    meta = _load_companies_meta(workspace_root)
    target = None
    for c in meta.get("companies") or []:
        if c.get("id") == company_id:
            if name.strip():
                c["name"] = name.strip()
            if currency.strip():
                c["currency"] = currency.strip().upper()[:6]
            c["tax_rate"] = max(0.0, float(tax_rate if tax_rate is not None else c.get("tax_rate", 11.0)))
            if tax_name.strip():
                c["tax_name"] = tax_name.strip()[:20]
            if isinstance(account_mapping, dict):
                c["account_mapping"] = {str(k): str(v).strip() for k, v in account_mapping.items() if str(v).strip()}
            target = dict(c)
            break
    if not target:
        raise ValueError("Company not found.")
    _save_companies_meta(workspace_root, meta)
    return target


def get_company_account_mapping(workspace_root: Path) -> Dict[str, str]:
    comp = get_active_company(workspace_root)
    accounts = list_accounts(workspace_root)
    return accounting_engine.resolve_account_mapping(accounts, comp.get("account_mapping"))


def switch_company(workspace_root: Path, company_id: str) -> Dict[str, Any]:
    meta = _load_companies_meta(workspace_root)
    for c in meta.get("companies") or []:
        if c.get("id") == company_id:
            meta["active_id"] = company_id
            _save_companies_meta(workspace_root, meta)
            return dict(c)
    raise ValueError("Company not found.")


def delete_company(workspace_root: Path, company_id: str) -> Dict[str, Any]:
    cid = (company_id or "").strip()
    if not cid:
        raise ValueError("Company id is required.")
    meta = _load_companies_meta(workspace_root)
    companies = list(meta.get("companies") or [])
    if len(companies) <= 1:
        raise ValueError("Cannot delete the only remaining project.")
    target = None
    remaining = []
    for c in companies:
        if c.get("id") == cid and target is None:
            target = dict(c)
        else:
            remaining.append(c)
    if not target:
        raise ValueError("Company not found.")
    meta["companies"] = remaining
    if meta.get("active_id") == cid:
        meta["active_id"] = remaining[0]["id"]
    _save_companies_meta(workspace_root, meta)

    # Remove the project's SQLite file if not referenced by any remaining project
    db_rel = target.get("db_file") or ""
    still_used = any((c.get("db_file") or "") == db_rel for c in remaining)
    if db_rel and not still_used:
        base = _base_dir(workspace_root).resolve()
        db_path = (base / db_rel).resolve()
        try:
            db_path.relative_to(base)
            for suffix in ("", "-wal", "-shm"):
                p = Path(str(db_path) + suffix)
                if p.exists() and p.is_file():
                    p.unlink()
        except (ValueError, OSError):
            pass
    return target


def get_db_path(workspace_root: Path) -> Path:
    base = _base_dir(workspace_root)
    comp = get_active_company(workspace_root)
    rel = comp.get("db_file") or "ledger.db"
    p = (base / rel).resolve()
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def get_conn(workspace_root: Path) -> sqlite3.Connection:
    comp = get_active_company(workspace_root)
    conn = sqlite3.connect(str(get_db_path(workspace_root)))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    _init_schema(conn, comp.get("coa_profile", "service"))
    return conn


def _init_schema(conn: sqlite3.Connection, coa_profile: str = "service"):
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS accounts (
            code TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            type TEXT NOT NULL CHECK(type IN ('asset','liability','equity','revenue','expense')),
            normal_balance TEXT NOT NULL CHECK(normal_balance IN ('debit','credit'))
        );

        CREATE TABLE IF NOT EXISTS journal_entries (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            entry_date TEXT NOT NULL,
            journal_type TEXT NOT NULL DEFAULT 'general',
            ref_no TEXT DEFAULT '',
            description TEXT NOT NULL,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS journal_lines (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            entry_id INTEGER NOT NULL,
            account_code TEXT NOT NULL,
            debit REAL NOT NULL DEFAULT 0,
            credit REAL NOT NULL DEFAULT 0,
            memo TEXT DEFAULT '',
            FOREIGN KEY (entry_id) REFERENCES journal_entries(id) ON DELETE CASCADE,
            FOREIGN KEY (account_code) REFERENCES accounts(code)
        );
        """
    )
    u_ver = conn.execute("PRAGMA user_version").fetchone()[0]
    cnt = conn.execute("SELECT COUNT(*) FROM accounts").fetchone()[0]
    if u_ver == 0 and cnt == 0:
        seed = COA_PROFILES.get(coa_profile, DEFAULT_COA)
        conn.executemany(
            "INSERT INTO accounts (code, name, type, normal_balance) VALUES (?, ?, ?, ?)",
            seed,
        )
    if u_ver == 0:
        conn.execute("PRAGMA user_version = 1")
    conn.commit()


def list_accounts(workspace_root: Path) -> List[Dict[str, Any]]:
    conn = get_conn(workspace_root)
    try:
        rows = conn.execute("SELECT * FROM accounts ORDER BY code").fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def add_account(workspace_root: Path, code: str, name: str, acc_type: str) -> Dict[str, Any]:
    clean_code = code.strip()
    clean_name = name.strip()
    t = acc_type.strip().lower()
    if not clean_code or not clean_name:
        raise ValueError("Account code and name are required.")
    if t not in ("asset", "liability", "equity", "revenue", "expense"):
        raise ValueError("Invalid account type.")
    normal_bal = "debit" if t in ("asset", "expense") else "credit"

    conn = get_conn(workspace_root)
    try:
        conn.execute(
            "INSERT INTO accounts (code, name, type, normal_balance) VALUES (?, ?, ?, ?)",
            (clean_code, clean_name, t, normal_bal),
        )
        conn.commit()
        return {"code": clean_code, "name": clean_name, "type": t, "normal_balance": normal_bal}
    finally:
        conn.close()


def update_account(workspace_root: Path, code: str, name: str, acc_type: str) -> Dict[str, Any]:
    clean_code = code.strip()
    clean_name = name.strip()
    t = acc_type.strip().lower()
    if not clean_code or not clean_name:
        raise ValueError("Account code and name are required.")
    if t not in ("asset", "liability", "equity", "revenue", "expense"):
        raise ValueError("Invalid account type.")
    normal_bal = "debit" if t in ("asset", "expense") else "credit"
    conn = get_conn(workspace_root)
    try:
        cur = conn.execute(
            "UPDATE accounts SET name = ?, type = ?, normal_balance = ? WHERE code = ?",
            (clean_name, t, normal_bal, clean_code),
        )
        conn.commit()
        if cur.rowcount == 0:
            raise ValueError(f"Account '{clean_code}' not found.")
        return {"code": clean_code, "name": clean_name, "type": t, "normal_balance": normal_bal}
    finally:
        conn.close()


def delete_account(workspace_root: Path, code: str) -> bool:
    conn = get_conn(workspace_root)
    try:
        used = conn.execute("SELECT COUNT(*) FROM journal_lines WHERE account_code = ?", (code.strip(),)).fetchone()[0]
        if used > 0:
            raise ValueError("Cannot delete account that already has journal transactions.")
        cur = conn.execute("DELETE FROM accounts WHERE code = ?", (code.strip(),))
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def create_journal_entry(
    workspace_root: Path,
    entry_date: str,
    description: str,
    lines: List[Dict[str, Any]],
    journal_type: str = "general",
    ref_no: str = "",
) -> Dict[str, Any]:
    if not description.strip():
        raise ValueError("Description is required.")
    if not lines or len(lines) < 2:
        raise ValueError("A double-entry journal requires at least 2 lines.")

    clean_lines = []
    tot_d = 0.0
    tot_c = 0.0
    for ln in lines:
        code = str(ln.get("account_code", "")).strip()
        d = round(float(ln.get("debit", 0) or 0), 2)
        c = round(float(ln.get("credit", 0) or 0), 2)
        memo = str(ln.get("memo", "")).strip()
        if not code:
            raise ValueError("Each journal line must specify an account_code.")
        if d < 0 or c < 0:
            raise ValueError("Debit/Credit amounts cannot be negative.")
        if d == 0 and c == 0:
            continue
        tot_d = round(tot_d + d, 2)
        tot_c = round(tot_c + c, 2)
        clean_lines.append((code, d, c, memo))

    if len(clean_lines) < 2 or tot_d <= 0:
        raise ValueError("Journal must have valid non-zero debit and credit lines.")
    if abs(tot_d - tot_c) > 0.009:
        raise ValueError(f"Unbalanced journal entry: Debit ({tot_d:,.2f}) != Credit ({tot_c:,.2f}).")

    j_type = journal_type.strip().lower()
    if j_type not in ("general", "sales", "purchase", "cash_in", "cash_out", "adjusting"):
        j_type = "general"

    now_iso = time.strftime("%Y-%m-%dT%H:%M:%S")
    e_date = entry_date.strip() or time.strftime("%Y-%m-%d")

    comp = get_active_company(workspace_root)
    conn = get_conn(workspace_root)
    try:
        accounts = [dict(r) for r in conn.execute("SELECT * FROM accounts ORDER BY code").fetchall()]
        mmap = accounting_engine.resolve_account_mapping(accounts, comp.get("account_mapping"))
        inv_errs = accounting_engine.validate_journal_entry(accounts, e_date, j_type, lines, mmap)
        if inv_errs:
            raise ValueError("; ".join(inv_errs))
        cur = conn.execute(
            "INSERT INTO journal_entries (entry_date, journal_type, ref_no, description, created_at) VALUES (?, ?, ?, ?, ?)",
            (e_date, j_type, ref_no.strip(), description.strip(), now_iso),
        )
        eid = cur.lastrowid
        for code, d, c, memo in clean_lines:
            conn.execute(
                "INSERT INTO journal_lines (entry_id, account_code, debit, credit, memo) VALUES (?, ?, ?, ?, ?)",
                (eid, code, d, c, memo),
            )
        conn.commit()
        return {"id": eid, "entry_date": e_date, "journal_type": j_type, "total": tot_d}
    finally:
        conn.close()


def list_journals(workspace_root: Path, journal_type: str = "") -> List[Dict[str, Any]]:
    conn = get_conn(workspace_root)
    try:
        if journal_type and journal_type != "all":
            entries = conn.execute(
                "SELECT * FROM journal_entries WHERE journal_type = ? ORDER BY entry_date DESC, id DESC",
                (journal_type,),
            ).fetchall()
        else:
            entries = conn.execute(
                "SELECT * FROM journal_entries ORDER BY entry_date DESC, id DESC"
            ).fetchall()

        out = []
        for e in entries:
            ed = dict(e)
            lines = conn.execute(
                """
                SELECT jl.*, a.name AS account_name
                FROM journal_lines jl
                JOIN accounts a ON a.code = jl.account_code
                WHERE jl.entry_id = ?
                ORDER BY jl.id
                """,
                (e["id"],),
            ).fetchall()
            ed["lines"] = [dict(l) for l in lines]
            ed["total_debit"] = round(sum(l["debit"] for l in ed["lines"]), 2)
            ed["total_credit"] = round(sum(l["credit"] for l in ed["lines"]), 2)
            out.append(ed)
        return out
    finally:
        conn.close()


def delete_journal_entry(workspace_root: Path, entry_id: int) -> bool:
    conn = get_conn(workspace_root)
    try:
        cur = conn.execute("DELETE FROM journal_entries WHERE id = ?", (entry_id,))
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def update_journal_entry(
    workspace_root: Path,
    entry_id: int,
    entry_date: str,
    description: str,
    lines: List[Dict[str, Any]],
    journal_type: str = "general",
    ref_no: str = "",
) -> Dict[str, Any]:
    if not description.strip():
        raise ValueError("Description is required.")
    if not lines or len(lines) < 2:
        raise ValueError("A double-entry journal requires at least 2 lines.")

    clean_lines = []
    tot_d = 0.0
    tot_c = 0.0
    for ln in lines:
        code = str(ln.get("account_code", "")).strip()
        d = round(float(ln.get("debit", 0) or 0), 2)
        c = round(float(ln.get("credit", 0) or 0), 2)
        memo = str(ln.get("memo", "")).strip()
        if not code:
            raise ValueError("Each journal line must specify an account_code.")
        if d < 0 or c < 0:
            raise ValueError("Debit/Credit amounts cannot be negative.")
        if d == 0 and c == 0:
            continue
        tot_d = round(tot_d + d, 2)
        tot_c = round(tot_c + c, 2)
        clean_lines.append((code, d, c, memo))

    if len(clean_lines) < 2 or tot_d <= 0:
        raise ValueError("Journal must have valid non-zero debit and credit lines.")
    if abs(tot_d - tot_c) > 0.009:
        raise ValueError(f"Unbalanced journal entry: Debit ({tot_d:,.2f}) != Credit ({tot_c:,.2f}).")

    j_type = journal_type.strip().lower()
    if j_type not in ("general", "sales", "purchase", "cash_in", "cash_out", "adjusting"):
        j_type = "general"
    e_date = entry_date.strip() or time.strftime("%Y-%m-%d")

    comp = get_active_company(workspace_root)
    conn = get_conn(workspace_root)
    try:
        accounts = [dict(r) for r in conn.execute("SELECT * FROM accounts ORDER BY code").fetchall()]
        mmap = accounting_engine.resolve_account_mapping(accounts, comp.get("account_mapping"))
        inv_errs = accounting_engine.validate_journal_entry(accounts, e_date, j_type, lines, mmap)
        if inv_errs:
            raise ValueError("; ".join(inv_errs))
        cur = conn.execute(
            "UPDATE journal_entries SET entry_date = ?, journal_type = ?, ref_no = ?, description = ? WHERE id = ?",
            (e_date, j_type, ref_no.strip(), description.strip(), int(entry_id)),
        )
        if cur.rowcount == 0:
            raise ValueError(f"Journal entry #{entry_id} not found.")
        conn.execute("DELETE FROM journal_lines WHERE entry_id = ?", (int(entry_id),))
        for code, d, c, memo in clean_lines:
            conn.execute(
                "INSERT INTO journal_lines (entry_id, account_code, debit, credit, memo) VALUES (?, ?, ?, ?, ?)",
                (int(entry_id), code, d, c, memo),
            )
        conn.commit()
        return {"id": int(entry_id), "entry_date": e_date, "journal_type": j_type, "total": tot_d}
    finally:
        conn.close()


def get_general_ledger(workspace_root: Path, account_code: str) -> Dict[str, Any]:
    conn = get_conn(workspace_root)
    try:
        acc = conn.execute("SELECT * FROM accounts WHERE code = ?", (account_code,)).fetchone()
        if not acc:
            raise ValueError(f"Account '{account_code}' not found.")
        rows = conn.execute(
            """
            SELECT je.entry_date, je.ref_no, je.description, je.journal_type,
                   jl.debit, jl.credit, jl.memo
            FROM journal_lines jl
            JOIN journal_entries je ON je.id = jl.entry_id
            WHERE jl.account_code = ?
            ORDER BY je.entry_date ASC, je.id ASC, jl.id ASC
            """,
            (account_code,),
        ).fetchall()

        bal = 0.0
        movements = []
        is_debit_normal = acc["normal_balance"] == "debit"
        for r in rows:
            d = float(r["debit"])
            c = float(r["credit"])
            bal = round(bal + (d - c if is_debit_normal else c - d), 2)
            item = dict(r)
            item["balance"] = bal
            movements.append(item)

        return {"account": dict(acc), "movements": movements, "ending_balance": bal}
    finally:
        conn.close()


def get_trial_balance(workspace_root: Path, start_date: str = "", end_date: str = "") -> Dict[str, Any]:
    conn = get_conn(workspace_root)
    try:
        date_conds = []
        params: List[Any] = []
        if start_date.strip():
            date_conds.append("je.entry_date >= ?")
            params.append(start_date.strip())
        if end_date.strip():
            date_conds.append("je.entry_date <= ?")
            params.append(end_date.strip())
        where_sql = (" AND " + " AND ".join(date_conds)) if date_conds else ""

        rows = conn.execute(
            f"""
            SELECT a.code, a.name, a.type, a.normal_balance,
                   COALESCE(SUM(jl.debit), 0) AS total_debit,
                   COALESCE(SUM(jl.credit), 0) AS total_credit
            FROM accounts a
            LEFT JOIN (
                SELECT jl.account_code, jl.debit, jl.credit
                FROM journal_lines jl
                JOIN journal_entries je ON je.id = jl.entry_id
                WHERE 1=1 {where_sql}
            ) jl ON jl.account_code = a.code
            GROUP BY a.code
            ORDER BY a.code
            """,
            params,
        ).fetchall()

        accounts = []
        grand_debit = 0.0
        grand_credit = 0.0
        for r in rows:
            td = round(float(r["total_debit"]), 2)
            tc = round(float(r["total_credit"]), 2)
            if td == 0 and tc == 0:
                continue
            net = td - tc
            bal_d = round(net, 2) if net > 0 else 0.0
            bal_c = round(-net, 2) if net < 0 else 0.0
            grand_debit = round(grand_debit + bal_d, 2)
            grand_credit = round(grand_credit + bal_c, 2)
            accounts.append({
                "code": r["code"],
                "name": r["name"],
                "type": r["type"],
                "debit": bal_d,
                "credit": bal_c,
            })

        return {
            "rows": accounts,
            "total_debit": grand_debit,
            "total_credit": grand_credit,
            "is_balanced": abs(grand_debit - grand_credit) < 0.01,
        }
    finally:
        conn.close()


def get_financial_statements(workspace_root: Path, start_date: str = "", end_date: str = "") -> Dict[str, Any]:
    tb = get_trial_balance(workspace_root, start_date=start_date, end_date=end_date)
    comp = get_active_company(workspace_root)
    accounts = list_accounts(workspace_root)
    mmap = accounting_engine.resolve_account_mapping(accounts, comp.get("account_mapping"))

    conn = get_conn(workspace_root)
    try:
        cash_codes = [c for c in {mmap.get("cash"), mmap.get("bank")} if c]
        for a in accounts:
            if accounting_engine._is_cash_or_bank(a, mmap) and a["code"] not in cash_codes:
                cash_codes.append(a["code"])
        cash_inflow = cash_outflow = 0.0
        if cash_codes:
            placeholders = ",".join("?" for _ in cash_codes)
            date_conds = []
            c_params: List[Any] = list(cash_codes)
            if start_date.strip():
                date_conds.append("je.entry_date >= ?")
                c_params.append(start_date.strip())
            if end_date.strip():
                date_conds.append("je.entry_date <= ?")
                c_params.append(end_date.strip())
            where_sql = (" AND " + " AND ".join(date_conds)) if date_conds else ""
            crow = conn.execute(
                f"""
                SELECT COALESCE(SUM(jl.debit), 0) AS inflow, COALESCE(SUM(jl.credit), 0) AS outflow
                FROM journal_lines jl
                JOIN journal_entries je ON je.id = jl.entry_id
                WHERE jl.account_code IN ({placeholders}) {where_sql}
                """,
                c_params,
            ).fetchone()
            cash_inflow = round(float(crow["inflow"]), 2)
            cash_outflow = round(float(crow["outflow"]), 2)
    finally:
        conn.close()

    revenues, expenses, assets, liabilities, equities = [], [], [], [], []
    tot_rev = tot_exp = tot_asset = tot_liab = tot_eq = 0.0

    for r in tb["rows"]:
        t = r["type"]
        if t == "revenue":
            amt = round(r["credit"] - r["debit"], 2)
            revenues.append({**r, "amount": amt})
            tot_rev = round(tot_rev + amt, 2)
        elif t == "expense":
            amt = round(r["debit"] - r["credit"], 2)
            expenses.append({**r, "amount": amt})
            tot_exp = round(tot_exp + amt, 2)
        elif t == "asset":
            amt = round(r["debit"] - r["credit"], 2)
            assets.append({**r, "amount": amt})
            tot_asset = round(tot_asset + amt, 2)
        elif t == "liability":
            amt = round(r["credit"] - r["debit"], 2)
            liabilities.append({**r, "amount": amt})
            tot_liab = round(tot_liab + amt, 2)
        elif t == "equity":
            amt = round(r["credit"] - r["debit"], 2)
            equities.append({**r, "amount": amt})
            tot_eq = round(tot_eq + amt, 2)

    net_income = round(tot_rev - tot_exp, 2)
    return {
        "trial_balance": tb,
        "income_statement": {
            "revenues": revenues,
            "expenses": expenses,
            "total_revenue": tot_rev,
            "total_expense": tot_exp,
            "net_income": net_income,
        },
        "balance_sheet": {
            "assets": assets,
            "liabilities": liabilities,
            "equities": equities,
            "total_assets": tot_asset,
            "total_liabilities": tot_liab,
            "total_equity": tot_eq,
            "current_net_income": net_income,
            "total_liab_and_equity": round(tot_liab + tot_eq + net_income, 2),
        },
        "cash_flow": {
            "cash_inflow": cash_inflow,
            "cash_outflow": cash_outflow,
            "net_cash_flow": round(cash_inflow - cash_outflow, 2),
        },
    }
