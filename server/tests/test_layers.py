"""Aturan layer `agent_api` (F52, ADR 0008), dicek dari AST setiap modul.

- `app.state` hanya disentuh `lifespan.py` (penulis) dan `api/deps.py` (pembaca).
- `services/` tidak meng-import `fastapi` atau `starlette`.
- `api/` tidak meng-import `providers/`.
- `Registry.resolve()` hanya dipanggil di `container.py`.

`sandbox_runner/` adalah app FastAPI terpisah dengan `app.state` sendiri, jadi aturan `app.state`
tidak berlaku di sana.
"""

import ast
from pathlib import Path

import agent_api

SERVER_DIR = Path(agent_api.__file__).parent
APP_STATE_OWNERS = frozenset({Path("lifespan.py"), Path("api/deps.py")})
SEPARATE_APP_DIR = Path("sandbox_runner")
WEB_FRAMEWORKS = frozenset({"fastapi", "starlette"})
PROVIDERS_PACKAGE = "agent_api.providers"
COMPOSITION_ROOT = Path("container.py")


def server_modules(subdir: str = "") -> dict[Path, ast.Module]:
    """AST setiap modul di bawah `SERVER_DIR / subdir`, dengan key path relatif ke `SERVER_DIR`."""
    modules: dict[Path, ast.Module] = {}
    for source_file in sorted((SERVER_DIR / subdir).rglob("*.py")):
        tree = ast.parse(source_file.read_text(encoding="utf-8"))
        modules[source_file.relative_to(SERVER_DIR)] = tree
    return modules


def imported_modules(tree: ast.Module) -> set[str]:
    """Nama lengkap modul dari setiap import absolute."""
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        if isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            names.add(node.module)
    return names


def touches_app_state(tree: ast.Module) -> bool:
    """Apakah modul membaca atau menulis `app.state` atau `<x>.app.state`."""
    for node in ast.walk(tree):
        if not isinstance(node, ast.Attribute) or node.attr != "state":
            continue
        owner = node.value
        if isinstance(owner, ast.Name) and owner.id == "app":
            return True
        if isinstance(owner, ast.Attribute) and owner.attr == "app":
            return True
    return False


def calls_resolve(tree: ast.Module) -> bool:
    """Apakah modul memanggil method bernama `resolve` (`Registry.resolve`)."""
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        if node.func.attr == "resolve":
            return True
    return False


def test_app_state_is_touched_only_by_lifespan_and_deps() -> None:
    touching: set[Path] = set()
    for path, tree in server_modules().items():
        if SEPARATE_APP_DIR not in path.parents and touches_app_state(tree):
            touching.add(path)
    assert touching == APP_STATE_OWNERS


def test_services_never_import_the_web_framework() -> None:
    violations: list[str] = []
    for path, tree in server_modules("services").items():
        roots = {name.split(".")[0] for name in imported_modules(tree)}
        violations.extend(f"{path}: {root}" for root in sorted(roots & WEB_FRAMEWORKS))
    assert violations == []


def test_api_never_imports_providers() -> None:
    violations: list[str] = []
    for path, tree in server_modules("api").items():
        for name in sorted(imported_modules(tree)):
            if name == PROVIDERS_PACKAGE or name.startswith(f"{PROVIDERS_PACKAGE}."):
                violations.append(f"{path}: {name}")
    assert violations == []


def test_registries_are_resolved_only_in_the_container() -> None:
    resolving = {path for path, tree in server_modules().items() if calls_resolve(tree)}
    assert resolving == {COMPOSITION_ROOT}


def test_checkers_detect_violations() -> None:
    assert touches_app_state(ast.parse("app.state.container = container"))
    assert touches_app_state(ast.parse("request.app.state.container"))
    assert not touches_app_state(ast.parse("request.state.user"))
    assert imported_modules(ast.parse("from fastapi import Request")) == {"fastapi"}
    assert calls_resolve(ast.parse("search_registry().resolve(key, settings)"))
