# Testing Patterns

**Analysis Date:** 2026-12-11

## Test Framework

**Runner:**
- Python: `unittest` (stdlib) — no pytest at repo root. `mcp-libre/pyproject.toml` lists `pytest`/`pytest-asyncio` as uv dev-dependencies but existing tests use `unittest`/script style.
- JavaScript: Node built-in test runner (`node:test` + `node:assert/strict`), jsdom for DOM tests.
- Config: `tests/simulator/package.json` defines the npm test script; no pytest.ini/tox.ini anywhere.

**Assertion Library:**
- Python: `unittest.TestCase` (`assertEqual`, `assertIsNone`, `assertIs`, `subTest`)
- JS: `node:assert/strict`

**Run Commands:**
```bash
# Extension unit tests (no UNO needed) — any Python 3
python3 -m unittest discover -s tests -p 'test_*.py'   # tests without UNO imports run anywhere

# Geometry/packaging tests specifically
python3 tests/test_writer_geometry.py
python3 tests/test_packaging.py

# Tests requiring real UNO — run with LibreOffice's bundled Python
<LibreOffice>/program/python tests/test_toolbar.py
<LibreOffice>/program/python tests/smoke_installation.py   # installs OXT in an isolated temp profile

# Website/simulator JS tests (needs Node with jsdom 30)
cd tests/simulator && npm ci --ignore-scripts && npm test
#   → node --test --test-timeout=15000 ../test_simulator.mjs ./selection.test.mjs

# mcp-libre tests (require a running LibreOffice via UNO)
python mcp-libre/tests/test_client.py       # asyncio script via MCP memory client
python mcp-libre/tests/test_insert_fix.py
```

## Test File Organization

**Location:**
- All extension tests in `tests/` (not co-located): `test_toolbar.py`, `test_writer_geometry.py`, `test_window_positioning.py`, `test_icon_interaction.py`, `test_extension_loading.py`, `test_packaging.py`, `smoke_installation.py`, `smoke_libreoffice.py`, `gui_positioning_session.py`
- JS tests: `tests/test_simulator.mjs` (pure core functions) and `tests/simulator/selection.test.mjs` (jsdom DOM integration)
- mcp-libre tests in `mcp-libre/tests/`

**Naming:**
- `test_<behavior>.py`, `smoke_<scenario>.py`, `<core>.test.mjs`

## Test Structure

**Suite Organization:**
```python
# tests/test_writer_geometry.py — canonical pattern
"""Writer positioning regression tests; no UNO installation or UI required."""
import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "writer_geometry_under_test",
    ROOT / "mini_toolbar_extension/pythonpath/MiniToolbarGeometry.py")
geometry = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(geometry)

class WriterViewGeometryTests(unittest.TestCase):
    def test_cursor_outside_viewport_is_rejected(self):
        for x, y in ((-1, 4500), (3000, -1), (15000, 4500), (3000, 9000)):
            with self.subTest(x=x, y=y):
                self.assertIsNone(geometry.writer_view_anchor(
                    view_data(x, y), (100, 200, 1000, 600)))

if __name__ == "__main__":
    unittest.main()
```

**Patterns:**
- Module-level docstring stating the runtime requirement (UNO vs pure Python) — always include it
- `Path(__file__).resolve().parents[1]` for repo-root-relative imports; either `sys.path.insert` (`tests/test_toolbar.py:9-11`) or `importlib.util.spec_from_file_location` with a unique module name (`tests/test_writer_geometry.py:8-12`) to dodge stale-module conflicts in LibreOffice's shared `sys.modules`
- Inline `if __name__ == "__main__": unittest.main()`
- Helper factory functions at module level: `toolbar()` in `tests/test_toolbar.py:18-21`, `view_data()` in `tests/test_writer_geometry.py:15-18`, `fixture(t, html)` in `tests/simulator/selection.test.mjs`
- Parameterized rejection tests via `with self.subTest(...)` loops over invalid inputs (see `test_writer_geometry.py:61-96`) — follow this for any input-validation code
- JS: flat top-level `test('description', () => {...})`, no nested suites (`tests/test_simulator.mjs`)

## Mocking

**Framework:** `unittest.mock` (`Mock`, `patch`, `side_effect`, `call_count`, `assert_called_once_with`)

**Patterns:**
```python
# Patch config loading + paths at construction; instantiate with a Mock ctx
def toolbar():
    with patch.object(service, 'set_paths'), patch.object(service.MiniToolbarExtension, '_load_cfg',
            return_value={'enabled': True, 'theme': 'dark', 'language': 'pt'}):
        return service.MiniToolbarExtension(Mock())
# tests/test_toolbar.py:18-21

# Stub internal methods with lambdas to isolate the method under test
bar._frame_ui_rect = lambda *args: (-1920, 0, 1920, 1000)
bar._a11y_pos = lambda node: Point(100, 100)

# side_effect for scripted return sequences; SimpleNamespace for UNO structs
node.getCharacterBounds.side_effect = [NS(X=20, ...), NS(X=80, ...)]
event = NS(Source=Mock(), Buttons=LEFT)   # NS = types.SimpleNamespace, stands in for UNO event structs
```

**What to Mock:**
- UNO objects and interfaces entirely — controllers, dialogs, nodes, windows (`Mock()` everywhere in `tests/test_toolbar.py`)
- `_load_cfg`, `set_paths` (filesystem/config side effects)
- Real module functions under test via `patch.object(package_oxt, '_write_archive', side_effect=OSError('disk full'))` (`tests/test_packaging.py:31`)

**What NOT to Mock:**
- The pure geometry module (`MiniToolbarGeometry.py`) — tested directly, no mocks (`tests/test_writer_geometry.py`)
- `package_oxt.package` archive contents — asserted with real `zipfile` reads (`tests/test_packaging.py:27-31`)
- jsdom tests: `execCommand` is intentionally stubbed to *throw* so tests fail if native browser commands are relied on (`tests/simulator/selection.test.mjs:16`)

## Fixtures and Factories

**Test Data:**
- Factory functions with keyword defaults instead of fixture files: `view_data(cursor_x=3000, cursor_y=4500, zoom=100, left=0, ...)` builds the semicolon-delimited `WriteUserData` string (`tests/test_writer_geometry.py:15-18`)
- Temp dirs via `tempfile.TemporaryDirectory(prefix='minitoolbar-package-')` registered with `self.addCleanup(self.temp.cleanup)`, plus an `assert root.is_relative_to(temp_root)` safety check (`tests/test_packaging.py:15-22`); smoke tests use unique temp profiles and remove them (`tests/smoke_installation.py:31-39`)
- jsdom: a `fixture(t, html)` helper constructs a JSDOM, monkey-patches `globalThis` window/document keys, mounts the real simulator, and returns selectors (`tests/simulator/selection.test.mjs:7-30`)

**Location:**
- All factories are inline in the test file; no shared conftest/fixtures directory exists

## Coverage

**Requirements:** None enforced (no coverage tooling configured).

## Test Types

**Unit Tests:**
- Pure geometry (`test_writer_geometry.py`), packaging safety (`test_packaging.py`), service behavior with mocked UNO (`test_toolbar.py`: geometry, selection, formatting suites)

**Integration/Smoke Tests:**
- Real LibreOffice required: `smoke_installation.py` (installs OXT via `unopkg`, launches headless soffice over a URP pipe, activates the service), `smoke_libreoffice.py`, `test_extension_loading.py`, `test_window_positioning.py`, `gui_positioning_session.py` (manual/interactive session)
- mcp-libre: in-process MCP client session exercising server tools against a live LibreOffice (`mcp-libre/tests/test_client.py:15-23` uses `create_connected_server_and_client_session`)

**E2E Tests:**
- No browser automation; jsdom DOM tests explicitly do not replace visual/keyboard checks (documented in `tests/simulator/README.md`)

## Common Patterns

**Async Testing:**
- Only in mcp-libre: top-level `asyncio.run(test_mcp_client())` with `async with client_session(...)`; assertions are print-based with emoji markers rather than strict asserts (`mcp-libre/tests/test_client.py:18-140`). Treat these as demo/smoke scripts; new strict tests should use `unittest` + real asserts.

**Error/Rejection Testing:**
- Loop invalid inputs with `subTest` and assert the safe-default contract (`None` returned, `assert_not_called`, `assertRaises(FileNotFoundError)` preserving prior artifact bytes — `tests/test_packaging.py:26-48`)

**Regression Test Style:**
- Test names encode the user-visible behavior being protected: `test_drag_does_not_flip`, `test_event_burst_queues_once_and_uses_latest`, `test_failed_build_preserves_previous_package`. Follow this naming style.

## Gaps to Be Aware Of

- No pytest/coverage/lint tooling at root; CI configuration absent
- `mcp-libre/tests/test_client.py` and `test_insert_fix.py` have no strict assertions (print-and-pray style)
- `MiniToolbarService.py` interaction coverage exists (`test_toolbar.py`) but the 3000-line module has many untested methods (drag, color popup, themes)

---

*Testing analysis: 2026-12-11*
