"""
Real Hardware & Sketch Engine for Lensetek IoT Studio Plugin.
Uses pyserial for real COM port discovery/monitoring, arduino-cli for real
compilation/flashing, and AST/regex analysis for interactive SVG wiring diagrams.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


BOARD_PROFILES = {
    "esp32": {
        "name": "ESP32 DevKit V1",
        "fqbn": "esp32:esp32:esp32",
        "builtin_led": "2",
        "i2c": ("21", "22"),
        "pins": ["3V3", "EN", "VP/36", "VN/39", "34", "35", "32", "33", "25", "26", "27", "14", "12", "GND", "13",
                 "23", "22", "TX0", "RX0", "21", "19", "18", "5", "17", "16", "4", "2", "15"],
    },
    "esp32s3": {
        "name": "ESP32-S3 DevKitC",
        "fqbn": "esp32:esp32:esp32s3",
        "builtin_led": "48",
        "i2c": ("8", "9"),
        "pins": ["3V3", "RST", "4", "5", "6", "7", "15", "16", "17", "18", "8", "3", "46", "9", "10", "11", "12", "13", "14", "GND",
                 "43/TX", "44/RX", "1", "2", "42", "41", "40", "39", "38", "37", "36", "35", "0", "45", "48", "47", "21", "20", "19"],
    },
    "esp32c3": {
        "name": "ESP32-C3 SuperMini",
        "fqbn": "esp32:esp32:esp32c3",
        "builtin_led": "8",
        "i2c": ("8", "9"),
        "pins": ["5V", "GND", "3V3", "0", "1", "2", "3", "4", "5", "6", "7", "8", "9", "10", "20/RX", "21/TX"],
    },
    "esp8266": {
        "name": "NodeMCU / Wemos D1 (ESP8266)",
        "fqbn": "esp8266:esp8266:nodemcuv2",
        "builtin_led": "D4",
        "i2c": ("D2", "D1"),
        "pins": ["A0", "GND", "VU", "S3", "S2", "S1", "SC", "SO", "SK", "GND2", "3V3", "EN", "RST", "GND3", "VIN",
                 "D0", "D1", "D2", "D3", "D4", "3V3_2", "GND4", "D5", "D6", "D7", "D8", "RX", "TX"],
    },
    "uno": {
        "name": "Arduino Uno R3",
        "fqbn": "arduino:avr:uno",
        "builtin_led": "13",
        "i2c": ("A4", "A5"),
        "pins": ["IOREF", "RESET", "3.3V", "5V", "GND", "VIN", "A0", "A1", "A2", "A3", "A4", "A5",
                 "13", "12", "11", "10", "9", "8", "7", "6", "5", "4", "3", "2", "1/TX", "0/RX"],
    },
    "uno_r4": {
        "name": "Arduino Uno R4 WiFi",
        "fqbn": "arduino:renesas_uno:unor4wifi",
        "builtin_led": "13",
        "i2c": ("A4", "A5"),
        "pins": ["IOREF", "RESET", "3.3V", "5V", "GND", "VIN", "A0", "A1", "A2", "A3", "A4", "A5",
                 "13", "12", "11", "10", "9", "8", "7", "6", "5", "4", "3", "2", "1/TX", "0/RX"],
    },
    "nano": {
        "name": "Arduino Nano",
        "fqbn": "arduino:avr:nano",
        "builtin_led": "D13",
        "i2c": ("A4", "A5"),
        "pins": ["D13", "3V3", "REF", "A0", "A1", "A2", "A3", "A4", "A5", "A6", "A7", "5V", "RST", "GND", "VIN",
                 "D12", "D11", "D10", "D9", "D8", "D7", "D6", "D5", "D4", "D3", "D2", "GND2", "RST2", "RX0", "TX1"],
    },
    "mega": {
        "name": "Arduino Mega 2560",
        "fqbn": "arduino:avr:mega",
        "builtin_led": "13",
        "i2c": ("20", "21"),
        "pins": ["5V", "GND", "A0", "A1", "A2", "A3", "A4", "A5", "A6", "A7", "20/SDA", "21/SCL", "19/RX1", "18/TX1",
                 "13", "12", "11", "10", "9", "8", "7", "6", "5", "4", "3", "2", "1/TX0", "0/RX0"],
    },
    "leonardo": {
        "name": "Arduino Leonardo",
        "fqbn": "arduino:avr:leonardo",
        "builtin_led": "13",
        "i2c": ("2", "3"),
        "pins": ["IOREF", "RESET", "3.3V", "5V", "GND", "VIN", "A0", "A1", "A2", "A3", "A4", "A5",
                 "13", "12", "11", "10", "9", "8", "7", "6", "5", "4", "3/SCL", "2/SDA", "1/TX", "0/RX"],
    },
    "rp2040": {
        "name": "Raspberry Pi Pico (RP2040)",
        "fqbn": "rp2040:rp2040:rpipico",
        "builtin_led": "25",
        "i2c": ("4", "5"),
        "pins": ["0", "1", "GND", "2", "3", "4", "5", "GND2", "6", "7", "8", "9", "GND3", "10", "11", "12", "13", "GND4", "14", "15",
                 "VBUS", "VSYS", "GND5", "3V3", "28/A2", "27/A1", "26/A0", "25", "22", "21", "20", "19", "18", "17", "16"],
    },
    "stm32": {
        "name": "STM32F103C8 (BluePill)",
        "fqbn": "STMicroelectronics:stm32:GenF1",
        "builtin_led": "PC13",
        "i2c": ("PB7", "PB6"),
        "pins": ["VBAT", "PC13", "PC14", "PC15", "PA0", "PA1", "PA2", "PA3", "PA4", "PA5", "PA6", "PA7", "PB0", "PB1", "PB10", "PB11",
                 "3V3", "GND", "5V", "PB9", "PB8", "PB7", "PB6", "PB5", "PB4", "PB3", "PA15", "PA12", "PA11", "PA10", "PA9", "PA8"],
    },
}


def get_toolchain_status() -> Dict[str, Any]:
    serial_ok = False
    try:
        import serial  # noqa: F401
        serial_ok = True
    except ImportError:
        serial_ok = False

    arduino_cli = shutil.which("arduino-cli")
    return {
        "pyserial_available": serial_ok,
        "arduino_cli_available": bool(arduino_cli),
        "arduino_cli_path": arduino_cli or "",
    }


def list_serial_ports() -> List[Dict[str, str]]:
    try:
        from serial.tools import list_ports
        ports = []
        for p in list_ports.comports():
            ports.append({
                "device": p.device,
                "description": p.description or p.device,
                "hwid": p.hwid or "",
            })
        return ports
    except Exception:
        return []


class SerialMonitorManager:
    """Thread-safe real serial port reader/writer."""

    def __init__(self):
        self._lock = threading.Lock()
        self._ser = None
        self._port = ""
        self._baud = 115200
        self._running = False
        self._lines: List[str] = []

    def status(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "connected": self._running and self._ser is not None,
                "port": self._port,
                "baudrate": self._baud,
                "buffer_len": len(self._lines),
            }

    def open_port(self, port: str, baudrate: int = 115200) -> Tuple[bool, str]:
        self.close_port()
        try:
            import serial
        except ImportError:
            return False, "pyserial is not installed (run: pip install pyserial)."

        try:
            ser = serial.Serial(port.strip(), int(baudrate), timeout=0.15)
        except Exception as exc:
            return False, f"Failed to open {port}: {exc}"

        with self._lock:
            self._ser = ser
            self._port = port.strip()
            self._baud = int(baudrate)
            self._running = True
            self._lines.append(f"[CONNECTED] {self._port} @ {self._baud} baud")

        def _reader():
            while True:
                with self._lock:
                    if not self._running or self._ser is None:
                        break
                    s_obj = self._ser
                try:
                    raw = s_obj.readline()
                    if raw:
                        txt = raw.decode("utf-8", errors="replace").rstrip("\r\n")
                        with self._lock:
                            self._lines.append(txt)
                            if len(self._lines) > 500:
                                self._lines = self._lines[-400:]
                except Exception as exc:
                    with self._lock:
                        self._lines.append(f"[SERIAL ERROR] {exc}")
                        self._running = False
                    break
                time.sleep(0.02)

        threading.Thread(target=_reader, daemon=True).start()
        return True, f"Connected to {port} @ {baudrate}"

    def close_port(self):
        with self._lock:
            self._running = False
            if self._ser is not None:
                try:
                    self._ser.close()
                except Exception:
                    pass
                self._ser = None
                self._lines.append("[DISCONNECTED]")

    def send(self, text: str) -> Tuple[bool, str]:
        with self._lock:
            if not self._running or self._ser is None:
                return False, "Serial port is not connected."
            s_obj = self._ser
        try:
            payload = (text.rstrip("\r\n") + "\n").encode("utf-8")
            s_obj.write(payload)
            with self._lock:
                self._lines.append(f"> {text}")
            return True, "Sent"
        except Exception as exc:
            return False, f"Send failed: {exc}"

    def read_lines(self, after: int = 0) -> Dict[str, Any]:
        with self._lock:
            total = len(self._lines)
            slice_lines = self._lines[after:] if after < total else []
            return {
                "connected": self._running and self._ser is not None,
                "port": self._port,
                "lines": slice_lines,
                "next_index": total,
            }


SERIAL_MGR = SerialMonitorManager()


def list_sketch_files(workspace_root: Path) -> List[str]:
    ws = Path(workspace_root).resolve()
    found = []
    skip = {".git", "node_modules", "__pycache__", ".venv", "venv"}
    for p in ws.rglob("*"):
        if any(part in skip for part in p.parts):
            continue
        if p.is_file() and p.suffix.lower() in (".ino", ".cpp", ".c", ".h"):
            found.append(str(p.relative_to(ws)).replace("\\", "/"))
    found.sort()
    return found[:100]


def analyze_sketch_wiring(code_text: str, board: str = "esp32") -> Dict[str, Any]:
    """
    Parse real pin definitions and peripheral calls from Arduino/ESP32 C++ code
    and detect pin conflicts.
    """
    profile = BOARD_PROFILES.get(board, BOARD_PROFILES["esp32"])
    connections: List[Dict[str, str]] = []
    pin_usage: Dict[str, List[str]] = {}

    def _norm_pin(raw_p: str) -> str:
        s = raw_p.strip()
        if s == "LED_BUILTIN":
            return str(profile.get("builtin_led", "2"))
        m_gpio = re.match(r"^GPIO(?:_NUM_)?(\d+)$", s, re.IGNORECASE)
        if m_gpio:
            return m_gpio.group(1)
        return s

    def _add_conn(comp_name: str, pin_str: str, role: str):
        clean_pin = _norm_pin(pin_str)
        if not clean_pin:
            return
        if not any(c["component"] == comp_name and c["pin"] == clean_pin for c in connections):
            connections.append({"component": comp_name, "pin": clean_pin, "role": role})
            pin_usage.setdefault(clean_pin, []).append(comp_name)

    # 1. #define NAME PIN  or  const int NAME = PIN;
    var_to_pin: Dict[str, str] = {"LED_BUILTIN": str(profile.get("builtin_led", "2"))}
    for m in re.finditer(r"#define\s+([A-Za-z_]\w*)\s+(A?\d+|D\d+|GPIO(?:_NUM_)?\d+|P[A-C]\d+|LED_BUILTIN)\b", code_text):
        p_norm = _norm_pin(m.group(2))
        var_to_pin[m.group(1)] = p_norm
        _add_conn(m.group(1), p_norm, "define")

    for m in re.finditer(r"(?:const\s+)?(?:int|uint8_t|byte)\s+([A-Za-z_]\w*)\s*=\s*(A?\d+|D\d+|GPIO(?:_NUM_)?\d+|P[A-C]\d+|LED_BUILTIN)\s*;", code_text):
        p_norm = _norm_pin(m.group(2))
        var_to_pin[m.group(1)] = p_norm
        _add_conn(m.group(1), p_norm, "const")

    # 2. pinMode / digitalWrite / digitalRead / analogRead / analogWrite
    for m in re.finditer(r"(?:pinMode|digitalWrite|digitalRead|analogRead|analogWrite)\s*\(\s*([A-Za-z0-9_]+)\s*(?:,|\))", code_text):
        target = m.group(1)
        resolved = var_to_pin.get(target, _norm_pin(target))
        if re.match(r"^(?:A?\d+|D\d+|P[A-C]\d+)$", resolved):
            _add_conn(target, resolved, "IO")

    # 3. I2C Wire.begin(SDA, SCL) or Wire.begin()
    found_explicit_wire = False
    for m in re.finditer(r"Wire\.begin\s*\(\s*(\d+)\s*,\s*(\d+)\s*\)", code_text):
        found_explicit_wire = True
        _add_conn("I2C_SDA", m.group(1), "I2C")
        _add_conn("I2C_SCL", m.group(2), "I2C")
    if not found_explicit_wire and re.search(r"Wire\.begin\s*\(\s*\)", code_text):
        sda, scl = profile.get("i2c", ("21", "22"))
        _add_conn("I2C_SDA", sda, "I2C")
        _add_conn("I2C_SCL", scl, "I2C")

    # 4. Servo.attach(PIN)
    for m in re.finditer(r"([A-Za-z_]\w*)\.attach\s*\(\s*([A-Za-z0-9_]+)\s*\)", code_text):
        resolved = var_to_pin.get(m.group(2), _norm_pin(m.group(2)))
        _add_conn(f"Servo:{m.group(1)}", resolved, "PWM")

    conflicts = []
    for pin, users in pin_usage.items():
        uniq = list(dict.fromkeys(users))
        if len(uniq) > 1:
            conflicts.append({"pin": pin, "components": uniq})

    return {
        "board": board,
        "board_name": profile["name"],
        "board_pins": profile["pins"],
        "connections": connections,
        "conflicts": conflicts,
    }


def run_arduino_cli(workspace_root: Path, action: str, sketch_rel: str, fqbn: str, port: str = "") -> Dict[str, Any]:
    cli_bin = shutil.which("arduino-cli")
    if not cli_bin:
        return {
            "ok": False,
            "returncode": -1,
            "output": "arduino-cli is not installed or not in PATH.\nInstall from: https://arduino.github.io/arduino-cli/latest/installation/",
        }

    ws = Path(workspace_root).resolve()
    target = (ws / sketch_rel).resolve()
    try:
        target.relative_to(ws)
    except ValueError:
        return {"ok": False, "returncode": -1, "output": "Sketch path outside workspace."}

    if not target.exists():
        return {"ok": False, "returncode": -1, "output": f"Sketch not found: {sketch_rel}"}

    sketch_dir = target.parent if target.is_file() else target
    if action == "compile":
        cmd = [cli_bin, "compile", "--fqbn", fqbn, str(sketch_dir)]
    elif action == "upload":
        if not port:
            return {"ok": False, "returncode": -1, "output": "Select a COM/Serial port before uploading."}
        cmd = [cli_bin, "upload", "-p", port, "--fqbn", fqbn, str(sketch_dir)]
    else:
        return {"ok": False, "returncode": -1, "output": f"Unknown action: {action}"}

    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
        combined = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
        return {"ok": proc.returncode == 0, "returncode": proc.returncode, "output": combined or "(no output)"}
    except Exception as exc:
        return {"ok": False, "returncode": -1, "output": str(exc)}
