"""Provider yang bisa diganti lewat konfigurasi: satu module dan satu registry per jenis (F52).

Setiap module punya dua fungsi publik: `<jenis>_registry()` membuat registry, mendaftarkan semua
implementasi, lalu membekukannya, dan `<jenis>_provider_key(settings)` memilih key dari
`ServerSettings`. Keduanya hanya dipanggil oleh `container.py`
"""
