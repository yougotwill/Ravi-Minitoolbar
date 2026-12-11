# Developing LibreOffice Extensions on macOS — Notes

Lessons learned while porting the Ravi Mini Toolbar to macOS (Dec 2026).
Most of these cost us a crash, a freeze, or a day of debugging — they are
recorded here so nobody pays that price twice.

## Runtime environment

- **`unopkg add` needs a running office for Python components.** Registering
  a Python UNO component with `unopkg add` while LibreOffice is closed fails
  with `com.sun.star.connection.NoConnectException` ("couldn't connect to
  pipe …"). The bundle gets copied but shows `is registered: no`. Fix: start
  any soffice instance (headless is fine), then run `unopkg add`, then
  restart the GUI.
- **Reinstall loop for iteration:**
  1. Make sure LibreOffice is *closed* (ask the user to Cmd+Q). Do not
     `pkill -f soffice`: it also kills the user's open documents, and a
     sandboxed shell cannot even see their process (`pgrep`/`ps` come back
     empty), so "no soffice running" proves nothing until the user says so.
  2. `soffice --headless --norestore &` (background; keep its PID)
  3. `unopkg remove <id>` (an error here just means nothing was installed)
     + `unopkg add -f build/MiniToolbar.oxt`
  4. kill only that headless PID, then check `unopkg list` shows
     `is registered: yes` and nothing is left running. Relaunch the GUI
     with `MINITOOLBAR_DEBUG=1 soffice --writer`.
  `unopkg` writes to the LibreOffice profile in the user's Library, so
  from a sandboxed tool it must run unsandboxed (the first attempt fails
  with a bare `ERROR: unopkg failed`).
- **A running LibreOffice never picks up a reinstalled extension.** The
  new build is on disk and registered, but the open instance keeps the old
  code until it is fully quit and restarted (a closed document window is
  not enough). "I installed it but nothing changed" almost always means
  this.
- **Check what is actually installed.** The unpacked copy lives at
  `~/Library/Application Support/LibreOffice/4/user/uno_packages/cache/uno_packages/<id>.tmp_/MiniToolbar.oxt/`
  and that `MiniToolbar.oxt` is a *directory* (`unzip` on it fails), so
  `grep` a marker string in its `pythonpath/*.py` to prove the new code
  landed. Only one copy of the extension should be cached after a
  remove + add cycle.
- **Out-of-process pyuno is a dead end on macOS.** LibreOffice's bundled
  Python (`LibreOfficePython.framework`) gets SIGKILLed on `import uno`
  when launched from a terminal, and system Python segfaults against
  `pyuno.so` (ABI mismatch). Instrument the extension itself and read its
  log instead of probing from outside.
- **The debug log is the primary tool.** `MINITOOLBAR_DEBUG=1` enables
  `$(user)/minitoolbar.log`
  (`~/Library/Application Support/LibreOffice/4/user/minitoolbar.log`).
  `log()` in `MiniToolbarService.py` rate-filters by message prefix
  (`POS `, `DIAG:`, `a11y:`) — new diagnostics should reuse those prefixes
  and stay debug-gated.

## Window geometry and positioning

- **There is no accessibility tree on macOS LibreOffice.**
  `getAccessibleContext()` and `getLocationOnScreen()` on window peers
  *raise* (not return None) — the Windows a11y-based anchor path is dead
  here, and so is any origin lookup through a11y.
- **`getWindowHandle()` returns None on macOS.** UNO exposes no native
  window handle, so every HWND-based workaround (Win32 cursor position,
  client-to-screen conversion, chrome stripping) is unusable.
- **The container window's `getPosSize()` is absolute screen coordinates.**
  This is the key discovery: top-level VCL windows report absolute
  top-left screen *points* on macOS, while child windows are
  parent-relative. `_window_rect_in_frame` uses this as the origin fallback
  for the whole anchor chain.
- **`getViewData()` works cross-platform.** Writer's serialized cursor +
  viewport data plus the editor rect is enough to anchor the toolbar
  (the view-cursor target). Do not rely on `CharHeight`-derived line
  heights being pixel-accurate — they are font-pt based.
- **Coordinate spaces:** UNO/VCL screen space is top-left *points*.
  `CoreGraphics.CGEventGetLocation` returns exactly that space — use it as
  the global cursor fallback. NSWindow frames are *bottom-left* — convert
  before mixing.
- **Line height math is Windows-tuned:** `height * 96 / 72 * zoom`. It
  happens to be close enough on macOS at 1:1 pt/px, but don't trust it for
  precision work.

## Native window surgery — what does NOT work

VCL (`libvclplug_osxlo.dylib`) owns its NSWindows and actively reasserts
window state. Everything below was tried and rejected:

- **`setStyleMask:` is ineffective on VCL windows.** Reading `styleMask`
  back immediately after setting the full-size-content-view bit (0x80)
  shows the old value (3 = titled|closable). VCL's NSWindow subclass
  overrides it. The title-bar strip therefore cannot be removed by
  merging it into the content.
- **`object_setClass()` re-classing crashes LibreOffice.** Replacing the
  window's class (even subclassing VCL's own class to allow borderless
  key windows) corrupts AppKit state: later `NSWindow` *creation* dies in
  `_commonInitFrame` (see `~/Library/Logs/DiagnosticReports/soffice-*.ips`).
- **Manually expanding the contentView breaks hit-testing.** After
  `setFrameSize:` buttons stop receiving clicks (VCL's coordinate mapping
  no longer matches) and VCL resets the geometry on the next show/hide.
- **`setFrame:` below the window's `minSize` raises an ObjC exception**
  which LibreOffice's signal handler turns into a hard abort. Lower
  `minSize`/`contentMinSize` first — but the whole approach is moot
  without the mask (see above).
- **Never let a Python exception escape a UNO callback invoked from VCL's
  main loop** (e.g. `AsyncCallback` → `XCallback.notify`). pyuno cannot
  translate it and `std::terminate` kills the process
  (`pyuno::PyRef::~PyRef` in the crash stack). Wrap the entire callback
  body in try/except, or avoid the mechanism.

## What does work: blend, don't remove

The shipped solution keeps the titled window and makes the strip invisible:

1. `setTitlebarAppearsTransparent(True)` + `setTitleVisibility(1)` +
   hide `standardWindowButton:` for close/miniaturize/zoom (these calls
   work; only `setStyleMask` is vetoed).
2. `setBackgroundColor:` with the toolbar theme color — the strip renders
   as part of the toolbar.
3. Use `colorWithSRGBRed:green:blue:alpha:` — the *calibrated* variant
   renders visibly lighter than VCL's sRGB theme colors.
4. Mirror the strip height with an equal bottom padding inside the dialog
   (`_titlebar_pad_units()`), so the controls sit optically centered.
5. Apply chrome **after** `setVisible(True)` and the focus hand-off back
   to the document — VCL reasserts native window styling when focus moves
   (`windowDidResignMain`), so chrome must win the event turn.

## Fonts and DPI

- **The extension palette mirrors the website simulator CSS.** THEMES in
  MiniToolbarService.py is sourced from website/simulator.css (the
  `--sim-*` variables plus the `.sim-light` overrides), including the
  `muted` placeholder grey and the white input boxes; when the demo
  changes, update THEMES to match. The picker's search field is themed
  (`toolbar_bg`/`button_text`), not a white box — only the toolbar
  fields are.
- **Tried and reverted (r9 -> r10): surface fill + BorderColor
  outlines.** BorderColor exists on these models since LO 7.4 and can be
  set + read back per control, but the user rejected the outlined look:
  the fields are plain fills again. The dark input grey 0x1E1E1F is
  deliberately just below the surface and near macOS's native dark-mode
  control background (#1E1E1E), so the fields read as sunken native
  wells rather than boxed controls; the light theme fill was later set
  to 0xFFFFFF (r11) so the fields read brighter than the 0xF6F7F8 strip.
  When a value must "read native", copy the platform's own control
  background, not the app palette.
- **Rounded family field (r12 -> r14): paint the frame into the dialog
  background.** UNO has no corner-radius property. Setting `Border = 1`
  on the Edit/ComboBox gives macOS's native rounded frame (kept on the
  size combo), but a native push button beside it (the arrow) cannot be
  rounded and its bevel reads as sunken; overlaying the arrow inside the
  field, as a button or a flat image control, either overflowed or
  looked patchy. A separate rounded image control behind the field and
  arrow showed correctly on first paint but the field and arrow vanished
  after a repaint (renaming it to sort first only fixed the first paint),
  and it also intercepted clicks: do not rely on sibling control
  stacking. (Native bordered Edit/ComboBox fields also paint their own
  background on macOS and ignore `BackgroundColor`; with `Border = 1` the
  fill you set is not what the user sees.) What works: render the toolbar background plus the rounded,
  bordered frame as one SVG in dialog units and set it as the dialog
  model's `Graphic` (`ImageScaleMode = 2`) — it is the dialog's own
  background, so it is always beneath every control, and the field
  stays a plain borderless control inset by `FP = 2` units.
- **Size field and family arrow (r15 -> r18).** macOS fixes the native
  ComboBox height: setting a taller `Height` on the size combo only moved
  it up. So the size combo is borderless too and gets its own frame in
  the same background graphic. Its native arrow cannot be restyled, so
  the family arrow imitates it: a tile (`arrow_tile`/`arrow_fg` in
  THEMES, colours and 22x11px triangle sampled from screenshots of the
  native arrow) painted into the background. A rounded rect inside an
  image control rendered with square corners and a native push button
  always draws a bevel, hence no arrow control at all: a `RegionClick`
  mouse listener on the dialog opens the picker when the tile area is
  clicked (pixel region from `_get_scale_factors()` at click time;
  confirmed on macOS: clicking the tile opens the font family window). The
  cost is no tooltip or hover state on the arrow. To tune the look,
  sample real pixels from a screenshot (a pure-Python PNG decode is
  enough) instead of eyeballing.
- **macOS rows start at y = 0.** The blended title strip is the top
  padding, so anything that extends above the control row (like the
  frame's margin) is clipped by the window. The family frame needs
  `YY += FP` and `DH += 2 * FP` on darwin; Windows already has 4 units
  above the row.
- **Tried and reverted (r6 -> r7): custom size popup, white input boxes,
  picker scrollbar.** The native combobox's OS arrow washed out on the
  r5 white boxes, so r6 rebuilt the size field as an Edit + themed drop
  button with a FontPicker-style popup; the user chose the native combo
  back, dark inputs on the dark strip (only the input_bg/input_text
  palette entries reverted), and no scrollbar at all (wheel + arrow keys
  scroll; rows span the freed strip). For reverts, restore against the
  pre-image commit — a byte-exact `git diff <pre-image>` proves
  fidelity for free.
- **VCL renders `FontHeight` at the device DPI: 96 px/inch on Windows,
  72 points/inch on macOS.** The same pt value yields 25% smaller text on
  a Mac. Scale font sizes by 96/72 (`_FONT_SCALE`).
- **macOS draws single-line combo/edit text top-aligned** (Windows centers
  it). With a tall control the text looks glued to the top. Two working
  mitigations: keep the control height snug around the text, and scale
  the font up so the slack is small (`L_FONT = 14` in large mode).
- **Order matters for darwin layout overrides.** The platform `if
  sys.platform == "darwin":` block must come *after* every unconditional
  base definition it touches — an override placed mid-block got clobbered
  by the base `L_*` assignments that followed it and became dead code
  (the size text sat wrong in large icon mode for a whole release).
  Grep the module for later re-assignments whenever you add overrides.
- **The font picker needs its own scale on top of `_FONT_SCALE`.** The
  popup's text was tuned against Windows sizes; even after the 96/72 DPI
  factor it reads small on the Mac, so `FontPicker.fh()` multiplies in
  `MAC_PICKER_SCALE = 1.5` (darwin only, user-validated: double the
  Windows-tuned point sizes). The rows are now preview-only, 20 appfont
  units on darwin / 19 on Windows.
- **UNO Edit has no placeholder property — emulate it on emptiness.** The
  font search hint is real text in the field, written in the subdued
  theme["border"] colour under the `rendering` guard. Model it on
  text-emptiness like HTML, never on focus: the picker auto-focuses the
  field on open, so a focus-cleared placeholder is invisible every time
  (that bug shipped once). keyPressed — which fires before the
  character inserts — clears it; textChanged-to-empty restores it; and
  textChanged must ignore the sentinel explicitly or every restore
  re-runs the filter.
- Layout metrics (appfont units) convert correctly via
  `convertSizeToPixel(..., APPFONT)` — scale factors came out as
  (2.15, 2.00) on a Retina Mac; do not "fix" them.

## ctypes + Objective-C rules (learned the hard way)

- **`objc_msgSend` is variadic and ctypes shares one `_FuncPtr` per
  symbol.** Configuring `restype`/`argtypes` on six local "wrappers"
  configures the *same* object — the last configuration wins for every
  call. Configure the signature per invocation.
- **Every pointer-returning C function needs an explicit
  `restype=c_void_p`.** The ctypes default is `c_int`; a truncated 64-bit
  pointer is garbage and crashes somewhere far from the bug. This applies
  to `objc_getClass`, `CGWindowListCopyWindowInfo`, `CFArrayGetValueAtIndex`,
  `CFDictionaryGetValue`, `CFStringCreateWithCString`, …
- **Loading the same function through a different CDLL** (e.g.
  `appkit.objc_getClass` instead of `libobjc.objc_getClass`) creates an
  *untyped* fresh `_FuncPtr` — the truncation trap again. Always use one
  configured handle per library.
- **Struct arguments are fine; struct returns are ABI-dependent.**
  Passing `NSRect`/`NSSize`/`CGPoint` by value works via plain
  `objc_msgSend`/C calls. *Reading* a struct back needs direct msgSend on
  arm64 and `objc_msgSend_stret` on x86_64.
- **Keep ctypes IMP callbacks referenced** (module-level cache) or the GC
  collects them and AppKit jumps into freed memory.
- **A hand-built block works without pyobjc, but local NSEvent monitors
  are dead under LibreOffice.** The blocks facts (proven by sorting an
  NSArray with a Python comparator): the block's isa must be the
  *address* of `_NSConcreteGlobalBlock` — read it as
  `ctypes.addressof(ctypes.c_void_p.in_dll(...))`; `.value` reads the
  symbol's contents instead and crashes AppKit; flags = BLOCK_IS_GLOBAL
  (1 << 28) so the runtime never copies or disposes it; a
  `CFUNCTYPE(c_void_p, c_void_p, c_void_p)` entry works as the invoke.
  But a debug-armed session showed `+[NSEvent
  addLocalMonitorForEventsMatchingMask:handler:]` attaching cleanly and
  then receiving ZERO events: VCL pumps AppKit through its own manual
  loop and macOS never consults local monitors there. The working
  interception point is `-[NSApplication sendEvent:]` — swizzle it via
  class_getInstanceMethod -> method_getImplementation ->
  method_setImplementation with a Python IMP that always chains to the
  original. `NSEvent.deltaY` is always in *lines* — AppKit scales
  precise (trackpad pixel) deltas to lines itself; accumulate it
  directly, never divide it again.

## Packaging and testing

- `package_oxt.py` validates a required-file list and builds atomically
  (dev builds go to `build/`; `--release` publishes to
  `website/MiniToolbar.oxt`, where the download links point; see below).
  Keep that list in sync with `META-INF/manifest.xml` — new modules
  (`MiniToolbarActions.py`, `MiniToolbarFonts.py`, `Commands.xcu`) are
  part of it.
- The tests that don't need UNO run anywhere:
  `python3 -m unittest tests.test_packaging`. Tests that import
  `MiniToolbarService` require LibreOffice's bundled Python (`uno` is not
  importable elsewhere).
- macOS has no CI story for the UNO smoke tests — `tests/smoke_libreoffice.py`
  must be run manually on a machine with LibreOffice installed.
- **Build vs release.** `python3 package_oxt.py` (or `package.ps1`) writes
  a dev build to the git-ignored `build/MiniToolbar.oxt`; install that
  one while iterating, so `website/` and git stay untouched.
  `python3 package_oxt.py --release` additionally builds
  `build/MiniToolbar-<version>.oxt` (version read from `description.xml`)
  and copies it over `website/MiniToolbar.oxt`, the file the site serves
  (`<a href="MiniToolbar.oxt" download>`). It warns if `website/index.html`
  does not mention that version. Commit the website binary only when
  releasing. `NOTES.md` is excluded from the archive (see
  `EXCLUDED_FILES` in `package_oxt.py`); it lives in the repo only.
- After source changes, rebuild and reinstall; LibreOffice caches the
  bundle copy under
  `~/Library/Application Support/LibreOffice/4/user/uno_packages/cache/`.

## Crash triage

- macOS crash reports land in `~/Library/Logs/DiagnosticReports/`
  (`soffice-*.ips` — JSON, read the faulting thread's frames).
- LibreOffice's own signal handler converts many aborts into a silent
  exit **without** a .ips file — absence of a report does not mean
  absence of a crash. When in doubt, bisect with debug logging inside the
  suspicious function (each `log()` line is flushed immediately).
- Recurring signatures seen in this project:
  - `_objc_terminate` + `pyuno::PyRef::~PyRef` → Python exception escaped
    a UNO callback.
  - `EXC_BAD_ACCESS` in `-[NSWindow _commonInitFrame:...]` during window
    creation → AppKit state corrupted by earlier window surgery.

## Cross-platform status

- **Developed and tested on macOS only.** The picker visuals (frames,
  arrow tile, click region, top/bottom margin) are gated by
  `FRAMED = sys.platform == "darwin"` in `_ensure_dialog`; with
  `FRAMED` false every extra padding is zero, so the layout reduces to the
  plain borderless fields with the native `FontDrop` button. Colours
  (`input_bg`/`input_text`) are shared across platforms. When tweaking
  native controls to look consistent, gate the tweak by platform: native
  widgets render differently on Windows and Linux, so a fix tuned on one
  platform is a guess on the others.
- **Reported, not investigated (2026-12-11, out of scope):**
  - Linux: the extension loads but the toolbar never appears, much like
    the early macOS state (anchor/positioning not resolving). Start with
    `MINITOOLBAR_DEBUG=1` and read the `POS ...` lines in
    `minitoolbar.log` in the profile folder.
  - Windows: the extension is installed but does not load or appear at
    all. Unknown whether this predates the 2026-12 picker work; bisect
    with the `.oxt` committed in `website/` at `439660b` (2.5.0 sync),
    `5603f60` (macOS fixes), `1f5bcc9` and later. Launch `soffice.exe`
    from a terminal to see a Python traceback, and check the Extension
    Manager for an error.
  - The sources parse down to Python 3.8 (checked with
    `ast.parse(..., feature_version=(3, 8))`), so a bundled-Python syntax
    incompatibility is not the cause.
- The bundled Python differs per platform and LibreOffice version, so keep
  new syntax conservative and run the feature_version check above when in
  doubt. Zip entries must use forward slashes (done in `package_oxt.py`),
  or LibreOffice's ZipPackage raises on the names.

## macOS feature summary (what was shipped)

- Window-origin fallback from absolute container `getPosSize` (enables
  view-cursor anchoring).
- Global cursor position via `CGEventGetLocation` (enables the mouse
  anchor and `mouse_pos` tracking).
- Title bar blended into the toolbar (transparent + hidden buttons +
  sRGB background color + symmetric bottom padding).
- Font scaling ×96/72 and snug combo heights for legible, centered text.
- Debug-gated diagnostics along the whole anchor chain (`POS view_cursor`,
  `POS a11y`, `POS mouse`) — keep them; they turned a week of guessing
  into one log read.

*Updated: 2026-12-11*
