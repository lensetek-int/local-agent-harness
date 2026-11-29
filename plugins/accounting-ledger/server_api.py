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

import accounting_engine
import excel_io
import ledger_db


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
    """Delegate ledger audit to principled accounting_engine."""
    accounts = ledger_db.list_accounts(ws)
    mapping = ledger_db.get_company_account_mapping(ws)
    journals = ledger_db.list_journals(ws)
    reports = ledger_db.get_financial_statements(ws)
    return accounting_engine.audit_ledger(journals, accounts, mapping, reports, today_str)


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
                "account_mapping": ledger_db.get_company_account_mapping(ws),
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
            s_date = (query.get("start_date") or [""])[0].strip()
            e_date = (query.get("end_date") or [""])[0].strip()
            return 200, {"reports": ledger_db.get_financial_statements(ws, start_date=s_date, end_date=e_date)}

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

        if sub == "journals/post_batch":
            try:
                entries = body.get("entries") or []
                if not isinstance(entries, list) or not entries:
                    return 400, {"error": "entries list is required"}
                posted = []
                for item in entries:
                    if not isinstance(item, dict):
                        continue
                    ent = ledger_db.create_journal_entry(
                        ws,
                        entry_date=str(item.get("entry_date", "")),
                        description=str(item.get("description", "")),
                        lines=item.get("lines", []),
                        journal_type=str(item.get("journal_type", "general")),
                        ref_no=str(item.get("ref_no", "")),
                    )
                    posted.append(ent)
                return 200, {"ok": True, "posted_count": len(posted), "entries": posted}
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
                    coa_profile=str(body.get("coa_profile", "service")),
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
                    account_mapping=body.get("account_mapping") if isinstance(body.get("account_mapping"), dict) else None,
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

        if sub == "company/delete":
            try:
                deleted = ledger_db.delete_company(ws, str(body.get("id", "")))
                return 200, {
                    "ok": True,
                    "deleted": deleted,
                    "company": ledger_db.get_active_company(ws),
                    "companies": ledger_db.list_companies(ws),
                }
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
            if mode == "auto" and accounting_engine.is_question_intent(prompt):
                mode = "explain"
            history = body.get("history") or []
            if not prompt:
                return 400, {"error": "Prompt is required"}
            try:
                import time as _time
                today_str = _time.strftime("%Y-%m-%d")
                accounts = ledger_db.list_accounts(ws)
                mapping = ledger_db.get_company_account_mapping(ws)
                lang = accounting_engine.detect_response_language(prompt, str(getattr(state, "language", "en") or "en"))

                auto_post = bool(body.get("auto_post", False))
                det_drafts = [] if mode == "explain" else accounting_engine.parse_text_to_drafts(prompt, today_str, accounts, mapping)
                if det_drafts and not auto_post:
                    reply = (
                        f"Disiapkan {len(det_drafts)} draft jurnal sesuai aturan akuntansi. Silakan periksa lalu klik **Post**:"
                        if lang == "id"
                        else f"Prepared {len(det_drafts)} validated journal draft(s). Review and click **Post**:"
                    )
                    return 200, {"ok": True, "reply": reply, "drafts": det_drafts, "mutated": False, "action_note": ""}

                if not state.server_mgr.is_healthy() and state.model_name:
                    import config
                    state.server_mgr.start(state.model_name, loras=config.get_active_loras())
                base_url = f"http://127.0.0.1:{state.llama_port}"
                model_name = Path(state.model_name).name if state.model_name else "local-model"
                lang_map = {
                    "id": "Indonesian (Bahasa Indonesia)", "cn": "Simplified Chinese",
                    "ja": "Japanese", "ko": "Korean", "es": "Spanish",
                    "fr": "French", "de": "German", "ar": "Arabic", "en": "English",
                }
                lang_name = lang_map.get(lang, "English")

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

                if det_drafts and auto_post:
                    actions = [{"action": "add_journal", **d} for d in det_drafts]
                    reply = (
                        f"Dicatat {len(det_drafts)} transaksi secara terpisah sesuai aturan akuntansi:"
                        if lang == "id"
                        else f"Recorded {len(det_drafts)} separate journal entries using accounting business rules:"
                    )
                else:
                    reply = _call_llm(messages)
                    allow_llm_actions = (mode == "execute") or bool(accounting_engine._MUTATION_CMD_RE.search(prompt))
                    actions = _extract_actions(reply) if (mode != "explain" and allow_llm_actions) else []
                mutated = False
                drafts: list[Dict[str, Any]] = []
                notes = []
                read_contents = []

                for act in actions:
                    aname = act.get("action")
                    try:
                        if aname == "add_journal":
                            norm = accounting_engine.normalize_journal_for_autofix(act, accounts, mapping, today_str)
                            errs = accounting_engine.validate_journal_entry(accounts, norm["entry_date"], norm["journal_type"], norm["lines"], mapping)
                            if errs:
                                notes.append(f"Skipped invalid journal: {'; '.join(errs)}")
                            elif not auto_post and mode != "execute":
                                drafts.append(norm)
                            else:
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
                            norm = accounting_engine.normalize_journal_for_autofix(act, accounts, mapping, today_str)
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
                            norm2 = accounting_engine.normalize_journal_for_autofix(act2, accounts, mapping, today_str)
                            entry = ledger_db.create_journal_entry(
                                ws,
                                entry_date=norm2["entry_date"],
                                description=norm2["description"],
                                lines=norm2["lines"],
                                journal_type=norm2["journal_type"],
                                ref_no=str(norm2.get("ref_no", "")),
                            )
                            mutated = True
                            notes.append(f"✓ Posted Journal #{entry.get('id')} ({entry.get('description')})")

                action_note = " | ".join(notes)
                return 200, {"ok": True, "reply": reply, "drafts": drafts, "mutated": mutated, "action_note": action_note}
            except Exception as exc:
                return 500, {"error": f"Accounting AI error: {exc}"}

    return 404, {"error": f"Unknown endpoint: {method} {sub}"}
