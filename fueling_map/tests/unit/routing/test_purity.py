"""The routing package is plain computation: it never imports Django (FR-015, Principle I)."""

import ast
from pathlib import Path

ROUTING_DIR = Path(__file__).resolve().parents[3] / "routing"


def _imported_modules(path: Path) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
    return names


def test_routing_package_imports_no_django() -> None:
    files = sorted(ROUTING_DIR.glob("*.py"))
    assert files, "routing/ not found; the purity check would pass vacuously"

    offenders = {
        f.name: sorted(m for m in _imported_modules(f) if m.split(".")[0] == "django")
        for f in files
    }

    assert {name: mods for name, mods in offenders.items() if mods} == {}


def test_routing_package_never_imports_the_stations_app() -> None:
    offenders = [
        f.name
        for f in sorted(ROUTING_DIR.glob("*.py"))
        if any(m.split(".")[0] == "stations" for m in _imported_modules(f))
    ]

    assert offenders == []
