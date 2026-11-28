"""
WebUI HTTP API Router for Lensetek Trading Desk Plugin (/api/plugin/trading-desk/*).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Tuple

import trading_engine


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
        if sub in ("", "status"):
            return 200, {
                "watchlist": trading_engine.list_watchlist(ws),
                "trades": trading_engine.list_trades(ws),
            }

        if sub == "quote":
            sym = (query.get("symbol") or [""])[0].strip()
            iv = (query.get("interval") or ["1d"])[0].strip()
            rng = (query.get("range") or ["3mo"])[0].strip()
            if not sym:
                return 400, {"error": "Missing symbol"}
            try:
                data = trading_engine.fetch_market_analysis(sym, interval=iv, range_str=rng)
                return 200, {"ok": True, "market": data}
            except Exception as exc:
                return 400, {"ok": False, "error": str(exc)}

        if sub == "search":
            q = (query.get("q") or [""])[0].strip()
            return 200, {"ok": True, "results": trading_engine.search_symbols(q)}

        return 404, {"error": f"Unknown GET endpoint: {sub}"}

    if method == "POST":
        if sub == "watchlist/add":
            try:
                wl = trading_engine.add_watchlist(ws, str(body.get("symbol", "")), str(body.get("label", "")))
                return 200, {"ok": True, "watchlist": wl}
            except Exception as exc:
                return 400, {"error": str(exc)}

        if sub == "watchlist/remove":
            wl = trading_engine.remove_watchlist(ws, str(body.get("symbol", "")))
            return 200, {"ok": True, "watchlist": wl}

        if sub == "trades/add":
            try:
                tr = trading_engine.add_trade(
                    ws,
                    symbol=str(body.get("symbol", "")),
                    side=str(body.get("side", "BUY")),
                    entry_price=float(body.get("entry_price", 0) or 0),
                    qty=float(body.get("qty", 0) or 0),
                    stop_loss=float(body.get("stop_loss", 0) or 0),
                    take_profit=float(body.get("take_profit", 0) or 0),
                    notes=str(body.get("notes", "")),
                )
                return 200, {"ok": True, "trade": tr, "trades": trading_engine.list_trades(ws)}
            except Exception as exc:
                return 400, {"error": str(exc)}

        if sub == "trades/close":
            tid = int(body.get("trade_id", 0) or 0)
            ex_p = float(body.get("exit_price", 0) or 0)
            ok = trading_engine.close_trade(ws, tid, ex_p)
            return 200, {"ok": ok, "trades": trading_engine.list_trades(ws)}

        if sub == "trades/delete":
            tid = int(body.get("trade_id", 0) or 0)
            ok = trading_engine.delete_trade(ws, tid)
            return 200, {"ok": ok, "trades": trading_engine.list_trades(ws)}

        if sub == "ai/chat":
            import json
            import re
            import urllib.request

            prompt = str(body.get("prompt", "")).strip()
            market = body.get("market") or {}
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

                trades = trading_engine.list_trades(ws)
                sys_prompt = (
                    f"You are an expert Quantitative Trading Analyst & Trade Journal Assistant.\n"
                    f"If the user asks to log/add a trade, close a trade, delete a trade, or add a symbol to watchlist, output a JSON action block:\n"
                    f"```json\n{{\"action\": \"add_trade\", \"symbol\": \"BTCUSDT\", \"side\": \"BUY\", \"entry_price\": 95000, \"qty\": 0.1, \"stop_loss\": 92000, \"take_profit\": 102000, \"notes\": \"...\"}}\n```\n"
                    f"Or `{{\"action\": \"close_trade\", \"trade_id\": 1, \"exit_price\": 98000}}` or `{{\"action\": \"delete_trade\", \"trade_id\": 1}}`.\n"
                    f"Respond clearly in {lang_name}."
                )
                ctx_msg = (
                    f"Active Market Summary: {json.dumps({k: v for k, v in market.items() if k in ('symbol', 'source', 'currency', 'indicators')}, ensure_ascii=False)}\n"
                    f"Trade Journal ({len(trades)} trades): {json.dumps(trades[:15], ensure_ascii=False)}"
                )
                messages = [{"role": "system", "content": sys_prompt}, {"role": "user", "content": ctx_msg}]
                for h in history[-6:]:
                    if isinstance(h, dict) and h.get("role") in ("user", "assistant") and h.get("content"):
                        messages.append({"role": h["role"], "content": str(h["content"])[:1800]})
                messages.append({"role": "user", "content": prompt})

                payload = {"model": model_name, "messages": messages, "temperature": 0.25, "max_tokens": 1400}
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
                        if aname == "add_trade":
                            tr = trading_engine.add_trade(
                                ws,
                                symbol=str(act.get("symbol", "")),
                                side=str(act.get("side", "BUY")),
                                entry_price=float(act.get("entry_price", 0) or 0),
                                qty=float(act.get("qty", 0) or 0),
                                stop_loss=float(act.get("stop_loss", 0) or 0),
                                take_profit=float(act.get("take_profit", 0) or 0),
                                notes=str(act.get("notes", "")),
                            )
                            mutated = True
                            action_note = f"✓ Logged {tr.get('side')} {tr.get('symbol')} #{tr.get('id')}"
                        elif aname == "close_trade":
                            ok = trading_engine.close_trade(ws, int(act.get("trade_id", 0) or 0), float(act.get("exit_price", 0) or 0))
                            mutated = ok
                            action_note = "✓ Trade closed" if ok else "Trade not found"
                        elif aname == "delete_trade":
                            ok = trading_engine.delete_trade(ws, int(act.get("trade_id", 0) or 0))
                            mutated = ok
                            action_note = "✓ Trade deleted" if ok else "Trade not found"
                    except Exception as act_exc:
                        action_note = f"Action error: {act_exc}"

                return 200, {"ok": True, "reply": reply, "mutated": mutated, "action_note": action_note}
            except Exception as exc:
                return 500, {"error": f"Trading AI error: {exc}"}

    return 404, {"error": f"Unknown endpoint: {method} {sub}"}
