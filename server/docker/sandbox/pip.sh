#!/bin/sh
# Pengganti `pip`, `pip3`, dan `pip3.12` di image sandbox. Sandbox tanpa internet, jadi instal
# paket selalu gagal. Tanpa script ini pip mencoba koneksi berulang kali dan hanya menampilkan
# error DNS, dan model bisa terus mencari jalan sampai batas token. Perintah lain (`pip list`,
# `pip show`) diteruskan ke pip asli. `python -m pip install` ditolak cepat lewat PIP_NO_INDEX.
for argument in "$@"; do
    case "$argument" in
        install|download|wheel)
            echo "Installing packages is not possible: the sandbox has no internet access." >&2
            echo "Use the installed packages instead; run \`pip list\` to see them." >&2
            exit 1
            ;;
    esac
done
exec python -m pip "$@"
