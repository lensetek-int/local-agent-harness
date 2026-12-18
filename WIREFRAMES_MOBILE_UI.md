# UI Wireframes & Screen Flows: Lensetek Edge Mobile

> **Design Principle:** *Mobile-View First* (`360–390 px` safe width, anti-overflow), *Thumb-Friendly* (aksi utama di 40% area bawah layar), mendukung lokalisasi **English (Default)** & **Bahasa Indonesia**, serta tema **OLED Pure Black** untuk *Blackout Mode*.  
> **Status:** Wireframes v1.2 (Final Synced with PRD v1.4)  
> **Reference PRD:** [PLAN_MOBILE_APP.md](file:///c:/Users/ACER/Documents/GitHub/local-llm/PLAN_MOBILE_APP.md) (v1.4)

---

## 1. Global App Shell & Navigation Map

```mermaid
flowchart TD
    A["Onboarding & Starter Pack Wizard<br/>(First Launch Only)"] --> B["Main App Shell<br/>(Top Telemetry Pill + 4 Bottom Tabs)"]
    B --> T1["Tab 1: Chat / Ngobrol"]
    B --> T2["Tab 2: Scribe / Catat"]
    B --> T3["Tab 3: Coach / Bahasa"]
    B --> T4["Tab 4: Vault & Survival"]
    B -. "Tap Telemetry Pill" .-> M1["Sheet: Model Hub & QR Pairing"]
    B -. "Tap Gear Icon" .-> M2["Sheet: Settings & Privacy"]
    T1 -. "Sensitive Tool Call" .-> S1["Bottom Sheet: Safety Guard Approval"]
    T4 -. "Toggle Blackout" .-> T4B["Blackout OLED Mode + SOS Tools"]
```

### Anatomi Shell Utama (Hadir di Semua Tab — Aman untuk Layar `360dp`)
```text
+------------------------------------------+
| [🟢 Local • Qwen-1.5B • 🎧]          [⚙] | <-- Compact Telemetry Pill (Tap -> Model Hub)
+------------------------------------------+
|                                          |
|              ACTIVE TAB BODY             |
|         (Scrollable / Responsive)        |
|                                          |
+------------------------------------------+
| 🎙️ Scribe Active (00:12:04)  [⏸️] [⏹️]  | <-- Global Active-Mic Mini-Bar (1-Mic Lock)
+------------------------------------------+
|  💬 Chat   |  🎙️ Scribe |  🗣️ Coach | 🛡️ Vault | <-- 4 Thumb-Friendly Tabs
+------------------------------------------+
```
*(Bahasa UI `[🌐]` berada di Onboarding & Settings agar Top Bar tidak penuh/membingungkan. Jika mic aktif di satu modul lalu user menekan mic di modul lain, muncul dialog konfirmasi 1-tap untuk memindahkan mic.)*

---

## 2. Onboarding & Day-1 Cold Start

Ditampilkan hanya saat pertama kali instalasi. Menjamin fitur *Survival Core* langsung bisa dipakai tanpa menunggu unduhan model.

```text
+------------------------------------------+
|  Lensetek Edge Personal AI               |
|  Language / Bahasa:  (EN) | [ID]         |
+------------------------------------------+
|                                          |
|  [Shield Icon]                           |
|  100% Local. Private. Ready Offline.     |
|                                          |
|  ✓ Survival Core DB Ready (Offline)      |
|  ✓ SOS Tools & GPS Ready                 |
|                                          |
|  +------------------------------------+  |
|  | 📱 Device Scan: RAM 6.0 GB (ARM64) |  |
|  | Recommended: Tier Ringan (1.5B)    |  |
|  | • LLM: Qwen2.5-1.5B Q4 (~1.0 GB)   |  |
|  | • STT: Whisper-Base (~145 MB)      |  |
|  +------------------------------------+  |
|                                          |
|  [ ⚡ 1-Click Setup Assistant (~1.1 GB) ]|
|                                          |
|  [   Skip — Use Survival / Desktop QR  ] |
+------------------------------------------+
```

---

## 3. Tab 1: `Ngobrol` / `Chat` (Teman Ngobrol & Personal Agent)

### A. Tampilan Chat + Collapsible Tool Log + Voice Barge-In
```text
+------------------------------------------+
| [🟢 Local • Qwen-1.5B • 🎧]          [⚙] |
+------------------------------------------+
|                                          |
|  You:                                    |
|  "Tolong cek struk belanja ini dan       |
|   catat pengeluarannya."                 |
|  [🖼️ receipt_photo.jpg]                  |
|                                          |
|  +------------------------------------+  |
|  | ⚙️ Agent Tools (2 steps)      [v]  |  | <-- Collapsible Chip (Default tertutup)
|  |  • vision_ocr(SmolVLM) -> OK       |  |
|  |  • vault_save(note) -> Pending     |  |
|  +------------------------------------+  |
|                                          |
|  Assistant:                              |
|  Total struk Rp 145.000 (Minimarket).    |
|  Mau saya simpan ke catatan keuangan?    |
|                                          |
+------------------------------------------+
|  [📷] [ Ask or speak...      ] [🎙️][➤]   | <-- Hold/Tap Mic untuk Full-Duplex + Barge-in
+------------------------------------------+
|  💬 Chat   |  🎙️ Scribe |  🗣️ Coach | 🛡️ Vault |
+------------------------------------------+
```

### B. Full-Screen Hands-Free Voice Companion Mode
Dibuka saat mengetuk tombol voice/headset di Tab Chat untuk pemakaian sambil berjalan atau menyetir.
```text
+------------------------------------------+
|  Teman Ngobrol • Hands-Free         [✕] |
+------------------------------------------+
|                                          |
|             ( ( (  🎙️  ) ) )             |
|                                          |
|       Status: SPEAKING (Barge-In On)     |
|     "Bicara kapan saja untuk menyela"    |
|                                          |
|  "Jadwal rapat Anda besok jam 09.00..."  |
|                                          |
|  [   🔇 Mute Mic   ]  [  ✕ Akhiri Suara  ]|
+------------------------------------------+
```

### C. Live Camera & Smart Glasses Vision Mode
Dibuka saat mengetuk ikon `[📷]` atau `[👓]` di Tab Chat, Language Coach (terjemahan menu/rambu), maupun Survival Mode (panduan perbaikan/P3K *hands-free*).
```text
+------------------------------------------+
|  Live Vision  [📱 Phone] [👓 Glasses] [✕]| <-- VisualInputSource Switcher
+------------------------------------------+
|                                          |
|      [   LIVE CAMERA / GLASSES FEED  ]   |
|      [   30 FPS Viewfinder / MJPEG   ]   |
|                                          |
|  ┌────────────────────────────────────┐  |
|  │ 🔍 OCR: "DANGER HIGH VOLTAGE 24V"  │  | <-- Fast Local OCR (< 30ms)
|  └────────────────────────────────────┘  |
|                                          |
|  Mode: ( Voice-Triggered ) | [Continuous]| <-- Keyframe Sampling Mode
|  Assistant: "Ini terminal aki 24V,       |
|  pastikan sekring dilepas dulu..."       |
|                                          |
|  [ 📸 Snap ]  [ 🎙️ Tanya Sambil Tatap ] |
+------------------------------------------+
```

---

### D. Bottom Sheet: Safety Guard Confirmation
Muncul setiap kali agent ingin melakukan aksi sensitif (kirim pesan, tulis kalender, akses file).
```text
+------------------------------------------+
|            ⚠️ Action Approval            |
+------------------------------------------+
|  Tool: Draft WhatsApp Message            |
|  To:   Budi (Contacts)                   |
|  Text: "Oke, saya berangkat jam 8 ya."   |
|                                          |
|  [ ✕ Cancel ]        [ ✓ Open & Send ]   |
+------------------------------------------+
```

---

## 4. Tab 2: `Catat` / `Scribe` (Tukang Catat Senyap)

### A. State Idle / Riwayat Catatan
```text
+------------------------------------------+
| [🟢 Local • Ready]                   [⚙] |
+------------------------------------------+
|  Recent Scribe Sessions                  |
|  +------------------------------------+  |
|  | 📝 Rapat Proyek Senin    (24m) [>] |  |
|  | 📝 Kuliah Sistem Tertanam (50m) [>] |  |
|  +------------------------------------+  |
|                                          |
|  ℹ️ Pastikan pihak terkait tahu sesi     |
|     ini dicatat secara lokal (offline).  |
|                                          |
|  [       🔴 Mulai Catat (Silent)       ] |
+------------------------------------------+
|  💬 Chat   |  🎙️ Scribe |  🗣️ Coach | 🛡️ Vault |
+------------------------------------------+
```

### B. State Sedang Merekam (Deferred LLM = Hemat Baterai & RAM)
```text
+------------------------------------------+
| [🎙️ Recording | ~200MB RAM | TTS OFF] [⚙] |
+------------------------------------------+
|  Session: Rapat Proyek Senin   00:24:18  |
|  [ ▁▂▃▅▇▅▃▂▁▂▃▅  VAD Active ]            |
|                                          |
|  +------------------------------------+  |
|  | Live Raw Transcript (Auto-Saved):  |  |
|  | "...deadline desain UI hari Kamis, |  |
|  |  nanti Andi yang handle testing    |  |
|  |  di HP Android..."                 |  |
|  +------------------------------------+  |
|                                          |
|  ℹ️ LLM unloaded during recording to     |
|     save battery (< 6%/hr).              |
|                                          |
|  [ ⏸️ Pause Mic ]   [ ⏹️ Stop & Summarize ]|
+------------------------------------------+
|  💬 Chat   |  🎙️ Scribe |  🗣️ Coach | 🛡️ Vault |
+------------------------------------------+
```
*(Jika ada telepon/WA masuk, banner merah tipis muncul di atas: `📞 PAUSED_BY_CALL — Transcript auto-saved to Vault`)*

### C. State Hasil Ringkasan (*Post-Session*)
```text
+------------------------------------------+
|  ← Rapat Proyek Senin (24m)       [Export]|
+------------------------------------------+
|  📌 Key Points                           |
|  • Finalisasi wireframe mobile hari ini  |
|  • Build APK tanpa Android Studio        |
|                                          |
|  ✅ Action Items                         |
|  [ ] Andi: Testing APK di device (Kamis) |
|      [ + Add to Calendar ]               |
|                                          |
|  ⚖️ Decisions                            |
|  • Pakai Flutter + Shared C++ FFI        |
+------------------------------------------+
```

---

## 5. Tab 3: `Bahasa` / `Coach` (Ambient Bilingual Coach)

### A. State Idle / Pengaturan Coach
```text
+------------------------------------------+
| [🟢 Local • Qwen-0.5B • 🎧]          [⚙] |
+------------------------------------------+
|  Learning Pair: [ Indonesia → English ]  | <-- Terpisah dari bahasa UI!
|  Cadence (Frekuensi Bisikan):            |
|  ( Jarang ) ---●--- ( Seimbang ) - (Aktif)|
|  Owner Voice Filter: [✓ Enrolled (5s)]   |
|                                          |
|  [     ▶️ Mulai Ambient Coach          ] |
|  [     📖 Today's Phrasebook (12)      ] |
+------------------------------------------+
|  💬 Chat   |  🎙️ Scribe |  🗣️ Coach | 🛡️ Vault |
+------------------------------------------+
```

### B. Live Ambient Coach Screen
```text
+------------------------------------------+
| [🗣️ Ambient Coach | 🎧 Split-Audio]   [⚙] |
+------------------------------------------+
|  Learning Pair: [ Indonesia → English ]  | <-- Terpisah dari bahasa UI!
|  Routing: Internal Mic -> Earbuds (A2DP) |
|  Owner Voice Filter: [✓ Active]          |
|                                          |
|  +------------------------------------+  |
|  | STATE: AWAITING_ECHO (6s left)     |  |
|  |                                    |  |
|  | You said (ID):                     |  |
|  | "Eh nanti kabarin ya kalau nyampe" |  |
|  |                                    |  |
|  | Whispered (EN):                    |  |
|  | 🔊 "Let me know once you get there"|  |
|  |                                    |  |
|  | [⏳ Listening for your echo...]    |  |
|  +------------------------------------+  |
|                                          |
|  [ ⏸️ Pause Coach ] [👓] [📖 Phrasebook] | <-- [👓] = Visual Menu/Sign Translation
+------------------------------------------+
|  💬 Chat   |  🎙️ Scribe |  🗣️ Coach | 🛡️ Vault |
+------------------------------------------+
```

### C. Silent Visual Fallback (Notifikasi / Lockscreen saat Tanpa Earbuds)
```text
+------------------------------------------+
| 🗣️ Lensetek Coach • Tap to practice      |
| "Let me know once you get there."        |
| (From: "nanti kabarin ya kalau nyampe")  |
+------------------------------------------+
```

### D. Auto-Phrasebook Harian (`📖 Phrasebook`)
```text
+------------------------------------------+
|  ← Today's Real-Life Phrasebook          |
+------------------------------------------+
|  [All]  [Practiced (7)]  [Mastered (5)]  |
+------------------------------------------+
|  "Let me know once you get there."       |
|  Context: Chatting with friend • 14:20   |
|  Status: [✓ Practiced]          [🔊 Play]|
+------------------------------------------+
|  "Could you send me the invoice?"        |
|  Context: Initiated in EN • 10:05        |
|  Status: [★ Mastered]           [🔊 Play]|
+------------------------------------------+
```

---

## 6. Tab 4: `Vault & Survival` (Personal RAG + Blackout Mode)

### A. Mode Normal: Personal Vault (Encrypted SQLCipher)
```text
+------------------------------------------+
| [🛡️ Vault (Encrypted)] [🚨 Blackout Mode]| <-- Switcher cepat
+------------------------------------------+
|  [ 🔍 Search notes, PDFs, transcripts... ]|
|                                          |
|  +------------------------------------+  |
|  | 📄 sop_kantor_2026.pdf   (142 chunks) |
|  | 📝 Rapat Proyek Senin    (Today)      |
|  | 📝 Catatan Keuangan      (Yesterday)  |
|  +------------------------------------+  |
|                                          |
|  [ + Import PDF / DOCX / TXT ]           |
|  [ 🔄 Sync with Desktop Vault ]          |
+------------------------------------------+
|  💬 Chat   |  🎙️ Scribe |  🗣️ Coach | 🛡️ Vault |
+------------------------------------------+
```

### B. Mode Darurat: `Blackout / Survival Mode` (OLED Pure Black `#000000`)
```text
+------------------------------------------+
| 🚨 BLACKOUT | 🔋 Pure RAG (LLM OFF)  [✕] | <-- Toggle Pure RAG vs 0.5B + Exit
+------------------------------------------+
|  [ 🔍 Search survival guide (offline)... ]|
|                                          |
|  [💧 Air] [🩹 Medis] [⚡ Energi] [🏕️ Pangan]|
|                                          |
|  +------------------------------------+  |
|  | 📖 Source: wilderness_aid.md §4.2  |  |
|  | Oralit Darurat (1 Liter Air Matang)|  |
|  | • 6 sendok teh rata gula pasir     |  |
|  | • 1/2 sendok teh rata garam        |  |
|  | ⚠️ Disclaimer: Panduan darurat     |  |
|  | lapangan, bukan pengganti medis.   |  |
|  +------------------------------------+  |
|                                          |
|  +------------------------------------+  |
|  | 📍 GPS: -6.2088, 106.8456          |  |
|  |     [ 📋 Copy ]   [ ✉️ Send SMS ]  |  | <-- SMS 2G fallback saat 4G mati
|  +------------------------------------+  |
|  [ 🔦 Morse SOS ] [ 📢 Whistle ] [ 👓 ]  | <-- [👓] = Hands-Free Survival Vision
+------------------------------------------+
```
*(Saat `[📢 SAR Whistle]` aktif, muncul tombol panik besar di bawah: `[ 🔊 WHISTLE ACTIVE — TAP TO STOP ]`)*

---

## 7. Modal Sheet: Model Hub & Desktop QR Pairing

Dibuka dengan mengetuk **Top Telemetry Pill**.

```text
+------------------------------------------+
|  Model Hub & Connection              [✕] |
|  ( On-Device Models ) | [ Desktop QR ]   |
+------------------------------------------+
|  Slot: [ LLM ] [ Voice ] [ Vision/Omni ] |
|  Voice: ( Modular ) | [ Omni S2S ]       | <-- Voice Pipeline Switcher
|  Backend: [Auto] [CPU Only] [GPU Vulkan] |
|  Device Free RAM: 3.8 GB                 |
+------------------------------------------+
|  [ 🔍 Search Hugging Face GGUF / ONNX... ]|
|  ⭐ Preset: [ Indo Fast ] [ EN Natural ] | <-- Curated 1-Tap Presets
|                                          |
|  +------------------------------------+  |
|  | Downloading: whisper-base-q5.bin   |  | <-- Active Download Card
|  | [██████████░░░░░] 68%  [⏸️] [✕]   |  |
|  +------------------------------------+  |
|  +------------------------------------+  |
|  | SmolVLM-500M + mmproj (Atomic Pair)|  | <-- Unduh berpasangan otomatis
|  | Size: 450 MB   | [🟢 Aman / Safe]   |  |
|  | [ ⏏️ Unload RAM ]   [ 🗑️ Delete ]  |  | <-- Unload ≠ Delete
|  +------------------------------------+  |
|  +------------------------------------+  |
|  | qwen2.5-1.5b-instruct-q4_k_m.gguf  |  |
|  | Size: 1.05 GB  | [🟢 Aman / Safe]   |  |
|  | [ ⬇️ Download (SHA256) ]            |  |
|  +------------------------------------+  |
+------------------------------------------+
```

### Sub-Tab: `Desktop QR` (Companion Mode + Tailscale Manual Fallback)
```text
+------------------------------------------+
|  Desktop Companion Pairing           [✕] |
+------------------------------------------+
|                                          |
|        +------------------------+        |
|        |   [ 📷 QR SCANNER ]    |        |
|        |  Scan QR from app.py   |        |
|        +------------------------+        |
|                                          |
|  [ ⌨️ Enter IP & 6-Digit Code Manually ] | <-- Fallback untuk Tailscale/Remote
|                                          |
|  Paired Server: http://192.168.1.10:3000 |
|  Token: Stored in Keystore (Valid)       |
|                                          |
|  [ 🔄 Switch to Desktop ]  [ 🚫 Revoke ] |
+------------------------------------------+
```

---

## 8. Sheet: Settings & Privacy

```text
+------------------------------------------+
|  Settings & Privacy                  [✕] |
+------------------------------------------+
|  🌐 App UI Language   [ English (Default) ▾] |
|     Options: English / Bahasa Indonesia  |
|                                          |
|  🎙️ Voice Enrollment  [ Re-record (5s) ] |
|  👓 Smart Glasses     [ Pair UVC / BLE ] |
|  🔋 Battery Exemption [ ✓ Granted ]      |
|  🔑 HF Token (Gated)  [ Set in Keystore ]|
|  📦 Model Backup      [ Excluded (Safe) ]|
+------------------------------------------+
```

---

## 9. OS System Surfaces (Lockscreen & Background)

### A. Android Persistent Notification (`FOREGROUND_SERVICE_MICROPHONE`)
```text
+------------------------------------------+
| ⚡ Lensetek Edge • Ambient Coach Active  |
| Listening (ID → EN) • Earbuds Connected  |
| [ ⏸️ Pause Mic ]          [ ⏹️ Stop ]    |
+------------------------------------------+
```

### B. iOS Dynamic Island / Live Activity
```text
+------------------------------------------+
| ( 🎙️ Lensetek • 00:12:04        [⏹️] )   |
+------------------------------------------+
```
