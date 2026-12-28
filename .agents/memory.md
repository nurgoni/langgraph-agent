# Project Memory

Memori kerja untuk coding agent dan kontributor. Baca sebelum mulai bekerja dan perbarui setelah
ada keputusan penting (lihat Definition of Done di [AGENTS.md](../AGENTS.md)). Prosedur kerja
berulang ada di dev-time skill `.claude/skills/` (daftar di AGENTS.md § Dev-time Skill).

**Aturan file ini** (skill `memory-maintenance`):

- Entri Decision Log bersifat append-only, dan entri terbaru ditaruh **paling atas**.
- Entri yang salah tidak dihapus. Tambahkan entri baru yang membatalkannya ("Supersedes: ...").
- Jaga file tetap ringkas (< ~300 baris) karena dimuat otomatis di setiap sesi. Entri milestone
  yang sudah dirilis dipindah utuh ke `.agents/archive/`, dan keputusan besar ke `docs/adr/`.
- Tanggal ditulis absolut (YYYY-MM-DD).

## Status Saat Ini

- **Fase:** v0.7.0 (M7 Files & Execution) dirilis 2026-11-18. PR release #46 ter-squash ke `main`;
  back-merge ke `develop` diselesaikan agent 2026-11-19 (`efe7364`, menunggu user push `develop`
  dan menghapus `release/v0.7.0` remote).
- **Berikutnya:** M8 Analytics Core: F47 → F39 → F48 → F51 → F52 → F49 → **F50** → F40. Sampai
  F49 sudah di-commit user. Sebelum F50: perbaikan library sandbox (`fix/sandbox-libraries`,
  menunggu commit user) dari review produk 2026-12-23. Berikutnya **F50** (plan & verify).
- **Repo:** remote `origin` = `https://github.com/nurgoni/langgraph-boilerplate-agent.git`.
  User yang melakukan push. CLI `gh` tidak terpasang, jadi PR dibuka lewat web.
- **Arsip:** Decision Log M0–M4 ada di
  [archive/decision-log-m0-m4.md](archive/decision-log-m0-m4.md), F26–F31 di
  [archive/decision-log-m4-m5.md](archive/decision-log-m4-m5.md), dev-time skill + F32–F34 di
  [archive/decision-log-m6.md](archive/decision-log-m6.md), dan F35–F38 beserta entri pasca rilis
  v0.7.0 di [archive/decision-log-m7.md](archive/decision-log-m7.md).
- **Terakhir diperbarui:** 2026-12-24 (library sandbox)

## Aturan Kerja

Keputusan user yang berlaku untuk semua pekerjaan. Detail asalnya ada di arsip.

- **Git dijalankan user** (F21): agent tidak menjalankan command git apa pun, termasuk yang
  read-only (`git status`, `git diff`, `git log`), juga di dalam rangkaian perintah verifikasi.
  Agent menulis daftar command (skill `git-handoff`). Branch dihapus lokal dan remote segera
  setelah di-merge.
- **Bahasa:** dokumen, docstring, dan komentar berbahasa Indonesia. Identifier, pesan error/log,
  commit message, docstring `@tool`, prompt agent, dan teks UI berbahasa Inggris.
- **Langkah 1 setiap fitur:** keputusan yang ambigu ditanyakan ke user sebelum menulis kode, dan
  jawabannya dicatat di ROADMAP (Langkah 1) dan Decision Log.
- **Class sebagai default**, function hanya untuk kasus di AGENTS.md § Class vs Function.
- **Settings:** nama field huruf kecil, `env_ignore_empty=True`. Test membuat `Settings` dengan
  `_env_file=None` supaya `.env` developer tidak terbaca.

## Pelajaran Lintas Fitur

Ringkasan pelajaran dari M0–M6 yang masih berlaku (detail di arsip dan entri fitur terkait).

- **Windows + psycopg:** async psycopg butuh `SelectorEventLoop` (uvicorn:
  `loop="asyncio:SelectorEventLoop"`). Pakai `127.0.0.1`, bukan `localhost`, untuk port compose.
  Selalu set `connect_timeout` (default 130 detik).
- **Windows + uv:** `uv sync`/`uv remove` gagal saat service/UI yang memakai paket masih berjalan;
  pakai `--no-sync`, lalu sync setelah proses berhenti. `uv lock --offline` cukup untuk bump versi.
- **Edit file lewat shell:** heredoc panjang atau berisi banyak backtick bisa gagal di-parse, dan
  `\n` di string Python bisa menjadi baris baru sungguhan. Tulis script ke scratchpad lalu
  jalankan, atau pakai Edit. Periksa hasilnya.
- **pyrefly:** `StateGraph(TypedDict)` perlu `# pyrefly: ignore[bad-specialization]`. Override
  method wajib punya semua parameter induk. Return node berupa TypedDict update eksplisit, bukan
  `{**typed_dict}`. `SystemMessage.text`, bukan `.content`. Hindari suppression lain; cari tipe yang
  benar (`UsageMetadata`, `dataclasses.replace`).
- **Hook pre-commit:** pyrefly memeriksa file untracked, dan perubahan yang belum di-stage
  disimpan sementara. File untracked yang bergantung pada perubahan commit berikutnya harus
  disingkirkan sementara. `ruff format --check .` juga memformat blok Python di Markdown.
- **Test:** pytest `--import-mode=importlib`, jadi file test tidak saling import dan fixture
  `conftest.py` hanya berlaku di foldernya. `ASGITransport` tidak menjalankan lifespan. Respons
  `FakeModel` berputar. Tabel migrasi baru masuk `KEPT_TABLES` di `conftest.py` root (sejak F51).
- **Dua package (F51):** library di `src/agent_service/` + `tests/`, server di
  `server/src/agent_api/` + `server/tests/`. Semua `uv run` dari root. Test yang menjalankan app
  atau runner ditaruh di `server/tests/`. `tests/test_package_boundary.py` gagal jika library
  meng-import `agent_api` atau pustaka HTTP.
- **Layer server (F52):** objek baru dirakit di `container.py` (`build_blueprint` jika dibutuhkan
  agent sebelum lifespan, `build_container` jika butuh resource async), ditambahkan ke
  `AppContainer`, lalu dibaca route lewat getter di `api/deps.py`. Provider yang bisa diganti
  didaftarkan di registry `providers/<jenis>.py`. Service tanpa FastAPI: tolak input dengan
  exception domain. `server/tests/test_layers.py` menjaga aturannya.
- **Verifikasi:** mutation check (patahkan logika sebentar lewat Edit, pastikan test gagal, lalu
  kembalikan) untuk test yang lulus di percobaan pertama, tetapi jangan saat e2e Docker sedang
  build. Smoke test dengan model asli (Ollama `qwen3.5:9b`) adalah satu-satunya cara menangkap
  perilaku provider; jalankan di database sementara, bukan database dev.
- **LangGraph:** reducer `add_messages` mengisi `id` in-place, jadi selalu kembalikan objek message
  baru. `interrupt()` di dalam tool menjalankan ulang semua tool call giliran itu saat dilanjutkan.
  Callback dan config diwariskan ke node dan sub-graph. `ToolNode` dengan `awrap_tool_call` mengubah exception
  apa pun dari wrapper menjadi pesan error (tuple `handle_tool_errors` tidak menyaring di sana), jadi
  pakai handler callable bertipe (`tool_error_text`). `ToolMessage` yang dikembalikan tool sendiri
  tidak mendapat `name` dari `ToolNode`.
- **Frontend:** pnpm lewat `corepack pnpm` dari dalam `frontend/` (corepack membaca
  `packageManager` dari folder kerja, bukan `--dir`; dari root pakai `corepack pnpm@<versi>`,
  seperti hook `frontend-check`). Tanpa `corepack enable` global. Registry npm
  lambat: install dan build image `web` dijalankan di background. Setelah `contracts/` berubah,
  jalankan `generate:api`. Kode aplikasi tidak mengedit vendor shadcn.
- **shadcn CLI:** butuh `pnpm` di PATH (shim `pnpm.cmd` → `corepack pnpm` di scratchpad), dan
  berhenti diam-diam (exit 0) di prompt overwrite; jawab `n` lewat stdin lalu cek file yang ditulis.
- **jsdom:** butuh polyfill `matchMedia`, `ResizeObserver`, `scrollTo`, `scrollIntoView`
  (`src/test/setup.ts`). openapi-fetch butuh base URL absolut. Daftar yang di-mount ulang selalu
  fetch ulang, jadi invalidasi query diuji lewat daftar yang tetap ter-mount.
- **E2E Docker:** build image `web` bisa melewati `BUILD_TIMEOUT_SECONDS` (900) atau putus karena
  registry. Build image terpisah tanpa timeout (dengan retry), lalu jalankan e2e. Untuk menguji fitur
  sebelumnya sambil mengerjakan fitur baru, jalankan e2e dari salinan repo di scratchpad.
- **Sandbox Docker (F37, relevan untuk F49):** volume anonim milik root kecuali image membuat
  foldernya untuk UID sandbox, tmpfs tidak bisa diisi sebelum container start, dan di Git Bash
  path `/workspace` diubah menjadi path Windows (pakai `MSYS_NO_PATHCONV=1`). Script Python di
  dalam string test e2e butuh `\\n`.
- **Data source (F39):** dataset demo memakai `setseed` dan SQL murni tanpa meta-command psql,
  supaya fixture test (`demo_database_urls`) dan `demo-seed` memakai file yang sama. Test dengan
  `create_app` tidak membaca `datasources.yaml` repo (fixture autouse `isolate_data_sources`).
  psycopg menjalankan banyak statement sekaligus hanya tanpa parameter, dan `SET` di dalam
  statement berantai tidak mengubah transaksi yang sudah berjalan (pakai `BEGIN READ WRITE`).
- **sqlglot 30:** kelas dasar node adalah `exp.Expr` (bukan `exp.Expression`) untuk type hint.
  `qualify` meng-expand `*` dan mengisi alias tabel; rujukan seluruh baris menjadi `exp.TableColumn`,
  dan subquery skalar dibungkus `exp.Subquery` (scope dicatat pada `SELECT` di dalamnya). `qualify`
  butuh skema `dict[str, object]` untuk pyrefly.
- **Docker Desktop bisa mati di tengah sesi:** test yang memakai Postgres lalu menggantung (koneksi
  tanpa `connect_timeout`). Cek `docker info` sebelum menduga bug; fixture demo kini gagal cepat.
- **Postgres + workspace:** `ORDER BY` teks memakai collation locale, jadi listing yang urutannya
  harus stabil memakai `COLLATE "C"`. `ToolRuntime` harus diberi parameter tipe
  (`ToolRuntime[HarnessContext]`).
- **Dokumen umum ikut usang:** fitur cenderung hanya menambah bagiannya sendiri. Di akhir fitur,
  periksa juga bagian umum ARCHITECTURE.md, status README, dan PRD §7–§8, serta `DATA_MODEL.md`.
- **Hook pre-commit pada file data:** `end-of-file-fixer` mengubah fixture yang sengaja diakhiri
  `\n\n` (dikecualikan), dan `check-yaml` butuh `--allow-multiple-documents` untuk lockfile pnpm.

## Decision Log

### 2026-12-24: Library sandbox dari review produk

- **Temuan review user (2026-12-23, chat biasa, model `muse-glimmer-1.5:30b` dan `qwen3.5:9b`):**
  sandbox hanya punya numpy, pandas, dan matplotlib; `pip install` gagal karena tanpa internet,
  lalu model berpikir sampai `LLM_MAX_TOKENS` (8192, termasuk reasoning) tanpa jawaban. Internal
  server error saat membuat chart ternyata `OpenAITimeoutError` (timeout model 60 detik di
  `llm/factory.py`). Web search dan database tidak ada di chat biasa karena agent default
  `chatbot` tanpa tool domain dan tool data hanya di project (sesuai desain F39). Timeout, max
  token, dan agent default belum dikerjakan; user memprioritaskan library sandbox.
- **Temuan saat memeriksa:** image sandbox tidak punya pyarrow, jadi Parquet hasil `run_sql` (F39)
  tidak bisa dibaca `run_python`. Alur F40 akan gagal di langkah pertama.
- **Keputusan user:** daftar library di `server/docker/sandbox/requirements.in`, lock penuh dengan
  hash lewat `uv pip compile` (batas `exclude-newer` sama dengan uv). Default: library analisa
  (pyarrow, scipy, statsmodels, scikit-learn), chart (seaborn), dan dokumen (openpyxl,
  python-pptx, python-docx). `pip install` gagal cepat dengan pesan jelas.
- **Keputusan desain:** `pip`/`pip3`/`pip3.12` diganti `sandbox/pip.sh` (menolak `install`,
  `download`, `wheel`; perintah lain diteruskan), dan `PIP_NO_INDEX=1` untuk `python -m pip`.
  Daftar paket ditulis di docstring `run_python`; `server/tests/docker/test_sandbox_requirements.py`
  menjaga `.in`, lock, docstring, dan Dockerfile tetap sinkron. Akses jaringan untuk sandbox
  (proxy PyPI) tidak diambil, karena mengubah ADR 0007.
- **Hasil ukur:** lock 59 paket. 1398 pytest (dari 1391). Mutation check 5/5 terbunuh. Image sandbox 649 MB →
  1,26 GB. E2E Compose 24/24 (71 dtk). Build pertama ±15 menit karena PyPI lambat.
- **Pelajaran:**
  - Model bisa membuat sinyal gagal tampak sukses: `pip install ... | tail -5` memberi exit code 0.
    Pesan error yang jelas lebih andal daripada exit code.
  - PyPI dari mesin ini putus-sambung (`Read timed out`, index tidak terjangkau sehingga pip
    melaporkan "from versions: none"). `pip install` di Dockerfile memakai cache mount BuildKit
    plus `--retries`/`--timeout`, supaya build ulang melanjutkan unduhan.
  - Di `python:3.12-slim`, `/usr/local/bin/pip` adalah symlink ke `pip3`: `COPY` ke `pip`
    menimpa `pip3` lewat symlink. Salin ke path lain, lalu buat symlink untuk setiap nama.
  - `python -m pip install` mencetak "Defaulting to user installation" ke stdout. Test e2e yang
    mem-parse stdout shell harus membuang output perintah yang tidak diuji.
  - Data run asli ada di `run_traces` (durasi, token, error per span) dan checkpoint thread. Untuk
    membacanya dari container, salin script ke `/tmp`, jalankan dengan `MSYS_NO_PATHCONV=1`, lalu
    hapus sebagai root (`exec -u 0`).

### 2026-12-23: Kernel per thread dari F49

- **Keputusan user:** ipykernel + `jupyter_client`, TTL idle 900 detik, maksimal 4 kernel aktif,
  workspace disalin utuh di setiap eksekusi. Kode ditulis agent (pola biasa, bukan pola F51/F52).
- **Keputusan desain:**
  - Runner menyusun `KernelSandbox`: Python dengan `session_id` (= `thread_id`) ke `KernelPool`,
    selain itu ke `DockerSandbox` sekali pakai. `DockerEngine` memegang semua panggilan Docker API
    dan `container_spec` (isolasi F37 di satu tempat).
  - Sel dijalankan lewat `docker exec` `kernel_cell.py` di dalam container (transport `ipc`),
    jadi runner tidak membuka port ke kernel. Timeout → `interrupt_request`; kernel yang tidak
    idle dalam 5 detik, crash, atau `exec` yang menggantung → container dibuang.
  - Semua kernel sibuk saat batas tercapai → `SandboxError` "busy" (bukan antrean). Kernel sisa
    runner lama dihapus lewat label saat start. Menghapus thread memanggil `end_session` lewat
    `SandboxSessionCleanup`; kegagalannya hanya di-log supaya hapus thread tetap 204.
  - `session_id` maksimal 256 karakter dan di-URL-encode di `DELETE /sessions/{id:path}`.
- **Hasil ukur:** probe: kernel siap 0,47 dtk setelah create, satu sel 0,4–1 dtk, interrupt
  0,01–0,04 dtk dan state bertahan. Image sandbox 526 → 649 MB. 1391 pytest (dari 1353), pyrefly
  0 error (19 suppressed). E2E Compose 23/23 (63 dtk). Mutation check 8/8 terbunuh (setelah test
  kernel sibuk yang melewati TTL ditambahkan).
- **Pelajaran:**
  - Docker API `exec` lewat httpx bisa dipakai langsung: body `application/vnd.docker.raw-stream`
    di-demux dengan `demux_logs` yang sama seperti log container. `PUT archive` bekerja pada
    container yang sedang berjalan.
  - Traceback ipykernel berisi kode warna ANSI; hapus sebelum dikirim ke model.
  - Fake Docker di test harus memberi ID container yang selalu naik. ID yang dipakai ulang setelah
    dihapus membuat test TTL lulus atau gagal secara salah.
  - `@asynccontextmanager` dengan return `AsyncIterator` memberi warning deprecation pyrefly;
    pakai `AsyncGenerator`. Warning yang sama di file F52 sudah ada sebelum F49.
  - Script yang berjalan di dalam image (bukan package) dites dengan memuatnya lewat path, dan
    konstanta yang harus sama dengan runner dijaga test paritas.
  - Kernel menampilkan nilai ekspresi terakhir seperti notebook (`f.write()` → `1`). E2E pertama
    gagal karena ekspektasi test, bukan kode. Sel di test diakhiri statement atau ekspresi yang
    memang diharapkan tampil.

### 2026-12-23: Layer dan registry server dari F52

- **Pelaksanaan:** user menulis kode bermakna dari panduan agent per commit. Agent mengerjakan
  perubahan mekanis (rename di test, pemindahan file dan import di commit 5) atas permintaan user,
  karena tidak membantu pemahaman. Penyesuaian commit ada di ROADMAP § F52.
- **Keputusan desain:**
  - Factory registry `ServerSettings → T`; perakitan dua tahap (`build_blueprint` sinkron untuk
    agent, `build_container` async CM untuk resource) karena agent harus ada saat `create_app`.
  - `errors.py` di `api/`, `Authenticator` di `services/`. `core/` hanya `settings` dan `registry`.
  - `InvalidRunInputError` menggantikan `RequestValidationError` di service; handler meneruskannya
    ke handler validasi FastAPI supaya body 422 identik.
  - Aturan layer dites lewat AST dengan perbandingan `==` (bukan "tidak ada pelanggar"), supaya
    test juga gagal jika pemilik yang sah berhenti memakai `app.state`/`resolve()`.
- **Hasil ukur:** 1353 pytest, pyrefly 0 error (19 suppressed, tidak bertambah), kontrak API
  identik. Mutation check test layer 6/6 terbunuh. E2E Compose 22/22 (53 dtk), percobaan pertama.
- **Pelajaran:**
  - pyrefly sudah menolak penulisan field frozen dataclass, jadi tidak perlu test runtime (yang
    malah butuh suppression).
  - pyrefly tidak mempersempit tipe lewat variabel bool hasil `isinstance`; pakai `if not
    isinstance(...): continue`.
  - Untuk `field_errors` pydantic pakai `pydantic_core.ErrorDetails`, bukan `Mapping[str, object]`.
  - Script pemindahan file: daftar file diambil dari isi folder, bukan dari dugaan (`test_projects.py`
    ternyata ada di `routes/`). Backup dulu, lalu jalankan ulang dari backup jika gagal di tengah.
  - `rm` dengan path dari variabel shell ditolak pemeriksaan keamanan; pakai path literal.
  - Kode user sempat berisi docstring kosong (`""" """`) yang lolos semua cek. Periksa docstring
    file yang ditulis ulang, karena ruff dan pyrefly tidak menangkapnya.

### 2026-12-22: Package server dari F51

- **Pelaksanaan:** user menulis kode dari panduan agent. Agent menyiapkan tooling, memverifikasi,
  dan menulis dokumen. Commit 1 dan 2 digabung (detail di ROADMAP § F51, Penyesuaian).
- **Hasil ukur:** 1326 pytest, pyrefly 0 error, kontrak API identik. E2E Compose 22/22 (53 dtk)
  dengan image dari `server/docker/Dockerfile`: service 827 MB, sandbox-runner 827 MB, ui 884 MB.
- **Pelajaran:**
  - Script ganti-import mekanis harus juga mencakup bentuk `from agent_service import <modul>`.
    Bentuk itu terlewat untuk `export_contracts`.
  - Path yang dihitung dengan `parents[n]` paling sering terlewat saat memindah file. Setelah
    pindah, periksa setiap `parents[` dan `__file__` di file yang dipindah dan di `conftest.py`.
  - Commit gagal karena `RM` (perbaikan setelah `git add` belum di-stage), dan karena hook ruff
    memperbaiki file. Keduanya membatalkan commit tanpa error yang jelas di `git log`.
  - `git add -A <folder>` ikut menangkap pekerjaan langkah berikutnya. Jika langkah dikerjakan di
    luar urutan, tahan dulu sampai commit sebelumnya terbentuk.
  - Re-export yang tidak sengaja (`agent_api.auth` meng-import `hash_password`) membuat import lama
    tetap lolos test. Grep rujukan lama, jangan hanya mengandalkan test hijau.
  - Jaringan mesin putus-sambung (DNS `no such host`, TLS ditolak `ghcr.io`, unduhan terpotong).
    Fixture e2e selalu `up --build`, jadi registry harus terjangkau walaupun image sudah ada.
    Build image satu per satu dengan retry, cek dengan `curl` ke endpoint token registry, lalu
    jalankan e2e dengan retry hanya untuk error jaringan.

### 2026-12-16: Pemisahan package server (F51, F52)

- **Keputusan user:** library tetap di root (`src/agent_service/`), lapisan HTTP menjadi package
  `agent_api` di `server/` (uv workspace), sandbox runner ikut pindah. Registry dibuat oleh fungsi
  dan didaftarkan eksplisit (bukan global + decorator seperti order-system). Dua PR: F51 mekanis,
  F52 desain (pola order-system phase 02–03). Bentuk error tetap `{"detail": str}`. `Settings`
  dipecah menjadi `ServerSettings`. Dikerjakan sebelum F49
  ([ADR 0008](../docs/adr/0008-server-package-and-layers.md)).
- **Aturan kerja khusus F51/F52:** semua kode Python ditulis ulang oleh user dari panduan agent
  (alur + penjelasan + kode lengkap). Agent menyiapkan tooling (pyproject, uv.lock, Docker,
  compose, CI, pre-commit), memverifikasi, dan menulis dokumen. Panduan dibagi per tahap supaya
  tidak terlalu banyak sekaligus.
- **Keputusan desain:** `hash_password`/`verify_password` pindah ke `agent_service/memory/passwords.py`
  (dipakai `manage.py` dan `Authenticator`). `tests/conftest.py` pindah ke root supaya fixture
  bersama berlaku untuk `server/tests/`. Test yang memakai app pindah ke `server/tests/`.
  `DEFAULT_DATA_SOURCES_FILE` sementara menunjuk `server/config/datasources.yaml`, lalu pindah ke
  `ServerSettings` di F52.
- **Temuan:** `.dockerignore` lama tidak mengecualikan `frontend/`, jadi `node_modules` ikut
  terkirim di setiap build image Python. Diperbaiki di tooling F51.

### 2026-11-28: Data catalog dan masking PII dari F48

- **Keputusan user:** schema katalog set lengkap (deskripsi, `pii`, catatan, metrik, dimensi,
  join, tanpa sinonim). Katalog hanya lewat tool, tanpa system prompt. Kolom hasil yang diturunkan
  dari kolom `pii` di-mask lewat lineage sqlglot; `count`, `WHERE`, dan `JOIN` tetap boleh.
- **Keputusan desain:**
  - `SchemaInspector.snapshot()` (satu query, saat data source dibuka) dipakai validasi katalog dan
    `qualify`. Katalog tidak valid → data source unavailable, dengan lima masalah pertama.
  - `PiiGuard` (`datasource/pii.py`) menelusuri scope sampai kolom tabel dasar. Fail closed hanya di
    data source yang punya kolom `pii`: `row_to_json(t)`, `pg_stats`/`information_schema`, dan `*`
    yang tidak ter-expand ditolak.
  - Error database untuk query yang membaca `pii` hanya menampilkan SQLSTATE (error cast memuat
    nilainya). `QueryFailedError.sqlstate` ditambahkan.
  - Katalog demo tidak menyebut pola tertanam, supaya eval F40 tetap menguji penemuan.
- **Hasil ukur:** smoke `qwen3.5:9b`, empat pertanyaan tanpa error tool. Gross revenue per channel
  Oktober 2026 dan energi per site September 2026 tepat sampai desimal, lewat
  `list_metrics → get_metric → run_sql`. Jumlah order 876 (termasuk cancelled, sesuai `order_count`),
  sedangkan di F39 model hanya menghitung yang completed. Permintaan email ditolak dengan penjelasan,
  dan riwayat thread tanpa email. Mutation check 11/12 terbunuh; yang bertahan adalah penjaga siklus
  CTE rekursif, yang ternyata kode mati dan dihapus.
- **Pelajaran:** `compose up <service>` menjalankan ulang dependency one-shot (`demo-seed`), jadi
  seed harus aman saat service hidup: satu transaksi per dataset. Jangan mengedit script yang
  di-mount ke container saat e2e berjalan (`sh` membacanya bertahap → exit 2). sqlglot 30
  mengarahkan rujukan diri CTE rekursif ke scope cabang anchor, jadi penelusuran scope tidak berputar. Test pertama sempat menggantung karena Docker Desktop mati,
  bukan karena kode.
  Heredoc bash kembali mengubah `\n` di string Python dan gagal parse untuk script panjang berisi
  backtick: tulis script lewat tool Write.

### 2026-11-26: Data source read-only dari F39

- **Keputusan user:** masking PII ditunda ke F48 (penanda `pii` di katalog). Profil exact sampai
  `PROFILE_EXACT_MAX_ROWS`, di atasnya `TABLESAMPLE`. Dataset demo: toko online + sensor IoT. Tool
  data di-bind ke chatbot dan research assistant hanya di project yang punya data source.
- **Keputusan desain:**
  - `datasource/` hanya bergantung pada `core/`. Pola ID data source di `core/constants.py`,
    disalin ke `schema/datasources.py` (schema hanya pydantic), dijaga sama oleh test.
  - psycopg pool langsung (bukan SQLAlchemy) dengan koneksi read-only dari callback `configure`;
    `statement_timeout` lewat `set_config(..., true)`. DSN dari env dinamis lewat `EnvReader`.
  - Registry dibuat di `create_app` dari file, dibuka di lifespan; yang gagal ditandai unavailable.
    Data source unavailable tetap boleh dipilih project.
  - `ToolCallingAgent` kini memakai `TurnModels`: daftar toolkit per giliran (skill, data) dan
    cache `bind_tools` per kombinasi tool. Tool tetap di-bind saat graph dibangun.
  - Dataset demo dan kunci jawabannya ada di `docker/demo/` (`planted_patterns.yaml`, setiap pola
    punya query cek yang dijalankan test). F40 memakai file ini.
- **Hasil ukur:** seed demo ±1 detik per dataset (22.045 order, 211.845 reading). Smoke
  `qwen3.5:9b`: sensor benar (17,2 s); toko menghitung order *completed* saja karena komentar tabel
  (26,1 s) — ambiguitas definisi metrik untuk F48/F50. Mutation check 11/11 terbunuh (satu baru
  terbunuh setelah test binding mencatat tool per panggilan model, bukan per `bind_tools`). E2E
  22/22; percobaan pertama gagal karena unduhan PyPI `sandbox-image` putus (sementara).
- **Pelajaran:** profil dari sampel melewatkan outlier langka; output sampel harus
  memperingatkannya. `regclass::text` menghilangkan schema `public` (tergantung `search_path`),
  jadi nama tabel dirakit dari `pg_namespace`. Heredoc bash kembali mengubah `\n` di string Python
  menjadi baris baru; pakai file script atau Edit.

### 2026-11-26: Batas langkah dan retry dari F47

- **Keputusan user:** `AGENT_RECURSION_LIMIT` default 50 (±24 putaran tool), exit code bukan nol
  dan timeout `run_python`/`run_shell` dihitung sebagai kegagalan, dan run yang melewati limit
  menjadi frame `error` (`/stream`) atau 500 (`/invoke`) dengan pesan `STEP_LIMIT_ERROR_DETAIL`.
- **Keputusan desain:**
  - `ToolFailureGuard` di `harness/tool_guard.py`, dipasang di luar `ToolOutputOffloader` lewat
    `around()`. Hitungan dibaca dari message sejak `HumanMessage` terakhir, nama tool dari tool call
    `AIMessage`. Default guard 3 di setiap `ToolCallingAgent`, termasuk expert supervisor.
  - Tool eksekusi menandai kegagalan dengan `ToolMessage(status="error")`, bukan pencocokan teks.
  - `recursion_limit` ada di `RunTarget` (route mengisinya dari `SettingsDep`). `build_run_input`
    punya default 50 agar test dan pemanggil lain tetap tanpa default LangGraph.
  - `AgentStepLimitError` dipetakan ke 500, bukan status baru, supaya kontrak tidak berubah.
- **Temuan:** sejak v0.7.0, agent dengan tool file menyembunyikan bug tool (`RuntimeError` menjadi
  `ToolMessage` error dan run berputar sampai 10.007 langkah, ±3 menit di test). Diperbaiki di F47.
- **Hasil ukur:** smoke `qwen3.5:9b`, tool selalu gagal. Prompt biasa: model berhenti sendiri
  setelah 3 kegagalan (23,5 s). Prompt "terus coba": 4 panggilan, 3 dijalankan, 1 diblokir, lalu
  model menjelaskan error (10,1 s). Mutation check: 8/8 terbunuh.
- **Pelajaran:** mutation check yang mematikan guard memicu loop panjang di test; jalankan dengan
  `pytest -x`, timeout per mutasi, dan output `-u` (unbuffered). Sesi yang terputus di tengah
  mutation check bisa meninggalkan mutasi di `src/`: cek baris aslinya dengan `grep -c` sebelum
  melanjutkan.

### 2026-11-26: Revisi M8 menjadi code-as-action

- **Supersedes:** urutan M8–M10 di "2026-11-15: Rencana Fase 2", rencana awal F39/F40 (tiga tool
  SQL, semantic layer sebagai skill `demo-metrics`, acceptance satu skenario), dan keputusan F37
  "satu container per eksekusi" untuk `run_python`.
- **Keputusan user (semua usulan disetujui):**
  - M8 dipecah: **M8 Analytics Core** (F47 → F39 → F48 → F49 → F50 → F40, `v0.8.0`) dan **M9
    Scheduled Analytics** (F41, F42, `v0.9.0`). Knowledge menjadi M10, Interop M11.
  - Kernel per thread (F49) dikerjakan **sebelum** F40.
  - Akses database **hanya lewat `run_sql` di service**. Sandbox tetap tanpa jaringan dan tanpa
    kredensial DB ([ADR 0007](../docs/adr/0007-code-as-action-execution.md)).
  - Semantic layer = **data catalog YAML terstruktur** per data source, sedangkan metode analisa
    tetap skill ([ADR 0006](../docs/adr/0006-data-catalog-semantic-layer.md)).
  - **Registry beberapa data source** sejak awal, dipilih per project (`data_source_ids`).
  - Batas retry berlaku untuk **semua tool**: 3 kegagalan beruntun pada tool yang sama.
- **Keputusan desain:**
  - Prinsip: agent diberi primitif (eksplorasi, query, kernel), pengetahuan (katalog + playbook),
    dan loop kerja (rencana, verifikasi, batas retry), bukan fungsi per skenario. Coverage diukur
    dengan eval lintas dua dataset demo dari domain berbeda (NFR-13).
  - Loop hipotesis untuk pertanyaan "kenapa" adalah **playbook skill**, bukan graph khusus. Rencana
    dibuat model per pertanyaan (`update_plan`), tanpa routing yang di-hardcode.
  - Ditunda ke backlog: tampilan rencana di UI (B8), uji hipotesis paralel (B9), LLM judge (B10),
    katalog lewat UI (B11). MicroVM tetap B5. Compiler metrik ditolak.
- **Temuan yang memicu revisi:** `recursion_limit` tidak pernah diatur, sehingga default LangGraph
  terpasang (10.007) praktis tanpa batas. Belum ada batas retry. `run_python` kehilangan state di
  setiap pemanggilan.

### 2026-11-15: Rencana Fase 2 (M4–M10)

- **Keputusan user:**
  - **Postgres-only**, dijalankan sebagai service di Docker Compose
    ([ADR 0001](../docs/adr/0001-postgres-only.md)).
  - **Harness dibangun sendiri**, tanpa `deepagents` atau package `langchain`
    ([ADR 0002](../docs/adr/0002-own-harness.md)). Alasan: belum ada waktu meriset perilakunya.
  - **Frontend React + TypeScript** dengan komponen standar (shadcn/ui, assistant-ui), tanpa
    komponen buatan sendiri, dan layout ala Claude dengan Projects
    ([ADR 0003](../docs/adr/0003-frontend-stack.md)). Streamlit menjadi dev console.
  - **Project = agent deklaratif** ([ADR 0004](../docs/adr/0004-project-as-declarative-agent.md)).
  - **Skill runtime built-in dulu** (`SKILL.md`, spesifikasi agentskills.io), untuk demo
    showcase. Skill lewat UI = backlog B1, tetapi setiap desain wajib menyediakan titik
    ekstensinya ([ADR 0005](../docs/adr/0005-skill-format-and-sources.md)).
  - Cron job: hasil analisa dikirim sebagai PDF di thread chat. Sumber data: database relasional.
- **Keputusan desain:**
  - Urutan: M4 Foundation → M5 Harness Core → M6 Frontend (demo) → M7 Files & Execution → M8 Data
    Analytics → M9 Knowledge → M10 Interop. Auth per user (F24) naik ke M4 karena frontend
    browser tidak boleh memegang `AUTH_SECRET`.
  - Fitur "general tools" (read/write/bash) dilebur ke F36 (workspace) dan F37 (sandbox). "Review"
    adalah skill/sub-agent, bukan tool.
  - Kode buatan model tidak pernah dijalankan di proses service (NFR-10). Referensi
    `charting_agent.py` (abh2050/langgraph_data_analytics_agents) memakai `exec()` tanpa sandbox,
    dan pola itu tidak ditiru.
  - Worker menjalankan agent lewat `AgentClient` dengan service account. Jendela waktu job dihitung
    dari waktu jadwal (UTC), dan `(job_id, window_start)` unik.
- **Di luar roadmap (ide user, jangan dijadwalkan):** memisahkan produk chat dari dev-time harness,
  seperti Claude memisahkan Claude Code dari chat biasa.
- **Pelajaran:** heredoc bash yang sangat panjang gagal dengan `ENAMETOOLONG`. Tulis konten ke file
  scratchpad, lalu `cat >>`.

## Pertanyaan Terbuka

Sinkron dengan [PRD.md §11](../PRD.md#11-open-questions). Dijawab di Langkah 1 fitur terkait:

- No. 9: library PDF (F42).
- No. 10: parser dokumen ingestion (F43).

## TODO Berikutnya

- [ ] Dari review produk 2026-12-23 (belum dikerjakan): `LLM_TIMEOUT_SECONDS` sebagai env var
      dan pesan error khusus saat model timeout, panduan `LLM_MAX_TOKENS` untuk model reasoning,
      dan agent default chat biasa (usulan: `research-assistant`, supaya ada `web_search`).
- [ ] User: pasang ruleset GitHub (CONTRIBUTING.md § Setup Awal Repo): `main` hanya "Merge",
      `develop` hanya "Squash", default commit squash = judul PR, blokir force-push. Mencegah
      ulang insiden squash rilis v0.7.0 dan judul squash yang salah (#40, #45).
- [ ] Usulkan ke user (dari audit ERD 2026-11-19): retensi `run_traces` atau hapus bersama thread,
      pembersihan artifact yatim (`thread_id` NULL lebih dari N jam), dan kebijakan hapus user.
- [ ] Setelah F32: pertimbangkan skill `api-contract-change` (ubah schema → export kontrak →
      generate tipe TS), pemicu dev-time skill berikutnya.
