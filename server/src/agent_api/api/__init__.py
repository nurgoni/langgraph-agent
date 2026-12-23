"""Lapisan HTTP: dependency FastAPI, pemetaan error, dan router (F52).

`deps.py` adalah satu-satunya pembaca `app.state`. Layer ini tidak meng-import `providers/`;
objek siap pakai diambil dari `AppContainer`.
"""
