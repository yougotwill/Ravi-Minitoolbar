# Technology Stack

**Analysis Date:** 2026-12-11

## Repository Shape

This is a multi-project repository (not a single app). It contains three distinct sub-projects plus a shared test directory:

1. **`mini_toolbar_extension/`** — LibreOffice Writer extension "Ravi Mini Toolbar" (Python + UNO API, packaged as `.oxt`)
2. **`website/`** — Static marketing site with an in-browser extension simulator (plain HTML/CSS/ES modules, deployed on Vercel)
3. **`mcp-libre/`** — A self-contained LibreOffice MCP (Model Context Protocol) server sub-project (Python 3.12, uv-managed)
4. **`tests/`** — Cross-project tests (Python unittest + Node with jsdom)

There is no root-level package manifest; each sub-project manages its own dependencies.

## Languages

**Primary:**
- Python 3.12 (`mcp-libre/.python-version` pins 3.12; `mcp-libre/pyproject.toml` requires `>=3.12`) — extension service code in `mini_toolbar_extension/pythonpath/`, MCP server in `mcp-libre/src/`, packaging in `package_oxt.py`, tests in `tests/*.py`
- JavaScript (ES modules, no transpiler) — website simulator in `website/simulator.mjs`, `website/simulator-core.mjs`, `website/simulator-icons.mjs`, `website/script.js`
- XML (LibreOffice configuration) — `mini_toolbar_extension/description.xml`, `Addons.xcu`, `Jobs.xcu`, `ProtocolHandler.xcu`, `META-INF/manifest.xml`; same set under `mcp-libre/plugin/`

**Secondary:**
- Bash — build/install scripts `mcp-libre/plugin/build.sh`, `mcp-libre/plugin/install.sh`, `mcp-libre/scripts/*.sh`, `mcp-libre/generate-config.sh`, `mcp-libre/mcp-helper.sh`
- PowerShell — `package.ps1` (Windows packaging wrapper that invokes LibreOffice's bundled `python.exe`)
- CSS — `website/style.css`, `website/simulator.css`

## Runtime

**Environment:**
- Python 3.12 (run either with system Python or, for the extension, with LibreOffice's bundled Python interpreter — see `package.ps1` and docstrings in `tests/smoke_installation.py`)
- Node.js ≥22.13 or ≥24.0 (required by jsdom 30 per `tests/simulator/package-lock.json` engines field) — only for simulator tests
- LibreOffice (desktop suite) — the actual host runtime for both extensions; the UNO Python bridge (`uno`, `unohelper`) ships inside LibreOffice

**Package Manager:**
- `uv` for `mcp-libre` (config templates in `mcp-libre/config/*.template` invoke `uv run`; `[tool.uv]` dev-dependencies in `mcp-libre/pyproject.toml`)
- `npm` for `tests/simulator` only (`package-lock.json` present; install with `npm ci --ignore-scripts` per `tests/simulator/README.md`)
- The extension and website have **zero** runtime package dependencies

## Frameworks

**Core:**
- **LibreOffice UNO API** — the platform framework for the extension (`mini_toolbar_extension/pythonpath/MiniToolbarService.py` implements `XJobExecutor`, `XJob`, `XServiceInfo`, `XSelectionChangeListener`, `XDispatchProvider`, AWT listeners; `mcp-libre/plugin/pythonpath/uno_bridge.py` wraps `com.sun.star.*` interfaces)
- **FastMCP** (`mcp[cli]>=1.10.1`, from `mcp.server.fastmcp import FastMCP`) — MCP server framework in `mcp-libre/src/libremcp.py` and `mcp-libre/libremcp.py`
- **Pydantic ≥2.0** — structured tool/resource response models in `mcp-libre/src/libremcp.py`
- No web framework on the website — vanilla HTML/CSS/JS ES modules

**Testing:**
- Python `unittest` + `unittest.mock` (`tests/test_packaging.py`) and pytest/pytest-asyncio ≥7/≥0.21 as uv dev-deps for `mcp-libre` (`mcp-libre/tests/test_client.py`, `test_insert_fix.py`)
- Node built-in test runner (`node --test`) with `jsdom` 30.0.1 (`tests/simulator/package.json` → `tests/simulator/selection.test.mjs`, `tests/test_simulator.mjs`)

**Build/Dev:**
- `package_oxt.py` — pure-stdlib Python packager (zipfile) producing `MiniToolbar.oxt` from `mini_toolbar_extension/`
- `package.ps1` — Windows wrapper for the same packager using LibreOffice's Python
- `mcp-libre/plugin/build.sh` — zips the MCP plugin variant into an `.oxt`
- `hatchling` — build backend for the `mcp-libre` Python package (`mcp-libre/pyproject.toml`)

## Key Dependencies

**Critical (mcp-libre only, per `mcp-libre/pyproject.toml`):**
- `mcp[cli]>=1.10.1` — MCP protocol server (FastMCP); the entire `mcp-libre` value proposition
- `pydantic>=2.0.0` — tool response schemas (`DocumentInfo`, `TextContent`, `ConversionResult`, `SpreadsheetData` in `mcp-libre/src/libremcp.py`)
- `httpx>=0.28.1` — HTTP client dependency (imported at `mcp-libre/src/libremcp.py:19`; see INTEGRATIONS.md note)

**Infrastructure:**
- `uno` / `unohelper` — provided by LibreOffice itself, not pip-installable; all UNO imports assume execution inside LibreOffice's Python
- `jsdom` 30.0.1 (dev-only) — DOM simulation for website simulator tests

**Extension (`mini_toolbar_extension/`) and website:** stdlib only / no dependencies.

## Configuration

**Environment:**
- No `.env` files required or detected. The MCP server takes no env vars except `PYTHONPATH` set by its config templates (`mcp-libre/config/claude_config.json.template`, `mcp-libre/config/mcp.config.json.template`)
- `MCP_CONFIG_PATH` env var optionally overrides the MCP client config location in `mcp-libre/scripts/mcp-helper.sh`
- Extension user settings are stored in LibreOffice's user profile (resolved via `uno.fileUrlToSystemPath` in `mini_toolbar_extension/pythonpath/MiniToolbarService.py`)

**Build:**
- `mini_toolbar_extension/description.xml` — extension identity `org.ravic.minitoolbar.extension`, version 2.4.0, 10 display languages
- `mini_toolbar_extension/META-INF/manifest.xml` — declares Python UNO component + three `.xcu` config files
- `mcp-libre/pyproject.toml` — hatchling build, console script `mcp-libre = "src.libremcp:main"`
- `website/vercel.json` — `cleanUrls: true` + Cache-Control headers for Vercel hosting

## Platform Requirements

**Development:**
- LibreOffice installed locally (bundled Python used for extension packaging/testing on Windows per `package.ps1`)
- Python 3.12 + uv for `mcp-libre` work
- Node 22.13+/24+ for simulator tests

**Production:**
- Extension ships as `MiniToolbar.oxt` (root and copy in `website/` for download), installed via LibreOffice Extension Manager or `unopkg add`
- Website deploys as a static site on Vercel (`website/vercel.json`)
- MCP server runs locally in stdio mode alongside an MCP client (e.g., Claude Desktop); the plugin variant exposes HTTP on `localhost:8765`

---

*Stack analysis: 2026-12-11*
