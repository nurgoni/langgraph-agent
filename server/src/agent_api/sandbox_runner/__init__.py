"""Service `sandbox-runner` (F37): app FastAPI terpisah yang memegang akses Docker.

Berjalan di container sendiri (`python -m agent_api.sandbox_runner.run`), tidak memakai
`AppContainer` milik service utama.
"""
