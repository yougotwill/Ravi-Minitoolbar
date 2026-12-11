# External Integrations

**Analysis Date:** 2026-12-11

## APIs & External Services

**None (no cloud/3rd-party APIs).** This codebase talks to exactly one external system: **LibreOffice itself**, via two different mechanisms:

**LibreOffice UNO API (in-process):**
- Used for: document manipulation, toolbar UI creation, selection tracking, dispatching Writer commands
- Client: the `uno` / `unohelper` Python modules bundled with LibreOffice
  - Extension: `mini_toolbar_extension/pythonpath/MiniToolbarService.py` (implements `XJobExecutor`, `XSelectionChangeListener`, AWT listeners, dispatch provider)
  - MCP plugin: `mcp-libre/plugin/pythonpath/uno_bridge.py` (`UNOBridge` wraps `com.sun.star.frame.Desktop`, document create/load, text/sheet/presentation manipulation)
- Auth: none (in-process component context via `uno.getComponentContext()`)

**LibreOffice CLI (subprocess):**
- Used for: headless document conversion, installation checks
- Client: `subprocess.run` in `mcp-libre/src/libremcp.py` (`_run_libreoffice_command` tries `libreoffice`, `loffice`, `soffice` executables)
- Auth: none

**Model Context Protocol (MCP):**
- `mcp-libre/src/libremcp.py` exposes ~14 MCP tools (`@mcp.tool()` — document read/write/convert/spreadsheet tools) and MCP resources (`documents://`, `document://{path}`) over **stdio JSON-RPC** to any MCP client (e.g., Claude Desktop)
- Config templates for clients: `mcp-libre/config/claude_config.json.template`, `mcp-libre/config/mcp.config.json.template`

**Embedded HTTP API (plugin variant):**
- `mcp-libre/plugin/pythonpath/ai_interface.py` runs a `HTTPServer` on **localhost:8765** with endpoints `GET /` (server info), `GET /tools`, `GET /health`, `POST /` (tool invocation) — a non-standard HTTP surface for AI assistants that can't speak stdio MCP
- Bind host/port: `localhost:8765` (`ai_interface.py:150`)

## Data Storage

**Databases:**
- None. No SQL, no ORM.

**File Storage:**
- Local filesystem only — LibreOffice documents (`.odt`, `.ods`, `.odp`, etc.) read/written directly via UNO and via `soffice --convert-to` in `mcp-libre/src/libremcp.py`

**Caching:**
- None

## Authentication & Identity

**Auth Provider:**
- None / custom-by-absence. No auth on the embedded HTTP API (`mcp-libre/plugin/pythonpath/ai_interface.py`) — it binds to localhost only, which is the sole mitigation
- Extension persistence uses LibreOffice's per-user profile (no external identity)

## Monitoring & Observability

**Error Tracking:**
- None (no Sentry or similar)

**Logs:**
- Python `logging` (INFO level, `logging.basicConfig`) in `mcp-libre/plugin/pythonpath/*.py`
- `print(..., file=sys.stderr)` startup diagnostics in `mcp-libre/src/libremcp.py:main()`
- UNO code uses `traceback` printing (e.g., `mini_toolbar_extension/pythonpath/MiniToolbarService.py`)

## CI/CD & Deployment

**Hosting:**
- Website: **Vercel** static deploy (`website/vercel.json` — cleanUrls, cache headers). No CI config found in the repo
- Extension: distributed as `MiniToolbar.oxt` (built by `package_oxt.py`, downloadable from `website/MiniToolbar.oxt`)
- MCP plugin variant: built by `mcp-libre/plugin/build.sh`, installed via `unopkg add` (`mcp-libre/plugin/install.sh`)

**CI Pipeline:**
- None detected (no `.github/workflows`)

## Environment Configuration

**Required env vars:**
- None required. Optional: `MCP_CONFIG_PATH` (custom MCP client config path, `mcp-libre/scripts/mcp-helper.sh`); `PYTHONPATH=mcp-libre/src` set by client configs
- No `.env` files present

**Secrets location:**
- None — this project holds no secrets

## Webhooks & Callbacks

**Incoming:**
- `POST http://localhost:8765/` — MCP tool invocation from local AI assistants (plugin variant only)

**Outgoing:**
- None. (`httpx` is declared as a dependency and imported at `mcp-libre/src/libremcp.py:19` but no `httpx.` calls were found in the source — the import is currently unused; any outbound HTTP would be new work, not existing integration.)

## Integration Touchpoints Summary

| Integration | Direction | Mechanism | Files |
|---|---|---|---|
| LibreOffice UNO | out (in-process) | `uno`/`unohelper` | `mini_toolbar_extension/pythonpath/*.py`, `mcp-libre/plugin/pythonpath/uno_bridge.py` |
| LibreOffice CLI | out (subprocess) | `soffice` | `mcp-libre/src/libremcp.py` |
| MCP client (Claude Desktop etc.) | in | stdio JSON-RPC (FastMCP) | `mcp-libre/src/libremcp.py`, `mcp-libre/libremcp.py` |
| Local AI assistants | in | HTTP :8765 | `mcp-libre/plugin/pythonpath/ai_interface.py` |
| Vercel | hosting | static deploy | `website/vercel.json` |

---

*Integration audit: 2026-12-11*
