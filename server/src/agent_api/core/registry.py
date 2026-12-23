"""Registry provider generik: contract → registry → register → freeze → resolve (F52, ADR 0008).

Satu `Registry` menyimpan factory untuk satu jenis provider (search, sandbox, artifact store),
masing-masing di bawah sebuah key. Registry dibuat dan diisi oleh satu fungsi per jenis di
`providers/`, lalu dibekukan, jadi isinya tidak berubah selama proses berjalan. `resolve()` hanya
dipanggil di composition root (`container.py`).

>>> registry = Registry[str]("greeting")
>>> registry.register("hello", lambda settings: "hello")
>>> registry.freeze()
>>> registry.keys()
['hello']
"""

from collections.abc import Callable

from agent_api.core.settings import ServerSettings

type ProviderFactory[T] = Callable[[ServerSettings], T]


class RegistryError(Exception):
    """Dasar semua kesalahan registry provider."""


class DuplicateProviderError(RegistryError):
    """key yang sama didaftarkan dua kali dalam satu registry."""

    def __init__(self, kind: str, key: str) -> None:
        """Buat pesan yang menyebut jenis provider dan key-nya."""
        super().__init__(f"{kind} provider {key!r} is already registered")


class RegistryFrozenError(RegistryError):
    """Registrasi setelah `freeze()`."""

    def __init__(self, kind: str, key: str) -> None:
        """Buat pesan yang menyebut jenis provider dan key yang ditolak."""
        super().__init__(f"cannot register {kind} provider {key!r}: the registry is frozen")


class UnknownProviderError(RegistryError):
    """Key yang di resolve tidak terdaftar."""

    def __init__(self, kind: str, key: str, available: list[str]) -> None:
        """Buat pesan yang menyebut key yang tersedia, supaya salah konfigurasi mudah dibetulkan."""
        super().__init__(f"unknown {kind} provider {key!r}, available: {', '.join(available)}")


class Registry[T]:
    """Peta key → factory `ServerSettings → T` untuk satu jenis provider.

    `T` adalah apa yang dihasilkan factory: objek siap pakai (`SearchBackend`), atau async context
    manager untuk resource yang harus dibuka dan ditutup bersama lifespan (sandbox, artifact store).
    """

    def __init__(self, kind: str) -> None:
        """Inisialisasi registry kosong yang belum dibekukan.

        Args:
            kind: Nama jenis provider untuk pesan error, misalnya `"search"`.
        """
        self._kind = kind
        self._factories: dict[str, ProviderFactory[T]] = {}
        self._frozen = False

    def register(self, key: str, factory: ProviderFactory[T]) -> None:
        """Daftarkan factory dibawah `key`.

        Raises:
            RegistryFrozenError: Jika registry sudah dibekukan.
            DuplicateProviderError: Jika `key` sudah terdaftar.
        """
        if self._frozen:
            raise RegistryFrozenError(self._kind, key)
        if key in self._factories:
            raise DuplicateProviderError(self._kind, key)
        self._factories[key] = factory

    def freeze(self) -> None:
        """Tolak registrasi berikutnya. Dipanggil sekali setelah semua provider didaftarkan."""
        self._frozen = True

    def keys(self) -> list[str]:
        """Key yang terdaftar, urut abjad."""
        return sorted(self._factories)

    def resolve(self, key: str, settings: ServerSettings) -> T:
        """Panggil factory milik `key` dengan `settings`

        Raises:
            UnknownProviderError: Jika `key` tidak terdaftar. Pesannya menyebut key yang tersedia..
        """
        factory = self._factories.get(key)
        if factory is None:
            raise UnknownProviderError(self._kind, key, self.keys())
        return factory(settings)
