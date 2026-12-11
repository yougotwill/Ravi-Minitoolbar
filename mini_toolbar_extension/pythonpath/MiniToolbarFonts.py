"""Searchable font dropdown with native, individually rendered font previews."""
import os
import sys
import uno
import unohelper
from com.sun.star.awt import (XMouseListener, XAdjustmentListener, XKeyListener, XFocusListener,
                              XTextListener, Point, Size)
from com.sun.star.awt import XCallback


MESSAGES = {
    "en": ("Search fonts", "No fonts found"),
    "pt": ("Buscar fontes", "Nenhuma fonte encontrada"),
    "es": ("Buscar fuentes", "No se encontraron fuentes"),
    "de": ("Schriften suchen", "Keine Schriften gefunden"),
    "fr": ("Rechercher des polices", "Aucune police trouvée"),
    "it": ("Cerca caratteri", "Nessun carattere trovato"),
    "pl": ("Szukaj czcionek", "Nie znaleziono czcionek"),
    "nl": ("Lettertypen zoeken", "Geen lettertypen gevonden"),
    "ru": ("Поиск шрифтов", "Шрифты не найдены"),
    "ja": ("フォントを検索", "フォントが見つかりません"),
}

# Common font sizes offered by the size popup (was the size combo's list).
COMMON_SIZES = [
    "6", "7", "8", "9", "10", "10.5", "11", "12", "13", "14", "15",
    "16", "18", "20", "22", "24", "26", "28", "32", "36", "40", "44",
    "48", "54", "60", "66", "72", "80", "96",
]


# ── macOS wheel interception: -[NSApplication sendEvent:] swizzle ────
# A local NSEvent monitor never fires under LibreOffice: the debug-armed
# user session showed the monitor attaching cleanly yet zero events
# arriving, because VCL pumps AppKit through its own manual loop and
# macOS does not consult local monitors there. sendEvent: is the
# chokepoint every *dispatched* AppKit event passes through, however the
# loop is pumped, so the swizzle sees the events instead. Install on
# show(), restore on hide(), so the per-event Python overhead only
# exists while the picker is open. There is no pyobjc in the bundled
# Python, so the IMP is a plain ctypes CFUNCTYPE and every ObjC call
# goes through per-invocation-configured objc_msgSend, mirroring the
# established chrome/cursor code in MiniToolbarService.py (NOTES.md
# ABI rules). The state is module-level and never freed: our IMP and
# the original IMP we chain to must outlive any single picker.

_MAC_SCROLL_EVENT_TYPE = 22  # NSEventTypeScrollWheel
_MAC_SWIZZLE = None


def _mac_swizzle_state(wheel):
    """Build the swizzle machinery once per session; None if setup failed.

    A failure is debug-logged via the wheel and simply degrades to the
    wheel-less behaviour; the build is retried on the next picker open.
    """
    global _MAC_SWIZZLE
    if _MAC_SWIZZLE is not None:
        return _MAC_SWIZZLE
    try:
        import ctypes
        import ctypes.util
        import platform

        objc = ctypes.cdll.LoadLibrary(ctypes.util.find_library("objc"))
        # Link AppKit so NSApplication exists; classes resolve via libobjc.
        ctypes.cdll.LoadLibrary(ctypes.util.find_library("AppKit"))
        cf = ctypes.cdll.LoadLibrary(ctypes.util.find_library("CoreFoundation"))
        cg = ctypes.cdll.LoadLibrary(ctypes.util.find_library("CoreGraphics"))
        # Pointer-returning functions need explicit c_void_p restypes;
        # ctypes otherwise truncates 64-bit pointers to 32-bit ints.
        VP = ctypes.c_void_p
        objc.objc_getClass.restype = VP
        objc.objc_getClass.argtypes = [ctypes.c_char_p]
        sel = objc.sel_registerName
        sel.restype = VP
        sel.argtypes = [ctypes.c_char_p]
        objc.class_getInstanceMethod.restype = VP
        objc.class_getInstanceMethod.argtypes = [VP, VP]
        objc.method_getImplementation.restype = VP
        objc.method_getImplementation.argtypes = [VP]
        objc.method_setImplementation.restype = VP
        objc.method_setImplementation.argtypes = [VP, VP]

        def sel_(name):
            return VP(sel(name))

        send = objc.objc_msgSend

        def call(restype, argtypes, *args):
            # objc_msgSend is variadic; ctypes shares one _FuncPtr per
            # symbol, so configure the signature per invocation.
            send.restype = restype
            send.argtypes = argtypes
            return send(*args)

        arm64 = platform.machine() == "arm64"

        def delta_y(event):
            # deltaY returns double: plain msgSend on arm64, the
            # float-return variant on x86_64 (NOTES.md ABI rules).
            if arm64:
                return call(ctypes.c_double, [VP, VP], event, sel_(b"deltaY"))
            fpret = objc.objc_msgSend_fpret
            fpret.restype = ctypes.c_double
            fpret.argtypes = [VP, VP]
            return fpret(event, sel_(b"deltaY"))

        class CGPoint(ctypes.Structure):
            _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double)]

        cg.CGEventCreate.restype = VP
        cg.CGEventCreate.argtypes = [VP]
        cg.CGEventGetLocation.restype = CGPoint
        cg.CGEventGetLocation.argtypes = [VP]
        cf.CFRelease.restype = None
        cf.CFRelease.argtypes = [VP]

        def cursor():
            """Global cursor in top-left screen points — the same space
            a top-level VCL window's getPosSize() reports (NOTES.md)."""
            event = VP(cg.CGEventCreate(None))
            if not event:
                return None
            try:
                return cg.CGEventGetLocation(event)
            finally:
                cf.CFRelease(event)

        state = {"wheel": None, "installed": False, "objc": objc,
                 "call": call, "sel_": sel_,
                 "delta_y": delta_y, "cursor": cursor}
        cls = objc.objc_getClass(b"NSApplication")
        method = objc.class_getInstanceMethod(cls, sel_(b"sendEvent:"))
        if not method:
            wheel.picker.owner._dbg("wheel mac: no sendEvent: method")
            return None
        original = objc.method_getImplementation(method)
        if not original:
            wheel.picker.owner._dbg("wheel mac: no sendEvent: implementation")
            return None
        # The original IMP we chain to for every event; kept callable
        # and referenced for the life of the process.
        chain = ctypes.CFUNCTYPE(None, VP, VP, VP)(original)

        def send_event_imp(app, cmd, event):
            # Runs inside a native callback on the app's main thread:
            # never let an exception escape, and always chain below.
            holder = None
            try:
                holder = state["wheel"]
                if (state["installed"] and event and holder is not None
                        and holder.rect is not None
                        and state["call"](ctypes.c_long, [VP, VP], event,
                                          state["sel_"](b"type"))
                        == _MAC_SCROLL_EVENT_TYPE):
                    holder._mac_scroll(event)
            except Exception:
                try:
                    if holder is not None:
                        holder._dbg_exc("wheel mac imp err")
                except Exception:
                    pass
            # ALWAYS chain — sendEvent: must dispatch every event; the
            # swizzle only observes, never swallows.
            chain(app, cmd, event)

        imp = ctypes.CFUNCTYPE(None, VP, VP, VP)(send_event_imp)
        state.update({"method": method, "original": original,
                      "chain": chain, "imp": imp})
        _MAC_SWIZZLE = state
    except Exception:
        wheel._dbg_exc("wheel mac swizzle build err")
    return _MAC_SWIZZLE


class WheelInput:
    """Subclass only this popup, on its owning UI thread; keep the callback alive."""

    def __init__(self, picker):
        self.picker = picker
        self.hwnd = None
        self.remainder = 0
        # macOS swizzle state: .rect caches the open picker's on-screen
        # position, .token marks that this wheel installed the swizzle.
        self.token = None
        self.rect = None
        self.mac_seen = False

    def feed(self, delta, lines=3):
        self.remainder += delta
        notches = int(self.remainder / 120)
        self.remainder -= notches * 120
        rows = self.picker.ROWS if lines == 0xffffffff else lines
        if notches and rows:
            self.picker.queue_scroll(-notches * rows)

    def attach(self, hwnd):
        if os.name != 'nt' or not hwnd or self.hwnd:
            return
        import ctypes as C
        from ctypes import wintypes as W
        user = C.WinDLL('user32', use_last_error=True)
        kernel = C.WinDLL('kernel32', use_last_error=True)
        user.GetWindowThreadProcessId.argtypes = [W.HWND, C.POINTER(W.DWORD)]
        user.GetWindowThreadProcessId.restype = W.DWORD
        kernel.GetCurrentThreadId.restype = W.DWORD
        pid = W.DWORD()
        thread = user.GetWindowThreadProcessId(hwnd, C.byref(pid))
        # Remote UNO integration tests have peers in a different process.
        if pid.value != os.getpid() or thread != kernel.GetCurrentThreadId():
            return
        callback_type = C.WINFUNCTYPE(C.c_ssize_t, W.HWND, W.UINT,
                                     C.c_size_t, C.c_ssize_t, C.c_size_t, C.c_size_t)
        lib = C.WinDLL('comctl32', use_last_error=True)
        lib.SetWindowSubclass.argtypes = [W.HWND, callback_type, C.c_size_t, C.c_size_t]
        lib.SetWindowSubclass.restype = W.BOOL
        lib.RemoveWindowSubclass.argtypes = [W.HWND, callback_type, C.c_size_t]
        lib.RemoveWindowSubclass.restype = W.BOOL
        lib.DefSubclassProc.argtypes = [W.HWND, W.UINT, C.c_size_t, C.c_ssize_t]
        lib.DefSubclassProc.restype = C.c_ssize_t
        user.GetWindowRect.argtypes = [W.HWND, C.POINTER(W.RECT)]
        user.SystemParametersInfoW.argtypes = [W.UINT, W.UINT, C.c_void_p, W.UINT]

        def dispatch(window, message, wp, lp, subclass_id, data):
            try:
                if message == 0x020A:  # WM_MOUSEWHEEL
                    rect = W.RECT()
                    x, y = C.c_short(lp & 0xffff).value, C.c_short((lp >> 16) & 0xffff).value
                    if user.GetWindowRect(window, C.byref(rect)) and rect.left <= x < rect.right and rect.top <= y < rect.bottom:
                        lines = W.UINT(3)
                        user.SystemParametersInfoW(0x0068, 0, C.byref(lines), 0)
                        self.feed(C.c_short((wp >> 16) & 0xffff).value, lines.value)
                        return 0
                elif message == 0x0082:  # WM_NCDESTROY
                    self.detach()
            except Exception:
                pass  # Never let a Python exception cross a native callback.
            return lib.DefSubclassProc(window, message, wp, lp)

        self.lib, self.callback = lib, callback_type(dispatch)
        if lib.SetWindowSubclass(hwnd, self.callback, id(self), 0):
            self.hwnd = hwnd

    def detach(self):
        self.remainder = 0
        if self.hwnd and self.lib.RemoveWindowSubclass(self.hwnd, self.callback, id(self)):
            self.hwnd = None

    # ── macOS: sendEvent: swizzle ───────────────────────────────────
    # getWindowHandle() is None on macOS (NOTES.md): the Windows popup
    # subclass cannot exist there and the wheel is simply dead. The
    # interception point is -[NSApplication sendEvent:] — swizzled in
    # attach_mac() (install) and detach_mac() (restore); see the module
    # level _mac_swizzle_state for the machinery and the full story.
    # The IMP runs on the app's main thread — the VCL main thread — so
    # UNO dispatch is safe, but every callback still guards its whole
    # body: a Python exception escaping a native callback kills the
    # process (NOTES.md).

    def _dbg_exc(self, label):
        """Debug-log a caught exception; never let the logging itself raise."""
        try:
            import traceback
            self.picker.owner._dbg(f"{label}: {traceback.format_exc()}")
        except Exception:
            pass

    def attach_mac(self):
        """Install the sendEvent: swizzle (macOS only, idempotent)."""
        if sys.platform != "darwin" or self.token:
            return
        try:
            import ctypes
            state = _mac_swizzle_state(self)
            if state is None:
                return
            if state["installed"]:
                # Already intercepting (the picker reopened before hide).
                state["wheel"] = self
                self.token = state["original"]
                return
            # method_setImplementation returns the previous IMP, which is
            # what detach_mac restores; state["original"] stays as backup.
            previous = state["objc"].method_setImplementation(
                state["method"], ctypes.cast(state["imp"], ctypes.c_void_p))
            if not previous:
                self.picker.owner._dbg("wheel mac: setImplementation failed")
                return
            state["installed"] = True
            state["wheel"] = self
            self.token = previous
            self.remainder = 0
            self.mac_seen = False
            self.picker.owner._dbg("wheel mac: swizzle installed")
        except Exception:
            self._dbg_exc("wheel mac attach err")

    def detach_mac(self):
        """Restore the original IMP and forget the rect (macOS, idempotent)."""
        self.rect = None
        self.remainder = 0
        token, self.token = self.token, None
        if sys.platform != "darwin" or not token:
            return
        try:
            import ctypes
            state = _MAC_SWIZZLE
            if state is None or not state["installed"]:
                return
            state["objc"].method_setImplementation(
                state["method"], state["original"])
            state["installed"] = False
            state["wheel"] = None
            self.picker.owner._dbg("wheel mac: swizzle restored")
        except Exception:
            self._dbg_exc("wheel mac detach err")

    def _mac_scroll(self, event):
        """Consume one scroll event seen by the swizzled sendEvent: (macOS).

        Fast guards only until the cursor is confirmed inside the open
        picker; all real work defers to queue_scroll's AsyncCallback
        dispatch, so no UNO call happens synchronously here.
        """
        try:
            if self.token is None or self.rect is None:
                return
            state = _MAC_SWIZZLE
            if state is None:
                return
            point = state["cursor"]()
            if point is None:
                return
            x, y, w, h = self.rect
            if not (x <= point.x < x + w and y <= point.y < y + h):
                return
            dy = state["delta_y"](event)
            # deltaY is in lines for wheel mice and trackpads alike (AppKit
            # scales precise pixel deltas to lines itself — verified), so
            # fractional trackpad deltas accumulate naturally.
            if abs(dy) > 20:  # absurd: garbage or a corrupt event, ignore
                return
            if not self.mac_seen:
                self.mac_seen = True
                self.picker.owner._dbg(f"wheel mac: first event dy={dy:+.2f}")
            self.remainder += dy
            if abs(self.remainder) >= 1:
                notches = int(self.remainder)  # whole notches, toward zero
                self.remainder -= notches
                if notches:
                    # Wheel up (deltaY > 0) scrolls toward earlier fonts,
                    # the same mapping as the Windows feed(), which also
                    # moves 3 rows per notch.
                    self.picker.queue_scroll(-notches * 3)
        except Exception:
            pass  # never propagate out of the native callback


class FontPicker(unohelper.Base, XMouseListener, XAdjustmentListener, XKeyListener, XTextListener, XFocusListener, XCallback):
    ROWS = 7
    # A row slot holds only the font preview itself (the old plain-name
    # label above each preview is gone), so the slot is tighter.
    ROW_HEIGHT = 20 if sys.platform == "darwin" else 19
    WIDTH = 190

    def __init__(self, owner):
        self.owner = owner
        self.dialog = None
        self.fonts = self.filtered = ()
        self.top, self.active = 0, -1
        self.ctrl = self.selection = None
        self.rendering = False
        self.placeholder = False
        self.wheel = WheelInput(self)
        self.callback = None
        self.generation = 0
        self.pending_scroll = 0
        self.scroll_queued = False
        self.pressed = None

    def tr(self, index):
        return MESSAGES.get(self.owner._language(), MESSAGES["en"])[index]

    # The picker's text was tuned for Windows and reads too small on
    # the Mac's 72 dpi rendering even after the DPI scale; enlarge it.
    # 1.5 is the user-validated size: +25% over the first 1.25 attempt,
    # i.e. double the original Windows-tuned point sizes.
    MAC_PICKER_SCALE = 1.5

    def fh(self, points):
        """Font size scaled for the platform DPI (macOS renders at 72 dpi)."""
        scale = getattr(self.owner, "_FONT_SCALE", 1.0)
        if sys.platform == "darwin":
            scale *= self.MAC_PICKER_SCALE
        return max(6, round(points * scale))

    def create(self, name):
        return self.owner.ctx.ServiceManager.createInstanceWithContext(name, self.owner.ctx)

    def _set_placeholder(self, showing):
        """Show or clear the emulated placeholder (UNO Edit has none).

        Real placeholder semantics (HTML, the web simulator): the hint is
        visible whenever the field is empty, focused or not; it leaves on
        typing and returns when the text is emptied again. The hint and
        its subdued colour are written under the rendering guard, so
        textChanged never treats them as a query.
        """
        self.rendering = True
        try:
            search = self.dialog.getControl("FontSearch")
            self.placeholder = showing
            # The hint uses the demo's --sim-muted (more legible than the
            # border grey); the field's normal text is button_text.
            colour = self.owner._theme()["muted" if showing else "button_text"]
            search.setText(self.tr(0) if showing else "")
            self.owner._set_model_values(search.getModel(), {"TextColor": colour})
        finally:
            self.rendering = False

    def ensure_dialog(self):
        if self.dialog:
            return
        theme = self.owner._theme()
        model = self.create("com.sun.star.awt.UnoControlDialogModel")
        model.Title = "FontPick"
        model.Width, model.Height = self.WIDTH, 26 + self.ROWS * self.ROW_HEIGHT + 4 + self.owner._titlebar_pad_units()
        model.BackgroundColor = theme["toolbar_bg"]
        model.Closeable = model.Moveable = model.Sizeable = False

        def add(kind, name, x, y, w, h, **values):
            item = model.createInstance("com.sun.star.awt.UnoControl" + kind + "Model")
            item.Name, item.PositionX, item.PositionY = name, x, y
            item.Width, item.Height = w, h
            self.owner._set_model_values(item, values)
            model.insertByName(name, item)

        # The search hint is not a label: an emulated placeholder lives in
        # the field itself (see _set_placeholder), visible whenever the
        # field is empty — like the web simulator, it leaves only on typing.
        # Unlike the toolbar's white boxes, the picker's search field is
        # THEMED (#sim-font-search in simulator.css).
        add("Edit", "FontSearch", 5, 5, 180, 16 if sys.platform == "darwin" else 14,
            Border=0, TabIndex=0, Tabstop=True,
            FontHeight=self.fh(9), BackgroundColor=theme["toolbar_bg"], TextColor=theme["button_text"],
            HelpText=self.tr(0))
        for row in range(self.ROWS):
            # The row IS the preview: VCL draws the font name in that font.
            y = 26 + row * self.ROW_HEIGHT
            add("Edit", f"FontRow{row}", 4, y,
                172, 17 if sys.platform == "darwin" else 16,
                Border=0, ReadOnly=True, FontHeight=self.fh(12), Align=0, Tabstop=True, TabIndex=row + 1,
                VerticalAlign=1,
                BackgroundColor=theme["toolbar_bg"], TextColor=theme["button_text"])
        # Themed scrollbar (not a custom one): the track melts into the
        # popup surface and the thumb reads as a slim grey. macOS VCL may
        # ignore these model properties — read the model back so the
        # debug log records what actually stuck.
        add("ScrollBar", "FontScroll", 179, 26, 5, self.ROWS * self.ROW_HEIGHT,
            Orientation=1, ScrollValueMin=0, LineIncrement=1, BlockIncrement=self.ROWS,
            VisibleSize=self.ROWS, Tabstop=False,
            BackgroundColor=theme["toolbar_bg"], SymbolColor=theme["muted"])
        try:
            sm = model.getByName("FontScroll")
            self.owner._dbg(f"font scrollbar props bg={int(sm.BackgroundColor):06X} "
                            f"symbol={int(sm.SymbolColor):06X}")
        except Exception:
            self.owner._dbg("font scrollbar props unsupported")
        dialog = self.create("com.sun.star.awt.UnoControlDialog")
        dialog.setModel(model)
        try:
            dialog.createPeer(self.create("com.sun.star.awt.Toolkit"), None)
            search = dialog.getControl("FontSearch")
            search.addTextListener(self)
            search.addKeyListener(self)
            try:
                search.getPeer().setProperty("AccessibleName", self.tr(0))
            except Exception:
                pass
            dialog.getControl("FontScroll").addAdjustmentListener(self)
            for row in range(self.ROWS):
                button = dialog.getControl(f"FontRow{row}")
                button.addMouseListener(self)
                button.addKeyListener(self)
                button.addFocusListener(self)
        except Exception:
            dialog.dispose()
            raise
        self.dialog = dialog

    def show(self):
        if self.dialog and self.dialog.isVisible():
            self.hide()
            return
        ctrl = self.owner._get_ctrl()
        if ctrl is None:
            return
        selection, selected = self.owner._get_text_selection(ctrl)
        if not selected:
            return
        previous = self.owner._busy
        self.owner._busy = True
        self.owner._pending_selection_ctrl = None
        try:
            self.owner._hide_color_popup()
            self.owner._hide_align_popup()
            self.owner.size_picker.hide()
            self.ensure_dialog()
            self.ctrl, self.selection = ctrl, selection
            self.fonts = tuple(self.owner._get_fonts())
            self._set_placeholder(True)
            current = self.owner.dialog.getControl("FontCombo").getText()
            self.filter_fonts("", current)
            from com.sun.star.util.MeasureUnit import APPFONT
            model = self.dialog.getModel()
            size = self.dialog.getPeer().convertSizeToPixel(Size(model.Width, model.Height), APPFONT)
            rect = self.owner._dialog_screen_rect(self.owner.dialog)
            target = Point(rect[0], rect[1] + rect[3] + 2)
            bounds = self.owner._frame_ui_rect(ctrl.getFrame())
            if bounds and target.Y + size.Height > bounds[1] + bounds[3]:
                target.Y = rect[1] - size.Height - 2
            target = self.owner._clamp(target, ctrl.getFrame(), size.Width, size.Height)
            self.owner._remove_chrome(self.dialog, size.Width, size.Height)
            self.owner._position_dialog(self.dialog, target, size.Width, size.Height)
            self.dialog.setVisible(True)
            self.owner._remove_chrome(self.dialog, size.Width, size.Height)
            self.dialog.getControl("FontSearch").setFocus()
            if self.callback is None:
                self.callback = self.create("com.sun.star.awt.AsyncCallback")
            self.wheel.attach(self.owner._get_handle(self.dialog))
            if sys.platform == "darwin":
                try:
                    # Top-level VCL windows report absolute screen points on
                    # macOS (NOTES.md) — the same space the swizzle's
                    # CGEventGetLocation cursor read uses — so this rect
                    # localises wheel events to the open picker.
                    pos = self.dialog.getPosSize()
                    self.wheel.rect = (pos.X, pos.Y, size.Width, size.Height)
                except Exception:
                    self.wheel.rect = None
                self.wheel.attach_mac()
            try:
                model = self.dialog.getModel()
                p = self.dialog.getPosSize()
                row0 = self.dialog.getControl("FontRow0").getPosSize()
                self.owner._dbg(f"fontpick model=({model.Width},{model.Height}) "
                                f"actual=({p.X},{p.Y},{p.Width},{p.Height}) "
                                f"row0=({row0.X},{row0.Y},{row0.Width},{row0.Height})")
            except Exception:
                pass
        finally:
            self.owner._busy = previous

    def hide(self, dispose=False):
        if sys.platform == "darwin":
            self.wheel.detach_mac()
        self.wheel.detach()
        self.reset_scroll()
        self.ctrl = self.selection = None
        if self.dialog:
            self.dialog.setVisible(False)
            if dispose:
                self.dialog.dispose()
                self.dialog = None
                self.fonts = self.filtered = ()

    def filter_fonts(self, query, current=""):
        self.reset_scroll()
        query = query.strip().casefold()
        self.filtered = tuple(font for font in self.fonts if query in font.casefold())
        self.active = self.filtered.index(current) if current in self.filtered else (0 if self.filtered else -1)
        self.top = max(0, min(self.active, len(self.filtered) - self.ROWS))
        self.render()

    def render(self):
        if not self.dialog:
            return
        self.rendering = True
        try:
            theme = self.owner._theme()
            for row in range(self.ROWS):
                index = self.top + row
                font = self.filtered[index] if index < len(self.filtered) else ""
                selected = index == self.active
                button = self.dialog.getControl(f"FontRow{row}")
                if not self.filtered and row == 0:
                    # The position counter line is gone; keep the no-match
                    # feedback by showing it in the list area itself.
                    self.owner._set_model_values(button.getModel(), {
                        "Text": self.tr(1), "FontName": "Segoe UI",
                        "Enabled": False,
                        "BackgroundColor": theme["toolbar_bg"],
                        "TextColor": theme["muted"],
                    })
                    button.setVisible(True)
                    try:
                        button.getPeer().setProperty("AccessibleName", self.tr(1))
                    except Exception:
                        pass
                    continue
                self.owner._set_model_values(button.getModel(), {
                    "Text": font, "FontName": font or "Segoe UI", "HelpText": font,
                    "Enabled": bool(font),
                    "BackgroundColor": theme["active_bg"] if selected else theme["toolbar_bg"],
                    "TextColor": theme["active_text"] if selected else theme["button_text"],
                })
                button.setVisible(bool(font))
                try:
                    button.getPeer().setProperty("AccessibleName", font)
                except Exception:
                    pass
            scroll = self.dialog.getControl("FontScroll").getModel()
            self.owner._set_model_values(scroll, {
                "ScrollValueMax": max(self.ROWS, len(self.filtered)),
                "VisibleSize": self.ROWS, "ScrollValue": self.top,
                "Enabled": len(self.filtered) > self.ROWS,
            })
        finally:
            self.rendering = False

    def move(self, delta):
        if not self.filtered:
            return
        self.active = max(0, min(self.active + delta, len(self.filtered) - 1))
        self.top = max(0, min(self.top, self.active))
        if self.active >= self.top + self.ROWS:
            self.top = self.active - self.ROWS + 1
        self.render()

    def choose(self, index):
        if not self.dialog or not self.dialog.isVisible() or not 0 <= index < len(self.filtered):
            return False
        ctrl, selection = self.ctrl, self.selection
        if not self.owner.actions.same_selection(ctrl, selection):
            self.owner._hide()
            return False
        font = self.filtered[index]
        self.hide()
        changed = self.owner._apply_combo_property("FontCombo", "CharFontName", font)
        if changed:
            ctrl.getFrame().getComponentWindow().setFocus()
        return changed

    def row_index(self, event):
        name = event.Source.getModel().Name
        return self.top + int(name.removeprefix("FontRow"))

    def mousePressed(self, event):
        self.pressed = self.row_index(event) if event.Buttons == 1 else None

    def mouseReleased(self, event):
        index, self.pressed = self.pressed, None
        if event.Buttons == 1 and index is not None and index == self.row_index(event):
            self.choose(index)

    def mouseEntered(self, event):
        pass

    def mouseExited(self, event):
        self.pressed = None

    def reset_scroll(self):
        self.generation += 1
        self.pending_scroll = 0
        self.scroll_queued = False
        self.pressed = None
        self.wheel.remainder = 0

    def queue_scroll(self, delta):
        if self.ctrl is None or self.callback is None:
            return
        self.pending_scroll += delta
        if not self.scroll_queued:
            self.scroll_queued = True
            self.callback.addCallback(self, self.generation)

    def notify(self, token):
        if token != self.generation:
            return
        delta, self.pending_scroll = self.pending_scroll, 0
        self.scroll_queued = False
        if self.ctrl is not None:
            self.scroll(delta)

    def scroll(self, delta):
        self.pressed = None
        self.top = max(0, min(self.top + delta, len(self.filtered) - self.ROWS))
        self.active = max(self.top, min(self.active, self.top + self.ROWS - 1)) if self.filtered else -1
        self.render()

    def adjustmentValueChanged(self, event):
        if self.rendering:
            return
        self.scroll(event.Value - self.top)

    def textChanged(self, event):
        if self.rendering:
            return
        text = event.Source.getText()
        if self.placeholder and text == self.tr(0):
            return  # the emulated placeholder is never a query
        if not text:
            # Emptied by user deletion: the placeholder returns.
            self._set_placeholder(True)
            return
        self.filter_fonts(text)

    def keyPressed(self, event):
        from com.sun.star.awt.Key import UP, DOWN, PAGEUP, PAGEDOWN, RETURN, ESCAPE, SPACE, F4
        # The placeholder leaves only when the user types. keyPressed
        # fires before the character inserts, so clearing here drops the
        # first typed char into an empty, normal-coloured field (paste is
        # covered too: keyPressed fires for Cmd+V). Clicking into the
        # field clears nothing — the focus path is HTML semantics.
        if event.Source.getModel().Name == "FontSearch" and self.placeholder:
            self._set_placeholder(False)
        key = event.KeyCode
        if key in (ESCAPE, F4):
            self.hide()
            if self.owner.dialog:
                self.owner.dialog.getControl("FontCombo").setFocus()
        elif key in (UP, DOWN, PAGEUP, PAGEDOWN):
            self.move({UP: -1, DOWN: 1, PAGEUP: -self.ROWS, PAGEDOWN: self.ROWS}[key])
        elif key == RETURN:
            self.choose(self.active)
        elif key == SPACE and event.Source.getModel().Name.startswith("FontRow"):
            self.choose(self.top + int(event.Source.getModel().Name.removeprefix("FontRow")))

    def keyReleased(self, event):
        pass

    def focusGained(self, event):
        name = event.Source.getModel().Name
        # FontSearch is deliberately not handled: the placeholder survives
        # focus (only typing clears it) — the picker auto-focuses search.
        if name.startswith("FontRow"):
            self.active = self.top + int(name.removeprefix("FontRow"))
            if not self.rendering:
                self.render()
        elif name in ("FontCombo", "SizeCombo"):
            self.hide()

    def focusLost(self, event):
        pass

    def disposing(self, event):
        pass


class SizePicker(unohelper.Base, XMouseListener, XAdjustmentListener, XKeyListener, XFocusListener, XCallback):
    """Common-size popup for the size field, mirroring FontPicker.

    The size field is an Edit plus a themed drop button (the native combo
    arrow washed out on the white background), so this popup replaces the
    native dropdown list: same theming, same show/hide lifecycle, same
    clamp-to-frame positioning, same swizzle-based wheel scrolling.
    """

    ROWS = 7
    # Same row slot as the font picker's preview-only rows.
    ROW_HEIGHT = 20 if sys.platform == "darwin" else 19
    WIDTH = 58

    def __init__(self, owner):
        self.owner = owner
        self.dialog = None
        self.sizes = ()
        self.top, self.active = 0, -1
        self.ctrl = self.selection = None
        self.rendering = False
        self.wheel = WheelInput(self)
        self.callback = None
        self.generation = 0
        self.pending_scroll = 0
        self.scroll_queued = False
        self.pressed = None

    def fh(self, points):
        """Font size scaled for the platform DPI, like FontPicker.fh."""
        scale = getattr(self.owner, "_FONT_SCALE", 1.0)
        if sys.platform == "darwin":
            scale *= FontPicker.MAC_PICKER_SCALE
        return max(6, round(points * scale))

    def create(self, name):
        return self.owner.ctx.ServiceManager.createInstanceWithContext(name, self.owner.ctx)

    def ensure_dialog(self):
        if self.dialog:
            return
        theme = self.owner._theme()
        model = self.create("com.sun.star.awt.UnoControlDialogModel")
        model.Title = "SizePick"
        model.Width, model.Height = self.WIDTH, 4 + self.ROWS * self.ROW_HEIGHT + 4 + self.owner._titlebar_pad_units()
        model.BackgroundColor = theme["toolbar_bg"]
        model.Closeable = model.Moveable = model.Sizeable = False

        def add(kind, name, x, y, w, h, **values):
            item = model.createInstance("com.sun.star.awt.UnoControl" + kind + "Model")
            item.Name, item.PositionX, item.PositionY = name, x, y
            item.Width, item.Height = w, h
            self.owner._set_model_values(item, values)
            model.insertByName(name, item)

        for row in range(self.ROWS):
            y = 4 + row * self.ROW_HEIGHT
            add("Edit", f"SizeRow{row}", 4, y, 42,
                17 if sys.platform == "darwin" else 16,
                Border=0, ReadOnly=True, FontHeight=self.fh(12), Align=0, Tabstop=True, TabIndex=row + 1,
                VerticalAlign=1,
                BackgroundColor=theme["toolbar_bg"], TextColor=theme["button_text"])
        # Themed scrollbar like the font picker's (see FontPicker for the
        # read-back rationale).
        add("ScrollBar", "SizeScroll", 49, 4, 5, self.ROWS * self.ROW_HEIGHT,
            Orientation=1, ScrollValueMin=0, LineIncrement=1, BlockIncrement=self.ROWS,
            VisibleSize=self.ROWS, Tabstop=False,
            BackgroundColor=theme["toolbar_bg"], SymbolColor=theme["muted"])
        try:
            sm = model.getByName("SizeScroll")
            self.owner._dbg(f"size scrollbar props bg={int(sm.BackgroundColor):06X} "
                            f"symbol={int(sm.SymbolColor):06X}")
        except Exception:
            self.owner._dbg("size scrollbar props unsupported")
        dialog = self.create("com.sun.star.awt.UnoControlDialog")
        dialog.setModel(model)
        try:
            dialog.createPeer(self.create("com.sun.star.awt.Toolkit"), None)
            dialog.getControl("SizeScroll").addAdjustmentListener(self)
            for row in range(self.ROWS):
                button = dialog.getControl(f"SizeRow{row}")
                button.addMouseListener(self)
                button.addKeyListener(self)
                button.addFocusListener(self)
        except Exception:
            dialog.dispose()
            raise
        self.dialog = dialog

    def _active_for(self, current):
        """Index of the current size: exact match, else the nearest entry."""
        if current in self.sizes:
            return self.sizes.index(current)
        try:
            value = float(current.replace(",", "."))
        except ValueError:
            return -1
        return min(range(len(self.sizes)),
                   key=lambda i: abs(float(self.sizes[i]) - value))

    def show(self):
        if self.dialog and self.dialog.isVisible():
            self.hide()
            return
        ctrl = self.owner._get_ctrl()
        if ctrl is None:
            return
        selection, selected = self.owner._get_text_selection(ctrl)
        if not selected:
            return
        previous = self.owner._busy
        self.owner._busy = True
        self.owner._pending_selection_ctrl = None
        try:
            self.owner._hide_color_popup()
            self.owner._hide_align_popup()
            self.owner.font_picker.hide()
            self.ensure_dialog()
            self.ctrl, self.selection = ctrl, selection
            self.sizes = tuple(COMMON_SIZES)
            current = self.owner.dialog.getControl("SizeCombo").getText().strip()
            self.active = self._active_for(current)
            self.top = max(0, min(self.active, len(self.sizes) - self.ROWS)) if self.active >= 0 else 0
            self.render()
            from com.sun.star.util.MeasureUnit import APPFONT
            model = self.dialog.getModel()
            size = self.dialog.getPeer().convertSizeToPixel(Size(model.Width, model.Height), APPFONT)
            rect = self.owner._dialog_screen_rect(self.owner.dialog)
            target = Point(rect[0], rect[1] + rect[3] + 2)
            try:
                # Centre under the size field, like the color popup does
                # under its button; the clamp keeps it on-frame either way.
                pos = self.owner.dialog.getControl("SizeCombo").getPosSize()
                target.X = rect[0] + pos.X - (size.Width - pos.Width) // 2
            except Exception:
                pass
            bounds = self.owner._frame_ui_rect(ctrl.getFrame())
            if bounds and target.Y + size.Height > bounds[1] + bounds[3]:
                target.Y = rect[1] - size.Height - 2
            target = self.owner._clamp(target, ctrl.getFrame(), size.Width, size.Height)
            self.owner._remove_chrome(self.dialog, size.Width, size.Height)
            self.owner._position_dialog(self.dialog, target, size.Width, size.Height)
            self.dialog.setVisible(True)
            self.owner._remove_chrome(self.dialog, size.Width, size.Height)
            if self.callback is None:
                self.callback = self.create("com.sun.star.awt.AsyncCallback")
            self.wheel.attach(self.owner._get_handle(self.dialog))
            if sys.platform == "darwin":
                try:
                    # Top-level VCL windows report absolute screen points on
                    # macOS (NOTES.md) — the same space the swizzle's
                    # CGEventGetLocation cursor read uses — so this rect
                    # localises wheel events to the open popup.
                    pos = self.dialog.getPosSize()
                    self.wheel.rect = (pos.X, pos.Y, size.Width, size.Height)
                except Exception:
                    self.wheel.rect = None
                self.wheel.attach_mac()
            row = min(max(self.active - self.top, 0), self.ROWS - 1) if self.active >= 0 else 0
            try:
                self.dialog.getControl(f"SizeRow{row}").setFocus()
            except Exception:
                pass
        finally:
            self.owner._busy = previous

    def hide(self, dispose=False):
        if sys.platform == "darwin":
            self.wheel.detach_mac()
        self.wheel.detach()
        self.reset_scroll()
        self.ctrl = self.selection = None
        if self.dialog:
            self.dialog.setVisible(False)
            if dispose:
                self.dialog.dispose()
                self.dialog = None
                self.sizes = ()

    def render(self):
        if not self.dialog:
            return
        self.rendering = True
        try:
            theme = self.owner._theme()
            for row in range(self.ROWS):
                index = self.top + row
                size = self.sizes[index] if index < len(self.sizes) else ""
                selected = index == self.active
                button = self.dialog.getControl(f"SizeRow{row}")
                self.owner._set_model_values(button.getModel(), {
                    "Text": size, "FontName": "Segoe UI", "HelpText": size,
                    "Enabled": bool(size),
                    "BackgroundColor": theme["active_bg"] if selected else theme["toolbar_bg"],
                    "TextColor": theme["active_text"] if selected else theme["button_text"],
                })
                button.setVisible(bool(size))
                try:
                    button.getPeer().setProperty("AccessibleName", size)
                except Exception:
                    pass
            scroll = self.dialog.getControl("SizeScroll").getModel()
            self.owner._set_model_values(scroll, {
                "ScrollValueMax": max(self.ROWS, len(self.sizes)),
                "VisibleSize": self.ROWS, "ScrollValue": self.top,
                "Enabled": len(self.sizes) > self.ROWS,
            })
        finally:
            self.rendering = False

    def _focus_active(self):
        if self.active < 0:
            return
        row = self.active - self.top
        if 0 <= row < self.ROWS:
            try:
                self.dialog.getControl(f"SizeRow{row}").setFocus()
            except Exception:
                pass

    def move(self, delta):
        if not self.sizes:
            return
        if self.active < 0:
            # Nothing highlighted: arrows start from the nearest edge.
            self.active = 0 if delta > 0 else len(self.sizes) - 1
            self.top = max(0, min(self.active, len(self.sizes) - self.ROWS))
        else:
            self.active = max(0, min(self.active + delta, len(self.sizes) - 1))
            self.top = max(0, min(self.top, self.active))
            if self.active >= self.top + self.ROWS:
                self.top = self.active - self.ROWS + 1
        self.render()
        self._focus_active()

    def choose(self, index):
        if not self.dialog or not self.dialog.isVisible() or not 0 <= index < len(self.sizes):
            return False
        ctrl, selection = self.ctrl, self.selection
        if not self.owner.actions.same_selection(ctrl, selection):
            self.owner._hide()
            return False
        size = self.sizes[index]
        self.hide()
        # Plain setText (not _set_combo_value): _on_size_changed's commit
        # bookkeeping must see this as a fresh value or it would no-op.
        self.owner.dialog.getControl("SizeCombo").setText(size)
        changed = self.owner._on_size_changed()
        if changed:
            ctrl.getFrame().getComponentWindow().setFocus()
        return changed

    def row_index(self, event):
        name = event.Source.getModel().Name
        return self.top + int(name.removeprefix("SizeRow"))

    def mousePressed(self, event):
        self.pressed = self.row_index(event) if event.Buttons == 1 else None

    def mouseReleased(self, event):
        index, self.pressed = self.pressed, None
        if event.Buttons == 1 and index is not None and index == self.row_index(event):
            self.choose(index)

    def mouseEntered(self, event):
        pass

    def mouseExited(self, event):
        self.pressed = None

    def reset_scroll(self):
        self.generation += 1
        self.pending_scroll = 0
        self.scroll_queued = False
        self.pressed = None
        self.wheel.remainder = 0

    def queue_scroll(self, delta):
        if self.ctrl is None or self.callback is None:
            return
        self.pending_scroll += delta
        if not self.scroll_queued:
            self.scroll_queued = True
            self.callback.addCallback(self, self.generation)

    def notify(self, token):
        if token != self.generation:
            return
        delta, self.pending_scroll = self.pending_scroll, 0
        self.scroll_queued = False
        if self.ctrl is not None:
            self.scroll(delta)

    def scroll(self, delta):
        self.pressed = None
        self.top = max(0, min(self.top + delta, len(self.sizes) - self.ROWS))
        self.active = max(self.top, min(self.active, self.top + self.ROWS - 1)) if self.sizes else -1
        self.render()

    def adjustmentValueChanged(self, event):
        if self.rendering:
            return
        self.scroll(event.Value - self.top)

    def keyPressed(self, event):
        from com.sun.star.awt.Key import UP, DOWN, PAGEUP, PAGEDOWN, RETURN, ESCAPE, SPACE, F4
        key = event.KeyCode
        if key in (ESCAPE, F4):
            self.hide()
            if self.owner.dialog:
                self.owner.dialog.getControl("SizeCombo").setFocus()
        elif key in (UP, DOWN, PAGEUP, PAGEDOWN):
            self.move({UP: -1, DOWN: 1, PAGEUP: -self.ROWS, PAGEDOWN: self.ROWS}[key])
        elif key == RETURN:
            self.choose(self.active)
        elif key == SPACE and event.Source.getModel().Name.startswith("SizeRow"):
            self.choose(self.top + int(event.Source.getModel().Name.removeprefix("SizeRow")))

    def keyReleased(self, event):
        pass

    def focusGained(self, event):
        name = event.Source.getModel().Name
        if name.startswith("SizeRow"):
            self.active = self.top + int(name.removeprefix("SizeRow"))
            if not self.rendering:
                self.render()
        elif name in ("FontCombo", "FontDrop", "SizeCombo", "SizeDrop"):
            self.hide()

    def focusLost(self, event):
        pass

    def disposing(self, event):
        pass
