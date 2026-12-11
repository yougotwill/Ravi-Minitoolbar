# Coding Conventions

**Analysis Date:** 2026-12-11

This repo contains two distinct Python codebases with different conventions plus a vanilla-JS website. Follow the conventions of the subsystem you are editing.

## Subsystems and Their Styles

| Subsystem | Files | Style |
|-----------|-------|-------|
| Mini Toolbar extension | `mini_toolbar_extension/pythonpath/*.py` | Stdlib-only, snake_case, no type hints, minimal deps |
| MCP server | `mcp-libre/src/libremcp.py`, `mcp-libre/plugin/pythonpath/*.py` | Typed (pydantic + `typing`), logging module, FastMCP |
| Website | `website/*.mjs`, `website/script.js` | ES modules, no framework, no build step |
| Tests | `tests/*.py`, `tests/*.mjs`, `mcp-libre/tests/*.py` | unittest + node:test |

## Naming Patterns

**Files:**
- Extension modules use `MiniToolbar` PascalCase prefix: `MiniToolbarService.py`, `MiniToolbarGeometry.py`, `MiniToolbarVisuals.py`
- Test files: `test_<topic>.py`, `smoke_<scenario>.py` (install/smoke scripts), `<name>.test.mjs` or `test_<topic>.mjs` for Node
- Website modules: `simulator.mjs`, `simulator-core.mjs`, `simulator-icons.mjs` (dot-free, camelCase names)

**Functions:**
- Python: `snake_case` everywhere (`clamp_position`, `writer_view_anchor`, `button_svg`). Private/internal methods use leading underscore: `_load_cfg`, `_get_text_selection`, `_flush_selection_update`
- Public constants are UPPER_SNAKE_CASE at module top: `IMPLEMENTATION_NAME`, `TOOLBAR_GAP`, `MAX_ACCESSIBLE_SEARCH`, `COLOR_PALETTE` (`mini_toolbar_extension/pythonpath/MiniToolbarService.py:37-63`)
- Layout constants are prefixed by layout variant: `N_WIDTH`/`N_HEIGHT` (normal), `L_WIDTH`/`L_HEIGHT` (large) (`MiniToolbarService.py:68-87`)
- JS: `camelCase` functions, named `export function` declarations (`website/simulator-core.mjs`)

**Types:**
- mcp-libre uses pydantic `BaseModel` with `Field(description=...)` on every field: `DocumentInfo`, `TextContent`, `ConversionResult`, `SpreadsheetData` (`mcp-libre/src/libremcp.py:31-68`)
- Extension code uses plain tuples/ints (e.g., rects as `(x, y, width, height)` tuples) — no dataclasses; docstrings document the tuple shape

**Modules:**
- One class or cohesive function-group per file for the extension; MCP plugin pythonpath uses one-class-per-module (`UNOBridge` in `uno_bridge.py`, `LibreOfficeMCPServer` in `mcp_server.py`)

## Code Style

**Formatting:**
- No formatter/linter config exists in the repo (no `.eslintrc`, `.prettierrc`, `ruff.toml`, `.flake8`). Match surrounding style manually.
- Python: 4-space indent, double quotes in extension code (`"..."`), single quotes in tests; ~100–110 char soft limit
- JS: 4-space indent, single quotes

**Linting:**
- One pyrefly suppression comment at the single unavoidable UNO import: `# pyrefly: ignore [missing-import]` (`mini_toolbar_extension/pythonpath/MiniToolbarService.py:1`). Do not scatter these; only for `uno`/`unohelper` imports that static checkers cannot resolve.

**Imports:**
- Python stdlib first, then third-party (`uno`, `unohelper`, `pydantic`, `mcp`), then local. Example: `MiniToolbarService.py:2-35`.
- No path aliases; modules import via explicit `sys.path.insert` in tests or `importlib.util.spec_from_file_location` at runtime (`MiniToolbarService.py:16-27` — required because the UNO loader does not add the script directory to `sys.path`).

## Error Handling

**Extension code (`mini_toolbar_extension/pythonpath/`):**
- Defensive catch-all pattern: UNO calls are wrapped in `try/except` (frequently bare `except:` or `except Exception:`) that return safe defaults (`None`, `False`, empty) instead of crashing the host office. See `MiniToolbarService.py` lines 396, 493-500, 587-802, 940-1283.
- New code should use `except Exception:` (not bare `except:`) and return an explicit safe default; log through `log()` when DEBUG_LOGGING is on.
- Never let an exception escape a UNO callback/listener — the toolbar would break the document window.

**Geometry module (`MiniToolbarGeometry.py`):**
- Pure functions return `None` on any invalid input (validated with `math.isfinite`, bounds checks) and never raise: `writer_view_anchor` (`MiniToolbarGeometry.py:33-66`). Replicate this contract for any new pure geometry helper.

**MCP server (`mcp-libre/`):**
- Standard `logging` module (`logger = logging.getLogger(__name__)`, `logging.basicConfig(level=logging.INFO)`) with `logger.error(...)` + `traceback.format_exc()` for failures (`mcp-libre/plugin/pythonpath/uno_bridge.py:22-27`, `registration.py:59-60`)
- Tools return a success flag + `error_message` field in pydantic models (`ConversionResult.success`, `ConversionResult.error_message`) instead of raising

**Packaging (`package_oxt.py`):**
- Raise specific exceptions (`FileNotFoundError`, `ValueError`) on failure; write to a temp file and `os.replace` so a failed build never corrupts the previous artifact (`package_oxt.py:23-38`)

## Logging

**Framework:**
- Extension: custom `log(msg)` function writing to `LOG_FILE` (`~/minitoolbar.log`) with 512 KB rotation to `.log.1` (`MiniToolbarService.py:387-394`). Enabled only when `MINITOOLBAR_DEBUG` env var is set (`MiniToolbarService.py:41`).
- mcp-libre: standard `logging` module.

**Patterns:**
- Extension logging is cheap/no-op when disabled; guard expensive log formatting behind the `log()` call.
- Keep user-visible UI free of log output; logs are diagnostic only.

## Comments

**When to Comment:**
- Docstring on every module explaining its contract and constraints (e.g., `MiniToolbarGeometry.py:1` — "independent of UNO and of a monitor's origin"; `MiniToolbarVisuals.py:1-3` — dependency-free SVG rationale)
- Comments explain *why* UNO/platform quirks force a design, not what the code does (`MiniToolbarService.py:13-15`, `MiniToolbarGeometry.py:20-22`, `MiniToolbarGeometry.py:57`)
- Test files open with a one-line docstring stating the run requirement: `"""Run with LibreOffice's Python to validate real UNO interfaces and enums."""` (`tests/test_toolbar.py:1`)

**JSDoc/TSDoc:**
- Not used. Python docstrings only; no type-hint annotations in extension code.

## Internationalization

- All UI strings come from the `TRANSLATIONS` dict keyed by locale (`"en"`, `"pt"`), looked up via `_tr(key)` (`MiniToolbarService.py:141-160, 766`). Never hardcode user-visible strings.
- Website uses the same pattern: `pt`/`en` language objects and a `lang-pt`/`lang-en` body class (`website/script.js:6-13`).

## Function Design

**Size:** Extension service file is a 3000-line module with 159 defs — acceptable as one service class; do not split mid-phase, but put new *pure* logic into `MiniToolbarGeometry.py` (untestable-free-of-UNO) when possible.

**Parameters:** Keyword defaults for tunables (`margin=4, anchor=None, gap=6` in `clamp_position`).

**Return Values:** Tuples for geometry, `bool` for handlers (`mousePressed` returns False to not consume events), `None` for failure in pure helpers.

## Module Design

**Exports:**
- Extension modules export free functions (`clamp_position`, `button_svg`); the service module exports a single `MiniToolbarExtension` UNO component class plus handler classes.
- Website uses named `export function`s; consumers import directly (`website/script.js:1`) with a cache-busting query param (`?v=2.5.0-sim1`).

**Barrel Files:**
- None. Do not add `__init__.py` re-export barrels except in test packages (`mcp-libre/tests/__init__.py` exists).

---

*Convention analysis: 2026-12-11*
