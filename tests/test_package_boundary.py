"""Library `agent_service` tidak bergantung pada lapisan HTTP (ADR 0008)

`agent_api` boleh meng-import library, tetapi tidak sebaliknya. FastAPI dan pustaka HTTP lain
hanya dependency package server, jadi library juga tidak boleh meng-import-nya.
"""

import ast
from pathlib import Path

import agent_service

LIBRARY_DIR = Path(agent_service.__file__).parent
FORBIDDEN_ROOTS = frozenset(
    {"agent_api", "fastapi", "starlette", "jwt", "uvicorn", "multipart", "python_multipart"}
)


def imported_roots(source: str) -> set[str]:
    """Nama package teratas dari setiap import absolute di satu module."""
    roots: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            roots.update(alias.name.split(".")[0] for alias in node.names)
        if isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            roots.add(node.module.split(".")[0])
    return roots


def test_library_never_imports_the_http_layer() -> None:
    violations: list[str] = []
    for source_file in sorted(LIBRARY_DIR.rglob("*.py")):
        forbidden = imported_roots(source_file.read_text(encoding="utf-8")) & FORBIDDEN_ROOTS
        for root in sorted(forbidden):
            violations.append(f"{source_file.relative_to(LIBRARY_DIR)}: {root}")
    assert violations == []


def test_checker_detects_http_imports() -> None:
    source = "import fastapi\nfrom agent_api.main import create_app\n"
    assert imported_roots(source) >= {"fastapi", "agent_api"}
