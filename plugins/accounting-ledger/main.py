"""
Entry point for Lensetek Double-Entry Accounting & Ledger Plugin.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict, List

_PLUGIN_DIR = Path(__file__).resolve().parent
if str(_PLUGIN_DIR) not in sys.path:
    sys.path.insert(0, str(_PLUGIN_DIR))

import excel_io
import ledger_db

_CTX: Dict[str, Any] = {}


def on_load(context: Dict[str, Any]):
    global _CTX
    _CTX = context or {}


def _get_ws() -> Path:
    ws = _CTX.get("workspace")
    return Path(ws).resolve() if ws else Path.cwd().resolve()


def _tool_list_accounts(_args: Dict[str, Any]) -> str:
    return json.dumps(ledger_db.list_accounts(_get_ws()), indent=2, ensure_ascii=False)


def _tool_add_journal(args: Dict[str, Any]) -> str:
    try:
        res = ledger_db.create_journal_entry(
            _get_ws(),
            entry_date=str(args.get("entry_date", "")),
            description=str(args.get("description", "")),
            lines=args.get("lines", []),
            journal_type=str(args.get("journal_type", "general")),
            ref_no=str(args.get("ref_no", "")),
        )
        return json.dumps({"ok": True, "entry": res}, indent=2)
    except Exception as exc:
        return f"Error posting journal: {exc}"


def _tool_get_reports(_args: Dict[str, Any]) -> str:
    return json.dumps(ledger_db.get_financial_statements(_get_ws()), indent=2, ensure_ascii=False)


def _tool_delete_journal(args: Dict[str, Any]) -> str:
    eid = int(args.get("entry_id", 0) or 0)
    ok = ledger_db.delete_journal_entry(_get_ws(), eid)
    return json.dumps({"ok": ok, "deleted_entry_id": eid})


def _tool_add_account(args: Dict[str, Any]) -> str:
    try:
        acc = ledger_db.add_account(
            _get_ws(),
            code=str(args.get("code", "")),
            name=str(args.get("name", "")),
            acc_type=str(args.get("type", "")),
        )
        return json.dumps({"ok": True, "account": acc}, indent=2, ensure_ascii=False)
    except Exception as exc:
        return f"Error adding account: {exc}"


def _tool_export_excel(args: Dict[str, Any]) -> str:
    ws = _get_ws()
    out_rel = str(args.get("output_path", "accounting_export.xlsx")).strip() or "accounting_export.xlsx"
    target = (ws / out_rel).resolve()
    try:
        target.relative_to(ws)
    except ValueError:
        return "Error: Access denied outside workspace."
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(excel_io.export_accounting_workbook(ws))
    return f"Exported multi-sheet Excel workbook to {out_rel}"


def register_tools() -> List[Dict[str, Any]]:
    return [
        {
            "type": "function",
            "function": {
                "name": "accounting_list_accounts",
                "description": "List Chart of Accounts (CoA) from the local SQLite accounting ledger.",
                "parameters": {"type": "object", "properties": {}, "required": []},
            },
            "handler": _tool_list_accounts,
        },
        {
            "type": "function",
            "function": {
                "name": "accounting_add_journal",
                "description": "Post a balanced double-entry journal (Debit == Credit) to SQLite ledger.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "entry_date": {"type": "string", "description": "YYYY-MM-DD"},
                        "journal_type": {"type": "string", "description": "general, sales, purchase, cash_in, cash_out, adjusting"},
                        "ref_no": {"type": "string"},
                        "description": {"type": "string"},
                        "lines": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "account_code": {"type": "string"},
                                    "debit": {"type": "number"},
                                    "credit": {"type": "number"},
                                    "memo": {"type": "string"},
                                },
                                "required": ["account_code"],
                            },
                        },
                    },
                    "required": ["description", "lines"],
                },
            },
            "handler": _tool_add_journal,
        },
        {
            "type": "function",
            "function": {
                "name": "accounting_get_reports",
                "description": "Get real-time Trial Balance, Income Statement, and Balance Sheet from SQLite ledger.",
                "parameters": {"type": "object", "properties": {}, "required": []},
            },
            "handler": _tool_get_reports,
        },
        {
            "type": "function",
            "function": {
                "name": "accounting_delete_journal",
                "description": "Delete a journal entry by entry_id from SQLite ledger.",
                "parameters": {
                    "type": "object",
                    "properties": {"entry_id": {"type": "integer"}},
                    "required": ["entry_id"],
                },
            },
            "handler": _tool_delete_journal,
        },
        {
            "type": "function",
            "function": {
                "name": "accounting_add_account",
                "description": "Add a new account to Chart of Accounts (asset, liability, equity, revenue, expense).",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "code": {"type": "string"},
                        "name": {"type": "string"},
                        "type": {"type": "string"},
                    },
                    "required": ["code", "name", "type"],
                },
            },
            "handler": _tool_add_account,
        },
        {
            "type": "function",
            "function": {
                "name": "accounting_export_excel",
                "description": "Export all journals (separate sheets per journal type), Trial Balance, Income Statement, Balance Sheet, and CoA into one multi-sheet .xlsx file.",
                "parameters": {
                    "type": "object",
                    "properties": {"output_path": {"type": "string", "description": "Relative .xlsx path (default: accounting_export.xlsx)"}},
                    "required": [],
                },
            },
            "handler": _tool_export_excel,
        },
    ]
