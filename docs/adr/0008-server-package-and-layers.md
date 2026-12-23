# 0008: Package `server/` (`agent_api`) terpisah dari library, dengan layer dan registry eksplisit

- **Status:** Accepted
- **Tanggal:** 2026-12-16
- **Fitur terkait:** F51, F52
- **Referensi pola:** project `order-system`, roadmap phase 01–03 (lifespan, container DI, registry)

## Konteks

`src/agent_service/` berisi dua hal yang berbeda sifatnya:

- **Mesin agent** (library): `core`, `llm`, `agents`, `harness`, `memory`, `files`, `sandbox`,
  `datasource`, `schema`, `client`, `evals`, `ui`.
- **Pengantar HTTP** (aplikasi): `service/` (FastAPI, route, auth, streaming) dan sandbox runner.

Batas keduanya sudah bersih: tidak ada modul library yang meng-import `service/`. Tetapi batas itu
hanya terlihat dari test layering, bukan dari packaging. Library ikut membawa FastAPI, dan
`service/app.py` (±300 baris) merakit semuanya sekaligus: resource, provider, service, dan router.
`service/dependencies.py` punya 12 getter yang masing-masing membaca `app.state` dengan nama
berbeda.

## Keputusan

**1. Dua package dalam satu uv workspace.**

```text
pyproject.toml          library `agent-service` + root workspace (members = ["server"])
src/agent_service/      library (nama package tidak berubah)
server/pyproject.toml   aplikasi `agent-service-api`, bergantung ke agent-service (workspace)
server/src/agent_api/   lapisan HTTP + sandbox runner
server/config/          datasources.yaml, catalogs/
server/docker/          Dockerfile, sandbox.Dockerfile, demo/
```

Library tidak pernah meng-import `agent_api` (dijaga test). FastAPI, uvicorn, PyJWT, dan
python-multipart hanya menjadi dependency `server`.

**2. Layer `agent_api` (F52), mengikuti order-system phase 02–03.**

```text
main ──► lifespan ──► container ──► services, providers, core, agent_service
main ──► api ──► services ──► core, agent_service
providers ──► core.registry, agent_service
sandbox_runner ──► agent_service.sandbox      (aplikasi kedua, terpisah dari sisa agent_api)
```

| Lapisan | Boleh | Tidak boleh |
|---|---|---|
| `api/routes` | Status code, header, parsing, SSE framing | Aturan bisnis, `resolve()` registry |
| `api/deps` | Membaca `app.state.container` (satu-satunya tempat) | Logika selain merakit dependency |
| `services` | Orkestrasi, kepemilikan, exception domain | `import fastapi`/`starlette` |
| `providers` | Mendaftarkan factory dan memilih key dari settings | Dipanggil selain dari container |
| `container` | Membuat, me-resolve, membuka, dan menutup resource | `import fastapi` |

**3. Registry dibuat oleh fungsi, didaftarkan eksplisit, lalu dibekukan.** Kelima bagian pola
order-system (contract, registry, register, discovery, resolve) tetap ada, dengan satu
penyesuaian: registry **bukan variabel global** yang diisi decorator saat import. Setiap jenis
provider punya satu fungsi (`search_registry()`, `sandbox_registry()`, ...) yang membuat registry,
mendaftarkan semua key secara eksplisit, lalu `freeze()`. Resolve hanya terjadi di
`build_container`, sekali (scope process).

**4. `ServerSettings` terpisah.** Konfigurasi yang hanya dibaca `agent_api` (host/port, JWT,
CORS, sandbox client, registry data source, artifact) pindah ke `ServerSettings` di `agent_api`.
Library `Settings` hanya berisi yang dibaca library.

**5. Bentuk respons error tetap `{"detail": str}`** (NFR-6). Kontrak API tidak berubah oleh
F51 maupun F52.

## Alternatif yang ditolak

| Alternatif | Alasan ditolak |
|---|---|
| Folder `backend/` berisi semua kode Python (tanpa memisah package) | Batas mesin vs pengantar tetap tidak terlihat di packaging, dan library tetap membawa FastAPI |
| Repository terpisah | `contracts/`, e2e Compose, rilis, dan dokumen harus dipecah. Biaya tinggi tanpa konsumen kedua |
| Registry global + decorator + side-effect import (persis order-system) | Melanggar Zen #2 (global yang dimutasi) dan Zen #8 (explicit). Order-system sendiri butuh fixture isolasi registry di test dan mengalami bug "registry kosong" |
| Format error `{"error": {code, message, request_id}}` | Mengubah kontrak frontend. Dicatat sebagai kemungkinan perubahan terpisah |

## Konsekuensi

- Pemisahan dilakukan dua langkah: F51 (mekanis: package, import, path) lalu F52 (desain:
  container, registry, layer, `ServerSettings`). Kontrak API dicek tidak berubah di keduanya.
- Satu `uv.lock` dan satu `.venv` untuk kedua package. `uv run` tetap dijalankan dari root.
- `conftest.py` pindah ke root repo, supaya fixture bersama berlaku untuk `tests/` dan
  `server/tests/`.
- Image Docker dibangun dengan context root (butuh library dan server), dan `.dockerignore`
  mengecualikan `frontend/`.
- Fitur berikutnya yang menyentuh HTTP atau sandbox runner (F49, F50, F41) dikerjakan di
  `server/`.

## Catatan implementasi (F52, 2026-12-23)

Keputusan di atas tetap berlaku. Penyesuaian saat implementasi:

- **Factory registry bertipe `ServerSettings → T`**, bukan selalu `→ AsyncContextManager[T]`.
  Provider tanpa resource (search) langsung mengembalikan objeknya, karena agent dibangun sinkron
  sebelum lifespan. Provider dengan resource (sandbox, artifact store) mengembalikan async context
  manager.
- **Perakitan dua tahap.** `build_blueprint` (sinkron, saat `create_app`) membuat registry skill,
  registry data source, dan agent. `build_container` (async context manager, di lifespan) membuka
  resource dan menghasilkan `AppContainer` beku. Keduanya di `container.py`.
- **`errors.py` di `api/`, bukan `core/`.** Isinya handler FastAPI, sedangkan `core/` hanya berisi
  fondasi tanpa dependency ke layer lain (`settings.py`, `registry.py`).
- **`Authenticator` di `services/auth.py`, bukan `core/security.py`.** Ia memakai repository user
  dan PyJWT, tidak memakai FastAPI. Pembacaan header Bearer tetap di `api/deps.py`.
- **`InvalidRunInputError`.** `run_input` sebelumnya me-raise `RequestValidationError` milik
  FastAPI. Kini service me-raise exception domain, dan `api/errors.py` meneruskannya ke handler
  validasi bawaan FastAPI, jadi respons 422 identik.
- **`sandbox_runner/` punya `app.state` sendiri.** Ia app FastAPI kedua, jadi aturan "`app.state`
  hanya di `lifespan.py` dan `api/deps.py`" berlaku untuk app service saja.
- Aturan layer dicek `server/tests/test_layers.py` lewat AST.
