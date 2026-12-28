"""Daftar library image sandbox: `requirements.in`, lock `requirements.txt`, dan pengganti pip.

Image-nya sendiri (paket terpasang, pip yang ditolak) dites di e2e Compose. Test ini menjaga
file-file yang membentuk image tetap sinkron satu sama lain dan dengan docstring tool.
"""

import re
import shutil
import subprocess
import tomllib
from pathlib import Path

import pytest

from agent_service.harness.tools.execute import RUN_PYTHON_TOOL_NAME, create_execution_tools

ROOT = Path(__file__).resolve().parents[3]
SANDBOX_DIR = ROOT / "server" / "docker" / "sandbox"
REQUIREMENTS_IN = SANDBOX_DIR / "requirements.in"
REQUIREMENTS_LOCK = SANDBOX_DIR / "requirements.txt"
PIP_SCRIPT = SANDBOX_DIR / "pip.sh"
DOCKERFILE = ROOT / "server" / "docker" / "sandbox.Dockerfile"
# Paket untuk kernel F49, bukan untuk kode model, jadi tidak perlu disebut di docstring tool.
KERNEL_PACKAGES = {"ipykernel", "jupyter-client", "pyzmq"}
LOCKED_LINE = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)==(\S+)")


def normalized(name: str) -> str:
    """Nama paket menurut PEP 503, supaya `jupyter_client` sama dengan `jupyter-client`."""
    return re.sub(r"[-_.]+", "-", name).lower()


def requested_packages() -> dict[str, str | None]:
    """Paket di `requirements.in` beserta versi yang dipin, atau `None` jika tidak dipin."""
    packages: dict[str, str | None] = {}
    for line in REQUIREMENTS_IN.read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        name, _, version = line.partition("==")
        packages[normalized(name)] = version or None
    return packages


def locked_packages() -> dict[str, str]:
    """Paket di lock beserta versinya."""
    packages: dict[str, str] = {}
    for line in REQUIREMENTS_LOCK.read_text(encoding="utf-8").splitlines():
        match = LOCKED_LINE.match(line)
        if match is not None:
            packages[normalized(match.group(1))] = match.group(2)
    return packages


def test_every_requested_package_is_locked_at_its_pinned_version() -> None:
    requested = requested_packages()
    locked = locked_packages()

    assert sorted(set(requested) - set(locked)) == []
    for name, version in requested.items():
        if version is not None:
            assert locked[name] == version, name


def test_the_lock_has_hashes_and_uses_the_uv_exclude_newer_date() -> None:
    lock = REQUIREMENTS_LOCK.read_text(encoding="utf-8")
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    exclude_newer = pyproject["tool"]["uv"]["exclude-newer"]

    assert f"--exclude-newer {exclude_newer}" in lock
    assert f"--exclude-newer {exclude_newer}" in REQUIREMENTS_IN.read_text(encoding="utf-8")
    assert lock.count("--hash=sha256:") >= len(locked_packages())


def test_run_python_tells_the_model_about_every_package() -> None:
    tools = {tool.name: tool for tool in create_execution_tools(timeout_seconds=30)}
    description = tools[RUN_PYTHON_TOOL_NAME].description

    missing = [
        name
        for name in requested_packages()
        if name not in KERNEL_PACKAGES and name not in description
    ]
    assert missing == []
    assert "not possible" in description


def test_the_image_installs_the_lock_and_replaces_pip() -> None:
    dockerfile = DOCKERFILE.read_text(encoding="utf-8")

    assert "--require-hashes -r /opt/sandbox/requirements.txt" in dockerfile
    assert "COPY --chmod=755 sandbox/pip.sh /opt/sandbox/pip.sh" in dockerfile
    assert 'for name in pip pip3 pip3.12; do ln -sf /opt/sandbox/pip.sh "/usr/local/bin/$name"' in (
        dockerfile
    )
    assert "PIP_NO_INDEX=1" in dockerfile


@pytest.mark.skipif(shutil.which("sh") is None, reason="needs a POSIX shell")
@pytest.mark.parametrize("arguments", [["install", "requests"], ["-q", "install", "x"], ["wheel"]])
def test_pip_refuses_to_install_with_a_clear_message(arguments: list[str]) -> None:
    shell = shutil.which("sh")
    assert shell is not None

    result = subprocess.run(
        [shell, str(PIP_SCRIPT), *arguments], capture_output=True, text=True, timeout=10
    )

    assert result.returncode == 1
    assert "no internet access" in result.stderr
    assert "pip list" in result.stderr
