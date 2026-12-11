# Codebase Structure

**Analysis Date:** 2026-12-11

## Directory Layout

```
[repo-root]/
├── mini_toolbar_extension/     # LibreOffice OXT source (the primary product)
│   ├── pythonpath/             # Python UNO components loaded by the extension
│   │   ├── MiniToolbarService.py    # Service/dispatch/UI god-class (3,028 lines)
│   │   ├── MiniToolbarGeometry.py   # Pure screen-pixel geometry helpers (78 lines)
│   │   └── MiniToolbarVisuals.py    # In-memory SVG artwork (50 lines)
│   ├── META-INF/manifest.xml   # OXT packaging manifest
│   ├── description.xml         # Extension identity, version 2.4.0, 10 display languages
│   ├── Jobs.xcu                # Event triggers (onFirstVisibleTask, OnViewCreated, OnFocus)
│   ├── Addons.xcu              # Menu tree (enable/size/language/theme)
│   └── ProtocolHandler.xcu     # org.ravic.minitoolbar.extension:* URL registration
├── MiniToolbar.oxt             # Committed build artifact (also copied into website/)
├── package_oxt.py              # OXT packager CLI with required-file validation
├── website/                    # Static demo/marketing site (Vercel)
│   ├── index.html              # Landing page (478 lines)
│   ├── script.js               # Language toggle, navbar scroll state
│   ├── style.css / simulator.css
│   ├── simulator.mjs           # Interactive browser demo (DOM, pt/en)
│   ├── simulator-core.mjs      # Pure logic shared with Node tests
│   ├── simulator-icons.mjs     # Icon paths mirrored from MiniToolbarVisuals.py
│   ├── MiniToolbar.oxt         # Downloadable extension copy
│   ├── Icon.png / logo.png
│   └── vercel.json             # cleanUrls + cache headers
├── tests/                      # Python + Node test suites (see TESTING.md)
│   ├── test_toolbar.py         # Mocked-UNO regression tests for the service
│   ├── test_icon_interaction.py
│   ├── test_window_positioning.py
│   ├── test_writer_geometry.py # Pure geometry regression (no UNO needed)
│   ├── test_packaging.py       # package_oxt.py tests
│   ├── test_extension_loading.py  # Real OXT loader tests (subprocess + UNO)
│   ├── smoke_libreoffice.py    # Real-UNO smoke test, isolated temp profile
│   ├── smoke_installation.py
│   ├── gui_positioning_session.py # Manual GUI QA fixture
│   ├── test_simulator.mjs      # Node tests for website/simulator-core.mjs
│   └── simulator/              # npm package for jsdom DOM tests
│       ├── package.json / package-lock.json
│       ├── selection.test.mjs
│       └── README.md
├── mcp-libre/                  # Vendored, self-contained secondary project
│   ├── src/libremcp.py         # External FastMCP server (1,290 lines, 14 tools)
│   ├── src/main.py             # stdio entry point
│   ├── libremcp.py             # Legacy 6-line stub (do not edit)
│   ├── plugin/                 # Embedded LibreOffice plugin variant
│   │   ├── pythonpath/registration.py  # Extension lifecycle
│   │   ├── pythonpath/ai_interface.py  # HTTP API for AI clients
│   │   ├── pythonpath/mcp_server.py    # Embedded MCP tool registry
│   │   ├── pythonpath/uno_bridge.py    # UNO API bridge
│   │   ├── Addons.xcu / ProtocolHandler.xcu / META-INF/manifest.xml
│   │   ├── build.sh / install.sh
│   │   └── test_plugin.py
│   ├── tests/                  # test_client.py, test_insert_fix.py
│   ├── examples/               # demo_editing.py, demo_live_viewing.py
│   ├── config/                 # claude_config.json.template, mcp.config.json.template
│   ├── scripts/                # generate-config.sh, mcp-helper.sh (+ root wrappers)
│   ├── docs/                   # 13 setup/guides markdown files
│   ├── pyproject.toml          # Python ≥3.12, httpx, mcp[cli], pydantic; uv
│   └── LICENSE                 # MIT
├── UI-2.4.0.md                 # Interface design notes (pt-BR)
├── ANALISE-PERFORMANCE-UX.md   # Performance/positioning/UX analysis (pt-BR)
├── Icon.ai / Icon.png          # Source artwork
└── .planning/                  # GSD planning docs (this directory)
```

## Directory Purposes

**`mini_toolbar_extension/`:**
- Purpose: Source tree for the LibreOffice extension; packaged verbatim into the OXT by `package_oxt.py`.
- Contains: UNO XML registry files and the three Python modules. The packager requires exactly these files (`package_oxt.py:18-19`).
- Key files: `pythonpath/MiniToolbarService.py` (nearly all behavior), `pythonpath/MiniToolbarGeometry.py` (pure math), `pythonpath/MiniToolbarVisuals.py` (SVG).

**`mini_toolbar_extension/pythonpath/`:**
- Purpose: LibreOffice's conventional directory for extension Python components; the manifest points at it (`mini_toolbar_extension/META-INF/manifest.xml:4`).
- Contains: Only the three `MiniToolbar*.py` modules — keep new helper modules here and follow the manual-load pattern if they need importing from `MiniToolbarService.py`.

**`website/`:**
- Purpose: Static product site with an interactive Writer simulator; deployed to Vercel.
- Contains: No build step, no runtime dependencies — plain HTML/CSS/ES modules. The site version strings are bumped manually via `?v=2.5.0-sim1` query params in `website/script.js:1` and `website/simulator.mjs:1-2`.

**`tests/`:**
- Purpose: Layered verification: pure-logic → mocked-UNO → real-UNO smoke → manual GUI fixture.
- Contains: Python `unittest` suites and a Node `--test` suite (jsdom-based) for the web simulator.

**`mcp-libre/`:**
- Purpose: Separate project (own packaging, license, docs) providing LibreOffice access to AI assistants via MCP — two deployment modes (external stdio server, embedded plugin).
- Contains: Fully independent; does not import anything from `mini_toolbar_extension/` or `website/`.

## Key File Locations

**Entry Points:**
- `mini_toolbar_extension/pythonpath/MiniToolbarService.py`: the only extension entry — `trigger` (:807), `execute` (:995), `dispatch` (:847), factory `createInstance` (:3017), registration at (:3026-3028).
- `package_oxt.py`: packager CLI (`python package_oxt.py`).
- `mcp-libre/src/main.py`: external MCP server entry → `mcp-libre/src/libremcp.py:958` (`main`).
- `mcp-libre/plugin/pythonpath/registration.py`: embedded plugin entry (`MCPExtension.trigger` :37).
- `website/index.html`: site entry; `website/script.js` boots the simulator.

**Configuration:**
- `mini_toolbar_extension/*.xcu` + `META-INF/manifest.xml`: extension wiring.
- `mini_toolbar_extension/pythonpath/MiniToolbarService.py:41-108`: runtime knobs (`MINITOOLBAR_DEBUG` env, layout constants `N_*`/`L_*`, `THEMES`, `COMMON_FONTS`, `COMMON_SIZES`).
- `$(user)/minitoolbar_config.json`: user settings (created at runtime, resolved in `set_paths` :45-55).
- `mcp-libre/pyproject.toml`: Python packaging for the MCP project.
- `website/vercel.json`: hosting config.

**Core Logic:**
- `mini_toolbar_extension/pythonpath/MiniToolbarGeometry.py`: geometry invariants (clamp, anchor, Writer view-data mapping).
- `mini_toolbar_extension/pythonpath/MiniToolbarVisuals.py`: icon paths and SVG rendering.
- `website/simulator-core.mjs`: testable demo logic (case conversion, counting, link sanitizing, shortcuts, fonts, popup clamping).
- `mcp-libre/src/libremcp.py`: all MCP tools and document operations.

**Testing:**
- `tests/test_toolbar.py` (mocked UNO; also imported by `tests/test_icon_interaction.py` via `from test_toolbar import service, toolbar`).
- `tests/test_writer_geometry.py`, `tests/test_window_positioning.py`, `tests/test_packaging.py`.
- `tests/test_extension_loading.py`, `tests/smoke_libreoffice.py`, `tests/smoke_installation.py` (real LibreOffice Python required).
- `tests/test_simulator.mjs` + `tests/simulator/selection.test.mjs` (Node `--test`).
- Details in `TESTING.md`.

## Naming Conventions

**Files (extension Python):**
- `MiniToolbar<Domain>.py` CamelCase prefix: `MiniToolbarService`, `MiniToolbarGeometry`, `MiniToolbarVisuals`. New sibling modules must follow this pattern (they share the UNO loader workaround).

**Files (web):**
- Lower-kebab/case ES modules: `script.js`, `simulator.mjs`, `simulator-core.mjs`, `simulator-icons.mjs`. Pure logic goes in `*-core.mjs`.

**Files (tests):**
- Python: `test_<subject>.py` in `tests/`; smoke/manual scripts use `smoke_*.py` / `*_session.py`.
- Node: `*.test.mjs`.

**Files (mcp-libre plugin):**
- lowercase snake_case modules (`uno_bridge.py`, `mcp_server.py`, `ai_interface.py`, `registration.py`) — different style from the mini toolbar; keep each project's style.

**Directories:**
- `pythonpath/` is a LibreOffice convention, not a choice.
- `META-INF/` required by the OXT zip format.

**Identifiers in code:**
- Extension service: `org.ravic.minitoolbar.MiniToolbarExtension`; dispatch URLs `org.ravic.minitoolbar.extension:<Command>` (must stay in sync with `Addons.xcu`/`ProtocolHandler.xcu`).
- Layout constants: `N_*` for normal size, `L_*` for large size (`MiniToolbarService.py:67-87`).
- Private methods: single leading underscore; UNO interface methods unprefixed (`dispatch`, `selectionChanged`, `mouseReleased`).
- Listener classes: 2–3 letter abbreviations (`AL`, `IL`, `FL`) for generic adapters; descriptive names (`IconAction`, `SelectionCallback`, `DocumentInputHandler`) for domain ones.

## Where to Add New Code

**New toolbar command/menu item:**
1. Menu entry + localized titles in `mini_toolbar_extension/Addons.xcu` (URL `org.ravic.minitoolbar.extension:YourCommand`).
2. Handle it in `MiniToolbarService.dispatch` (`MiniToolbarService.py:847`) and update menu state in `_update_all_menu_states` (:943)/`_notify_listener` (:917).
3. Persist the setting via `_load_cfg`/`_save_cfg` defaults (:580/:598) so it lands in `$(user)/minitoolbar_config.json`.

**New toolbar button:**
1. Glyph path in `mini_toolbar_extension/pythonpath/MiniToolbarVisuals.py` `PATHS` (:7-23).
2. Button creation in `MiniToolbarService._ensure_dialog` (:2093) / `_add_btn` (:2361); action in `_on_btn_click` (:2496); state refresh in `_update_button_states` (:2510).
3. Label translations in `TRANSLATIONS` (`MiniToolbarService.py:141`) for every supported language.
4. Mirror the icon into `website/simulator-icons.mjs` and bump the `?v=` cache-bust string.
5. Add regression tests to `tests/test_toolbar.py`.

**New positioning/geometry rule:**
1. Pure function in `mini_toolbar_extension/pythonpath/MiniToolbarGeometry.py` (keep it UNO-free so `tests/test_writer_geometry.py` can load it via `importlib.util.spec_from_file_location` — see `tests/test_writer_geometry.py:6-12`).
2. Wire it into the target-resolution chain in `MiniToolbarService.py` (`_target_*` :1638-1816, `_clamp` :1825).

**New web simulator capability:**
1. Pure logic in `website/simulator-core.mjs` (must stay DOM-free — it runs in Node tests).
2. DOM wiring in `website/simulator.mjs`; pt/en strings in its `messages` dicts (:4-60).
3. Node tests in `tests/test_simulator.mjs` (imports directly from `../website/simulator-core.mjs`).

**New MCP tool (mcp-libre):**
- External mode: add to `mcp-libre/src/libremcp.py` following the existing FastMCP/Pydantic pattern (response models at top of file :35-65).
- Embedded mode: register in `mcp-libre/plugin/pythonpath/mcp_server.py` `_register_tools`, implement in `mcp-libre/plugin/pythonpath/uno_bridge.py`.

**New helper module for the extension:**
- Place it in `mini_toolbar_extension/pythonpath/` with the `MiniToolbar` prefix.
- Load it from `MiniToolbarService.py` using the `importlib.util.spec_from_file_location` pattern at `MiniToolbarService.py:16-27` (unique module name, exec from `__file__`) — **do not** use a plain `import`.
- Add the filename to the required-files check in `package_oxt.py:18-19` so the packager fails fast if it is missing.

**Tests:**
- Python unit tests: `tests/test_<subject>.py`, `unittest` style, reuse the `toolbar()` factory from `tests/test_toolbar.py` when you need a service instance with mocks.
- Real-UNO checks: extend `tests/smoke_libreoffice.py` (isolated temp profile, never the user's office profile).
- Packaging-affecting changes: update `tests/test_packaging.py` expected file list.

## Special Directories

**`mini_toolbar_extension/`:**
- Purpose: Exact contents of the shipped OXT.
- Generated: No — this is the source of truth.
- Committed: Yes.

**`MiniToolbar.oxt` (root and `website/`):**
- Purpose: Built extension artifact (root: deliverable; `website/`: public download).
- Generated: Yes, by `package_oxt.py`.
- Committed: Yes (both copies must be updated together after repackaging).

**`.planning/`:**
- Purpose: GSD planning and codebase-analysis documents.
- Generated: Yes (by GSD commands).
- Committed: Directory exists; contents per project git policy.

**`tests/simulator/`:**
- Purpose: npm package providing jsdom for the simulator DOM tests.
- Generated: `node_modules/` is (ignored); package manifests committed.
- Committed: Manifests yes; install with `npm ci --ignore-scripts` per `tests/simulator/README.md`.

**`mcp-libre/`:**
- Purpose: Vendored independent project; 51 of 92 tracked repo files live here.
- Generated: No.
- Committed: Yes, wholesale — including its own `docs/`, `LICENSE`, and `.gitignore`.

---

*Structure analysis: 2026-12-11*
