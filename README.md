# LangGraph Agent Service

Service untuk menjalankan beberapa agent [LangGraph](https://langchain-ai.github.io/langgraph/)
lewat satu API FastAPI, lengkap dengan streaming SSE, Project, skill, file, sandbox kode, frontend
React, Python client, dan dev console Streamlit.

Project ini adalah rewrite dari [`agent-service-toolkit/`](agent-service-toolkit/) dengan fokus pada
kode yang sederhana, eksplisit, dan mudah dites (Zen of Python).

> **Status:** `v0.7.0` (M7 Files & Execution) sudah dirilis. M8 Analytics Core sedang berjalan:
> F47 (step budget & retry guard), F39 (data source read-only & primitif eksplorasi), F48
> (data catalog), F51 (package server), F52 (layer & registry server), dan F49 (kernel Python
> per thread) selesai, berikutnya F50 (plan & verify).
> Lihat [docs/ROADMAP.md](docs/ROADMAP.md) untuk status per fitur dan
> [.agents/memory.md](.agents/memory.md) untuk konteks terkini.

## Fitur

- **Multi-agent registry**: pilih agent lewat URL `/{agent_id}/...`.
- **Streaming SSE**: token dan message (termasuk tool call dan sub-agent) dikirim secara real-time.
- **Reasoning terlihat**: pemikiran model reasoning (misalnya Qwen3 lewat Ollama) di-stream
  sebelum jawaban dan tampil di blok "Thinking" UI. Batas token jawaban dengan tanda `truncated`.
- **Percakapan persisten**: riwayat thread disimpan di Postgres via LangGraph checkpointer.
- **Human-in-the-loop**: agent bisa berhenti (`interrupt`) dan melanjutkan dengan input user.
- **Project**: agent deklaratif (agent dasar + instruksi, skill, model, pengaturan), termasuk
  project built-in untuk demo.
- **Harness**: system prompt dirakit setiap giliran, skill built-in dengan progressive disclosure,
  ringkasan riwayat otomatis, dan long-term memory per user dengan persetujuan.
- **File dan kode**: upload dan unduh artifact, workspace file per thread, serta `run_python`/
  `run_shell` di sandbox Docker yang terisolasi.
- **Data source read-only**: project memilih database analisa; agent menjelajah skema, memprofil
  tabel, dan menjalankan satu `SELECT` per panggilan, dengan hasil sebagai Parquet di workspace.
  Dua dataset demo (toko online dan sensor IoT) di-seed oleh compose.
- **Trace dan eval**: trace per run (model, tool, token, latensi) dan runner eval lewat API.
- **Frontend React**: login, chat streaming, Projects, Recents, dan panel artifact bergaya Claude.
- **Python client**: `AgentClient` sync dan async.
- **Dev console Streamlit**: chat, riwayat thread, pemilih agent dan model.
- **Auth per user**: login username/password, access token JWT.

## Arsitektur

```text
┌──────────────────┐ /api  ┌──────────────────────────────────────────────┐
│ web (React)      │ ────► │ agent-service (FastAPI)                      │
│ frontend/        │       │  router ─► StreamService                     │
└──────────────────┘       │              │                               │
┌──────────────────┐       │              ▼                               │
│ Streamlit / eval │ ────► │  AgentRegistry ─► agent (graph LangGraph)    │
│ via AgentClient  │       │                     │ harness: prompt, skill,│
└──────────────────┘       │                     │ memory, file, sandbox  │
                           │  ModelFactory ──────┘                        │
                           └───────┬──────────────────┬───────────────────┘
                                   ▼                  ▼
                        Postgres (checkpoint,   sandbox-runner ─► Docker
                        tabel aplikasi, store)  (container sekali pakai)
```

Detail ada di [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), dan skema database di
[docs/DATA_MODEL.md](docs/DATA_MODEL.md).

## Quickstart

Prasyarat: Python 3.12+, [uv](https://docs.astral.sh/uv/), dan Docker (untuk Postgres).

```bash
# 1. Install dependency (semua extra + tool dev)
uv sync

# 2. Konfigurasi
cp .env.example .env
# isi LLM_BASE_URL, LLM_API_KEY, DEFAULT_MODEL
# atau USE_FAKE_MODEL=true untuk mencoba tanpa API key

#    isi JWT_SECRET (wajib, minimal 32 karakter):
#    uv run python -c "import secrets; print(secrets.token_urlsafe(48))"

# 3. Jalankan Postgres, siapkan skemanya, dan buat akun login
docker compose up -d postgres
uv run python -m agent_service.run_migrate
uv run python -m agent_service.manage create-user demo   # password ditanya dua kali

# 4. Jalankan service (http://localhost:8080, docs di /docs)
uv run python -m agent_api.run_service

# 5. Jalankan UI di terminal lain (http://localhost:8501)
uv run streamlit run src/agent_service/ui/app.py
```

Service menolak start jika Postgres tidak terjangkau atau migrasi belum dijalankan, dan pesan
error-nya menyebut perintah yang perlu dijalankan.

UI hanya client: service (langkah 3) harus sudah berjalan di `AGENT_URL`. Jika belum, UI
menampilkan pesan "Cannot reach the agent service at ..." saat pesan dikirim.

**Package dan extras.** Repo berisi dua package dalam satu uv workspace
([ADR 0008](docs/adr/0008-server-package-and-layers.md)): library `agent-service` di root, dan
server `agent-service-api` di `server/`. Semua perintah `uv` dijalankan dari root. Susunan layer
server dan cara menambah provider ada di
[docs/ARCHITECTURE.md § Layer agent_api](docs/ARCHITECTURE.md#layer-agent_api).

| Package / extra | Untuk | Isi utama |
|---|---|---|
| `agent-service` (dasar) | `AgentClient` sebagai library | pydantic, httpx |
| `agent-service[service]` | Mesin agent | langgraph, langchain, Postgres (psycopg, SQLAlchemy, Alembic), argon2 |
| `agent-service[analytics]` | Tool data source | sqlglot, pyarrow |
| `agent-service[ui]` | UI Streamlit | streamlit, pydantic-settings |
| `agent-service[evals]` | Runner eval (`run_evals`) | pydantic-settings, pyyaml |
| `agent-service-api` | API FastAPI dan sandbox runner | fastapi, uvicorn, pyjwt, python-multipart + `agent-service[service,analytics]` |

`uv sync` untuk development meng-install semuanya, karena grup `dev` mereferensikan semua extra
library dan `agent-service-api`. Untuk satu komponen saja:
`uv sync --no-dev --package agent-service-api` (server) atau
`uv sync --no-dev --package agent-service --extra ui` (UI).

UI meminta login dengan akun dari `manage create-user`. URL UI berisi `thread_id` dan `agent`,
tanpa identitas user, jadi URL yang dibagikan hanya bisa dibuka oleh pemilik thread.

### Docker Compose

```bash
docker compose up --build        # Postgres, migrasi, API :8080, web :3000, dev console :8501
docker compose down              # hentikan (tambahkan -v untuk menghapus data Postgres)
```

- **Model:** stack memakai FakeModel secara default, jadi bisa jalan tanpa API key. Konfigurasi LLM
  di `.env` sengaja tidak dipakai di dalam container.
- **Variabel yang diambil dari shell atau `.env`:** `JWT_SECRET` (default nilai dev yang tidak
  aman, ganti di luar mesin dev), `JWT_TTL_SECONDS`, `CORS_ORIGINS`, dan `LOG_LEVEL`. Port bisa
  dipindah dengan `SERVICE_PORT`, `WEB_PORT`, dan `UI_PORT`.
- **Web:** buka `http://localhost:3000` dan login dengan akun dari `manage create-user`. Image
  `web` (nginx) menyajikan build React dan meneruskan `/api/*` ke service, jadi browser tidak butuh
  CORS.
- **Akun:** `docker compose exec agent-service python -m agent_service.manage create-user demo`.
- **Sandbox kode (F37, F49):** `sandbox-image` membangun image eksekusi (Python + library analisa
  dan dokumen, lihat [Library sandbox](#library-sandbox)) lalu selesai. `sandbox-runner` menjalankan `run_python` di kernel Python
  per thread (variabel bertahan antar pemanggilan, berhenti setelah idle
  `KERNEL_IDLE_TTL_SECONDS`, maksimal `KERNEL_MAX_ACTIVE` kernel), dan `run_shell` di container
  sekali pakai. Keduanya tanpa jaringan, rootfs read-only, user non-root, 512 MB, 1 CPU, 128
  proses, timeout `SANDBOX_TIMEOUT_SECONDS`. Hanya `sandbox-runner` yang me-mount `docker.sock`,
  tanpa port di host; agent-service memanggilnya dengan `SANDBOX_TOKEN`. Runner menyimpan peta
  kernel di memori, jadi jalankan satu replika.
- **Data source demo (F39):** `demo-seed` membuat database `demo_shop` dan `demo_sensors` serta
  user read-only `analyst_ro` (ganti lewat `DEMO_READONLY_USER`/`DEMO_READONLY_PASSWORD`), lalu
  selesai. Isinya dibuat ulang setiap kali stack dinyalakan. Untuk API di host:
  `docker compose up demo-seed`, lalu isi `DEMO_SHOP_DATABASE_URL`/`DEMO_SENSORS_DATABASE_URL` di
  `.env` (lihat `.env.example`).
- **Data catalog (F48):** `server/config/catalogs/<id>.yaml` dirujuk `catalog` di
  `server/config/datasources.yaml`, dan seluruh `server/config/` di-mount read-only ke container. Katalog divalidasi saat service start. Katalog yang tidak cocok dengan
  skema membuat data source itu unavailable (lihat `GET /datasources`), bukan menggagalkan service.
- **Urutan start:** `postgres` (healthy) → `migrate` dan `demo-seed` (lalu selesai)
  → `agent-service` → `web` dan `ui`. Migrasi tidak dijalankan di lifespan, supaya beberapa replika tidak
  menjalankannya bersamaan.
- **Data:** thread tersimpan di volume `postgres-data`. Postgres hanya dibuka di `127.0.0.1`
  (port `POSTGRES_PORT`, default 5432). Kredensial dev bisa diganti lewat `POSTGRES_USER`,
  `POSTGRES_PASSWORD`, dan `POSTGRES_DB`.
- **Image:** setiap image hanya membawa extra-nya. Image `service` sekitar 505 MB (tanpa
  Streamlit), dan image `ui` sekitar 881 MB (tanpa LangGraph). Sebelumnya keduanya sekitar 1 GB.

Untuk LLM OpenAI-compatible asli (nilai `LLM_*` dan `DEFAULT_MODEL` dibaca dari `.env`):

```bash
docker compose -f compose.yaml -f compose.llm.yaml up --build
```

Jika LLM berjalan di host (misalnya Ollama di `localhost:11434`), set
`DOCKER_LLM_BASE_URL=http://host.docker.internal:11434/v1`. Dari dalam container, `localhost`
menunjuk ke container itu sendiri.

## Konfigurasi

| Variabel | Wajib | Keterangan |
|---|---|---|
| `LLM_BASE_URL` | ya* | Endpoint OpenAI-compatible |
| `LLM_API_KEY` | ya* | API key |
| `DEFAULT_MODEL` | ya* | Model default |
| `AVAILABLE_MODELS` | tidak | Allowlist model, dipisah koma |
| `USE_FAKE_MODEL` | tidak | `true` untuk dev/test tanpa LLM |
| `LLM_MAX_TOKENS` | tidak | Batas token jawaban per giliran model, default `8192`. Pada model reasoning (Ollama), token reasoning ikut dihitung. Jawaban yang terpotong ditandai `truncated` |
| `CONTEXT_MAX_TOKENS` | tidak | Anggaran token riwayat (beserta ringkasannya) yang dikirim ke model setiap panggilan, default `16000`, minimum `1000`. Jika terlampaui, giliran lama diringkas sampai riwayat langsung tinggal ±50%. `/history` tetap lengkap |
| `LLM_MAX_TOKENS_PARAM` | tidak | Nama parameter batas token di request: `max_tokens` (default, untuk Ollama/vLLM/llama.cpp) atau `max_completion_tokens` (model reasoning OpenAI seperti gpt-5/o-series) |
| `DATABASE_URL` | tidak | Postgres, default `postgresql://agent:agent@127.0.0.1:5432/agent_service` (service `postgres` di compose). Pakai `127.0.0.1`, bukan `localhost`, di Docker Desktop Windows |
| `JWT_SECRET` | **ya** | Kunci penanda tangan access token (HS256), minimal 32 karakter. Service menolak start tanpa nilai ini |
| `JWT_TTL_SECONDS` | tidak | Umur access token, default `43200` (12 jam). Tidak ada refresh token |
| `CORS_ORIGINS` | tidak | Origin browser yang boleh memanggil API, dipisah koma. Kosong = tidak ada |
| `FIRECRAWL_API_KEY` | tidak | Key [Firecrawl](https://firecrawl.dev) untuk tool `web_search` (research-assistant, supervisor). Kosong = tanpa pencarian web |
| `ARTIFACT_DIR` | tidak | Folder isi file artifact, default `data/artifacts`. Compose memakai volume `artifacts` |
| `TOOL_OUTPUT_MAX_TOKENS` | tidak | Output tool lebih besar dari ini (default `4000` token) disimpan di workspace thread, dan model menerima cuplikan + path |
| `SANDBOX_URL`, `SANDBOX_TOKEN` | tidak | URL service `sandbox-runner` dan token bersamanya. Kosong = tanpa `run_python`/`run_shell`. Compose mengisi `SANDBOX_URL` sendiri; `SANDBOX_TOKEN` default nilai dev yang tidak aman |
| `SANDBOX_TIMEOUT_SECONDS` | tidak | Batas waktu satu eksekusi kode, default `60`, maksimum `600` |
| `KERNEL_IDLE_TTL_SECONDS`, `KERNEL_MAX_ACTIVE` | tidak | Dibaca `sandbox-runner` (F49): kernel Python thread yang idle selama ini dihentikan (default `900`), dan paling banyak sekian kernel aktif (default `4`, yang paling lama idle dihentikan lebih dulu) |
| `AGENT_RECURSION_LIMIT` | tidak | Batas langkah graph per run, default `50` (±24 putaran tool), minimum `4`. Run yang melewatinya berhenti dengan pesan step limit |
| `TOOL_MAX_CONSECUTIVE_ERRORS` | tidak | Kegagalan beruntun satu tool di satu giliran sebelum tool itu tidak dijalankan lagi, default `3` |
| `DATA_SOURCES_FILE` | tidak | Registry data source read-only, default `server/config/datasources.yaml` (relatif terhadap folder kerja, yaitu root repo). File tidak ada = tanpa data source. Setiap entri menyebut env var DSN-nya (`url_env`) |
| `DEMO_SHOP_DATABASE_URL`, `DEMO_SENSORS_DATABASE_URL` | tidak | DSN dataset demo (user read-only). Compose mengisinya sendiri |
| `SQL_MAX_ROWS`, `SQL_TIMEOUT_SECONDS` | tidak | Batas baris `run_sql` (default `10000`) dan `statement_timeout` per query (default `30` detik) |
| `PROFILE_EXACT_MAX_ROWS` | tidak | Di atas perkiraan baris ini `profile_table` memakai sampel, default `1000000` |
| `ARTIFACT_MAX_BYTES` | tidak | Batas ukuran upload, default `26214400` (25 MB). Upload lebih besar → 413. Di balik proxy `web`, naikkan juga `API_MAX_BODY_SIZE` (default `26m`) |
| `AGENT_URL` | tidak | URL service untuk UI/client/eval, default `http://localhost:8080` |
| `EVAL_USERNAME`, `EVAL_PASSWORD` | eval | Akun untuk `run_evals`, sebaiknya service account (`--role service`) |
| `EVAL_TIMEOUT_SECONDS` | tidak | Batas waktu per request eval, default `300` |

\* Tidak wajib jika `USE_FAKE_MODEL=true`. Daftar lengkap ada di [PRD.md §8](PRD.md#8-konfigurasi-env-var).

## API Singkat

| Method | Path | Fungsi |
|---|---|---|
| POST | `/auth/login` | Tukar username dan password dengan access token, tanpa auth |
| GET | `/info` | Daftar agent dan model |
| POST | `/{agent_id}/invoke` | Jalankan agent, kembalikan jawaban akhir |
| POST | `/{agent_id}/stream` | Jalankan agent dengan streaming SSE |
| POST | `/{agent_id}/history` | Riwayat satu thread |
| GET | `/{agent_id}/threads` | Daftar thread milik user |
| PATCH | `/{agent_id}/threads/{thread_id}` | Ganti judul thread |
| DELETE | `/{agent_id}/threads/{thread_id}` | Hapus thread beserta riwayatnya |
| GET, POST | `/projects` | Daftar project (built-in + milik user), buat project |
| GET, PATCH, DELETE | `/projects/{project_id}` | Satu project. Built-in read-only (403). Hapus = ikut hapus thread-nya |
| POST | `/projects/{project_id}/invoke`, `/stream`, `/history` | Chat di dalam project |
| GET, PATCH, DELETE | `/projects/{project_id}/threads[/{thread_id}]` | Thread di dalam project |
| GET | `/skills`, `/skills/{scope}/{name}` | Skill yang bisa diaktifkan di project (read-only) |
| GET | `/datasources` | Data source read-only yang bisa dipilih project, beserta statusnya |
| GET | `/memories` | Long-term memory milik user, yang terakhir diubah lebih dulu |
| DELETE | `/memories/{memory_id}` | Hapus satu memory. Memory user lain menjawab 404 |
| GET | `/runs/{run_id}/trace` | Trace satu run: durasi, token, panggilan model dan tool. Run user lain menjawab 404 |
| POST | `/artifacts` | Upload satu file (multipart, field `file`). Lebih besar dari `ARTIFACT_MAX_BYTES` → 413 |
| GET, DELETE | `/artifacts/{artifact_id}` | Unduh (selalu `attachment`) atau hapus artifact. Artifact user lain menjawab 404 |
| GET | `/health` | Health check, selalu tanpa auth |

Semua endpoint selain `/health` dan `/auth/login` butuh `Authorization: Bearer <access_token>`.
Identitas user diambil dari token, bukan dari body atau query. Response `/invoke` dan `/stream`
membawa header `X-Thread-Id`; kirim lagi sebagai `thread_id` untuk melanjutkan thread yang sama.
Thread milik user lain menjawab 404.

```bash
TOKEN=$(curl -s -X POST http://localhost:8080/auth/login \
  -H "Content-Type: application/json" \
  -d '{"username": "demo", "password": "..."}' | python -c "import json,sys; print(json.load(sys.stdin)['access_token'])")
curl -N -X POST http://localhost:8080/chatbot/stream \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"message": "Halo!", "stream_tokens": true}'
```

### Artifact

File diunggah lewat `POST /artifacts`, lalu dilampirkan ke pesan dengan `artifact_ids`. Lampiran
tampil di `ChatMessage.artifacts` pada riwayat, dan artifact ikut terhapus saat thread-nya dihapus.
Satu artifact hanya bisa dilampirkan di satu thread (thread lain → 409).

Chatbot dan research assistant punya workspace per thread (F36): lampiran disalin ke
`uploads/<nama>`, dan agent memakai tool `read_file`, `write_file`, `edit_file`, `list_files`,
`grep` (teks literal), serta `share_file` untuk memberi file ke user sebagai artifact. Output tool
yang lebih besar dari `TOOL_OUTPUT_MAX_TOKENS` disimpan di `tool-outputs/`. Workspace ikut
terhapus bersama thread-nya.

Jika sandbox dikonfigurasi (F37), agent yang sama juga punya `run_python` dan `run_shell`. Kode
berjalan di container terisolasi dengan seluruh isi workspace di `/workspace`, dan file yang ditulis
kembali ke workspace (misalnya chart, lalu dibagikan dengan `share_file`). Project dengan
`settings.tool_approval = "always"` (checkbox "Ask before running code" di form) meminta
persetujuan sebelum setiap eksekusi.

#### Library sandbox

Sandbox tidak punya internet, jadi kode model hanya bisa memakai library yang sudah ada di image:
numpy, pandas, pyarrow, scipy, statsmodels, scikit-learn, matplotlib, seaborn, openpyxl,
python-pptx, dan python-docx. `pip install` di sandbox langsung gagal dengan pesan bahwa instal
tidak mungkin, sedangkan `pip list` tetap jalan. Untuk menambah library:

1. Tambahkan satu baris di [`server/docker/sandbox/requirements.in`](server/docker/sandbox/requirements.in).
2. Kunci ulang semua versi (termasuk dependency transitif, dengan hash):

   ```bash
   uv pip compile server/docker/sandbox/requirements.in -o server/docker/sandbox/requirements.txt \
     --python-version 3.12 --python-platform x86_64-manylinux_2_28 \
     --exclude-newer 2026-10-18T00:00:00Z --generate-hashes
   ```

3. Sebutkan paketnya di docstring `run_python` (`src/agent_service/harness/tools/execute.py`)
   supaya model tahu paket itu ada. `uv run pytest server/tests/docker` gagal jika lupa.
4. Bangun ulang image: `docker compose build sandbox-image`, lalu
   `docker compose restart sandbox-runner` supaya kernel lama (dari image sebelumnya) dihentikan.

```python
with AgentClient(base_url="http://localhost:8080") as client:
    client.login("demo", "rahasia-demo")
    artifact = client.upload_artifact(b"region,total
north,10
", "sales.csv", "text/csv")
    reply = client.invoke("Ringkas file ini", artifact_ids=[artifact.id])
    content = client.download_artifact(artifact.id)
```

Kontrak lengkap ada di [`contracts/openapi.json`](contracts/openapi.json) dan
[`contracts/stream-event.schema.json`](contracts/stream-event.schema.json) (satu frame SSE). Keduanya
dihasilkan dari kode dan dicek CI, jadi aman dipakai untuk generate client bertipe.

### Project

Project adalah agent deklaratif ([ADR 0004](docs/adr/0004-project-as-declarative-agent.md)): satu
agent kode (`base_agent_id`, tidak bisa diganti), ditambah model, instruksi, skill, dan
`settings.max_tokens`. Chat di project memakai route `/projects/{project_id}/...`. Model yang
dipakai: model di request, lalu model project, lalu `DEFAULT_MODEL`. Thread project hanya bisa
dibuka lewat project-nya. Project built-in (`general-assistant`, `research-assistant`) di-seed saat
startup dan read-only.

```python
from agent_service.schema.projects import ProjectCreate

project = client.create_project(
    ProjectCreate(
        name="Riset pasar",
        base_agent_id="research-assistant",
        instructions="Jawab dalam Bahasa Indonesia.",
        settings={"max_tokens": 2048},
    )
)
client.project_id = project.id  # chat dan thread berikutnya masuk ke project ini
reply = client.invoke("Siapa pemain utama pasar EV di Asia Tenggara?")
```

### Skill

Skill adalah instruksi prosedural (format [Agent Skills](https://agentskills.io)) yang dimuat model
hanya saat relevan ([ADR 0005](docs/adr/0005-skill-format-and-sources.md)). Skill built-in ada di
`src/agent_service/skills/builtin/<name>/SKILL.md`: `meeting-notes` dan `research-report`.

- Aktifkan skill di project lewat `skill_ids`, dengan ID dari `GET /skills`
  (`builtin/research-report`).
- Setiap giliran, system prompt berisi daftar nama + deskripsi skill aktif, dan model memanggil
  tool `load_skill(name, path?)` untuk isi lengkapnya. Tool ini hanya muncul jika project punya skill
  aktif, dan hanya bisa memuat skill yang aktif di project itu.
- Skill dengan `SKILL.md` tidak valid dilewati saat startup dan dicatat di log.

### Data source

Data source adalah database analisa yang hanya dibaca (FR-51). Operator mendaftarkannya di
`server/config/datasources.yaml` (`id`, `description`, `url_env`), dengan DSN di env var dan user database
read-only. Project memilihnya lewat `settings.data_source_ids`, dengan ID dari `GET /datasources`.

- Tool `list_data_sources`, `search_schema`, `describe_table`, `profile_table`, dan `run_sql` hanya
  muncul di project yang punya data source, dan hanya bisa membaca data source project itu.
- `run_sql` menerima satu `SELECT` (dicek sqlglot) di transaksi read-only dengan
  `SQL_TIMEOUT_SECONDS`, memotong hasil di `SQL_MAX_ROWS`, lalu menyimpannya di workspace thread
  (`data/<nama>.parquet`) untuk dimuat kode di sandbox.
- Data source yang env-nya kosong atau tidak terjangkau tampil `available: false` dengan alasannya;
  service tetap berjalan.

```python
project = client.create_project(
    ProjectCreate(
        name="Analisa toko", base_agent_id="chatbot", settings={"data_source_ids": ["shop"]}
    )
)
client.project_id = project.id
reply = client.invoke("How many orders were placed in October 2026, by channel?")
```

### Long-term memory

`chatbot` dan `research-assistant` bisa mengingat fakta tentang user lintas thread.

- Saat user meminta sesuatu diingat, model memanggil `save_memory`, dan agent bertanya dulu:
  `Save this to memory for future conversations? "..." Reply "yes" to save it`. Balas `yes`, `ya`,
  `ok`, atau `simpan` untuk menyimpan. Balasan lain membatalkan, dan model menanggapi balasan itu.
- Hingga 20 memory terbaru masuk ke system prompt setiap giliran. Model mencari memory lama lewat
  tool `search_memory` (pencarian kata, belum memakai embedding).
- Memory tersimpan per user (maksimal 200), dilihat lewat `GET /memories`, dan dihapus lewat
  `DELETE /memories/{memory_id}` (`AgentClient.list_memories()`/`delete_memory()`).
- Setelah update ke versi ini, jalankan lagi `run_migrate` untuk membuat tabel store. Tanpa itu,
  service menolak start.

### Trace dan eval

Setiap run `/invoke` dan `/stream` menyimpan trace di tabel `run_traces`: durasi run, setiap
panggilan model (dengan token, jika provider mengirim usage) dan tool, serta status (`ok`, `error`,
`interrupted`). Isi prompt dan hasil tool tidak disimpan. `run_id` ada di setiap `ChatMessage`,
dan trace dibaca lewat `GET /runs/{run_id}/trace` atau `AgentClient.get_run_trace(run_id)`.

Eval menjalankan dataset YAML di `evals/` lewat `AgentClient`, dengan jalur yang sama seperti user,
lalu menulis laporan JSON + Markdown ke `eval-reports/` (tidak di-commit):

```bash
uv run python -m agent_service.manage create-user evals --role service
# isi EVAL_USERNAME=evals dan EVAL_PASSWORD di .env, lalu dengan service berjalan:
uv run python -m agent_service.run_evals evals/skills.yaml
```

Cek per kasus: `contains`, `not_contains`, `tools_called`, `tools_not_called`, `skills_loaded`, dan
`max_latency_seconds`. Exit code 1 jika ada kasus gagal. `evals/smoke.yaml` (FakeModel) ikut
dijalankan pytest di CI.

## Frontend

React + TypeScript di `frontend/` ([ADR 0003](docs/adr/0003-frontend-stack.md)): Vite, Tailwind,
shadcn/ui, React Router, dan TanStack Query. Butuh Node 24 (`frontend/.nvmrc`). pnpm dijalankan
lewat corepack bawaan Node, dan versinya di-pin di `package.json` (`packageManager`).

```bash
cd frontend
corepack pnpm install          # sekali; resolusi versi memakai cooldown 14 hari
corepack pnpm dev              # http://localhost:5173, /api di-proxy ke service :8080
corepack pnpm test             # Vitest
corepack pnpm run check        # tipe API sinkron dengan contracts/, tsc, ESLint
corepack pnpm generate:api     # generate ulang tipe API setelah contracts/ berubah
corepack pnpm build            # build statis ke dist/
```

- **Tipe API** digenerate dari kontrak, tidak ditulis manual: `src/api/schema.d.ts` dari
  `contracts/openapi.json`, dan `src/api/stream-event.d.ts` (event SSE) dari
  `contracts/stream-event.schema.json`. Client `openapi-fetch` menambahkan `Authorization: Bearer`
  dan logout otomatis saat service menjawab 401.
- **Chat** (F33) memakai assistant-ui dengan runtime yang membaca SSE `POST /stream` agent default:
  token streaming, blok reasoning, status tool call, langkah sub-agent bertingkat, pertanyaan
  interrupt, dan peringatan jawaban terpotong. Chat baru ada di `/`, dan setelah respons pertama
  URL berganti ke `/chat/<thread_id>` sehingga bisa dibuka ulang. Model dipilih di composer.
- **Projects dan Recents** (F34): sidebar berisi chat baru, Projects, dan Recents (chat umum,
  dengan rename dan hapus). `/projects` menampilkan project built-in (read-only) dan milik user.
  Halaman project (`/projects/<id>`) berisi instruksi, skill, daftar chat, dan composer untuk chat
  baru di project itu; chat project dibuka ulang di `/projects/<id>/chat/<thread_id>`. Form buat
  dan edit project memakai komponen form shadcn (react-hook-form + zod) dengan pemilih skill dari
  `GET /skills`.
- **Artifact** (F38): file yang dibagikan agent dan lampiran user tampil sebagai kartu; klik untuk
  membuka panel kanan (lebar bisa ditarik) dengan preview gambar, tabel CSV (200 baris pertama),
  PDF (viewer browser), atau teks, plus tombol unduh. Tombol klip di composer meng-upload file
  saat dipilih (lebih dari `ARTIFACT_MAX_BYTES` langsung ditolak), lalu file ikut terkirim
  bersama pesan.
- **Token** disimpan di `sessionStorage`: bertahan saat refresh, hilang saat tab ditutup.
- **`src/components/assistant-ui/`** berisi template registry assistant-ui. `thread.tsx` sudah
  disesuaikan untuk service, sedangkan `elements/` disalin apa adanya supaya bisa dibandingkan saat
  upgrade.
- **`src/components/ui/`** adalah salinan vendor shadcn/ui dan tidak diedit. Tambah komponen dengan
  `corepack pnpm dlx shadcn@4.23.0 add <nama>`. CLI shadcn memanggil `pnpm` langsung, jadi
  jalankan `corepack enable` sekali (atau sediakan `pnpm` di PATH).
- Dev server memakai service di `AGENT_URL` (default `http://127.0.0.1:8080`).

## Menggunakan AgentClient

```python
from agent_service.client import AgentClient

with AgentClient(base_url="http://localhost:8080", agent_id="chatbot") as client:
    client.login("demo", "rahasia-demo")  # token dipakai untuk request berikutnya
    reply = client.invoke("Halo!")
    print(reply.message.content, reply.thread_id)

    # Lanjutkan thread yang sama. Event: TokenEvent, MessageEvent, atau ErrorEvent.
    with client.stream("Lanjut", thread_id=reply.thread_id) as run:
        for event in run:
            print(event)

    print(client.get_threads().threads)
```

Setiap method punya versi async berawalan `a` (`ainvoke`, `astream` dengan `async with`, dan
seterusnya). Error HTTP atau koneksi dilempar sebagai `AgentClientError` dengan `status_code`
dan `detail`. Token yang kedaluwarsa menghasilkan 401; panggil `login()` lagi. Token yang sudah
ada (misalnya disimpan aplikasi) bisa dipakai lewat `AgentClient(access_token=...)` atau
`set_access_token()`.

## Menambah Agent Baru

Langkah lengkap dengan contoh kode ada di
[docs/ARCHITECTURE.md § Menambah Agent](docs/ARCHITECTURE.md#menambah-agent). Ringkasnya:
buat subclass `BaseAgent` yang mengimplementasikan `build(model, checkpointer)`, daftarkan di
`create_default_agents()` (`agents/catalog.py`), lalu tulis test dengan `FakeModel`. Service
dan UI otomatis menampilkan agent baru.

## Development

```bash
docker compose up -d postgres # database untuk test (sekali per sesi kerja)
uv run pytest                 # test (tanpa test integration)
uv run pytest -m integration  # test e2e Docker Compose (butuh Docker)
uv run alembic revision --autogenerate -m "add projects"   # migrasi baru dari memory/tables.py
uv run python -m agent_api.export_contracts                # ekspor ulang contracts/ setelah ubah API
uv run python -m agent_service.run_evals evals/skills.yaml # eval dengan model asli (service berjalan)
uv run ruff check . --fix     # lint
uv run ruff format .          # format
uv run pyrefly check          # type check
pre-commit install            # pasang git hook
```

Test database membuat database sementara `agent_service_test_<acak>` di server Postgres, menjalankan
migrasi sekali per sesi, mengosongkan tabel sebelum setiap test, lalu menghapus database itu.
Server lain bisa dipakai lewat `TEST_DATABASE_URL`.

Aturan penulisan kode (prosedur 5 langkah, Class vs Function, checklist Zen) ada di
[AGENTS.md](AGENTS.md). Wajib dibaca sebelum berkontribusi.

## Dokumentasi

| Dokumen | Isi |
|---|---|
| [AGENTS.md](AGENTS.md) | Aturan kode dan workflow untuk coding agent dan kontributor |
| [PRD.md](PRD.md) | Requirement, kontrak API, scope, milestone |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Lifespan, alur request, kepemilikan thread, harness, frontend, cara menambah agent |
| [docs/DATA_MODEL.md](docs/DATA_MODEL.md) | ERD, kamus tabel, relasi, dan alur penghapusan data |
| [docs/adr/](docs/adr/README.md) | Keputusan arsitektur besar (Postgres-only, harness, frontend, Project, skill) |
| [.agents/memory.md](.agents/memory.md) | Status, decision log, pelajaran dari kode lama |
| [docs/ROADMAP.md](docs/ROADMAP.md) | Daftar fitur, urutan eksekusi, rencana commit per fitur |
| [CONTRIBUTING.md](CONTRIBUTING.md) | Git lifecycle: branch, commit message, PR, release, hotfix |
| [`agent-service-toolkit/`](agent-service-toolkit/) | Kode asli (referensi, read-only) |
