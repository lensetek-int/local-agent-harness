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
                "accounts": ledger_db.list_accounts(ws),
                "journals": ledger_db.list_journals(ws),
                "reports": ledger_db.get_financial_statements(ws),
            }

        if sub == "accounts":
            return 200, {"accounts": ledger_db.list_accounts(ws)}

        if sub == "journals":
            j_type = (query.get("type") or [""])[0].strip()
            return 200, {"journals": ledger_db.list_journals(ws, journal_type=j_type)}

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
            history = body.get("history") or []
            if not prompt:
                return 400, {"error": "Prompt is required"}
            try:
                if not state.server_mgr.is_healthy() and state.model_name:
                    import config
                    state.server_mgr.start(state.model_name, loras=config.get_active_loras())
                base_url = f"http://127.0.0.1:{state.llama_port}"
                model_name = Path(state.model_name).name if state.model_name else "local-model"
                lang = str(getattr(state, "language", "en") or "en")
                lang_map = {
                    "id": "Indonesian (Bahasa Indonesia)", "cn": "Simplified Chinese",
                    "ja": "Japanese", "ko": "Korean", "es": "Spanish",
                    "fr": "French", "de": "German", "ar": "Arabic", "en": "English",
                }
                lang_name = lang_map.get(lang, "English")

                accounts = ledger_db.list_accounts(ws)
                journals = ledger_db.list_journals(ws)[:25]
                reports = ledger_db.get_financial_statements(ws)
                coa_summary = ", ".join(f"{a['code']}:{a['name']}({a['type']})" for a in accounts)

                sys_prompt = (
                    f"You are an expert Double-Entry Accountant AI integrated with SQLite ledger.\n"
                    f"Chart of Accounts: {coa_summary}\n"
                    f"Import Template Columns: entry_date (YYYY-MM-DD), journal_type (general|sales|purchase|cash_in|cash_out|adjusting), ref_no, description, account_code, debit, credit, memo.\n"
                    f"If the user asks you to record/post a journal entry, delete an entry, or add an account, output a JSON action block:\n"
                    f"```json\n{{\"action\": \"add_journal\", \"entry_date\": \"YYYY-MM-DD\", \"journal_type\": \"general\", \"ref_no\": \"\", \"description\": \"...\", \"lines\": [{{\"account_code\": \"1101\", \"debit\": 1000, \"credit\": 0, \"memo\": \"\"}}]}}\n```\n"
                    f"Or `{{\"action\": \"delete_journal\", \"entry_id\": 1}}` or `{{\"action\": \"add_account\", \"code\": \"1105\", \"name\": \"...\", \"type\": \"asset\"}}`.\n"
                    f"Always ensure Debit == Credit. Respond clearly in {lang_name}."
                )
                ctx_msg = (
                    f"Recent Journals ({len(journals)}): {json.dumps(journals[:10], ensure_ascii=False)}\n"
                    f"Financial Summary: {json.dumps(reports, ensure_ascii=False)[:2500]}"
                )
                messages = [{"role": "system", "content": sys_prompt}, {"role": "user", "content": ctx_msg}]
                for h in history[-6:]:
                    if isinstance(h, dict) and h.get("role") in ("user", "assistant") and h.get("content"):
                        messages.append({"role": h["role"], "content": str(h["content"])[:1800]})
                messages.append({"role": "user", "content": prompt})

                payload = {"model": model_name, "messages": messages, "temperature": 0.2, "max_tokens": 1400}
                req = urllib.request.Request(
                    f"{base_url}/v1/chat/completions",
                    data=json.dumps(payload).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=90) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                    reply = data["choices"][0]["message"]["content"]

                mutated = False
                action_note = ""
                jm = re.search(r"```(?:json)?\s*(\{[\s\S]*?\})\s*```", reply, re.IGNORECASE)
                if jm:
                    try:
                        act = json.loads(jm.group(1))
                        aname = act.get("action")
                        if aname == "add_journal":
                            entry = ledger_db.create_journal_entry(
                                ws,
                                entry_date=str(act.get("entry_date", "")),
                                description=str(act.get("description", "AI Journal")),
                                lines=act.get("lines", []),
                                journal_type=str(act.get("journal_type", "general")),
                                ref_no=str(act.get("ref_no", "")),
                            )
                            mutated = True
                            action_note = f"✓ Posted Journal #{entry.get('id')}"
                        elif aname == "delete_journal":
                            ok = ledger_db.delete_journal_entry(ws, int(act.get("entry_id", 0) or 0))
                            mutated = ok
                            action_note = "✓ Journal deleted" if ok else "Journal not found"
                        elif aname == "add_account":
                            acc = ledger_db.add_account(
                                ws,
                                code=str(act.get("code", "")),
                                name=str(act.get("name", "")),
                                acc_type=str(act.get("type", "")),
                            )
                            mutated = True
                            action_note = f"✓ Account {acc.get('code')} added"
                    except Exception as act_exc:
                        action_note = f"Action error: {act_exc}"

                return 200, {"ok": True, "reply": reply, "mutated": mutated, "action_note": action_note}
            except Exception as exc:
                return 500, {"error": f"Accounting AI error: {exc}"}

    return 404, {"error": f"Unknown endpoint: {method} {sub}"}
