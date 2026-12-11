<!-- refreshed: 2026-12-11 -->
# Architecture

**Analysis Date:** 2026-12-11

## System Overview

The repo contains **three independent subsystems** sharing one root:

```text
┌────────────────────────────────────────────────────────────────────────┐
│  Ravi Mini Toolbar — LibreOffice Writer floating formatting toolbar    │
│                                                                        │
│  ┌──────────────────────────────────────────────────────────────────┐ │
│  │ Extension metadata layer (LibreOffice registry)                  │ │
│  │ `mini_toolbar_extension/Jobs.xcu`         (event triggers)       │ │
│  │ `mini_toolbar_extension/ProtocolHandler.xcu` (menu dispatch)     │ │
│  │ `mini_toolbar_extension/Addons.xcu`       (menu definitions)     │ │
│  │ `mini_toolbar_extension/META-INF/manifest.xml`                  │ │
│  │ `mini_toolbar_extension/description.xml`  (identity, 10 langs)   │ │
│  └───────────────┬──────────────────────────────────────────────────┘ │
│                  │ instantiates service on office events               │
│  ┌───────────────▼──────────────────────────────────────────────────┐ │
│  │ Service / dispatch layer                                         │ │
│  │ `mini_toolbar_extension/pythonpath/MiniToolbarService.py`        │ │
│  │   MiniToolbarExtension — JobExecutor + Job + ProtocolHandler     │ │
│  │   + selection/mouse/key listeners + dispatch provider            │ │
│  └──────┬──────────────────────┬────────────────────────────────────┘ │
│         │ geometry             │ artwork                              │
│  ┌──────▼──────────────┐  ┌────▼────────────────────────────────────┐ │
│  │ Geometry layer      │  │ Visuals layer                           │ │
│  │ (pure functions)    │  │ (in-memory SVG generation)              │ │
│  │ `MiniToolbarGeometry│  │ `MiniToolbarVisuals.py`                 │ │
│  │  .py`               │  └─────────────────────────────────────────┘ │
│  └─────────────────────┘                                              │
│                  │ persists                                           │
│  ┌───────────────▼──────────────────────────────────────────────────┐ │
│  │ Persistence: `$(user)/minitoolbar_config.json` +                 │ │
│  │ LibreOffice ConfigurationProvider (5s cache) +                   │ │
│  │ `$(user)/minitoolbar.log` (DEBUG-gated)                          │ │
│  └──────────────────────────────────────────────────────────────────┘ │
└────────────────────────────────────────────────────────────────────────┘

┌────────────────────────────────────────────────────────────────────────┐
│  website — static demo site (Vercel)                                   │
│  `website/index.html` + `website/style.css` + `website/script.js`      │
│  + simulator modules: `website/simulator.mjs` (DOM),                   │
│  `website/simulator-core.mjs` (pure logic),                            │
│  `website/simulator-icons.mjs` (icons mirrored from Python)            │
└────────────────────────────────────────────────────────────────────────┘

┌────────────────────────────────────────────────────────────────────────┐
│  mcp-libre — vendored, self-contained secondary project                │
│                                                                        │
│  Mode A (external stdio server):                                       │
│    `mcp-libre/src/main.py` → `mcp-libre/src/libremcp.py`               │
│    FastMCP server (14 tools), drives soffice via subprocess            │
│                                                                        │
│  Mode B (embedded plugin):                                             │
│    `mcp-libre/plugin/pythonpath/registration.py`  (lifecycle)          │
│      → `ai_interface.py` (HTTP API) → `mcp_server.py` (tool registry)  │
│      → `uno_bridge.py` (direct UNO API calls)                          │
└────────────────────────────────────────────────────────────────────────┘
```

## Component Responsibilities

| Component | Responsibility | File |
|-----------|----------------|------|
| Jobs.xcu | Fires `MiniToolbarStartJob` on `onFirstVisibleTask`, `OnViewCreated`, `OnFocus` | `mini_toolbar_extension/Jobs.xcu` |
| ProtocolHandler.xcu | Registers `org.ravic.minitoolbar.extension:*` URL scheme | `mini_toolbar_extension/ProtocolHandler.xcu` |
| Addons.xcu | Menu tree: Activate/Deactivate, Icon Size, Language (10), Theme | `mini_toolbar_extension/Addons.xcu` |
| MiniToolbarExtension | God-class: job execution, dispatching, selection tracking, toolbar UI, popups, dragging, positioning, config, theming, i18n | `mini_toolbar_extension/pythonpath/MiniToolbarService.py` |
| Geometry helpers | Pure screen-pixel math: rect intersection, selection anchor, Writer cursor mapping, clamping | `mini_toolbar_extension/pythonpath/MiniToolbarGeometry.py` |
| Visuals | Original SVG path data and button/swatch rendering as bytes | `mini_toolbar_extension/pythonpath/MiniToolbarVisuals.py` |
| packager | Zips `mini_toolbar_extension/` into `MiniToolbar.oxt`, validates required files, atomic write | `package_oxt.py` |
| Simulator core | Pure logic for the web demo: case conversion, word count, link sanitizing, shortcut matching, font filtering, popup clamping | `website/simulator-core.mjs` |
| Simulator UI | Full DOM implementation of the browser demo (pt/en) | `website/simulator.mjs` |
| MCP external server | FastMCP server for Claude Desktop / Super Assistant; document read/convert/edit via subprocess | `mcp-libre/src/libremcp.py` |
| UNO bridge | MCP operations → direct UNO API calls inside LibreOffice | `mcp-libre/plugin/pythonpath/uno_bridge.py` |

## Pattern Overview

**Overall:** UNO component extension (singleton service registered against multiple LibreOffice interfaces) + listener-based reactive UI.

**Key Characteristics:**
- One process-local **singleton** instance of the service (`_ACTIVE_INSTANCE`, `createInstance` at `mini_toolbar_extension/pythonpath/MiniToolbarService.py:3017-3023`); repeated `createInstance` calls re-attach the context rather than build a second instance.
- **God-class pattern** (deliberate trade-off for extension size): `MiniToolbarExtension` implements 10 UNO interfaces (XJobExecutor, XJob, XServiceInfo, XSelectionChangeListener, XMouseListener, XMouseMotionListener, XKeyListener, XFocusListener, XDispatchProvider, XDispatch) in ~2,500 lines / 160+ methods (`mini_toolbar_extension/pythonpath/MiniToolbarService.py:531-3015`).
- **Pure-logic separation** where testability matters: geometry math and web demo logic are dependency-free modules tested without UNO/browser (`MiniToolbarGeometry.py`, `website/simulator-core.mjs`).
- **Defensive fallback chains** for everything environment-dependent (positioning targets, theming, locale, artwork).
- **Manual sibling-module loading** to survive the UNO Python loader's lack of sys.path setup (see Architectural Constraints).

## Layers

**Extension metadata layer:**
- Purpose: Tell LibreOffice when to start the job, which URLs the component handles, and which menu items exist.
- Location: `mini_toolbar_extension/*.xcu`, `META-INF/manifest.xml`, `description.xml`
- Contains: XML registry data only; no logic. Manifest declares the Python component plus the three .xcu files (`mini_toolbar_extension/META-INF/manifest.xml`).
- Depends on: nothing.
- Used by: LibreOffice extension manager.

**Service / dispatch layer:**
- Purpose: Lifecycle (trigger/execute), menu command handling (`dispatch`), per-frame listener registration/unregistration, selection change events.
- Location: `mini_toolbar_extension/pythonpath/MiniToolbarService.py` lines ~807-1135
- Contains: `trigger()` (:807), `queryDispatch`/`queryDispatches` (:835/:840), `dispatch` (:847 — Enable/Disable, Small/LargeIcons, Language*, Theme*), `addStatusListener`/`removeStatusListener` (:902/:909), `_register`/`_unregister` (:1008/:1051), `selectionChanged` (:1086).
- Depends on: UNO desktop/frame/controller APIs, configuration access.
- Used by: LibreOffice framework (never called by other layers directly).

**UI construction layer:**
- Purpose: Build and rebuild the borderless toolbar dialog and the align/color popups; wire listeners; maintain button state from document formatting.
- Location: `MiniToolbarService.py` lines ~2093-2990
- Contains: `_ensure_dialog` (:2093), `_add_btn` (:2361), `_icon_model` (:2412), `_graphic`/`_button_graphic` (:2424/:2446), `_paint_button` (:2457), `_update_button_states` (:2510), `_ensure_align_popup` (:2627), `_ensure_color_popup` (:2828), `_remove_chrome` (:2919), `_dispatch_cmd` (:2967), `_hide` (:2984).
- Depends on: Visuals layer (SVG bytes), config/theme/i18n accessors, dispatch layer for `.uno:` commands.
- Used by: positioning flow and event handlers.

**Positioning / geometry layer:**
- Purpose: Decide where the toolbar appears relative to the selection, in true screen pixels, across monitors, DPI, and platforms.
- Location: `MiniToolbarService.py` lines ~1383-2092 (target resolution and coordinate correction) + `mini_toolbar_extension/pythonpath/MiniToolbarGeometry.py` (pure math)
- Contains: `_cursor_screen_point` (:1383), `_event_hwnd_screen_point` (:1404), `_win32_cursor_logical_point` (:1424), `_win32_work_area` (:1441, ctypes user32 calls at :1408-1441), `_target_a11y` (:1638), `_target_view_cursor` (:1759), `_target_mouse` (:1804), `_target_fallback` (:1816), `_clamp` (:1825), `_frame_ui_rect` (:1843); pure functions `clamp_position`, `selection_anchor`, `writer_view_anchor`, `intersect_rects` in `MiniToolbarGeometry.py`.
- Depends on: accessibility tree, view cursor data, Win32 (Windows only), geometry module.
- Used by: `_show_toolbar` (:1571), drag handlers (:1289-1320), popups.

**Visuals layer:**
- Purpose: Dependency-free SVG artwork generated in memory (no asset files in the installed OXT).
- Location: `mini_toolbar_extension/pythonpath/MiniToolbarVisuals.py`
- Contains: `PATHS` glyph dict (:7-23), `button_svg()` (:26), `swatch_svg()` (:46); consumed through `_graphic` with a 96-entry graphic cache (`MiniToolbarService.py` `_graphic` :2424).
- Depends on: nothing (stdlib string formatting).
- Used by: UI construction layer; mirrored manually into `website/simulator-icons.mjs` for the web demo.

**Persistence layer:**
- Purpose: Remember enabled/large/theme/language across sessions; record debug logs.
- Location: `MiniToolbarService.py` — `set_paths` (:45, resolves `$(user)`), `_load_cfg` (:580), `_save_cfg` (:598), `_read_config_value` (:611, ConfigurationProvider with `CONFIG_CACHE_SECONDS = 5.0` :42), `log()` (:387).
- Contains: JSON config at `$(user)/minitoolbar_config.json`; log at `$(user)/minitoolbar.log` (gated by `MINITOOLBAR_DEBUG` env var :41).
- Depends on: LibreOffice PathSubstitution, ConfigurationProvider.
- Used by: service layer, UI layer.

## Data Flow

### Primary flow: selection → toolbar appears

1. LibreOffice fires an office event (`onFirstVisibleTask` / `OnViewCreated` / `OnFocus`) defined in `mini_toolbar_extension/Jobs.xcu`.
2. UNO instantiates the registered service via `createInstance` (`MiniToolbarService.py:3017`); singleton `_ACTIVE_INSTANCE` is created or context-refreshed.
3. `trigger(args)` (:807) / `execute(args)` (:995) call `_register()` (:1008), which attaches selection-change and mouse/key/window listeners to the current controller(s) (`_detach_controller` :1060 cleans up on frame close; `disposing` :3000 removes dialog when the owning frame dies).
4. User selects text → `selectionChanged` (:1086) or document mouse events (`_document_mouse_event` :1093) → `_queue_selection_update` (:1122) coalesces bursts (debounce via `SelectionCallback` XCallback :476, `RECENT_MOUSE_SECONDS = 3.0` :57).
5. `_flush_selection_update` (:1136) → `_show_toolbar_for_current_selection` (:985) → `_show_toolbar` (:1571).
6. Target resolution chain: `_target_a11y` (:1638, accessible-tree search capped at `MAX_ACCESSIBLE_SEARCH = 60` and `_find_selected_a11y_node` visit cap 300) → `_target_view_cursor` (:1759, uses `MiniToolbarGeometry.writer_view_anchor` to map Writer's twips-based view data to screen pixels) → `_target_mouse` (:1804) → `_target_fallback` (:1816).
7. Position clamped by `MiniToolbarGeometry.clamp_position` (prefers above, then below the selection; respects `TOOLBAR_GAP`, `UI_CLAMP_MARGIN`, work area via `_win32_work_area`/`_toolkit_work_area` :1441/:1477).
8. `_position_dialog` (:1907) shows the dialog; `_refresh_toolbar_state` (:2301) reads current format values and `_update_button_states` (:2510) sets active/hover states.

### Secondary flow: button click → document formatting

1. `IconAction` (:429) fires on mouse release inside the control / Enter / Space.
2. `_on_btn_click(cmd)` (:2496) → popup toggles (`_show_align_popup` :2575, `_show_color_popup` :2754) or `_dispatch_cmd` (:2967).
3. `_dispatch_cmd` forwards the `.uno:` command to the document controller's dispatch provider; combo changes go through `_apply_combo_property` (:2720) → `_on_font_changed`/`_on_size_changed` (:2698/:2706).
4. Document updates → format refresh cycle repeats (step 8 above).

### Secondary flow: menu command → setting change

1. Menu item URL `org.ravic.minitoolbar.extension:<Command>` (from `mini_toolbar_extension/Addons.xcu`) → `queryDispatch` (:835) returns self → `dispatch` (:847).
2. `dispatch` mutates `self._cfg`, calls `_save_cfg` (:598), rebuilds/destroys the dialog as needed (`_destroy_dialog` :960), and notifies status listeners (`_notify_listener` :917, `_update_all_menu_states` :943) so menu checkmarks stay in sync.

**State Management:**
- Module-level singleton `_ACTIVE_INSTANCE` (`MiniToolbarService.py:65`, :3018-3023).
- Per-instance mutable state held as flat attributes on `MiniToolbarExtension.__init__` (:536-577): dialog refs, listener registries (`_lsnr`, `_input_handlers`, `_status_listeners`), drag state, hover/focus tracking, `_config_cache`, `_graphic_cache`.
- Persistent state in JSON config file; read-through cache with 5s TTL for registry values.
- No threads; all work runs on LibreOffice's main UI thread. Debouncing uses `XCallback` post, not timers/threads.

## Key Abstractions

**MiniToolbarExtension (UNO service):**
- Purpose: The single registered component; every extension capability routes through it.
- Location: `mini_toolbar_extension/pythonpath/MiniToolbarService.py:531`
- Pattern: Service + ProtocolHandler + multi-listener facade; registered via `g_ImplementationHelper.addImplementation(createInstance, IMPLEMENTATION_NAME, SERVICE_NAMES)` (:3026-3028) with `IMPLEMENTATION_NAME = "org.ravic.minitoolbar.MiniToolbarExtension"` (:37) and `SERVICE_NAMES = ("com.sun.star.task.JobExecutor", "com.sun.star.task.Job", "com.sun.star.frame.ProtocolHandler")` (:38).

**Geometry tuple protocol:**
- Purpose: Screen-pixel `(x, y, width, height)` rects as plain tuples, independent of UNO types and monitor origins.
- Location: `mini_toolbar_extension/pythonpath/MiniToolbarGeometry.py`
- Pattern: Pure functions, documented invariants, defensive against non-finite input.

**Listener adapter classes:**
- Purpose: Wrap callbacks into UNO interface implementations.
- Location: `MiniToolbarService.py` — `AL` (:400), `IL` (:409), `FL` (:418), `IconAction` (:429), `SelectionCallback` (:476), `DocumentInputHandler` (:485).
- Pattern: Thin `unohelper.Base` adapters delegating to callables or the owner instance.

**MCP tool registry (mcp-libre):**
- Purpose: Expose document operations as MCP tools.
- Location: `mcp-libre/src/libremcp.py` (`@mcp.tool`-style FastMCP registration, 14 tools, Pydantic response models `DocumentInfo`/`TextContent`/`ConversionResult`); embedded variant `LibreOfficeMCPServer._register_tools` in `mcp-libre/plugin/pythonpath/mcp_server.py`.
- Pattern: FastMCP server (external) vs hand-rolled registry + HTTP handler (embedded plugin).

## Entry Points

**LibreOffice job trigger:**
- Location: `mini_toolbar_extension/pythonpath/MiniToolbarService.py:807` (`trigger`), wired by `mini_toolbar_extension/Jobs.xcu`
- Triggers: first visible task, view created, focus gained.
- Responsibilities: initialize, register listeners, optionally show toolbar per config.

**Menu dispatch:**
- Location: `MiniToolbarService.py:847` (`dispatch`), wired by `mini_toolbar_extension/Addons.xcu` + `ProtocolHandler.xcu`
- Triggers: menu selections (`Enable`, `Disable`, `LargeIcons`, `SmallIcons`, `ThemeAuto/Light/Dark`, `LanguageAuto/...`).
- Responsibilities: apply setting, persist, rebuild UI, sync menu state.

**Packager CLI:**
- Location: `package_oxt.py:6` (`main`)
- Triggers: `python package_oxt.py`
- Responsibilities: validate required files, zip `mini_toolbar_extension/` → `MiniToolbar.oxt` atomically (:16-33).

**MCP external server:**
- Location: `mcp-libre/src/main.py` → `mcp-libre/src/libremcp.py:958` (`main`)
- Triggers: `uv run python src/main.py` or installed `mcp-libre` console script (`mcp-libre/pyproject.toml [project.scripts]`).
- Responsibilities: run the FastMCP stdio server.

**MCP plugin (embedded):**
- Location: `mcp-libre/plugin/pythonpath/registration.py:25` (`MCPExtension.trigger`)
- Triggers: LibreOffice job events (same Jobs mechanism as the mini toolbar).
- Responsibilities: start the HTTP AI interface and embedded MCP server inside LibreOffice.

**Website:**
- Location: `website/index.html` + `website/script.js:1` (`mountSimulator`)
- Triggers: static hosting on Vercel (`website/vercel.json`, cleanUrls + cache headers).
- Responsibilities: marketing page + interactive browser simulator with pt/en toggle.

## Architectural Constraints

- **UNO loader path quirk:** The UNO Python loader does not add the component's directory to `sys.path`. The service therefore loads its sibling helpers explicitly by `__file__` with unique module names, refusing stale modules cached under the same name from other OXT versions (`MiniToolbarService.py:13-27`). Do not convert these to plain `import` statements; this was the root cause of the 2.3.1 `ImportError` install bug (documented in `ANALISE-PERFORMANCE-UX.md`).
- **Threading:** Single-threaded; all logic runs on LibreOffice's main UI thread. Concurrency is managed by debouncing (`SelectionCallback` + `RECENT_MOUSE_SECONDS`) and `_busy`/`_syncing_ui` re-entrancy flags (`MiniToolbarService.py:550-551`), never by worker threads.
- **Global state:** `_ACTIVE_INSTANCE` singleton and mutable module paths `LOG_FILE`/`CONFIG_FILE` (`MiniToolbarService.py:39-40`, :65). Tests patch these (`tests/test_toolbar.py:15-17`).
- **Platform coupling:** Win32 coordinate correction via `ctypes.windll.user32` (`MiniToolbarService.py:1408-1441`) is imported lazily and guarded at runtime; all other platforms fall back to toolkit-derived geometry (:1477).
- **Zero runtime dependencies in the OXT:** only `uno`/`unohelper`/stdlib; SVGs are generated in memory so the installed extension needs no writable asset directory (`MiniToolbarVisuals.py` docstring).
- **Circular imports:** None known. The mini-toolbar modules are a strict star: Service → Geometry + Visuals. `mcp-libre` plugin is a chain: registration → ai_interface → mcp_server → uno_bridge.
- **mcp-libre is vendored:** It is a self-contained project (own `pyproject.toml`, `.gitignore`, docs, Python 3.12 requirement) living inside this repo; its Python version and dependency set are independent of the OXT code.
- **Duplicate committed artifacts:** `MiniToolbar.oxt` exists both at the repo root and in `website/` (download copy); both are committed build outputs, so repackaging requires updating both.

## Anti-Patterns

### God-class service

**What happens:** `MiniToolbarExtension` (`mini_toolbar_extension/pythonpath/MiniToolbarService.py:531`) owns lifecycle, dispatch, listeners, positioning, UI construction, popups, config, i18n, theming — ~2,500 lines across 10 interfaces.
**Why it's wrong:** Any change risks unrelated behavior; the class is the de-facto module API surface and every test must patch it heavily (see `tests/test_toolbar.py:15-17`).
**Do this instead:** When extending, push new pure logic into `MiniToolbarGeometry.py` or a new sibling helper module loaded the same way (:16-27), and keep the class as a thin UNO-facing shell. Do not refactor wholesale without the real-UNO smoke tests (`tests/smoke_libreoffice.py`, `tests/test_extension_loading.py`).

### Manually mirrored icon data

**What happens:** SVG path data exists twice: `mini_toolbar_extension/pythonpath/MiniToolbarVisuals.py:7-23` and `website/simulator-icons.mjs` ("Shared artwork from MiniToolbarVisuals.py").
**Why it's wrong:** The copy drifts silently; the web demo can show stale icons.
**Do this instead:** When changing an icon, update both files in the same commit and bump the `?v=` cache-bust query used in `website/simulator.mjs:1-2` and `website/script.js:1`.

### Stub/duplicate module in mcp-libre

**What happens:** `mcp-libre/libremcp.py` (6 lines) is a stub FastMCP instance that duplicates the real implementation in `mcp-libre/src/libremcp.py`; `pyproject.toml` wheel config (`[tool.hatch.build.targets.wheel] packages = ["libremcp.py", "main.py"]`) points at the wrong files while the console script points at `src.libremcp:main`.
**Why it's wrong:** Packaging inconsistencies; editing the stub has no effect.
**Do this instead:** Always edit `mcp-libre/src/libremcp.py`; treat `mcp-libre/libremcp.py` as legacy.

### Broad bare excepts

**What happens:** Several fallback paths use bare `except:` (e.g., `set_paths` `MiniToolbarService.py:52`, `_load_cfg` :587).
**Why it's wrong:** Hides real errors in the fallback chain; debugging depends on the DEBUG-gated log.
**Do this instead:** Follow the module's better pattern — narrow exception tuples like `MiniToolbarGeometry.py:65` (`except (TypeError, ValueError, OverflowError)`).

## Error Handling

**Strategy:** Fail-soft with fallback chains; never crash the host application (LibreOffice).

**Patterns:**
- Fallback chains for target resolution (a11y → view cursor → mouse → frame fallback, `MiniToolbarService.py:1638-1816`) and for platform geometry (Win32 → toolkit :1441/:1477).
- Pure helpers return `None` instead of raising on invalid input (`MiniToolbarGeometry.py:41-66`); callers treat `None` as "no usable anchor".
- Bare/narrow `except` around every UNO call that may fail on other platforms; degrade to native buttons if SVG loading fails (documented in `UI-2.4.0.md`).
- Logging via module-level `log()` (`MiniToolbarService.py:387`) writing to `$(user)/minitoolbar.log`, active only when `MINITOOLBAR_DEBUG` is truthy (:41); performance-sensitive paths log point/rect dumps via `_fmt_pt`/`_fmt_rect` (:1350/:1358).
- `mcp-libre` uses standard `logging` per module (`mcp-libre/plugin/pythonpath/uno_bridge.py:16-17`) instead of a shared config.

## Cross-Cutting Concerns

**Logging:** `log()` → `$(user)/minitoolbar.log`, gated by `MINITOOLBAR_DEBUG` env var (`MiniToolbarService.py:41`, :387). Off by default.

**Validation:** Input validation lives in pure helpers (finite-number checks `MiniToolbarGeometry.py:50-58`); URL sanitizing in the web demo (`safeLink` in `website/simulator-core.mjs`, tested against `javascript:`/`data:`/`file:` schemes in `tests/test_simulator.mjs:27-29`).

**Authentication:** None. Extension is local; `mcp-libre` embedded HTTP interface binds locally without auth (`mcp-libre/plugin/pythonpath/ai_interface.py` — uses stdlib `HTTPServer`).

**i18n:** `TRANSLATIONS` dict with `en` plus other locales (`MiniToolbarService.py:141`); language chosen via menu commands or LibreOffice locale (`_get_ui_locale` :745, `_language` :756, `_tr` :766). Website mirrors this with pt/en message dicts (`website/simulator.mjs:4-60`).

**Theming:** `THEMES` dict `dark`/`light` (`MiniToolbarService.py:110-139`); auto-detection from LibreOffice style settings (`_theme_from_style_settings` :657, `_system_theme_name` :716, luminance helper :739).

---

*Architecture analysis: 2026-12-11*
