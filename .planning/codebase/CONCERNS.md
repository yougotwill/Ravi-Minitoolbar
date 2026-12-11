# Codebase Concerns

**Analysis Date:** 2026-12-11

> Repo context: LibreOffice Writer "Ravi Mini Toolbar" extension (`mini_toolbar_extension/`, Python/UNO), a browser simulator website (`website/`), an unrelated embedded product `mcp-libre/`, and a Python test suite (`tests/`). `ANALISE-PERFORMANCE-UX.md` documents prior performance/UX findings (2.3.x era); `UI-2.4.0.md` documents the 2.4.0 UI; the website and `website/MiniToolbar.oxt` advertise 2.5.0.

## Tech Debt

**`MiniToolbarService.py` is a 3,028-line monolith:**
- Issue: UNO registration, dispatch provider, selection handling, positioning, dialog construction, theming, i18n, config caching, and drag handling all live in one file/class (`MiniToolbarExtension` with ~90 methods).
- Files: `mini_toolbar_extension/pythonpath/MiniToolbarService.py`
- Impact: Any change risks regressing UNO integration; only geometry was extracted (`MiniToolbarGeometry.py`). Tests must import the whole module (`tests/test_toolbar.py` imports `MiniToolbarService` wholesale with patched `set_paths`/`_load_cfg`).
- Fix approach: Gradual extraction, as already documented in `ANALISE-PERFORMANCE-UX.md` (final section): controller registry, config layer, state presentation. Extract one concern per release, guarded by `tests/test_toolbar.py` and `tests/test_extension_loading.py`.

**128 bare/broad `except` clauses in the core service:**
- Issue: `grep -c "except"` in `MiniToolbarService.py` returns 128 — most are bare `except:` or `except Exception:` around UNO calls, silently swallowing all errors.
- Files: `mini_toolbar_extension/pythonpath/MiniToolbarService.py` (throughout, e.g. lines 52, 587–1526 range)
- Impact: Real failures (typos in UNO property names, None derefs, config parse errors) are indistinguishable from expected platform gaps (no a11y peer, no caret). Debugging is limited to `MINITOOLBAR_DEBUG=1` diagnostics, which are off by default.
- Fix approach: Narrow exception types to the expected UNO exceptions (`com.sun.star.uno.RuntimeException`, `NoSuchElementException`, etc.); keep broad catches only at event boundaries, but log via the existing debug hook when `MINITOOLBAR_DEBUG=1`.

**Stale committed artifact + version drift:**
- Issue: Three versions coexist in the repo. Root `MiniToolbar.oxt` is 2.4.0 and **diverges from source** (`pythonpath/MiniToolbarService.py` and `ProtocolHandler.xcu` in the committed OXT do not match `mini_toolbar_extension/`). `mini_toolbar_extension/description.xml` still says `2.4.0`, while `website/MiniToolbar.oxt` and the website say `2.5.0`.
- Files: `MiniToolbar.oxt` (root, 32,901 bytes), `website/MiniToolbar.oxt` (48,629 bytes), `mini_toolbar_extension/description.xml:5`, `package_oxt.py`
- Impact: Users/installers picking the root OXT get old, untested code; a repackage with `package_oxt.py` would silently publish 2.4.0 metadata over a 2.5.0 feature set.
- Fix approach: Delete the root `MiniToolbar.oxt` (it is a build output), keep the single artifact in `website/`, and make `package_oxt.py` bump/sync `description.xml` version (or at least fail if `description.xml` version is older than the last release).

**Duplicated, divergent files in `mcp-libre/`:**
- Issue: `mcp-libre/libremcp.py` differs from `mcp-libre/src/libremcp.py`; `mcp-libre/mcp-helper.sh` and `mcp-libre/generate-config.sh` differ from their copies in `mcp-libre/scripts/`. The `pyproject.toml` declares entry point `mcp-libre = "src.libremcp:main"` but the hatch build config targets `packages = ["libremcp.py", "main.py"]` at the root — the buildable package is not the one the script entry points to.
- Files: `mcp-libre/pyproject.toml`, `mcp-libre/libremcp.py`, `mcp-libre/src/libremcp.py`, `mcp-libre/mcp-helper.sh`, `mcp-libre/scripts/mcp-helper.sh`, `mcp-libre/generate-config.sh`, `mcp-libre/scripts/generate-config.sh`
- Impact: `pip install mcp-libre` / `uv run mcp-libre` behavior depends on which copy wins; root `src/main.py`'s plain `import libremcp` only works with the PYTHONPATH hack shown in `mcp-libre/config/claude_config.json.template`.
- Fix approach: Delete the root duplicates (`mcp-libre/libremcp.py`, root `mcp-helper.sh`/`generate-config.sh`/`quick-test.sh`), keep `src/` + `scripts/`, and align `pyproject.toml` build targets with the entry point.

**Embedded second product with no separation guard:**
- Issue: `mcp-libre/` is a full independent MCP server/plugin (own `.gitignore`, docs, tests) inside the MiniToolbar repo. `ANALISE-PERFORMANCE-UX.md` (§ "Site e organização do projeto") explicitly flags this confusion risk.
- Files: `mcp-libre/**`
- Impact: Changes to `mcp-libre/` cannot affect the toolbar, yet it occupies most of the repo surface; map/mapping and packaging automation must exclude it.
- Fix approach: Extract to its own repository, or add an explicit README note plus CI/package globs that ignore `mcp-libre/**`.

**Hardcoded Windows-only positioning paths inside the monolith:**
- Issue: `_event_hwnd_screen_point`, `_win32_cursor_logical_point`, `_win32_work_area`, `_origin_hwnd`, `_client_rect_hwnd` implement Windows-specific HWND/GetGUIThreadInfo logic inline; no abstraction for other platforms.
- Files: `mini_toolbar_extension/pythonpath/MiniToolbarService.py` (lines ~1404–2090)
- Impact: Linux/macOS behavior is a pure fallback chain (hidden toolbar when no anchor); untestable without a platform shim. `ANALISE-PERFORMANCE-UX.md` states Linux/macOS were not executed in that revision.
- Fix approach: Extract a platform-geometry module (mirroring the `MiniToolbarGeometry.py` extraction) with an interface each platform implements.

## Known Bugs

**Dropdown/popup item clicks can re-trigger the container (website, documented, likely still present):**
- Symptoms: Per `ANALISE-PERFORMANCE-UX.md` § Site: clicking a dropdown item closes the menu but the click propagates to the container handler that can reopen it. Current `website/simulator.mjs` has no `stopPropagation` anywhere (verified by grep) — menus are now popup-based (`openMore`, `openFonts`, `openColors`), so the exact original repro may have shifted, but the propagation concern was never explicitly addressed.
- Files: `website/simulator.mjs` (click delegation at `root.addEventListener('click', ...)` ~line 486), `website/script.js`
- Trigger: Click a popup/palette item and observe whether the popup toggles closed-then-reopened.
- Workaround: None in code; user double-flick of the menu.

**Toolbar width exceeds narrow windows (no overflow layout):**
- Symptoms: When the Writer window is narrower than the physical toolbar width, containment clamps but the toolbar cannot fit; documented as requiring "a future overflow layout."
- Files: `mini_toolbar_extension/pythonpath/MiniToolbarService.py` (`_clamp`, `_position_dialog`), `mini_toolbar_extension/pythonpath/MiniToolbarGeometry.py`
- Trigger: Resize the Writer window below toolbar width (~528 px) and select text.
- Workaround: Toolbar hides/clamps; no command truncation menu.

**Toolbar can outlive its document window on app switch:**
- Symptoms: Visibility is not tied to document-window focus; switching apps/documents can leave the toolbar actionable on a stale selection. Documented as a high-priority backlog item (not yet fixed).
- Files: `mini_toolbar_extension/pythonpath/MiniToolbarService.py` (`_show_toolbar`, `_hide`, `_unregister`)
- Trigger: Select text, Alt+Tab to another app, return.
- Workaround: Any selection change rebuilds the anchor.

## Security Considerations

**mcp-libre HTTP interface binds all interfaces with no auth (highest severity):**
- Risk: `mcp-libre/plugin/pythonpath/ai_interface.py:173` creates `socketserver.TCPServer(("", self.port), MCPRequestHandler)` — the empty-string bind listens on **all network interfaces**, even though `AIInterface.__init__` accepts `host="localhost"` and `registration.py:92` passes `host="localhost"` (the parameter is stored but never used in the bind). Handlers accept unauthenticated `POST /tools/{name}` and `POST /execute`, return full tool output including document text, and set `Access-Control-Allow-Origin: *`.
- Files: `mcp-libre/plugin/pythonpath/ai_interface.py` (lines 126–144, 165–192), `mcp-libre/plugin/pythonpath/registration.py:92`
- Current mitigation: None (no token, no auth check, no bind restriction).
- Recommendations: Bind to `self.host` instead of `""`; require a shared-secret header; restrict CORS to the local UI origin; document that the endpoint exposes document content.

**mcp-libre spawns unauthenticated UNO socket listeners:**
- Risk: `mcp-libre/src/libremcp.py` (~lines 550–558, 1117–1165) launches `libreoffice --headless --accept=socket,host=127.0.0.1,port=2002;urp;`. UNO sockets have no authentication; another local process can attach and control the document. Confined to localhost, but a local-privilege/file-disclosure surface for shared machines.
- Files: `mcp-libre/src/libremcp.py`
- Current mitigation: loopback bind only.
- Recommendations: Use named pipes (like the toolbar's test harness does) and document the risk; kill spawned soffice deterministically (current code relies on timeouts).

**HTTP server thread drives UNO from a non-main thread:**
- Risk: `ai_interface.start()` runs the HTTP server in a `threading.Thread(daemon=True)` and handlers call `asyncio.run(self.mcp_server.execute_tool(...))` → UNO bridge calls from a foreign thread. UNO's bridge is generally main-thread-oriented for AWT/desk work; this is a latent race/crash vector, not just style.
- Files: `mcp-libre/plugin/pythonpath/ai_interface.py:96, 173–185`
- Recommendations: Marshal tool execution onto the LibreOffice main thread (same pattern the MiniToolbar extension uses with its UNO callback queue — see `SelectionCallback` in `mini_toolbar_extension/pythonpath/MiniToolbarService.py:476`).

**Secrets: clean.**
- No `.env*`, credentials, or key files found in the repo; nothing to rotate. `.gitignore` covers only bytecode/caches and temp AI files.

## Performance Bottlenecks

**Selection-path performance is already optimized, but unmeasured in real terms:**
- Problem: The 2.3.2 revision removed per-event `getString()` copying and added coalescing via the UNO callback queue (documented ~70–72% reduction on a 1.1M-char stress selection, median of 9 runs).
- Files: `mini_toolbar_extension/pythonpath/MiniToolbarService.py` (`_get_text_selection`, `_queue_selection_update`, `_flush_selection_update`, `SelectionCallback`)
- Cause of residual risk: Measurement was via remote UNO, not the embedded Python; no p95/p99, no CPU/memory profiling in continuous use (explicitly stated in `ANALISE-PERFORMANCE-UX.md` § "Evidência e limites da validação").
- Improvement path: Add a diagnostic panel capturing anchor source and p50/p95 timings (listed in the doc as low-priority backlog), gated behind `MINITOOLBAR_DEBUG=1`.

**Config/theme cache staleness of 5 seconds:**
- Problem: Language/theme/config reads are cached for 5 s (`_read_config_value` caching noted in `ANALISE-PERFORMANCE-UX.md`); automatic theme changes can take up to 5 s plus one toolbar update to appear.
- Files: `mini_toolbar_extension/pythonpath/MiniToolbarService.py` (`_read_config_value`, `_resolved_theme_name`, `_theme_from_style_settings`)
- Improvement path: Invalidate the cache on dispatched theme/language menu commands instead of relying on TTL.

**Silent excepts on the hot selection path:**
- Problem: Bare `except` around every UNO read in the selection/position pipeline hides pathological retry patterns; a repeated exception per selection event is invisible.
- Files: `mini_toolbar_extension/pythonpath/MiniToolbarService.py`
- Improvement path: Counter-based debug logging (log first N occurrences per signature when `MINITOOLBAR_DEBUG=1`).

## Fragile Areas

**Anchor/positioning pipeline (most fragile code in the repo):**
- Files: `mini_toolbar_extension/pythonpath/MiniToolbarService.py` (`_target_a11y`, `_target_view_cursor`, `_target_mouse`, `_target_fallback`, `_frame_ui_rect`, `_window_rect_in_frame`, `_position_dialog`, `_dialog_owner_origin`), `mini_toolbar_extension/pythonpath/MiniToolbarGeometry.py`
- Why fragile: Deeply coupled to LibreOffice VCL internals, a11y tree roles, `getViewData()` serialization units, Windows HWNDs, DPI, and multi-monitor work areas. Versions 2.3.1 (ImportError in loader) and 2.3.2 (UI regression after geometry tests passed) both shipped real-world regressions from code that passed the suite.
- Safe modification: Always route numeric math through `MiniToolbarGeometry.py` (pure functions, heavily tested in `tests/test_toolbar.py`); keep service-side changes to plumbing; run `tests/smoke_libreoffice.py` and `tests/gui_positioning_session.py` on Windows before release.
- Test coverage: Geometry math is well covered; the UNO plumbing around it is only covered by manual Windows smoke scripts — no CI.

**UNO import-path bootstrap (`set_paths` / module registration):**
- Files: `mini_toolbar_extension/pythonpath/MiniToolbarService.py:13–52`, `mini_toolbar_extension/pythonpath/MiniToolbarVisuals.py` (registered under the `_ravic_minitoolbar_visuals` alias at `MiniToolbarService.py:25`)
- Why fragile: The UNO `pythonloader` does not add the component directory to `sys.path`; the component must self-register by `__file__`. This exact mechanism caused the 2.3.1 packaging failure, and the test suite masked it earlier by inserting paths itself. Any new sibling module must follow the same registration pattern or it will fail only after install.
- Safe modification: Add new modules to `package_oxt.py`'s required-files list (`package_oxt.py:17–21`) and extend `tests/test_extension_loading.py` (fresh-process loader + conflicting-module case).

**Dialog lifecycle (`_ensure_dialog` / `_destroy_dialog` / `disposing`):**
- Files: `mini_toolbar_extension/pythonpath/MiniToolbarService.py` (~2093–2244, ~960–985, ~3000–3017)
- Why fragile: Toolbar and popups (align/color) are rebuilt on demand; listener cleanup on controller disposal was a past bug source (multiple windows per document, stale UI callbacks — fixed in 2.3.x per `ANALISE-PERFORMANCE-UX.md` table).
- Safe modification: Keep the registry of registered controllers/windows as a single source of truth; never attach listeners outside `_register`/`_detach_controller`.
- Test coverage: `tests/test_toolbar.py` covers dispose paths with mocks; real multi-window disposal covered only by `tests/smoke_libreoffice.py`.

## Scaling Limits

**Not applicable to the extension core** (per-document UI, no server component). Limited relevance:
- `tests/simulator/` node tests depend on a local `node_modules` (gitignored); fine at current size.
- Debug log caps itself at ~512 KiB + one backup (`ANALISE-PERFORMANCE-UX.md`), preventing unbounded growth.

## Dependencies at Risk

**Extension core — healthy:**
- Zero external runtime dependencies; uses the bundled UNO/Python. No supply-chain exposure for the shipped OXT.

**`mcp-libre/`:**
- Risk: `pyproject.toml` declares `mcp[cli]>=1.10.1`, `httpx>=0.28.1`, `pydantic>=2.0.0` with loose floors; combined with the broken build-target config above, a fresh install may resolve an untested combination.
- Files: `mcp-libre/pyproject.toml`, `mcp-libre/uv.lock` (absent — only `.python-version` present)
- Impact: Unreproducible installs for the MCP server.
- Migration plan: Add a lockfile (`uv lock`) and a smoke test that exercises `mcp-libre = src.libremcp:main` from an installed wheel.

**Website:**
- Risk: No lockfile-verified pipeline; `website/vercel.json` cache policy is now conservative (`max-age=0, must-revalidate`), so no immutable-cache hazard remains. `tests/simulator/package-lock.json` exists.

## Missing Critical Features

**Overflow layout for narrow windows** (documented as "Alta" backlog):
- Problem: Toolbar cannot shrink below its intrinsic width; blocks use of the extension in split-view/narrow windows.
- Blocks: Split-screen editing workflows.

**Menu-command focus access + configurable shortcut:**
- Problem: Keyboard-only access to the toolbar (focus command + configurable LibreOffice shortcut) was the top backlog item in `ANALISE-PERFORMANCE-UX.md`; the 2.5.0 website copy advertises shortcuts, but no test or code path in `mini_toolbar_extension/` was verified for a configurable accelerator registry.
- Blocks: Accessibility-first users; needs verification before relying on the website claim.

**Undo grouping for multi-range edits:**
- Problem: Direct edits across multiple ranges are not wrapped in a single undo action (backlog "Média").
- Blocks: Predictable Ctrl+Z after color/highlight on non-contiguous selections.

## Test Coverage Gaps

**No CI pipeline:**
- What's not tested automatically: everything. There is no `.github/workflows/` or equivalent; the documented suite requires Windows + LibreOffice's bundled `python.exe` (`ANALISE-PERFORMANCE-UX.md` repro commands).
- Files: repository root, `tests/`
- Risk: Regressions like 2.3.1/2.3.2 can ship again; geometry tests can pass while UI breaks.
- Priority: High.

**`MiniToolbarVisuals.py` has no direct tests:**
- What's not tested: SVG icon generation, graphic cache (96-entry limit), fallback to native buttons when `GraphicProvider` fails.
- Files: `mini_toolbar_extension/pythonpath/MiniToolbarVisuals.py`, `mini_toolbar_extension/pythonpath/MiniToolbarService.py` (`_graphic`, `_button_graphic` ~2424–2474)
- Risk: Icon-format regressions surface only visually.
- Priority: Medium.

**Platform coverage:**
- What's not tested: Linux/macOS execution of the extension; mixed-DPI, multi-monitor, zoom 75/200%, tables, bottom-up selection, app-switch transitions (explicitly listed as pending visual validation in `ANALISE-PERFORMANCE-UX.md`).
- Files: `mini_toolbar_extension/pythonpath/MiniToolbarService.py` (positioning chain)
- Risk: Silent fallback (toolbar hidden) on non-Windows platforms.
- Priority: Medium (High if Linux/macOS are target platforms).

**`mcp-libre/plugin/` (HTTP layer):**
- What's not tested: `ai_interface.py` endpoints, auth (none exists), thread-safety of UNO calls from server threads. Only `mcp-libre/tests/test_client.py` and `test_insert_fix.py` exist, targeting the CLI server side.
- Files: `mcp-libre/plugin/pythonpath/ai_interface.py`, `mcp-libre/plugin/pythonpath/uno_bridge.py`
- Risk: The security issues above go unnoticed.
- Priority: High (given the security findings).

**Website:**
- What's not tested: popup open/close propagation (the documented bug), mobile layout, language persistence. `tests/test_simulator.mjs` + `tests/simulator/selection.test.mjs` cover core selection/serialization logic only.
- Files: `website/simulator.mjs`, `website/style.css`, `website/simulator.css`
- Priority: Low.

## Lint/Tooling Gaps

- No linter or formatter config for Python (no ruff/flake8/pyproject at repo root) or JS (`website/`, `tests/simulator/`).
- With 128 bare excepts and a 3,028-line file, introducing ruff (`--select E,F,B,S110` starting with `S110` flagged) plus `biome`/`eslint` for `website/` would codify the fix approach above.
- Priority: Medium.

---

*Concerns audit: 2026-12-11*
