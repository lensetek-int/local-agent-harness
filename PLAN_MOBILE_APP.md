# PRD & Architecture Blueprint: Lensetek Edge Mobile (Personal AI Assistant)

> **Status:** Final Locked v1.5 (Aligned with Base Repo `mobile-lensetek-ai-agent`)  
> **Base Repository:** [mobile-lensetek-ai-agent](file:///c:/Users/ACER/Documents/GitHub/mobile-lensetek-ai-agent/README.md) (`https://github.com/lensetek-int/mobile-lensetek-ai-agent`)  
> **Target Platforms:** Android (Primary, Full Background Capabilities) & iOS (Cross-Platform Launch)  
> **Tech Stack:** Flutter (Dart) + `llama_cpp_dart` / `sherpa_onnx` / `flutter_gemma` + Thin Native Bridge (Kotlin / Swift)  
> **Related Desktop Repo:** [README.md](file:///c:/Users/ACER/Documents/GitHub/local-llm/README.md) (`app.py`, `cli-agent/`, `rag_engine.py`, `safety_guard.py`)

---

## 1. Product Vision & Positioning

**Lensetek Edge Mobile** mengadaptasi kemampuan **Lensetek Edge AI Agent Harness** dari desktop ke perangkat mobile sebagai **Ambient Personal AI Assistant** yang bekerja 100% lokal (*air-gapped* / *privacy-first*), sekaligus mendukung **Companion Mode** ke server desktop (`app.py` `/v1/chat/completions`).

Aplikasi ini dirancang bukan sekadar chatbot, melainkan asisten harian yang menyatu dengan aktivitas pengguna melalui **3 Modul Unggulan** di atas satu mesin audio-AI terpadu.

---

## 2. Arsitektur Teknologi (*Tech Stack*)

| Lapisan | Teknologi | Peran & Tanggung Jawab |
| :--- | :--- | :--- |
| **UI & App Logic (Shared)** | **Flutter (Dart)** | Antarmuka *mobile-view first*, *state management*, HF Model Hub UI, Phrasebook, Catatan, SQLite RAG UI (berbasis `lib/app.dart` & `lib/features/`). |
| **Core AI Engine (On-Device)** | **`llama_cpp_dart` + `sherpa_onnx` + `flutter_gemma` + `Silero VAD` + ML Kit OCR** | Sudah teruji di base repo (`16 KB page aligned`): GGUF + `mtmd` Vision (`llama_cpp_dart`), Whisper STT & Kokoro TTS (`sherpa_onnx`), MediaPipe `.task` (`flutter_gemma`), ditambah *Silero VAD* & *Audio Ring Buffer* untuk mode *ambient*. |
| **Hardware & OS Bridge (Thin Native)** | **Kotlin (Android)** & **Swift (iOS)** via `MethodChannel` / `EventChannel` | `Foreground Service` (Android), `AVAudioSession` (iOS), deteksi *Bluetooth Earbuds* + *Proximity Sensor*, *Audio Ducking*, pembacaan RAM & suhu perangkat secara *real-time*, *Quick Settings Tile*. |
| **Local Storage & Security** | **SQLite (`sqlite3_flutter_libs` + `FTS5` + SQLCipher)** + **Android Keystore / iOS Keychain** | Memisahkan **`personal_vault.db`** (terenkripsi SQLCipher untuk catatan, transkrip, memori) dari **`survival_core.db`** (*read-only* instan), port *bit-exact* hash 256-dimensi `EdgeRAG`, serta enkripsi kredensial di Keystore/Keychain. |

### Akselerasi Hardware per Platform, Isolasi Build & Adaptive CPU Fallback
* **Android (64-Bit Only `arm64-v8a`):** CPU ARM64 NEON/DotProd (fondasi universal untuk semua HP) + GPU **Vulkan / OpenCL** opsional (via Android NDK `.so`). Target 32-bit (`armeabi-v7a`) ditiadakan.
* **iOS:** Apple Silicon + **Apple Metal** (via `.xcframework`).
* **Isolasi Simbol `ggml`:** `llama.cpp` dan `whisper.cpp` dikompilasi sebagai library terpisah (`libllama_wrapper.so` & `libwhisper_wrapper.so`) dengan flag CMake **`-fvisibility=hidden`** agar tidak terjadi konflik simbol `ggml_*`.
* **Strategi Perangkat Tanpa GPU Compute Stabil:**
  1. **Auto-Detect:** Saat startup, aplikasi mengecek dukungan driver Vulkan (Android). Jika tidak kompatibel, otomatis menggunakan **CPU-Only (`n_gpu_layers = 0`)**.
  2. **Crash-Safe Fallback:** Jika *load* model dengan GPU pernah menyebabkan *crash*, aplikasi menandai flag lokal dan otomatis mengunci mode **CPU-Only** pada sesi berikutnya (anti *boot-loop*).
  3. **Toggle Manual di Settings:** Pengguna bisa memilih `Auto (Disarankan)` | `CPU Only (Paling Stabil & Hemat Baterai)` | `GPU Acceleration`.

---

## 3. Mode Eksekusi & Dynamic Model Hub (Hugging Face)

### A. Dual Execution Mode & QR Pairing
1. **On-Device Mode (Offline / Air-Gapped):** Semua inferensi audio, teks, dan RAG berjalan di memori HP.
2. **Companion Mode (Remote Harness):** Terhubung ke server desktop lokal (`/v1/chat/completions`) melalui LAN atau tunnel terenkripsi (Tailscale/WireGuard + Bearer Token).
   * **Opt-In LAN Bind (`app.py`):** Karena default `app.py` hanya *bind* ke `127.0.0.1`, mode Companion memerlukan sakelar *opt-in* di desktop untuk *bind* ke LAN/Tailscale IP disertai pengecualian *cleartext* lokal terbatas di Android/iOS (`network_security_config` / ATS).
   * **Secure QR Code Pairing (Zero-Secret Exposure):** QR Code di Web UI desktop (`app.py`) hanya berisi **One-Time Pairing Code (berlaku 60 detik)**—bukan `API_KEY` utama. HP menukar kode tersebut dengan **Device Session Token** khusus HP yang disimpan di **Android Keystore / iOS Keychain** dan dapat dicabut (*revoke*) kapan saja dari PC.

### B. Hugging Face Model Hub, Tiered Profile & Concurrent RAM Guard
Pengguna dapat mencari dan mengunduh model langsung dari **Hugging Face Hub REST API** (`https://huggingface.co/api/models`):
* **Tiered Model Profile (Menghindari OOM saat 3 Mesin Aktif):**
  * **Tier Ringan (0.5B – 1.5B `Q4_K_M`, mis. `qwen2.5-0.5b/1.5b`):** Default untuk *Ambient Language Coach* (respons < 0.5 detik, total RAM aktif semua mesin ≤ 1.2–1.5 GB).
  * **Tier Menengah/Pro (2B – 3B `Q4_K_M`, mis. `lensetek-edge-loop-3b`, `LFM3-Omni-2B`):** Untuk *Teman Ngobrol* / *Complex Agent* (khusus perangkat RAM ≥ 8 GB).
  * **Vision (`mmproj`):** Mis. `SmolVLM-500M` + `mmproj`.
  * **STT & TTS:** Model `whisper.cpp` (`tiny`, `base`, `small`) dan `kokoro-onnx` / `Piper TTS` (plus *fallback* **Native OS TTS** 0 MB).
* **Voice Pipeline Switcher (`Modular` vs `Omni Speech-to-Speech`):**
  * **Mode Modular (Default):** Menggabungkan slot **STT** (`whisper.cpp`), **LLM** (`llama.cpp`), dan **TTS** (`Native OS TTS` 0 MB / `Piper` / `kokoro-onnx`).
  * **Mode Speech-to-Speech / Omni (Flagship RAM ≥ 8 GB):** Memakai model audio-native (`LFM3-Omni-2B` + `mmproj`) dan otomatis menonaktifkan STT/TTS terpisah dari RAM.
  * **Curated Presets & Atomic `mmproj` Pair:** Tersedia preset *"Recommended"* untuk pemula, serta pengunduhan otomatis berpasangan (`model.gguf` + `mmproj.gguf`) untuk Vision/Omni agar tidak pernah gagal *load*.
* **Concurrent RAM, Auto Hot-Swap & Thermal Guard:**
  * Menghitung **total budget memori aktif** (OS/Flutter ~250 MB + `whisper.cpp` ~200 MB + TTS ~150 MB + LLM + KV Cache) terhadap sisa RAM bebas perangkat via native bridge.
  * **Auto Hot-Swap (Anti-OOM Dual Model):** Saat *Live Vision* dibuka pada HP RAM terbatas (≤ 6 GB), aplikasi otomatis melakukan *suspend/unload* LLM teks sementara sebelum memuat VLM (`SmolVLM-500M`), kecuali model aktif sudah multimodal.
  * Menampilkan indikator kompatibilitas: **Aman** / **Ketat (berisiko lambat)** / **Tidak Disarankan (OOM)**.
  * Di iOS, sistem otomatis membatasi rekomendasi pada Tier Ringan (0.5B–1.5B/2B) agar mematuhi batas memori OS Apple.
* **Resumable Download, Storage Exclusion & Integrity:** Unduhan di latar belakang (`WorkManager` / `URLSession`) dengan verifikasi *SHA256* dan penyimpanan di direktori privat aplikasi (*internal app storage*). Folder model wajib ditandai **`NSURLIsExcludedFromBackupKey = true`** (iOS, wajib App Store) dan dikecualikan di `data_extraction_rules.xml` (Android) agar model GGUF tidak membebani kuota iCloud/Google Drive, dilengkapi **1-Tap Delete/Unload Model**.
* **Day-1 Cold Start & Onboarding:**
  * Paket instalasi awal membundel `survival_core.db` (~5–10 MB) + `Silero VAD` (~2 MB), sehingga *Pure RAG Survival Search*, *SOS Morse*, dan *GPS Offline* langsung berfungsi 100% sejak detik pertama tanpa perlu mengunduh model LLM.
  * **1-Click Starter Pack Wizard:** Saat pertama dibuka, aplikasi mendeteksi RAM HP dan menawarkan 1 tombol *"Setup Otomatis Asisten"* untuk mengunduh paket model kurasi yang paling sesuai.

---

## 4. Tiga Modul Unggulan (*Unified Audio-Agent Pipeline*)

Semua modul berbagi jalur audio yang sama: `Mic -> Silero VAD (Hemat Baterai) -> Owner Voice Filter -> whisper.cpp -> Mode Router -> llama.cpp`.

* **Pocket-Aware Split Audio Routing (Anti-A2DP Drop):** Secara default menggunakan **Mikrofon Internal HP** untuk menangkap suara sementara **Output Bisikan TTS dikirim ke Earbuds (A2DP)**, sehingga kualitas audio TWS tidak turun menjadi mono/pecah (*HFP/SCO*) saat user memutar musik/media. Menggunakan **Proximity Sensor** untuk otomatis beralih ke **Mic TWS** jika HP terdeteksi berada di dalam saku/tas.
* **TTS Mic Gating:** Selama AI berbisik + jeda 300 ms setelahnya, input VAD di-*mute* sementara agar mikrofon tidak menangkap gema suara AI sendiri.
* **Call Interruption Handling (`PAUSED_BY_CALL`):** Saat ada panggilan telepon/WhatsApp masuk yang merebut mikrofon, audio pipeline langsung melakukan **Auto-Save / Flush** transkrip sementara ke `personal_vault.db`, masuk ke status `PAUSED_BY_CALL`, dan melanjutkan/memberi notifikasi setelah panggilan selesai.
* **Owner Voice Filtering:** Menggunakan *dBFS Energy Threshold* + opsional *Lightweight Speaker Verification* (ONNX ~10 MB, *voice enrollment* 5 detik) agar sistem dapat membedakan suara pemilik HP dengan suara lawan bicara.

### Modul 1: Teman Ngobrol (*Full-Duplex Companion*)
* **Alur:** `STT -> LLM (Konteks Memori Pribadi + RAG) -> TTS + Barge-in`.
* **Perilaku:** Responsif, dapat dipotong pembicaraannya kapan saja (*barge-in*), dan mengingat preferensi serta obrolan sebelumnya dari SQLite lokal.

### Modul 2: Tukang Catat (*Silent Scribe & Deferred LLM*)
* **Alur Rekam:** `Mic -> Silero VAD -> whisper.cpp -> SQLite Raw Transcript` (**TTS OFF & `llama.cpp` UNLOADED** selama merekam, RAM hanya ~200 MB sehingga sangat dingin dan irit baterai).
* **Alur Ringkas (*Deferred LLM*):** `llama.cpp` baru dimuat sesaat ketika user menekan **"Ringkas Catatan"** (atau otomatis setelah sesi selesai).
* **Output Otomatis:** Mengelompokkan hasil tangkapan menjadi:
  * Ringkasan poin utama
  * *Action items / To-do* (bisa langsung ditawarkan jadi pengingat/kalender)
  * Keputusan penting

### Modul 3: Belajar Bahasa Keseharian (*Ambient Bilingual Coach*)
Dirancang agar pengguna belajar bahasa target (mis. Inggris) **berdampingan dengan aktivitas harian tanpa meluangkan waktu khusus**.

#### State Machine Interaksi:
1. **`LISTENING_AMBIENT` (Bahasa Asal, mis. Indonesia):**
   * Hanya memproses suara pemilik HP (*Owner Voice Filtering*) agar tidak menerjemahkan ucapan lawan bicara.
   * **Cadence Filter:** Asisten tidak menerjemahkan setiap kata; ia menunggu jeda hening alami (1.5–2 detik) dan menerapkan *cooldown* (mis. maks 1 intervensi per 30–60 detik) hanya untuk kalimat yang bernilai belajar tinggi.
   * **Earbuds-First & Audio Ducking:** Jika *earbuds/TWS* terhubung, asisten mengecilkan audio lain sejenak dan membisikkan padanan natural (*idiomatic*, bukan terjemahan kaku):
     > *"Natural English: 'Let me know once you get there.'"*
   * **Silent Visual Fallback:** Jika *tidak* memakai *earbuds*, terjemahan muncul sebagai kartu notifikasi/overlay senyap agar tidak mengganggu lawan bicara.
2. **`AWAITING_ECHO` (Echo Feedback Window: 8–10 detik):**
   * Jika pengguna menirukan ucapan tersebut (*shadowing*), `whisper.cpp` mencocokkan **kelengkapan kata, struktur kalimat, dan skor *token confidence*** (bukan deteksi fonetik/aksen), lalu asisten memberi *micro-feedback* (< 1.5 detik):
     * Tepat & jelas: *"Spot on!"* → dicatat ke *Phrasebook* sebagai `practiced`.
     * Ada kata terlewat/kurang jelas: *"Almost—jangan lupa kata 'once'-nya."* / *"Kurang jelas di kata 'there', coba ulangi."*
   * Jika pengguna mengabaikan dan lanjut mengobrol, *window* berakhir otomatis tanpa suara.
3. **`TARGET_LANG_INITIATED` (User Inisiasi Bahasa Target Lebih Dulu):**
   * `whisper.cpp` mendeteksi otomatis jika pengguna mulai berbicara dalam Bahasa Inggris.
   * Jika kalimat masih kaku (mis. *"Later tell me if you already arrive"*), asisten membisikkan versi naturalnya: *"More natural: 'Let me know once you get there.'"* dan membuka *Echo Window*.
   * Jika sudah natural, asisten diam (atau memberi *subtle chime*) dan mencatat frasa sebagai `mastered`.
4. **Sinergi Auto-Phrasebook Harian:**
   * Semua frasa yang muncul dari percakapan nyata hari itu dirangkum ke **Personal Phrasebook** di SQLite untuk diulas singkat saat santai.

---

## 5. Personal Assistant Tools & Safety Guard

Mengadaptasi `cli-agent/` dan `safety_guard.py` ke dalam *sandbox* mobile:

| Kategori Tool | Kemampuan | Aturan Keamanan (*Safety Guard*) |
| :--- | :--- | :--- |
| **Jadwal & Pengingat** | Buat alarm, timer, acara kalender lokal | Konfirmasi 1-tap sebelum menulis ke kalender. |
| **Komunikasi** | Draf pesan WhatsApp / Email / SMS; ringkas notifikasi masuk (opsional) | **Wajib konfirmasi manual user** sebelum membuka app/mengirim pesan. |
| **Offline RAG & Memori** | Indeks & cari PDF, DOCX, TXT, catatan harian di SQLite (`FTS5`) dengan **skema kompatibel `knowledge_rag.db`** (`rag_engine.py`) | Hanya membaca file yang dipilih eksplisit oleh user via *System File Picker*; mendukung sinkronisasi dua arah dengan desktop. |
| **Vision / Kamera & Smart Glasses** | Foto & **Realtime Video AI** (`SmolVLM-500M` / `mmproj` + Fast Local OCR) dari kamera HP atau Smart Glasses | Frame diproses lokal (*ephemeral* di RAM) atau dikirim ringan (~40 KB JPEG) ke desktop Companion saat *offload*. |
| **Kontrol Cepat OS** | Senter, buka app, *Quick Settings Tile*, *Digital Assistant Trigger* | Hanya aksi aman; semua aksi dicatat ke *append-only audit log* (kompatibel `safety_guard.py`). |

### B. Offline Survival RAG Pack & Blackout Mode (Bencana / Off-Grid)
Mengintegrasikan kemampuan [usecase/survival-agent](file:///c:/Users/ACER/Documents/GitHub/local-llm/usecase/survival-agent) dan `DOMAIN_SYNONYMS` darurat dari [rag_engine.py](file:///c:/Users/ACER/Documents/GitHub/local-llm/rag_engine.py#L23-L50) ke dalam paket SQLite lokal siap pakai untuk skenario **internet mati, listrik mati, air mati**:

* **4 Domain Pengetahuan Survival Offline:**
  1. **Air Bersih & Sanitasi:** Purifikasi air (filter pasir/arang aktif, perebusan, *SODIS* UV, takaran kaporit aman) dan pemanenan air hujan.
  2. **Medis Lapangan (*Wilderness First Aid*):** *START Triage*, pendarahan arteri (balut tekan & *tourniquet*), luka bakar, bidai patah tulang, takaran oralit darurat, hipotermia/*heatstroke*, dan keracunan *(wajib disertai disclaimer non-preskriptif `safety_guard.py`)*.
  3. **Energi Off-Grid & Komunikasi:** Manajemen aki 12V, panel surya portabel + MPPT, genset dasar, frekuensi darurat radio VHF/UHF (ORARI/RAPI, Channel 16), dan antena *dipole* darurat.
  4. **Pangan, Api & *Shelter*:** Pengawetan makanan tanpa kulkas (penggaraman, pengeringan, pengasapan), teknik menyalakan api darurat, dan pemilihan *shelter* aman.
* **Fitur Khusus *Blackout Mode*:**
  * **Ultra-Low-Power & Pure RAG Search:** Tema *OLED Pure Black* dan opsi pencarian SQLite `FTS5` instan **tanpa memuat LLM** saat baterai kritis, atau paksa ke **Tier Ringan 0.5B**.
  * **Strict Grounded Citation:** Untuk takaran medis/kimia, LLM wajib mengutip langsung paragraf dokumen sumber lokal (*zero-hallucination*).
  * **Hardware Survival Tools:** Senter **Morse SOS (`... --- ...`)**, peluit frekuensi tinggi dari speaker, dan kartu koordinat **GPS Offline** (tanpa sinyal seluler).

### C. Realtime Event-Driven Vision & Smart Glasses (`VisualInputSource`)
Untuk menghadirkan **Realtime Camera / Video AI** tanpa membuat HP cepat panas atau *lag*, seluruh input visual menggunakan abstraksi `VisualInputSource` dan arsitektur **Event-Driven Keyframe Sampling**:

* **Sumber Kamera yang Didukung (`VisualInputSource`):**
  1. **Kamera Internal HP:** `CameraX` (Android) / `AVFoundation` (iOS) untuk *viewfinder* 30/60 FPS mulus.
  2. **Smart Glasses USB-C (UVC):** *Plug & play* di Android untuk kacamata AR/UVC berkabel ke HP di saku.
  3. **Open Smart Glasses (Wi-Fi / BLE):** Mendukung stream RTSP / HTTP MJPEG / BLE Snapshot (mis. *Brilliant Labs Frame*, *OpenGlass ESP32-S3*) + audio Bluetooth.
  4. **Closed Smart Glasses (Audio-Only):** Seperti *Ray-Ban Meta* (audio Bluetooth 100% jalan; kamera menunggu SDK resmi vendor).
* **Pipeline Realtime Hemat Baterai:**
  * **Voice-Triggered Vision (Default):** Kamera menyimpan *rolling buffer* 2 frame terakhir (beban ~0%). Tepat saat `Silero VAD` menangkap pertanyaan user, **1 keyframe paling tajam** (*auto-downscale* `384×384` / `512×512`) dikirim ke `mmproj` VLM (`SmolVLM-500M` ~450 MB RAM, atau offload ke server PC desktop via *Companion Mode*).
  * **Continuous Watch (0.5–1 FPS + *Scene-Change Gate*):** Filter C++ (< 1 ms) memastikan VLM hanya dipanggil ulang saat objek/adegan di depan kamera benar-benar berubah.
  * **Fast Local OCR (< 30 ms):** Ekstraksi teks cepat (ML Kit Offline / ONNX OCR) untuk membaca rambu, struk, atau menu bahasa asing secara *realtime* mendampingi `SmolVLM`.

---

## 6. Desain UI/UX (*Mobile-View First*)

* **Thumb-Friendly Navigation:** 4 tab utama di bawah fokus aktivitas harian: **Ngobrol** | **Catat** | **Bahasa** | **Vault & Survival** *(berisi Dokumen RAG, Catatan, & tombol cepat Blackout/SOS)*.
* **Live Hardware Telemetry Pill (Top Bar):** Menampilkan status koneksi (*On-Device* vs *Desktop*), sisa RAM, kecepatan (`tok/s`), dan ikon *Earbuds Connected*. Ketuk pill ini untuk membuka **Model Hub (Hugging Face)** & **QR Desktop Pairing**.
* **Collapsible Agent Logs:** Proses *tool calling* agent ditampilkan sebagai chip/kartu ringkas yang bisa dibuka-tutup agar layar chat tetap bersih.
* **Kontrol Privasi Instan:** Notifikasi persisten `Foreground Service` selalu menyediakan tombol **Pause / Mute Mic** 1-ketuk.
* **Multi-Language UI & Localization (i18n/l10n):**
  * Menggunakan `flutter_localizations` + `intl` berbasis file `.arb` (`app_en.arb` sebagai default/fallback global & `app_id.arb` untuk Bahasa Indonesia, serta siap ditambah bahasa lain).
  * Otomatis mengikuti bahasa sistem perangkat saat pertama install dan bisa diubah instan di Settings tanpa *restart* app.
  * Seluruh teks UI, label tab, notifikasi `Foreground Service`, dan *disclaimer* medis `safety_guard` mengikuti *locale* aktif.
  * **Pemisahan Bahasa UI vs. Pasangan Bahasa Belajar:** Bahasa antarmuka (`English` / `Indonesia`) terpisah dari pengaturan **Language Coach Pair** (mis. UI tetap *English*, tetapi pasangan belajar di Modul 3 tetap *Indonesia → English*).

---

## 7. Keamanan, Privasi & Matriks Platform

### Aturan Keamanan Kredensial
* **Zero Hardcoded Secrets:** Tidak ada API key, HF Token, atau password server di dalam kode Dart/Kotlin/Swift maupun aset aplikasi.
* **Encrypted Storage:** Seluruh token (HF Token opsional, Desktop Companion Auth Token, serta **kredensial stream RTSP/BLE Smart Glasses**) wajib disimpan di **Android Keystore** / **iOS Keychain** (`flutter_secure_storage`) dan disensor otomatis (*redacted*) dari seluruh log.
* **Ephemeral Audio Buffer:** Audio mikrofon diproses di RAM dan langsung dibuang; tidak ada file audio mentah yang disimpan permanen atau dikirim ke cloud.

### Platform Capability Matrix & Kepatuhan OS (Android vs iOS)

| Fitur | Android (14+ Ready) | iOS (App Store Ready) |
| :--- | :--- | :--- |
| **On-Device GGUF + `whisper.cpp` + TTS** | Penuh (ARM64 + Vulkan/OpenCL opsional) | Penuh (Apple Metal, profil Tier Ringan 0.5B–2B) |
| **Background Mic (Layar Mati)** | Penuh via `FOREGROUND_SERVICE_MICROPHONE`, `CAMERA`, & `CONNECTED_DEVICE` (untuk Smart Glasses USB/BLE, dimulai dari foreground) + izin *Ignore Battery Optimizations* | Terbatas sesi audio aktif + **Live Activity / Dynamic Island Indicator** wajib |
| **Smart Glasses Camera (`VisualInputSource`)** | Penuh: USB-C (`UVC`), Wi-Fi (`RTSP/MJPEG`), & BLE Snapshot | Terbatas **Wi-Fi (`RTSP/MJPEG`) & BLE Snapshot** *(iPhone tidak mendukung kamera USB-C UVC)* |
| **Earbuds Detection & Audio Ducking** | Penuh (`AudioManager` + *Split Audio Routing*) | Penuh (`AVAudioSession`) |
| **Digital Assistant / Quick Tile Trigger** | Penuh | Terbatas (Siri Shortcuts / App Intents) |

### Target Performa, SLA & Verification Gate
* **Echo Feedback Latency (Modul 3):** `< 1.5 detik` setelah pengguna berhenti mengulang frasa.
* **Peak RAM (Mode Standar / iOS):** `≤ 1.5 GB` (Tier Ringan `0.5B–1.5B` + `whisper-tiny/base`).
* **Konsumsi Baterai (Mode Tukang Catat):** `< 6% per jam` (berkat *Silero VAD* + *Deferred LLM*).
* **Automated Verification Gate (Tanpa Android Studio):**
  * *Unit Test Paritas `EdgeRAG`:* Memastikan output vektor 256-dimensi Dart/C++ 100% identik dengan `rag_engine.py`.
  * *Unit Test State Machine Modul 3:* Menguji transisi `LISTENING_AMBIENT` → `AWAITING_ECHO` → `PAUSED_BY_CALL` secara otomatis.
  * *Credential Scan Gate:* Memastikan nol token/secret di kode *client* sebelum *build/commit*.

---

## 8. Rencana Struktur Proyek (`mobile-lensetek-ai-agent/`)

Menggunakan struktur existing di `c:\Users\ACER\Documents\GitHub\mobile-lensetek-ai-agent` sebagai pondasi dan mengembangkannya menjadi:

```text
mobile-lensetek-ai-agent/
├── lib/
│   ├── main.dart
│   ├── app.dart                        # Upgrade ke 4 Tab (Chat/Ngobrol | Scribe/Catat | Coach/Bahasa | Vault/Survival) + Telemetry Pill + Active-Mic Mini-Bar
│   ├── l10n/                           # BARU: app_en.arb (default) & app_id.arb
│   ├── core/
│   │   ├── agent/                      # Existing: agent_loop.dart, context_compressor.dart, tool.dart
│   │   ├── config/                     # Existing + Upgrade: model_catalog.dart (HF Search, Omni S2S, RAM Guard)
│   │   ├── engine/                     # Existing: llm_engine.dart
│   │   ├── platform/                   # BARU: MethodChannel Kotlin/Swift (Foreground Service, Split-Audio, Proximity, RAM/Thermal, SOS/GPS)
│   │   ├── security/                   # BARU: flutter_secure_storage (Keystore/Keychain) & Redacted Logging
│   │   ├── services/                   # Existing + Upgrade: voice_service.dart (Silero VAD + Streaming), gguf_store.dart, ocr_service.dart
│   │   └── storage/                    # Existing + Upgrade: agent_database.dart -> personal_vault.db (SQLCipher) + survival_core.db (EdgeRAG bit-exact)
│   ├── features/
│   │   ├── chat/                       # Existing + Upgrade: Full-Screen Voice Barge-in & Collapsible Tool Logs
│   │   ├── scribe/                     # BARU (Modul 2): Tukang Catat (Silent Scribe & Deferred LLM)
│   │   ├── language_coach/             # BARU (Modul 3): Ambient Bilingual Coach + Auto-Phrasebook
│   │   ├── library/                    # Existing + Upgrade -> Vault & Blackout Survival Mode (Morse SOS, Whistle, GPS Offline)
│   │   ├── vision_glasses/             # BARU: Realtime Event-Driven Vision & Smart Glasses (VisualInputSource)
│   │   ├── models/                     # Existing + Upgrade: HF Search, Voice Pipeline Switcher (Modular vs Omni S2S), Desktop QR Pairing
│   │   └── settings/                   # Existing + Upgrade: UI Language (EN/ID), Voice Enrollment (5s), Battery Exemption, Smart Glasses
├── assets/
│   ├── db/survival_core.db             # BARU: Pre-bundled offline survival database
│   └── prompts/harness.md              # Existing system prompt
├── android/                            # Existing (arm64-v8a, 16KB aligned) + Tambah ForegroundService & Hardware Bridge
└── ios/                                # BARU: flutter create --platforms=ios . + AVAudioSession, Metal, Live Activity
```

---

## 9. Roadmap Penyelarasan Bertahap (Di Atas Base Repo)

* **Phase 1 — Foundation, Lokalisasi & Companion Mode:**
  * Aktifkan `flutter_localizations` (`app_en.arb` default & `app_id.arb`), rapikan *Shell* 4 tab (`Ngobrol | Catat | Bahasa | Vault`), tambahkan *Top Telemetry Pill*, *Global Active-Mic Mini-Bar*, `flutter_secure_storage`, dan aktifkan kembali `studio_engine.dart` untuk **Companion Mode + QR Pairing** ke `app.py`.
* **Phase 2 — Dynamic HF Model Hub, Omni S2S & RAM Guard:**
  * Perluas `model_catalog.dart` & `model_screen.dart` dengan **Hugging Face Search API**, **Voice Pipeline Switcher (`Modular` vs `Omni S2S` `LFM3-Omni-2B`)**, **Atomic `mmproj` Pair**, **Auto Hot-Swap**, dan **Concurrent RAM Guard** (`ActivityManager`).
* **Phase 3A — Background Voice Core & Tukang Catat (*Silent Scribe*):**
  * Tambah `FOREGROUND_SERVICE_MICROPHONE` (Kotlin), `Silero VAD` + *streaming audio buffer* di `voice_service.dart`, `PAUSED_BY_CALL`, **Full-Screen Voice Barge-in**, dan **Modul 2: Tukang Catat (*Deferred LLM*)**.
* **Phase 3B — Ambient Language Coach:**
  * Tambah **Pocket-Aware Split Audio Routing** (*Proximity Sensor* + *Audio Ducking*), **Owner Voice Filter**, State Machine **Modul 3 (`LISTENING_AMBIENT` → `AWAITING_ECHO` → `TARGET_LANG_INITIATED`)**, dan **Auto-Phrasebook Harian**.
* **Phase 4 — Survival Blackout Pack, Realtime Vision/Smart Glasses & iOS:**
  * Bundel `survival_core.db` + porting *bit-exact* hash 256-dimensi `EdgeRAG` (`rag_engine.py`), **Blackout OLED Mode** (*Pure RAG Search*, *Morse SOS*, *SAR Whistle*, *GPS Offline*), **Realtime Vision & Smart Glasses** (`VisualInputSource` UVC/RTSP/BLE + Fast OCR), serta tambahkan target **iOS (`AVAudioSession` + `Live Activity`)**.

---

## 10. Prasyarat Build di Windows (Tanpa Android Studio)

Untuk meng-compile dan menguji `.apk` Android langsung lewat Antigravity di Windows:
1. **Flutter SDK** (ditambahkan ke `PATH`).
2. **JDK 17** (OpenJDK / Temurin).
3. **Android Command-Line Tools** (`sdkmanager` untuk memasang `platform-tools`, `build-tools`, `platforms;android-34`, `ndk`, dan `cmake`).
4. **Perangkat Android Fisik** (kabel USB + *USB Debugging* aktif) untuk `flutter run` / `adb install`.
