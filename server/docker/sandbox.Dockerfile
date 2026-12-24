# syntax=docker/dockerfile:1
# Image eksekusi kode model (F37, FR-49). Dijalankan `sandbox-runner` tanpa jaringan, rootfs
# read-only, dan user non-root, dengan dua cara: container sekali pakai per eksekusi (`run_shell`)
# dan container kernel berumur panjang per thread (`run_python`, F49, FR-61). Library analisa data
# hanya ada di image ini, bukan di image service.
#   docker build -f server/docker/sandbox.Dockerfile -t agent-service-sandbox:local server/docker

ARG PYTHON_VERSION=3.12
FROM python:${PYTHON_VERSION}-slim

# Versi dipin supaya hasil analisa bisa diulang; dirilis sebelum batas `exclude-newer` uv.
# ipykernel + jupyter_client: kernel per thread, didengarkan lewat Unix socket (transport ipc).
RUN pip install --no-cache-dir \
        numpy==2.3.4 \
        pandas==2.3.3 \
        matplotlib==3.10.7 \
        ipykernel==7.4.0 \
        jupyter_client==8.10.0 \
        pyzmq==27.2.0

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
    PYTHONUNBUFFERED=1
CMD ["python", "--version"]
