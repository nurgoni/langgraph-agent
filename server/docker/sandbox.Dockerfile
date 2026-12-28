# syntax=docker/dockerfile:1
# Image eksekusi kode model (F37, FR-49). Dijalankan `sandbox-runner` tanpa jaringan, rootfs
# read-only, dan user non-root, dengan dua cara: container sekali pakai per eksekusi (`run_shell`)
# dan container kernel berumur panjang per thread (`run_python`, F49, FR-61). Library analisa data
# hanya ada di image ini, bukan di image service.
#   docker build -f server/docker/sandbox.Dockerfile -t agent-service-sandbox:local server/docker

ARG PYTHON_VERSION=3.12
FROM python:${PYTHON_VERSION}-slim

# Daftar library ada di sandbox/requirements.in, dan semua versi (termasuk dependency transitif)
# dikunci dengan hash di requirements.txt, supaya hasil analisa bisa diulang. Cara menambah
# library: README § Library sandbox.
# Cache mount: wheel yang sudah terunduh dipakai lagi saat build diulang setelah jaringan putus
# (cache tidak ikut ke image). Retry dan timeout untuk koneksi PyPI yang lambat.
COPY sandbox/requirements.txt /opt/sandbox/requirements.txt
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install --retries 10 --timeout 120 --require-hashes -r /opt/sandbox/requirements.txt

# Sandbox tanpa internet: `pip install` diganti pesan yang langsung gagal (sandbox/pip.sh).
# Disalin ke /opt dulu: di image dasar `pip` adalah symlink ke `pip3`, jadi COPY langsung ke
# `pip` akan menimpa `pip3` lewat symlink itu.
COPY --chmod=755 sandbox/pip.sh /opt/sandbox/pip.sh
RUN for name in pip pip3 pip3.12; do ln -sf /opt/sandbox/pip.sh "/usr/local/bin/$name"; done

# Client sel yang dijalankan runner lewat `docker exec` (agent_service.sandbox.kernels).
COPY sandbox/kernel_cell.py /opt/sandbox/kernel_cell.py

# UID sama dengan SANDBOX_UID di sandbox/docker.py. `/workspace` milik user ini, jadi volume anonim
# yang dibuat runner mewarisi pemiliknya.
RUN useradd --create-home --uid 10001 sandbox \
    && mkdir /workspace \
    && chown 10001:10001 /workspace
USER 10001
WORKDIR /workspace
# Rootfs read-only: cache matplotlib, IPython, dan HOME diarahkan ke tmpfs /tmp.
ENV HOME=/tmp \
    MPLCONFIGDIR=/tmp \
    IPYTHONDIR=/tmp/.ipython \
    JUPYTER_RUNTIME_DIR=/tmp/jupyter \
    MPLBACKEND=Agg \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_INDEX=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1
CMD ["python", "--version"]
