"""
WebUI HTTP API Router for Lensetek IoT Studio Plugin (/api/plugin/iot-studio/*).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Tuple

import iot_engine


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
                "language": str(getattr(state, "language", "en") or "en"),
                "toolchain": iot_engine.get_toolchain_status(),
                "ports": iot_engine.list_serial_ports(),
                "sketches": iot_engine.list_sketch_files(ws),
                "serial": iot_engine.SERIAL_MGR.status(),
                "boards": {k: {"name": v["name"], "fqbn": v["fqbn"]} for k, v in iot_engine.BOARD_PROFILES.items()},
            }

        if sub == "file":
            rel = (query.get("path") or [""])[0].strip()
            if not rel:
                return 400, {"error": "Missing path"}
            target = (ws / rel).resolve()
            try:
                target.relative_to(ws)
            except ValueError:
                return 403, {"error": "Access denied outside workspace"}
            if not target.exists() or not target.is_file():
                return 404, {"error": "Sketch file not found"}
            return 200, {"path": rel, "content": target.read_text(encoding="utf-8", errors="replace")}

        if sub == "serial/read":
            after = int((query.get("after") or ["0"])[0] or 0)
            return 200, iot_engine.SERIAL_MGR.read_lines(after=after)

        return 404, {"error": f"Unknown GET endpoint: {sub}"}

    if method == "POST":
        if sub == "file/save":
            rel = str(body.get("path", "")).strip()
            content = str(body.get("content", ""))
            if not rel:
                return 400, {"error": "Missing path"}
            target = (ws / rel).resolve()
            try:
                target.relative_to(ws)
            except ValueError:
                return 403, {"error": "Access denied outside workspace"}
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
            return 200, {"ok": True, "path": rel}

        if sub == "file/delete":
            rel = str(body.get("path", "")).strip()
            if not rel:
                return 400, {"error": "Missing path"}
            target = (ws / rel).resolve()
            try:
                target.relative_to(ws)
            except ValueError:
                return 403, {"error": "Access denied outside workspace"}
            if not target.exists() or not target.is_file():
                return 404, {"error": "File not found"}
            target.unlink()
            return 200, {"ok": True, "path": rel}

        if sub == "wiring/analyze":
            code = str(body.get("code", ""))
            board = str(body.get("board", "esp32"))
            return 200, {"ok": True, "wiring": iot_engine.analyze_sketch_wiring(code, board=board)}

        if sub in ("compile", "upload"):
            sketch = str(body.get("sketch", "")).strip()
            board = str(body.get("board", "esp32"))
            fqbn = iot_engine.BOARD_PROFILES.get(board, iot_engine.BOARD_PROFILES["esp32"])["fqbn"]
            port = str(body.get("port", "")).strip()
            res = iot_engine.run_arduino_cli(ws, sub, sketch, fqbn, port=port)
            return 200, res

        if sub == "serial/open":
            port = str(body.get("port", "")).strip()
            baud = int(body.get("baudrate", 115200) or 115200)
            ok, msg = iot_engine.SERIAL_MGR.open_port(port, baud)
            return (200 if ok else 400), {"ok": ok, "message": msg}

        if sub == "serial/close":
            iot_engine.SERIAL_MGR.close_port()
            return 200, {"ok": True}

        if sub == "serial/send":
            txt = str(body.get("text", ""))
            ok, msg = iot_engine.SERIAL_MGR.send(txt)
            return (200 if ok else 400), {"ok": ok, "message": msg}

        if sub == "ai/chat":
            import json
            import re
            import urllib.request

            prompt = str(body.get("prompt", "")).strip()
            mode = str(body.get("mode", "auto") or "auto").strip().lower()
            if mode not in ("auto", "explain", "execute"):
                mode = "auto"
            code = str(body.get("code", ""))
            board = str(body.get("board", "esp32"))
            compile_out = str(body.get("compile_output", ""))[-1500:]
            serial_out = str(body.get("serial_output", ""))[-1000:]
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

                if mode == "explain":
                    sys_prompt = (
                        f"You are an embedded IoT & microcontroller AI teacher (Arduino, ESP32, STM32, MicroPython). "
                        f"MODE: EXPLAIN ONLY. Do NOT output full replacement ```cpp``` sketch blocks. "
                        f"Explain clearly in {lang_name} how the current sketch works, pin/wiring logic, sensor behavior, "
                        f"or the root cause of any compiler/serial error."
                    )
                else:
                    mode_note = (
                        " MODE: EXECUTE — Provide complete, ready-to-compile sketch code in a ```cpp ... ``` block."
                        if mode == "execute"
                        else " When providing full or updated sketch code, wrap it in a ```cpp ... ``` block."
                    )
                    sys_prompt = (
                        f"You are an embedded IoT & microcontroller AI engineer (Arduino, ESP32, STM32, MicroPython). "
                        f"Help the user generate firmware code, debug compiler/serial errors, and design pin wiring.{mode_note} "
                        f"Respond clearly in {lang_name}."
                    )
                ctx_msg = (
                    f"Target Board: {board}\n"
                    f"Current Sketch:\n```cpp\n{code[:4000]}\n```\n"
                    f"Recent Compiler Output:\n{compile_out}\n"
                    f"Recent Serial Output:\n{serial_out}"
                )
                messages = [{"role": "system", "content": sys_prompt}, {"role": "user", "content": ctx_msg}]
                for h in history[-6:]:
                    if isinstance(h, dict) and h.get("role") in ("user", "assistant") and h.get("content"):
                        messages.append({"role": h["role"], "content": str(h["content"])[:2000]})
                messages.append({"role": "user", "content": prompt})

                payload = {"model": model_name, "messages": messages, "temperature": 0.25, "max_tokens": 1600}
                req = urllib.request.Request(
                    f"{base_url}/v1/chat/completions",
                    data=json.dumps(payload).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=90) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                    reply = data["choices"][0]["message"]["content"]
                extracted_code = ""
                if mode != "explain":
                    m = re.search(r"```(?:cpp|c\+\+|ino|arduino|python)?\s*([\s\S]*?)```", reply, re.IGNORECASE)
                    extracted_code = m.group(1).strip() if m else ""
                return 200, {"ok": True, "reply": reply, "code": extracted_code}
            except Exception as exc:
                return 500, {"error": f"IoT AI error: {exc}"}

    return 404, {"error": f"Unknown endpoint: {method} {sub}"}
