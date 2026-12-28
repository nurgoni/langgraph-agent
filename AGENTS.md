# AGENTS.md

Panduan kerja untuk semua coding agent (Claude Code, Codex, Cursor, Copilot) maupun manusia yang
menulis kode di repo ini. Baca file ini dan [`.agents/memory.md`](.agents/memory.md) **sebelum**
mulai bekerja.

- Apa yang dibangun dan kenapa → [PRD.md](PRD.md)
- Cara menjalankan project → [README.md](README.md)
- Keputusan, status, dan konteks terakhir → [.agents/memory.md](.agents/memory.md)
- Cara kerja service (lifespan, alur request, menambah agent) → [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)
- Tabel, relasi, dan alur penghapusan data (ERD) → [docs/DATA_MODEL.md](docs/DATA_MODEL.md)
- Daftar fitur dan urutan pengerjaan → [docs/ROADMAP.md](docs/ROADMAP.md)
- Branch, commit, PR, dan release → [CONTRIBUTING.md](CONTRIBUTING.md)
- Prosedur kerja berulang untuk coding agent → [Dev-time Skill](#dev-time-skill)

## Ringkasan Project

Rewrite dari `agent-service-toolkit/` (referensi, **jangan diubah**): service agent berbasis
LangGraph yang diekspos lewat FastAPI (invoke + SSE streaming), dengan Python client dan UI
Streamlit.

| Komponen | Teknologi |
|---|---|
| Bahasa | Python 3.12+ |
| Agent | LangGraph, LangChain |
| API | FastAPI + Uvicorn, SSE |
| Persistence | Postgres-only ([ADR 0001](docs/adr/0001-postgres-only.md)): `AsyncPostgresSaver` + SQLAlchemy Core async + Alembic, driver psycopg 3 |
| Data source | Postgres read-only lewat psycopg pool, sqlglot (guard SQL), pyarrow (Parquet). Extra `analytics` (F39) |
| Client | httpx (sync + async) |
| UI | Streamlit. **Mulai F32:** frontend React + TypeScript di `frontend/` ([ADR 0003](docs/adr/0003-frontend-stack.md)), Streamlit menjadi dev console |
| Tooling | uv, ruff, pyrefly, pytest, pre-commit |
| Packaging | uv workspace: library `agent_service` di root + server `agent_api` di `server/` ([ADR 0008](docs/adr/0008-server-package-and-layers.md)). Satu `uv.lock`, semua perintah dijalankan dari root |

Arah Fase 2 (M4–M11) ada di [docs/ROADMAP.md](docs/ROADMAP.md) dan keputusan besarnya di
[docs/adr/](docs/adr/README.md).

## Perintah

```bash
uv sync                                   # install dependency (termasuk dev)
uv run pytest                             # semua test
uv run pytest --cov --cov-report=term     # test + coverage (agent_service + agent_api)
uv run ruff check . --fix                 # lint
uv run ruff format .                      # format
uv run pyrefly check                      # type check
docker compose up -d postgres             # database untuk dev dan test
docker compose up demo-seed               # dataset demo data source (F39), user read-only
uv run python -m agent_service.run_migrate   # migrasi skema (Alembic + checkpointer)
uv run python -m agent_service.manage create-user demo   # buat akun login
uv run python -m agent_api.export_contracts              # ekspor ulang contracts/ (FR-35)
uv run python -m agent_service.run_evals evals/skills.yaml   # eval agent lewat API (FR-41)
uv run python -m agent_api.run_service       # jalankan API di :8080
docker compose up -d --build sandbox-runner   # sandbox kode (F37); runner hanya jalan di container
docker compose build sandbox-image           # setelah mengubah server/docker/sandbox/requirements.in
                                             #   dan compile ulang lock (README § Library sandbox)
uv run streamlit run src/agent_service/ui/app.py  # jalankan dev console Streamlit di :8501
cd frontend                                # perintah frontend dijalankan dari sini (corepack
corepack pnpm install                      #   membaca versi pnpm dari package.json di folder kerja)
corepack pnpm dev                          # frontend di :5173, /api di-proxy ke :8080
corepack pnpm run check                    # tipe API vs contracts/, tsc, ESLint
corepack pnpm test                         # Vitest
```

Sebelum menyatakan pekerjaan selesai, jalankan: `ruff check`, `ruff format --check`,
`pyrefly check`, dan `pytest`. Semua harus hijau. Jika API berubah, jalankan juga
`export_contracts` dan `corepack pnpm generate:api` (di `frontend/`), lalu sertakan
`contracts/` dan `frontend/src/api/` (`schema.d.ts`, `stream-event.d.ts`) di commit yang sama
(CONTRIBUTING § Kontrak API). Jika `frontend/` berubah, jalankan juga `check` dan `test` frontend.

## Struktur Folder Target

```text
src/agent_service/   # LIBRARY (mesin agent, tanpa FastAPI)
├── core/      # Settings, logging, konstanta global
├── llm/       # ModelFactory, FakeModel
├── agents/    # BaseAgent, AgentRegistry, implementasi agent, tools
├── memory/    # Engine Postgres, migrasi Alembic, CheckpointerProvider, repository tabel
├── schema/    # Pydantic model untuk API (TANPA dependency UI)
├── client/    # AgentClient
└── ui/        # Streamlit app dan komponen view
tests/         # test library, mirror struktur src/agent_service/
conftest.py    # fixture bersama untuk tests/ dan server/tests/

server/              # SERVER (lapisan HTTP, F51, ADR 0008)
├── src/agent_api/   # lapisan HTTP, per layer (F52, docs/ARCHITECTURE.md § Layer agent_api)
│   ├── main.py  lifespan.py  container.py   # create_app, lifespan, composition root
│   ├── core/        # ServerSettings, Registry generik
│   ├── providers/   # registry search, sandbox, artifact store
│   ├── api/         # deps.py, errors.py, routes/
│   ├── services/    # logika tanpa FastAPI: run input, streaming, thread, project, auth
│   └── sandbox_runner/  # app kedua untuk container sandbox-runner
├── tests/           # test yang menjalankan app/runner, mirror src/agent_api/ (+ integration/)
├── config/          # datasources.yaml, catalogs/ (konfigurasi operator, di-mount ke container)
└── docker/          # Dockerfile, sandbox.Dockerfile, demo/
```

**Tambahan Fase 2** (dibuat oleh fitur di kolom kanan, bukan sebelumnya):

```text
src/agent_service/
├── harness/     # ContextBuilder, SkillRegistry, ContextPolicy, tool harness,  F27–F30, F36,
│                #   retry guard, plan & verify                                 F47, F50
├── skills/      # skill built-in: builtin/<name>/SKILL.md (data, bukan kode)   F28, F40
├── files/       # ArtifactStore, Workspace, renderer PDF                       F35, F36, F42
├── sandbox/     # Sandbox protocol, DockerSandbox, FakeSandbox, kernel/thread  F37, F49
├── datasource/  # DataSourceRegistry read-only, QueryGuard, profiler, catalog  F39, F48
├── knowledge/   # parser, chunker, embedder, retriever                         F43, F44
├── worker/      # scheduler, job runner, task ingestion                        F41, F43
└── evals/       # runner dan scorer eval                                       F31
frontend/        # React + TypeScript (Vite, shadcn/ui, assistant-ui)           F32
contracts/       # openapi.json, stream-event.schema.json (hasil generate)      F25
evals/           # dataset eval (YAML)                                          F31
server/config/catalogs/  # data catalog YAML per data source (semantic layer)   F48
```

### Batas dependensi antar layer

Panah berarti "boleh import". Import ke arah sebaliknya **dilarang**.

```text
agent_api (server) ──► agent_service (library)     tidak pernah sebaliknya
ui ──► client ──► schema
agent_api ──► agents ──► llm ──► core
agent_api ──► memory ──► core
agent_api ──► schema
```

- **Library tidak pernah meng-import `agent_api`**, `fastapi`, `starlette`, `jwt`, `uvicorn`,
  atau multipart. Dijaga `tests/test_package_boundary.py`.
- `schema/` hanya boleh bergantung pada `pydantic` dan standard library. Tidak boleh import
  `streamlit`, `fastapi`, atau `langgraph`.
- `client/` dan `ui/` tidak boleh import `agents/`, `agent_api`, atau `llm/`. Keduanya bicara ke
  service hanya lewat HTTP.
- Test yang menjalankan app FastAPI atau sandbox runner ada di `server/tests/`, bukan `tests/`.
- **Layer `agent_api`** (dijaga `server/tests/test_layers.py`): `app.state` hanya disentuh
  `lifespan.py` dan `api/deps.py`; `services/` tidak meng-import `fastapi`/`starlette`; `api/`
  tidak meng-import `providers/`; `Registry.resolve()` hanya di `container.py`. Objek baru
  dirakit di `container.py` dan dibaca route lewat dependency di `api/deps.py`. Service menolak
  input dengan exception domain, yang dipetakan ke status HTTP di `api/errors.py`.

**Batas layer Fase 2:**

```text
agent_api ──► agents ──► harness ──► llm, memory, files, sandbox ──► core
agents ──► datasource, knowledge ──► memory ──► core
worker ──► client (menjalankan agent lewat HTTP), knowledge, memory
evals ──► client
frontend ──► contracts (tipe hasil generate), lewat HTTP saja
```

- `harness/` tidak boleh import `agents/` atau `agent_api`. Agent memakai harness lewat komposisi
  ([ADR 0002](docs/adr/0002-own-harness.md)).
- Kode buatan model **tidak pernah** dijalankan di proses service (`exec`, `eval`, subprocess).
  Semua eksekusi lewat `sandbox/` (NFR-10). Sandbox tidak pernah menerima kredensial database:
  data masuk lewat `run_sql` di service lalu workspace ([ADR 0007](docs/adr/0007-code-as-action-execution.md)).
- Kemampuan analitik dibangun dari **primitif generik + pengetahuan + loop kerja**, bukan satu
  fungsi per skenario. Tidak ada nama domain di tool, prompt agent, atau skill (NFR-13). Pengetahuan
  data ada di `server/config/catalogs/`, dan pengetahuan metode ada di skill
  ([ADR 0006](docs/adr/0006-data-catalog-semantic-layer.md)).
- `frontend/src/components/ui/` adalah salinan vendor shadcn/ui dan tidak diedit. Komponen
  aplikasi hanya menyusun komponen vendor ([ADR 0003](docs/adr/0003-frontend-stack.md)).

## Prosedur Penulisan Kode

Saat menghasilkan kode, ikuti langkah berikut secara berurutan:

1. **Klarifikasi Input/Output**: Tentukan tipe data masuk dan keluar. Jika ambigu, tanyakan ke
   pengguna sebelum menulis kode.
2. **Tulis Signature + Docstring**: Definisikan fungsi/class dengan type hint lengkap dan docstring
   singkat (satu baris ringkasan, parameter, return, exception). Utamakan class dibandingkan
   function (lihat [Class vs Function](#class-vs-function)).
3. **Implementasi Paling Sederhana**: Tulis versi yang paling mudah dibaca, bahkan jika sedikit
   lebih panjang. Jangan optimasi dulu.
4. **Review Mental Zen**: Periksa apakah ada:
   - Nama yang membingungkan → ganti.
   - Nesting > 2 level → refactor.
   - `except` terlalu luas → persempit.
   - Magic number → jadikan konstanta bernama.
5. **Sertakan Contoh Penggunaan**: Berikan satu blok `if __name__ == "__main__":` atau doctest yang
   mendemonstrasikan pemanggilan.

### Penjelasan per langkah

**Langkah 1: Klarifikasi Input/Output.** Tuliskan tipe sebagai type hint atau Pydantic model,
bukan `dict` bebas. Kalau ada lebih dari satu interpretasi yang masuk akal (misalnya "riwayat"
berarti semua message atau hanya message human/ai), **berhenti dan tanyakan**. Jangan menebak.

**Langkah 2: Signature + Docstring.** Format docstring adalah Google-style:

```python
class ThreadTitleBuilder:
    """Membuat judul thread dari message human pertama."""

    def __init__(self, max_length: int = TITLE_MAX_LENGTH) -> None:
        """Inisialisasi builder.

        Args:
            max_length: Panjang maksimum judul, dalam karakter.
        """
        self._max_length = max_length

    def build(self, messages: list[BaseMessage]) -> str:
        """Ambil konten message human pertama, dipotong ke `max_length`.

        Args:
            messages: Daftar message dalam satu thread, urut kronologis.

        Returns:
            Judul thread, atau `DEFAULT_TITLE` jika tidak ada message human.

        Raises:
            TypeError: Jika konten message bukan string.
        """
```

**Langkah 3: Implementasi paling sederhana.** Pilih `for` loop yang jelas daripada comprehension
bertingkat. Pilih beberapa `if` dengan early return daripada ekspresi ternary berantai. Optimasi
hanya jika ada bukti (profil/benchmark), dan catat alasannya di `.agents/memory.md`.

**Langkah 4: Review Mental Zen.** Checklist yang harus lolos sebelum commit:

| Cek | Aturan | Contoh perbaikan |
|---|---|---|
| Nama | Nama menjelaskan *apa*, bukan *bagaimana*. Hindari `data`, `tmp`, `res`, `handle`. | `res` → `chat_message` |
| Nesting | Maksimal 2 level di dalam satu function/method. | Early return, ekstrak method privat |
| `except` | Tangkap exception spesifik. `except Exception` hanya di batas sistem (handler SSE terluar), wajib di-log dengan `logger.exception`. | `except Exception` → `except httpx.HTTPStatusError` |
| Magic number | Semua literal angka/string bermakna jadi konstanta `UPPER_CASE` di modul atau `core/constants.py`. | `k=5` → `RETRIEVER_TOP_K = 5` |
| Panjang | Function/method sekitar ≤ 40 baris. | Pecah menjadi method privat |

**Langkah 5: Contoh penggunaan.** Setiap modul publik punya salah satu dari:

```python
if __name__ == "__main__":
    builder = ThreadTitleBuilder(max_length=20)
    print(builder.build([HumanMessage("Halo, tolong ringkas dokumen ini")]))
```

atau doctest di docstring (`>>> ...`), yang ikut dijalankan pytest via `--doctest-modules`.

## Class vs Function

**Default: class.** Gunakan class untuk komponen yang punya **state, dependency, atau lifecycle**:

- `Settings`, `ModelFactory`, `AgentRegistry`, `BaseAgent` beserta subclass-nya
- `CheckpointerProvider`, `StreamService`, `AgentClient`, view Streamlit

Class membuat dependency eksplisit lewat konstruktor, mudah di-mock di test, dan menghilangkan
kebutuhan global state.

**Pengecualian: function lebih baik** pada kasus berikut. Setiap kali memilih function, alasannya
harus jelas termasuk salah satu kategori ini:

| Kasus | Kenapa function lebih baik |
|---|---|
| **Node LangGraph** murni | LangGraph memanggil node sebagai `callable(state) -> dict`. Function murni bisa dites dengan satu baris (`assert node(state) == {...}`). Membungkusnya dalam class hanya menambah boilerplate tanpa state. Node yang butuh dependency (model, tools) dijadikan **method** pada class agent builder, bukan class terpisah. |
| **Tool LangChain (`@tool`)** | Decorator `@tool` membaca signature dan docstring function untuk membuat schema tool yang dikirim ke LLM. Method instance membuat `self` ikut terbaca dan merusak schema. |
| **Transformasi murni** tanpa state | Contoh: `langchain_to_chat_message(msg) -> ChatMessage`. Class di sini hanya jadi namespace. *"Simple is better than complex."* Modul sudah berfungsi sebagai namespace. |
| **Dependency FastAPI & entrypoint** | `Depends(current_principal)` dan `main()` adalah konvensi framework/CLI, dan function adalah bentuk yang diharapkan. |
| **Fixture pytest** | Pytest mendefinisikan fixture sebagai function. |

**Aturan praktis:** jika sebuah class hanya berisi `__init__` + **satu** method publik dan tidak
menyimpan state yang berubah, ubah menjadi function. Sebaliknya, jika beberapa function terus
saling mengoper argumen yang sama (`settings`, `model`, `checkpointer`), satukan ke dalam class.

## Aturan Zen Tambahan

1. **Tidak ada side effect saat import.** Tidak ada `Settings()`, `get_model()`, compile graph, atau
   koneksi DB di level modul. Semua dibuat di factory/lifespan.
   *Kode lama:* `core/settings.py:262`, `agents/langgraph_supervisor_agent.py:8`.
2. **Tidak ada global yang bisa dimutasi.** Dependency di-inject lewat konstruktor atau disimpan di
   `app.state`. Checkpointer diberikan saat `graph.compile(checkpointer=...)`, bukan ditempel
   belakangan. *Kode lama:* `agents/agents.py:34`, `service/service.py:112-114`.
3. **Waktu dan nilai dinamis dihitung saat dipakai**, bukan saat import.
   *Kode lama:* `current_date` di `agents/research_assistant.py:39`.
4. **`logging`, bukan `print`.** Satu logger per modul: `logger = logging.getLogger(__name__)`.
5. **Tidak ada mutable default** (`def f(data: dict = {})`). Gunakan `None` atau
   `field(default_factory=dict)`. *Kode lama:* `agents/bg_task_agent/task.py:32`.
6. **Error HTTP yang tepat.** Agent tidak dikenal → 404, input tidak valid → 422, bukan 500.
   Definisikan exception domain (`AgentNotFoundError`) dan petakan di exception handler.
7. **Resource mahal dibuat sekali** (vector store, HTTP client, LLM client) lalu di-reuse.
   *Kode lama:* `agents/tools.py:60-68` membangun Chroma di setiap tool call.
8. **Explicit is better than implicit.** Jangan bergantung pada pencocokan string nama node
   (`"supervisor" in node`, `service/service.py:282`). Gunakan tag/metadata eksplisit.

## Konvensi

- **Type hint wajib** di semua signature publik dan privat. `Any` hanya dengan komentar alasan.
- **ruff**: line length 100, target py312, rule set `E,F,I,UP,B,SIM`.
- **Komentar**: default tanpa komentar. Tulis komentar hanya untuk menjelaskan *kenapa* sesuatu
  tidak jelas. Docstring tetap wajib (Langkah 2).
- **Penamaan**: class `PascalCase`, function/method `snake_case`, konstanta `UPPER_CASE`,
  privat diawali `_`.
- **Settings**: semua env var dibaca lewat `Settings` (pydantic-settings). Tidak ada
  `os.environ[...]` di luar `core/`.
- **Async**: kode I/O di service bersifat `async`. Jangan memanggil fungsi blocking di event loop.

## Testing

- Setiap class publik punya test yang mirror package-nya: library di `tests/` (mirror
  `src/agent_service/`), server di `server/tests/` (mirror `server/src/agent_api/`). Fixture
  bersama ada di `conftest.py` root, karena pytest hanya memakai `conftest.py` di folder test dan
  induknya.
- LLM dites dengan `FakeModel` dari `llm/`. **Tidak ada network call di unit test.**
- Endpoint dites dengan `httpx.AsyncClient` + `ASGITransport` dan registry berisi agent fake.
- Test yang menyentuh database memakai fixture `database_url` (Postgres asli, database test
  terpisah per sesi). Butuh `docker compose up -d postgres`. Kode async yang memakai psycopg
  harus berjalan di `SelectorEventLoop` (loop default Windows tidak didukung psycopg).
- Test integrasi (Docker, API asli) diberi marker `@pytest.mark.integration` dan dilewati secara
  default.
- Target coverage ≥ 80%.

## Git Workflow

Ringkasan. Detail lengkap ada di [CONTRIBUTING.md](CONTRIBUTING.md).

- Strategi: **Git Flow ringan**. `main` berisi rilis, `develop` adalah integrasi dan default
  branch.
- Satu fitur dari ROADMAP = satu branch `feature/Fxx-<slug>` yang dibuat dari `develop`. Contoh:
  `feature/F05-agent-registry`.
- Commit message memakai **Conventional Commits dalam bahasa Inggris**:
  `<type>(<scope>): <subject>`. Subject imperatif, huruf kecil, tanpa titik, ≤ 72 karakter. Body
  menjelaskan *kenapa*. Footer berisi `Refs: Fxx`.
- Commit atomik: satu perubahan logis, test ikut di commit yang sama, setiap commit lolos hook dan
  test. Ikuti **Rencana commit** milik fitur di ROADMAP.
- Jangan pernah memakai `--no-verify`, force-push ke `main`/`develop`, atau commit langsung ke
  branch permanen.
- PR ke `develop` dengan judul = squash title dari ROADMAP, lalu **squash merge**.
- Release per milestone lewat `release/vX.Y.Z` → `main` dengan **`--no-ff`** (bukan squash), tag
  annotated, lalu back-merge ke `develop`.
- Commit atau push hanya dilakukan jika diminta user.

## Dev-time Skill

Prosedur kerja berulang ditulis sebagai skill (format [Agent Skills](https://agentskills.io)) di
`.claude/skills/`. Claude Code memicunya otomatis dari deskripsinya. Agent lain dan manusia
membaca file `SKILL.md`-nya langsung sebelum mengerjakan tugas yang cocok.

| Skill | Kapan dipakai |
|---|---|
| [`feature-workflow`](.claude/skills/feature-workflow/SKILL.md) | Mengerjakan satu fitur ROADMAP: Langkah 1, implementasi, verifikasi, dokumentasi |
| [`git-handoff`](.claude/skills/git-handoff/SKILL.md) | Menyusun daftar command git untuk user. Agent tidak pernah menjalankan git |
| [`release`](.claude/skills/release/SKILL.md) | Menyiapkan rilis milestone: versi, CHANGELOG, kontrak, command release |
| [`memory-maintenance`](.claude/skills/memory-maintenance/SKILL.md) | Entri Decision Log, Status, dan arsip memory.md saat > ±300 baris |

Skill ini untuk **mengembangkan repo**, berbeda dengan skill runtime produk di
`src/agent_service/skills/` (F28) yang dimuat oleh agent service.

## Definition of Done

- [ ] Prosedur 5 langkah diikuti, dan checklist Review Mental Zen lolos.
- [ ] Lint, format, type check, dan test hijau.
- [ ] Ada contoh penggunaan (`__main__` atau doctest).
- [ ] README diperbarui jika ada perintah/env var/endpoint baru.
- [ ] `contracts/` diekspor ulang jika schema atau route API berubah.
- [ ] `docs/ARCHITECTURE.md` diperbarui jika alur atau desain berubah, dan
      `docs/DATA_MODEL.md` jika skema data berubah.
- [ ] PRD diperbarui jika requirement berubah.
- [ ] Status fitur di [docs/ROADMAP.md](docs/ROADMAP.md) diperbarui.
- [ ] **`.agents/memory.md` diperbarui** jika ada keputusan desain, perubahan scope, atau pelajaran
      penting (tambahkan entri baru di paling atas Decision Log).
