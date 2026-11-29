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

                import time as _time
                today_str = _time.strftime("%Y-%m-%d")
                accounts = ledger_db.list_accounts(ws)
                journals = ledger_db.list_journals(ws)[:25]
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
                        f"1. Do NOT output JSON action blocks (no add_journal, edit_journal, delete_journal, etc.) and do NOT modify any data.\n"
                        f"2. Explain clearly in {lang_name} using simple, beginner-friendly language:\n"
                        f"   - Why an account goes to Debit vs Credit (normal balances: Asset & Expense increase on Debit; Liability, Equity & Revenue increase on Credit).\n"
                        f"   - Which Chart of Accounts code(s) a transaction should be posted to and why.\n"
                        f"   - Reference the user's actual recent journals and balances when relevant."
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
                ctx_msg = (
                    f"Workspace files: {', '.join(ws_files)}\n"
                    f"Recent Journals ({len(journals)}): {json.dumps(journals[:10], ensure_ascii=False)}\n"
                    f"Financial Summary: {json.dumps(reports, ensure_ascii=False)[:2500]}"
                )
                messages = [{"role": "system", "content": sys_prompt}, {"role": "user", "content": ctx_msg}]
                for h in history[-6:]:
                    if isinstance(h, dict) and h.get("role") in ("user", "assistant") and h.get("content"):
                        messages.append({"role": h["role"], "content": str(h["content"])[:1800]})
                messages.append({"role": "user", "content": prompt})

                def _call_llm(msgs):
                    payload = {"model": model_name, "messages": msgs, "temperature": 0.2, "max_tokens": 1600}
                    req = urllib.request.Request(
                        f"{base_url}/v1/chat/completions",
                        data=json.dumps(payload).encode("utf-8"),
                        headers={"Content-Type": "application/json"},
                        method="POST",
                    )
                    with urllib.request.urlopen(req, timeout=90) as resp:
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

                reply = _call_llm(messages)
                actions = [] if mode == "explain" else _extract_actions(reply)
                mutated = False
                notes = []
                read_contents = []

                for act in actions:
                    aname = act.get("action")
                    try:
                        if aname == "add_journal":
                            raw_lines = [dict(l) for l in (act.get("lines") or []) if isinstance(l, dict)]
                            e_date = str(act.get("entry_date", "")).strip()
                            if not re.match(r"^\d{4}-\d{2}-\d{2}$", e_date):
                                e_date = today_str
                            desc_str = str(act.get("description") or "").strip() or "AI Journal"
                            tot_d = sum(float(l.get("debit") or 0) for l in raw_lines)
                            tot_c = sum(float(l.get("credit") or 0) for l in raw_lines)
                            diff = round(tot_d - tot_c, 2)
                            if abs(diff) > 0.01:
                                has_cash_debit = any(str(l.get("account_code", "")) in ("1-101", "1-102") and float(l.get("debit") or 0) > 0 for l in raw_lines)
                                if diff > 0 and has_cash_debit:
                                    # Cash was debited (money in) -> credit Revenue 4-101 instead of crediting Cash back!
                                    bal_acc, bal_memo = "4-101", "Auto-balanced Revenue"
                                else:
                                    bal_acc, bal_memo = "1-101", f"Kas ({desc_str})"
                                raw_lines.append({
                                    "account_code": bal_acc,
                                    "debit": abs(diff) if diff < 0 else 0,
                                    "credit": diff if diff > 0 else 0,
                                    "memo": bal_memo,
                                })
                            entry = ledger_db.create_journal_entry(
                                ws,
                                entry_date=e_date,
                                description=desc_str,
                                lines=raw_lines,
                                journal_type=str(act.get("journal_type", "general")),
                                ref_no=str(act.get("ref_no", "")),
                            )
                            mutated = True
                            notes.append(f"✓ Posted Journal #{entry.get('id')} ({desc_str})")
                        elif aname == "edit_journal":
                            eid = int(act.get("entry_id", 0) or 0)
                            raw_lines = [dict(l) for l in (act.get("lines") or []) if isinstance(l, dict)]
                            e_date = str(act.get("entry_date", "")).strip()
                            if not re.match(r"^\d{4}-\d{2}-\d{2}$", e_date):
                                e_date = today_str
                            desc_str = str(act.get("description") or "").strip() or "AI Journal"
                            entry = ledger_db.update_journal_entry(
                                ws,
                                entry_id=eid,
                                entry_date=e_date,
                                description=desc_str,
                                lines=raw_lines,
                                journal_type=str(act.get("journal_type", "general")),
                                ref_no=str(act.get("ref_no", "")),
                            )
                            mutated = True
                            notes.append(f"✓ Updated Journal #{entry.get('id')} ({desc_str})")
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
