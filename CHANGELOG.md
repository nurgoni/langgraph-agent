# Changelog

Semua perubahan penting dicatat di file ini. Format mengikuti
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), dan versi mengikuti
[Semantic Versioning](https://semver.org/). Proses rilis ada di [CONTRIBUTING.md](CONTRIBUTING.md#release).

## [Unreleased]

**Catatan upgrade:**

1. `uv sync` (extra baru `analytics`: sqlglot, pyarrow; dependency `python-dotenv`). Tanpa migrasi.
2. Env var opsional: `AGENT_RECURSION_LIMIT` (default `50`), `TOOL_MAX_CONSECUTIVE_ERRORS` (`3`),
   `DATA_SOURCES_FILE` (`server/config/datasources.yaml`), `SQL_MAX_ROWS` (`10000`), `SQL_TIMEOUT_SECONDS` (`30`),
   `PROFILE_EXACT_MAX_ROWS` (`1000000`), dan DSN data source yang disebut di file registry.
3. Docker Compose: `docker compose up -d --build`. Service baru `demo-seed` membuat database
   `demo_shop` dan `demo_sensors` serta user read-only `analyst_ro` di service `postgres`.
   Untuk API di host: `docker compose up demo-seed`, lalu isi `DEMO_SHOP_DATABASE_URL` dan
   `DEMO_SENSORS_DATABASE_URL` di `.env`. Compose me-mount `server/config/` (registry + katalog
   F48) ke agent-service.
4. **Package server terpisah (F51).** Jalankan `uv sync` sekali (workspace baru). Entrypoint HTTP
   pindah: `python -m agent_api.run_service`, `python -m agent_api.export_contracts`, dan
   `python -m agent_api.sandbox_runner.run` (sebelumnya `agent_service.*`). `run_migrate`,
   `manage`, dan `run_evals` tetap di `agent_service`. Konfigurasi di `server/config/`, Dockerfile di
   `server/docker/`. Kode yang meng-import `agent_service.service` harus memakai `agent_api`.
5. **Layer server (F52).** Env var tidak berubah. Field server (host/port, JWT, CORS, sandbox
   client, data source, artifact) pindah dari `agent_service.core.settings.Settings` ke
   `agent_api.core.settings.ServerSettings`. Modul `agent_api` pindah ke layer:
   `agent_api.app` → `agent_api.main`, `dependencies`/`errors`/`routes` → `agent_api.api.*`,
   modul logika → `agent_api.services.*`, dan runner → `python -m agent_api.sandbox_runner.run`.
   Service compose `migrate` tidak lagi butuh `JWT_SECRET`.
6. **Kernel per thread (F49).** Bangun ulang image sandbox (`docker compose up -d --build`;
   ipykernel menambah ±120 MB). Env var opsional untuk `sandbox-runner`:
   `KERNEL_IDLE_TTL_SECONDS` (default `900`) dan `KERNEL_MAX_ACTIVE` (`4`). Runner kini stateful,
   jadi jalankan satu replika. Tanpa migrasi.
7. **Library sandbox.** Bangun ulang image sandbox (`docker compose build sandbox-image`, lalu
   `docker compose restart sandbox-runner`). Image naik dari ±650 MB menjadi ±1,26 GB karena library baru. Daftar
   library kini di `server/docker/sandbox/requirements.in`, dikunci di `requirements.txt`.

### Added

- Library sandbox untuk analisa dan dokumen: pyarrow, scipy, statsmodels, scikit-learn, seaborn,
  openpyxl, python-pptx, dan python-docx, selain numpy, pandas, dan matplotlib. Daftarnya di
  `server/docker/sandbox/requirements.in`, dan semua versi (termasuk dependency transitif)
  dikunci dengan hash di `requirements.txt` (`uv pip compile`). Cara menambah library ada di
  README § Library sandbox. Docstring `run_python` menyebut paket yang tersedia.

- Kernel Python per thread untuk `run_python` (F49, FR-61): variabel, import, dan DataFrame
  bertahan antar pemanggilan di thread yang sama, dengan isolasi F37. Kernel (ipykernel, transport
  ipc) berjalan di container berumur panjang yang dikelola `sandbox-runner`. Timeout
  meng-interrupt sel tanpa menghapus variabel. Kernel dihentikan setelah idle
  `KERNEL_IDLE_TTL_SECONDS`, saat `KERNEL_MAX_ACTIVE` tercapai (yang paling lama idle lebih
  dulu), saat thread dihapus, atau saat kernel rusak, dan model diberi tahu saat memakai kernel
  baru. Endpoint runner `DELETE /sessions/{id}`. `run_shell` tetap sekali pakai.
- Data catalog sebagai semantic layer (F48, FR-60). File YAML opsional per data source
  (`catalog` di `datasources.yaml`, contoh di `catalogs/`) berisi deskripsi tabel dan kolom,
  metrik, dimensi, join, catatan kualitas, dan penanda kolom `pii`. Katalog divalidasi terhadap
  skema database saat start; katalog yang tidak valid membuat data source itu unavailable. Tool
  baru `list_metrics` dan `get_metric`; `list_data_sources`, `describe_table`, dan `search_schema`
  menampilkan isi katalog. Kolom `pii` di-mask di output `describe_table`, `profile_table`, dan
  `run_sql` (termasuk Parquet), dan query yang alurnya tidak bisa diperiksa ditolak di data source
  yang punya kolom `pii`.
- Data source read-only dan primitif eksplorasi (F39, FR-51). Registry di `DATA_SOURCES_FILE`
  (DSN dari env), `GET /datasources`, dan `ProjectSettings.data_source_ids`. Tool
  `list_data_sources`, `search_schema`, `describe_table`, `profile_table`, dan `run_sql` di-bind
  ke chatbot dan research assistant hanya di project yang punya data source. `run_sql` menerima
  satu `SELECT` (sqlglot) di transaksi read-only dengan batas baris dan timeout, lalu menyimpan
  hasilnya sebagai Parquet di workspace thread. `AgentClient.list_data_sources`.
- Dua dataset demo dengan pola tertanam dan kunci jawaban (`docker/demo/`): toko online dan sensor
  IoT, di-seed oleh service compose `demo-seed` dengan user database read-only.

- Batas langkah dan retry untuk semua agent (F47, FR-59). Service selalu mengisi `recursion_limit`
  dari `AGENT_RECURSION_LIMIT`, menggantikan default LangGraph (10.007). `ToolFailureGuard` tidak
  lagi menjalankan tool yang gagal 3 kali beruntun di satu giliran (`TOOL_MAX_CONSECUTIVE_ERRORS`),
  dan meminta model menjelaskan error ke user. `run_python`/`run_shell` dengan exit code bukan nol
  atau timeout kini berstatus `error` dan ikut dihitung.

- `docs/DATA_MODEL.md`: ERD semua tabel Postgres (aplikasi dan LangGraph), kamus kolom,
  kardinalitas, rujukan ke luar database, dan alur penghapusan data.
- ADR 0006 (data catalog sebagai semantic layer terstruktur) dan ADR 0007 (code-as-action: kernel
  per thread, akses data lewat service).

### Changed

- **Lapisan HTTP menjadi package `agent-service-api` (`agent_api`) di `server/`** (F51,
  [ADR 0008](docs/adr/0008-server-package-and-layers.md)), dalam satu uv workspace dengan library
  `agent-service`. Library tidak lagi bergantung pada FastAPI, uvicorn, PyJWT, dan
  python-multipart, dan dijaga test agar tidak pernah meng-import `agent_api`. Hash password
  pindah ke `agent_service.memory.passwords`. Image Python dibangun dari
  `server/docker/Dockerfile` dengan context root, dan `.dockerignore` kini mengecualikan
  `frontend/`. Kontrak API tidak berubah.
- **`agent_api` dipecah per layer dengan composition root** (F52,
  [ADR 0008](docs/adr/0008-server-package-and-layers.md)): `core/` (`ServerSettings`, `Registry`
  generik), `providers/` (registry search, sandbox, artifact store), `api/` (deps, errors,
  routes), `services/`, dan `sandbox_runner/`. `container.py` merakit semua objek menjadi
  `AppContainer` beku, dan `app.state` hanya berisi `container`. Aturan layer dicek oleh test
  AST. Kontrak API tidak berubah.
- Run yang melewati `recursion_limit` kini dijawab `/invoke` dengan 500 berisi pesan step limit, dan
  `/stream` dengan frame `error` berisi pesan yang sama, bukan `"Internal server error"`.
- `demo-seed` mengisi setiap dataset demo dalam satu transaksi (F48). `docker compose up` yang
  menjalankan ulang seed saat service hidup tidak lagi membuat tabel demo hilang sementara.
- Error database untuk query yang membaca kolom `pii` hanya menampilkan SQLSTATE (F48).

### Fixed

- Parquet hasil `run_sql` (F39) tidak bisa dibaca di sandbox karena image sandbox tidak punya
  pyarrow.
- `pip install` di sandbox tanpa internet kini langsung gagal dengan pesan jelas ("Installing
  packages is not possible"), bukan mencoba koneksi berulang kali. Sebelumnya model bisa terus
  mencari jalan sampai batas token.
- Exception selain `ToolException` dari tool kembali menggagalkan run pada agent dengan tool file
  workspace. Sebelumnya `ToolNode` dengan `awrap_tool_call` mengubah semua exception menjadi pesan
  error, sehingga bug di tool tersembunyi.
- Pool data source kini ditutup walaupun startup gagal setelah dibuka, misalnya karena database
  tidak bisa dihubungi (F52).

- Dokumentasi disinkronkan dengan `v0.7.0`: bagian umum `docs/ARCHITECTURE.md` (gambaran besar,
  layer, siklus hidup, error, client, deployment, testing), status dan fitur `README.md`, endpoint,
  schema, dan env var `PRD.md`, serta status rilis per milestone di `docs/ROADMAP.md`.
- Rencana M8 direvisi menjadi strategi code-as-action: **M8 Analytics Core** (F47 step budget &
  retry guard, F39 data source & primitif eksplorasi, F48 data catalog, F49 kernel per thread, F50
  plan & verify, F40 data analyst) dan **M9 Scheduled Analytics** (F41, F42). Knowledge menjadi M10
  dan Interop M11. Requirement baru FR-59–FR-62 dan NFR-13, serta revisi FR-51 dan FR-52.

## [0.7.0] - 2026-11-18

M7 Files & Execution: file milik user dan agent. Upload dan unduh artifact, workspace per thread
dengan tool file, eksekusi Python/shell di sandbox Docker terisolasi, dan panel artifact di
frontend (preview gambar, CSV, PDF). Kode buatan model tidak pernah dijalankan di proses service.

**Catatan upgrade:**

1. `uv sync`, lalu `uv run python -m agent_service.run_migrate`. Migrasi menambah tabel
   `artifacts` (revisi `0006`) dan `workspace_files` (revisi `0007`). Service menolak start sebelum
   migrasi dijalankan.
2. Docker Compose: `docker compose up -d --build`. Service baru `sandbox-image` (membangun image
   eksekusi lalu selesai) dan `sandbox-runner`, yang me-mount `/var/run/docker.sock`; host harus
   punya Docker Engine atau Docker Desktop. Volume baru `artifacts`. Build pertama image sandbox
   mengunduh numpy, pandas, dan matplotlib.
3. Di luar mesin dev, isi `SANDBOX_TOKEN` (minimal 32 karakter) seperti `JWT_SECRET`. Tanpa
   `SANDBOX_URL` (service di host tanpa runner), `run_python`/`run_shell` tidak tersedia dan agent
   tetap berjalan.
4. Jika `ARTIFACT_MAX_BYTES` dinaikkan, naikkan juga `API_MAX_BODY_SIZE` image `web` (default
   `26m`), karena proxy nginx menolak body yang lebih besar lebih dulu.
5. Chatbot dan research assistant kini selalu punya tool file workspace (dan tool eksekusi jika
   sandbox dikonfigurasi), jadi prompt tool ke model bertambah. Agent custom tidak terdampak:
   signature `BaseAgent.build` tidak berubah; workspace datang lewat runtime context
   (`ToolCallingAgent(files=WorkspaceToolkit(...))`).
6. Frontend: `corepack pnpm install` di `frontend/` (dependency baru `papaparse` dan
   `react-resizable-panels`). Kontrak API hanya bertambah (`artifact_ids`, `ChatMessage.artifacts`,
   `ProjectSettings.tool_approval`, route `/artifacts`), tanpa perubahan yang breaking.

### Added

- Artifact (FR-46): `POST /artifacts` (upload multipart), `GET /artifacts/{id}` (unduh, selalu
  `attachment`), dan `DELETE /artifacts/{id}`, hanya untuk pemiliknya. Pesan bisa melampirkan
  upload lewat `artifact_ids` di input run, dan lampiran tampil di `ChatMessage.artifacts`.
  Artifact ikut terhapus saat thread atau project-nya dihapus. `AgentClient` mendapat
  `upload_artifact`, `download_artifact`, dan `delete_artifact` (+ versi async) (F35).
- Env `ARTIFACT_DIR` (default `data/artifacts`) dan `ARTIFACT_MAX_BYTES` (default 25 MB), volume
  compose `artifacts`, dan `API_MAX_BODY_SIZE` untuk proxy nginx image `web` (default `26m`)
  (F35).
- Workspace per thread (FR-47, FR-48): chatbot dan research assistant mendapat tool `read_file`,
  `write_file`, `edit_file`, `list_files`, `grep` (teks literal), dan `share_file` (file workspace →
  artifact). Lampiran disalin ke `uploads/<nama>` supaya agent bisa membacanya. Output tool yang
  melebihi `TOOL_OUTPUT_MAX_TOKENS` (default 4.000) disimpan di `tool-outputs/` dan model menerima
  cuplikan + path. Workspace ikut terhapus bersama thread (F36).
- Sandbox kode (FR-49, NFR-10): tool `run_python` dan `run_shell` untuk chatbot dan research
  assistant, dijalankan di container sekali pakai tanpa jaringan (rootfs read-only, non-root,
  512 MB, 1 CPU, 128 proses, timeout `SANDBOX_TIMEOUT_SECONDS` default 60 detik). File workspace
  disalin masuk, file baru atau berubah kembali ke workspace. Service compose baru `sandbox-image`
  dan `sandbox-runner` (satu-satunya dengan `docker.sock`), env `SANDBOX_URL`, `SANDBOX_TOKEN`, dan
  `SANDBOX_TIMEOUT_SECONDS` (F37).
- `ProjectSettings.tool_approval` (`never`/`always`, default `never`): minta persetujuan user
  sebelum setiap eksekusi kode; checkbox "Ask before running code" di form project (F37).
- Panel artifact di frontend (FR-50): kartu untuk file yang dibagikan agent dan lampiran user,
  panel kanan yang lebarnya bisa ditarik dengan preview gambar, tabel CSV, PDF, dan teks, serta
  tombol unduh. Upload file dari composer (saat dipilih, dikirim sebagai `artifact_ids`), dan
  gambar markdown yang menyebut nama artifact ditampilkan dari artifact itu (F38).

## [0.6.0] - 2026-11-18

M6 Frontend: aplikasi web React + TypeScript bergaya Claude di `frontend/`, dengan login, chat
streaming (reasoning, tool call, sub-agent, interrupt), Projects, dan Recents. Streamlit menjadi
dev console. Tidak ada perubahan API, skema database, atau dependency Python.

**Catatan upgrade:**

1. Docker Compose: service baru `web` (`WEB_PORT`, default 3000) menyajikan frontend dan
   mem-proxy `/api` ke service. Jalankan `docker compose up -d --build`, lalu login di
   `http://localhost:3000` dengan akun dari `manage create-user`. Build pertama image `web`
   mengunduh semua paket npm dan bisa lama.
2. Pengembangan frontend: Node 24 dan `corepack pnpm install` di `frontend/` (lihat README §
   Frontend). Setelah `contracts/` berubah, jalankan `corepack pnpm generate:api`.

### Added

- Frontend React + TypeScript di `frontend/` (FR-42, ADR 0003): Vite, Tailwind, shadcn/ui, React
  Router, TanStack Query. Halaman login, route terproteksi, dan app shell dengan sidebar. Token di
  `sessionStorage`. Tipe API digenerate dari `contracts/openapi.json` (F32).
- Service compose `web` (`WEB_PORT`, default 3000): nginx menyajikan build React dan mem-proxy
  `/api/*` ke service (same-origin, SSE tanpa buffering). Job CI `frontend` dan hook pre-commit
  `frontend-check` (F32).
- Chat di frontend (FR-43): assistant-ui dengan runtime custom untuk SSE `POST /stream`. Token
  streaming, blok reasoning, status tool call, langkah sub-agent bertingkat, pertanyaan interrupt,
  peringatan jawaban terpotong, tombol Stop, dan pemilih model. Thread dibuka ulang lewat
  `/chat/<thread_id>`. Tipe event SSE digenerate dari `contracts/stream-event.schema.json` (F33).
- Image `web` memakai cache mount BuildKit untuk store pnpm, jadi rebuild hanya mengunduh paket
  yang berubah (F33).
- Projects dan Recents di frontend (FR-44): sidebar dengan chat baru, Projects, dan Recents (rename
  dan hapus). Halaman Projects, halaman project dengan instruksi, skill, daftar chat, dan composer,
  serta form buat/edit project dengan pemilih skill. Project built-in tampil read-only (F34).

## [0.5.0] - 2026-11-17

M5 Harness Core: Project sebagai agent deklaratif, system prompt yang dirakit per giliran, skill
built-in, context management, long-term memory dengan persetujuan, serta trace dan eval.

**Catatan upgrade:**

1. `uv sync` (extra baru `evals`), lalu `uv run python -m agent_service.run_migrate`. Migrasi
   menambah tabel `projects`, store memory, dan `run_traces` (revisi 0003–0005). Service menolak
   start sebelum migrasi dijalankan.
2. Agent custom: `BaseAgent.build` kini `build(model, checkpointer, store=None)`, dan
   `ContextBuilder` tidak lagi menerima `memory=` (pakai argumen `memories` per panggilan).
   `ToolCallingAgent` menerima `ContextBuilder` alih-alih `system_prompt` + `clock`.
3. Untuk eval: buat service account (`manage create-user evals --role service`) dan isi
   `EVAL_USERNAME`/`EVAL_PASSWORD`.
4. Opsional: `CONTEXT_MAX_TOKENS` (default 16000) mengatur anggaran riwayat yang dikirim ke model.

### Added

- Project sebagai agent deklaratif (FR-36, ADR 0004): CRUD `/projects`, chat di
  `/projects/{project_id}/invoke|stream|history|threads`, dan project built-in read-only
  (`general-assistant`, `research-assistant`) yang di-seed saat startup. Project memilih agent
  dasar (tidak bisa diganti), model (request → project → default), instruksi, skill, dan
  `settings.max_tokens` (FR-30). Menghapus project ikut menghapus thread-nya.
  `ThreadSummary.project_id`, dan `AgentClient` mendapat `project_id` serta method CRUD project
  (F26).
- System prompt dirakit setiap giliran oleh `ContextBuilder` (FR-37): instruksi agent, instruksi
  project, slot skill (F28) dan memory (F30), lalu bagian lingkungan (tanggal dan timezone), masing-
  masing dengan batas ukuran. Instruksi project kini benar-benar sampai ke model (F27).
- Skill built-in (FR-38, ADR 0005): `meeting-notes` dan `research-report` dalam format Agent Skills,
  divalidasi saat startup (yang tidak valid dilewati dan dicatat di log). `GET /skills` dan
  `GET /skills/{scope}/{name}`. Model melihat daftar skill aktif project di system prompt dan
  memuat isinya lewat tool `load_skill(name, path?)`, yang hanya muncul jika project punya skill
  aktif. Project built-in kini membawa skill. `AgentClient.list_skills()`/`get_skill()` (F28).
- Context management (FR-39): riwayat yang dikirim ke model dijaga di bawah `CONTEXT_MAX_TOKENS`
  (default 16.000). Saat terlampaui, giliran lama diringkas oleh model (tanpa di-stream) sampai
  riwayat langsung tinggal ±50%. Ringkasan disimpan di state thread dan masuk ke system prompt.
  Tool call dan hasilnya tidak pernah dipisah, dan `/history` tetap lengkap (F29).
- Long-term memory per user (FR-40) untuk `chatbot` dan `research-assistant`: tool `save_memory`
  meminta persetujuan lewat interrupt (balas "yes"/"ya" untuk menyimpan), `search_memory` mencari
  dengan kata kunci, dan 20 memory terbaru masuk ke system prompt di semua thread user.
  `GET /memories`, `DELETE /memories/{memory_id}`, dan `AgentClient.list_memories()`/
  `delete_memory()`. Memory disimpan di `AsyncPostgresStore`; **jalankan ulang `run_migrate`**
  (revisi 0004) sebelum start (F30).
- Trace run (FR-41): setiap `/invoke` dan `/stream` mencatat span run, model (dengan token jika
  provider mengirim usage), dan tool beserta durasi dan status di tabel `run_traces` (revisi 0005),
  tanpa isi prompt atau jawaban. `GET /runs/{run_id}/trace` dan `AgentClient.get_run_trace()`.
  `ChatOpenAI` kini meminta usage saat streaming (`stream_usage`) (F31).
- Eval agent (FR-41): dataset YAML di `evals/`, runner lewat `AgentClient`
  (`python -m agent_service.run_evals`), cek deterministik (teks, tool, skill, latensi), laporan
  JSON + Markdown di `eval-reports/`. Extra baru `evals`. Smoke eval FakeModel berjalan di CI (F31).

### Changed

- `BaseAgent.build(model, checkpointer, store=None)` dan `AgentRegistry(..., store=None)`: store
  long-term memory diberikan saat graph dibangun. Agent custom perlu menambah parameter `store`.
  Slot `memory` di konstruktor `ContextBuilder` diganti argumen `memories` per panggilan, karena
  memory dibaca async dari store (F30).
- `Project.skill_ids` berisi ID skill `<scope>/<name>` (`builtin/research-report`), dan ID yang
  tidak dikenal ditolak (422). `ChatbotAgent` kini dibangun di atas `ToolCallingAgent`, sehingga
  bisa memakai skill (F28).
- Semua agent, termasuk `chatbot`, mendapat bagian lingkungan di akhir system prompt, sehingga
  model tahu tanggal hari ini. `ToolCallingAgent` menerima `ContextBuilder` alih-alih
  `system_prompt` + `clock`, dan placeholder `{current_date}` tidak dipakai lagi (F27).

### Fixed

- `.env.example` tidak lagi mengisi `LLM_MAX_TOKENS_PARAM=max_completion_tokens`. Ollama
  mengabaikan parameter itu, sehingga batas token tidak berlaku bagi yang menyalin contoh ini.

## [0.4.0] - 2026-11-15

M4 Foundation: Postgres, login per user, batas token jawaban, image lebih kecil, dan kontrak API
yang dipublikasikan.

**Catatan upgrade (breaking):**

1. Jalankan Postgres (`docker compose up -d postgres`), lalu
   `uv run python -m agent_service.run_migrate`. Data `checkpoints.db` lama tidak dimigrasi.
2. Isi `JWT_SECRET` (minimal 32 karakter) dan hapus `AUTH_SECRET` dari `.env`.
3. Buat akun: `uv run python -m agent_service.manage create-user <username>`.
4. Client harus login (`AgentClient.login()` atau `POST /auth/login`) dan tidak lagi mengirim
   `user_id`.

### Added

- Batas token jawaban `LLM_MAX_TOKENS` (default 8192) untuk model OpenAI-compatible, bisa ditimpa
  lewat `ModelFactory.create(..., max_tokens=...)`. Jawaban yang berhenti karena batas
  (`finish_reason = "length"`) ditandai `ChatMessage.truncated` di `/invoke`, `/stream`, dan
  `/history`, dan UI menampilkan peringatan "jawaban terpotong". `LLM_MAX_TOKENS_PARAM` memilih nama
  parameter di request (`max_tokens` untuk Ollama, `max_completion_tokens` untuk model reasoning
  OpenAI) (F21).
- Dependency dipisah menjadi extras: install dasar hanya `schema` + `client` (pydantic, httpx),
  extra `service` untuk API, dan extra `ui` untuk Streamlit. Image Docker hanya meng-install
  extra-nya: image `service` turun dari ±1 GB ke ±505 MB dan tanpa Streamlit, image `ui` ±881 MB
  dan tanpa LangGraph (F22).
- Login per user (FR-33): `POST /auth/login` menukar username dan password (hash argon2id) dengan
  access token JWT HS256 (`JWT_SECRET`, `JWT_TTL_SECONDS`, default 12 jam, tanpa refresh token).
  Akun dibuat lewat `python -m agent_service.manage create-user <username> [--role service]`.
  `AgentClient.login()`/`alogin()`, dan form login + logout di UI Streamlit (F24).
- CORS untuk origin di `CORS_ORIGINS` (FR-34), dengan header `X-Thread-Id` diekspos ke browser
  (F24).
- Kontrak API dipublikasikan di `contracts/openapi.json` dan `contracts/stream-event.schema.json`
  (FR-35), dihasilkan oleh `python -m agent_service.export_contracts`. CI dan hook pre-commit gagal
  jika file tidak sinkron dengan kode. Header `X-Thread-Id` kini tercatat di OpenAPI (F25).
- Rencana Fase 2 (M4–M10, F21–F46): requirement FR-30–FR-58 dan NFR-9–NFR-12 di PRD, rincian
  fitur dan backlog di ROADMAP, serta ADR 0001–0005 (Postgres-only, harness sendiri, frontend
  React, Project sebagai agent deklaratif, format skill) di `docs/adr/`.

### Changed

- **Breaking:** `user_id` diambil dari access token. Field `user_id` dihapus dari semua request
  (`UserInput`, `ChatHistoryInput`, `ThreadRenameInput`, query `/threads` dan `DELETE`), header
  `X-User-Id` dihapus, dan method `AgentClient` tidak lagi menerima `user_id`. URL UI tidak lagi
  berisi `user_id`. Semua endpoint selain `/health` dan `/auth/login` butuh token (F24).
- **Breaking:** persistence pindah ke Postgres (ADR 0001): checkpointer `AsyncPostgresSaver` dan
  tabel `thread_metadata` lewat SQLAlchemy Core async + Alembic, dengan satu env `DATABASE_URL`
  (default Postgres compose lokal). `docker compose up` kini menjalankan `postgres` → `migrate` →
  service. Service menolak start jika database tidak terjangkau atau migrasi belum dijalankan
  (`python -m agent_service.run_migrate`) (F23).

### Removed

- `AUTH_SECRET` (shared bearer token) dan opsi `auth_secret` di `AgentClient`, diganti JWT per user
  (F24).
- SQLite: `SQLITE_DB_PATH`, `aiosqlite`, `langgraph-checkpoint-sqlite`, dan volume compose
  `agent-data`. Data di `checkpoints.db` lama tidak dimigrasi (F23).

## [0.3.0] - 2026-11-12

### Added

- Reasoning model terlihat: field reasoning dari provider OpenAI-compatible (`reasoning`/
  `reasoning_content`) diteruskan sebagai frame SSE `reasoning` sebelum token jawaban, disimpan
  di `ChatMessage.reasoning`, dan ditampilkan di blok "Thinking" UI yang bisa dibuka-tutup
  (F19).
- Agent `research-assistant`: `ToolCallingAgent` generik dengan tool web search dan kalkulator
  numexpr. Error tool dikembalikan ke model agar bisa dicoba ulang (F15).
- Agent `interrupt-agent`: menanyakan tanggal lahir lewat `interrupt()` jika belum diketahui, lalu
  melanjutkan dari jawaban user (resume). Ulangan pertanyaan berjalan lewat edge graph, tanpa
  rekursi atau mutasi state (F16).
- Agent `supervisor`: mendelegasikan tugas ke `math_expert` dan `research_expert`, dengan model
  dari request. Message expert ditandai `ChatMessage.agent`, dikirim bertahap selama expert
  bekerja, dan dirender bertingkat di UI (F17).
- Tool `web_search` berbasis Firecrawl Search API (dipakai `research-assistant` dan
  `research_expert`). Key dibaca dari env baru `FIRECRAWL_API_KEY`. Tanpa key, tool menjawab
  "not configured" dan agent tetap berjalan (F20).

## [0.2.0] - 2026-11-05

### Added

- `AgentClient` sync dan async: `invoke` (mengembalikan `AgentReply` berisi ID thread/user),
  `stream` (context manager `StreamRun`), history, daftar thread, rename, delete, dan info yang
  diambil lazy. Error HTTP dibungkus `AgentClientError` dengan status dan detail (F11).
- UI chat Streamlit: token streaming, tool call sebagai status yang bisa di-expand, pertanyaan
  interrupt sebagai pesan AI, dan error service ditampilkan di chat (F12).
- Sidebar UI: chat baru, pemilih agent dan model, toggle streaming, daftar thread dengan aksi
  rename dan hapus. `user_id`, `thread_id`, dan `agent` disimpan di URL sehingga percakapan bisa
  dibuka ulang (F13).
- Stack Docker Compose (service + UI) dengan FakeModel sebagai default, override `compose.llm.yaml`
  untuk LLM asli, test e2e bermarker `integration`, dan job CI `e2e` (F14).

### Fixed

- Model OpenAI-compatible kini dibuat dengan `streaming=True`, sehingga `/stream` mengirim token
  satu per satu untuk LLM asli, bukan satu chunk berisi seluruh jawaban (F11).
- UI menampilkan URL service dan perintah untuk menjalankannya saat service tidak terjangkau,
  bukan error socket mentah. Client membedakannya lewat `ServiceUnreachableError` (F12).

## [0.1.0] - 2026-11-04

### Added

- Dokumen fondasi: AGENTS.md, PRD.md, README.md, CONTRIBUTING.md, docs/ROADMAP.md,
  .agents/memory.md.
- Tooling project: uv, ruff, pyrefly, pytest, pre-commit, CI GitHub Actions (F00).
- `Settings` berbasis pydantic-settings dengan validasi konfigurasi LLM dan allowlist model,
  konstanta bernama, dan `configure_logging` (F01).
- Schema API: model request, response, dan event SSE. `ChatHistoryInput` mewajibkan `user_id`
  (F04).
- `ModelFactory` untuk model OpenAI-compatible dengan allowlist dan cache per instance, serta
  `FakeModel` dengan respons dan tool call yang bisa di-script. Unit test kini gagal jika membuka
  koneksi network (F02).
- `CheckpointerProvider`: async context manager untuk `AsyncSqliteSaver` yang menyiapkan tabel
  saat dibuka dan menutup koneksi saat keluar (F03).
- `BaseAgent` dengan `config_schema` per agent, `AgentRegistry` yang meng-compile graph per agent dan
  model, error `AgentNotFoundError`/`AgentUnavailableError`, dan agent `chatbot` (F05).
- Service FastAPI: `create_app` dengan lifespan, bearer auth opsional, pemetaan error domain ke
  404/422/503, endpoint `/health` dan `/info`, serta entrypoint `run_service` (F06).
- Endpoint `/invoke` dan `/history` (juga varian agent default). ID thread/user dikembalikan lewat
  header `X-Thread-Id`/`X-User-Id`, thread milik user atau agent lain menjawab 404, dan
  `agent_config` divalidasi per agent (F07).
- Endpoint `/threads`: daftar thread milik user per agent, yang terakhir di-update lebih dulu,
  dengan `limit` 1–100 (F09).
- Rename (`PATCH`) dan hapus (`DELETE`) thread. Judul custom disimpan di tabel `thread_metadata`
  dan tampil di listing. Thread milik user lain menjawab 404 (F18).
- Endpoint `/stream` (SSE): frame `token`, `message`, dan `error`, selalu diakhiri `[DONE]`, dengan
  header ID dan cek kepemilikan yang sama seperti `/invoke` (F08).
- `docs/ARCHITECTURE.md`: lifespan, alur request, kepemilikan thread, error, persistence, dan cara
  menambah agent (F10).

[Unreleased]: https://github.com/nurgoni/langgraph-boilerplate-agent/compare/v0.7.0...HEAD
[0.7.0]: https://github.com/nurgoni/langgraph-boilerplate-agent/compare/v0.6.0...v0.7.0
[0.6.0]: https://github.com/nurgoni/langgraph-boilerplate-agent/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/nurgoni/langgraph-boilerplate-agent/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/nurgoni/langgraph-boilerplate-agent/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/nurgoni/langgraph-boilerplate-agent/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/nurgoni/langgraph-boilerplate-agent/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/nurgoni/langgraph-boilerplate-agent/releases/tag/v0.1.0
