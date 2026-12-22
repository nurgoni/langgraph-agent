"""Hash dan verifikasi password akun dengan argon2id (FR-33)

Dipakai dua pihak: `manage.py` saat membuat akun, dan `Authenticator` di server saat login.
Karena itu modul ini ada di library, bukan di lapisan HTTP (ADR 0008).

Ditulis sebagai function: transformasi tanpa state (AGENTS.md § Class vs Function).

>>> password_hash = hash_password("rahasia123")
>>> password_hash.startswith("$argon2id$")
True
>>> verify_password(password_hash, "rahasia123")
True
>>> verify_password(password_hash, "salah")
False
>>> verify_password("bukan-hash", "rahasia123")
False
"""

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError


def hash_password(password: str) -> str:
    """Hash password dengan argon2id (parameter default argon2-cffi).

    Args:
        password: Password asli.

    Returns:
        Hash berformat PHC (`$argon2id$...`) yang aman disimpan di database.

    """
    return PasswordHasher().hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    """Cocokkan password dengan hasn. Hash rusak dianggap tidak cocok, bukan error.

    Args:
        password_hash: Hash yang tersimpan di tabel `users`.
        password: Password asli dari user.

    Returns:
        `True` jika cocok.
    """
    try:
        return PasswordHasher().verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False
