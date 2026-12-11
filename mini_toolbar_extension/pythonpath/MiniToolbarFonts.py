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


class WheelInput:
    """Subclass only this popup, on its owning UI thread; keep the callback alive."""
    # macOS: NSEventTypeScrollWheel is 22, so NSEventMaskScrollWheel
    # (the local-monitor mask) is 1 << 21.
    MAC_SCROLL_MASK = 1 << 21
    # BLOCK_IS_GLOBAL: the blocks runtime never copies or disposes such a
    # block, so AppKit can hold the handler while it lives in Python.
    MAC_BLOCK_IS_GLOBAL = 1 << 28

    def __init__(self, picker):
        self.picker = picker
        self.hwnd = None
        self.remainder = 0
        # macOS local-monitor state: .rect caches the open picker's
        # on-screen position, .token is the monitor handle, .mac holds the
        # ctypes/Block bridge built once by _mac_bridge().
        self.token = None
        self.rect = None
        self.mac = None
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

    # ── macOS: local NSEvent monitor ────────────────────────────────
    # getWindowHandle() is None on macOS (NOTES.md): the Windows popup
    # subclass cannot exist there and the wheel is simply dead. A local
    # event monitor needs no accessibility permission and fires on the
    # app's own main thread — VCL pumps its events through NSApplication,
    # so the handler runs on the VCL main thread and UNO dispatch is safe.
    # Still, every callback guards its whole body: a Python exception
    # escaping a native callback kills the process (NOTES.md). The bundled
    # Python has no pyobjc, so the handler block is hand-built from
    # libsystem_blocks primitives and every ObjC call goes through
    # per-invocation-configured objc_msgSend, mirroring the established
    # chrome/cursor code in MiniToolbarService.py.

    def _dbg_exc(self, label):
        """Debug-log a caught exception; never let the logging itself raise."""
        try:
            import traceback
            self.picker.owner._dbg(f"{label}: {traceback.format_exc()}")
        except Exception:
            pass

    def _mac_bridge(self):
        """Build the ctypes/Block machinery once; None if anything failed.

        The returned dict keeps the callback, descriptor and Block struct
        referenced for as long as the monitor may exist (NOTES.md GC rule);
        this instance lives inside the long-lived service via the picker.
        A failure just degrades to the previous wheel-less behaviour.
        """
        if self.mac is not None:
            return self.mac
        try:
            import ctypes
            import ctypes.util
            import platform

            objc = ctypes.cdll.LoadLibrary(ctypes.util.find_library("objc"))
            # Link AppKit so NSEvent exists; classes resolve via libobjc.
            ctypes.cdll.LoadLibrary(ctypes.util.find_library("AppKit"))
            cf = ctypes.cdll.LoadLibrary(ctypes.util.find_library("CoreFoundation"))
            cg = ctypes.cdll.LoadLibrary(ctypes.util.find_library("CoreGraphics"))
            blocks = ctypes.CDLL("/usr/lib/system/libsystem_blocks.dylib")
            # Pointer-returning functions need explicit c_void_p restypes;
            # ctypes otherwise truncates 64-bit pointers to 32-bit ints.
            objc.objc_getClass.restype = ctypes.c_void_p
            objc.objc_getClass.argtypes = [ctypes.c_char_p]
            sel = objc.sel_getUid
            sel.restype = ctypes.c_void_p
            sel.argtypes = [ctypes.c_char_p]

            def sel_(name):
                return ctypes.c_void_p(sel(name))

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
                    return call(ctypes.c_double, [ctypes.c_void_p, ctypes.c_void_p],
                                event, sel_(b"deltaY"))
                fpret = objc.objc_msgSend_fpret
                fpret.restype = ctypes.c_double
                fpret.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
                return fpret(event, sel_(b"deltaY"))

            class CGPoint(ctypes.Structure):
                _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double)]

            cg.CGEventCreate.restype = ctypes.c_void_p
            cg.CGEventCreate.argtypes = [ctypes.c_void_p]
            cg.CGEventGetLocation.restype = CGPoint
            cg.CGEventGetLocation.argtypes = [ctypes.c_void_p]
            cf.CFRelease.restype = None
            cf.CFRelease.argtypes = [ctypes.c_void_p]

            def cursor():
                """Global cursor in top-left screen points — the same space
                a top-level VCL window's getPosSize() reports (NOTES.md)."""
                event = ctypes.c_void_p(cg.CGEventCreate(None))
                if not event:
                    return None
                try:
                    return cg.CGEventGetLocation(event)
                finally:
                    cf.CFRelease(event)

            callback_type = ctypes.CFUNCTYPE(ctypes.c_void_p,
                                             ctypes.c_void_p, ctypes.c_void_p)

            def invoke(block, event):
                # Inside a native callback: never let an exception escape.
                try:
                    self._mac_scroll(event)
                except Exception:
                    pass
                # Always pass the event through: the picker's own views
                # ignore scroll events, and returning NULL would swallow
                # wheel scrolling for the rest of the application.
                return event

            class BlockDescriptor(ctypes.Structure):
                _fields_ = [("reserved", ctypes.c_ulonglong),
                            ("size", ctypes.c_ulonglong),
                            ("copy_helper", ctypes.c_void_p),
                            ("dispose_helper", ctypes.c_void_p)]

            class Block(ctypes.Structure):
                _fields_ = [("isa", ctypes.c_void_p),
                            ("flags", ctypes.c_int),
                            ("reserved", ctypes.c_int),
                            ("invoke", ctypes.c_void_p),
                            ("descriptor", ctypes.c_void_p)]

            # A compiled global block stores the ADDRESS of the symbol in
            # its isa (verified against clang output); in_dll().value reads
            # the symbol's contents instead and would crash AppKit.
            concrete = ctypes.addressof(
                ctypes.c_void_p.in_dll(blocks, "_NSConcreteGlobalBlock"))
            callback = callback_type(invoke)
            descriptor = BlockDescriptor(0, ctypes.sizeof(Block), None, None)
            block = Block(concrete, self.MAC_BLOCK_IS_GLOBAL, 0,
                          ctypes.cast(callback, ctypes.c_void_p),
                          ctypes.addressof(descriptor))
            self.mac = {
                "objc": objc, "call": call, "sel_": sel_,
                "delta_y": delta_y, "cursor": cursor,
                "callback": callback, "descriptor": descriptor, "block": block,
            }
        except Exception:
            self._dbg_exc("wheel mac bridge err")
        return self.mac

    def attach_mac(self):
        """Install the local scroll-wheel monitor (macOS only, idempotent)."""
        if sys.platform != "darwin" or self.token:
            return
        try:
            import ctypes
            bridge = self._mac_bridge()
            if bridge is None:
                return
            event_class = bridge["objc"].objc_getClass(b"NSEvent")
            if not event_class:
                self.picker.owner._dbg("wheel mac: no NSEvent class")
                return
            # The monitor API is a class method on NSEvent itself, not on
            # NSApplication (the receivers differ; verified on this OS).
            token = bridge["call"](
                ctypes.c_void_p,
                [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulonglong, ctypes.c_void_p],
                event_class,
                bridge["sel_"](b"addLocalMonitorForEventsMatchingMask:handler:"),
                self.MAC_SCROLL_MASK, ctypes.addressof(bridge["block"]))
            if not token:
                self.picker.owner._dbg("wheel mac: monitor rejected")
                return
            self.token = token
            self.remainder = 0
            self.mac_seen = False
            self.picker.owner._dbg("wheel mac: monitor attached")
        except Exception:
            self._dbg_exc("wheel mac attach err")

    def detach_mac(self):
        """Remove the monitor and forget the picker rect (macOS, idempotent)."""
        self.rect = None
        self.remainder = 0
        token, self.token = self.token, None
        if sys.platform != "darwin" or not token or not self.mac:
            return
        try:
            import ctypes
            bridge = self.mac
            event_class = bridge["objc"].objc_getClass(b"NSEvent")
            if event_class:
                bridge["call"](None,
                               [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p],
                               event_class, bridge["sel_"](b"removeMonitor:"), token)
                self.picker.owner._dbg("wheel mac: monitor detached")
        except Exception:
            self._dbg_exc("wheel mac detach err")

    def _mac_scroll(self, event):
        """Consume one scroll event seen by the monitor (macOS).

        Fast guards only until the cursor is confirmed inside the open
        picker; all real work defers to queue_scroll's AsyncCallback
        dispatch, so no UNO call happens synchronously here.
        """
        try:
            if self.token is None or self.rect is None or self.mac is None:
                return
            point = self.mac["cursor"]()
            if point is None:
                return
            x, y, w, h = self.rect
            if not (x <= point.x < x + w and y <= point.y < y + h):
                return
            dy = self.mac["delta_y"](event)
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
            pass  # never propagate out of the native block callback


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

        The hint text and its subdued colour are written under the
        rendering guard, so textChanged never treats them as a query.
        """
        self.rendering = True
        try:
            search = self.dialog.getControl("FontSearch")
            self.placeholder = showing
            colour = self.owner._theme()["border" if showing else "input_text"]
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
        model.Width, model.Height = self.WIDTH, 26 + self.ROWS * self.ROW_HEIGHT + 12 + self.owner._titlebar_pad_units()
        model.BackgroundColor = theme["toolbar_bg"]
        model.Closeable = model.Moveable = model.Sizeable = False

        def add(kind, name, x, y, w, h, **values):
            item = model.createInstance("com.sun.star.awt.UnoControl" + kind + "Model")
            item.Name, item.PositionX, item.PositionY = name, x, y
            item.Width, item.Height = w, h
            self.owner._set_model_values(item, values)
            model.insertByName(name, item)

        # The search hint is not a label: an emulated placeholder lives in
        # the field itself (see _set_placeholder), like the web simulator.
        add("Edit", "FontSearch", 5, 5, 180, 16 if sys.platform == "darwin" else 14,
            Border=0, TabIndex=0, Tabstop=True,
            FontHeight=self.fh(9), BackgroundColor=theme["input_bg"], TextColor=theme["input_text"],
            HelpText=self.tr(0))
        for row in range(self.ROWS):
            # The row IS the preview: VCL draws the font name in that font.
            y = 26 + row * self.ROW_HEIGHT
            add("Edit", f"FontRow{row}", 4, y,
                172, 17 if sys.platform == "darwin" else 16,
                Border=0, ReadOnly=True, FontHeight=self.fh(12), Align=0, Tabstop=True, TabIndex=row + 1,
                VerticalAlign=1,
                BackgroundColor=theme["toolbar_bg"], TextColor=theme["button_text"])
        add("ScrollBar", "FontScroll", 179, 26, 7, self.ROWS * self.ROW_HEIGHT,
            Orientation=1, ScrollValueMin=0, LineIncrement=1, BlockIncrement=self.ROWS,
            VisibleSize=self.ROWS, Tabstop=False)
        add("FixedText", "FontCount", 5, model.Height - 10 - self.owner._titlebar_pad_units(), 180,
            10 if sys.platform == "darwin" else 9,
            FontHeight=self.fh(7), TextColor=theme["button_text"])
        dialog = self.create("com.sun.star.awt.UnoControlDialog")
        dialog.setModel(model)
        try:
            dialog.createPeer(self.create("com.sun.star.awt.Toolkit"), None)
            search = dialog.getControl("FontSearch")
            search.addTextListener(self)
            search.addKeyListener(self)
            search.addFocusListener(self)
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
                    # macOS (NOTES.md) — the same space the monitor's
                    # CGEventGetLocation cursor read uses — so this rect
                    # localises the wheel monitor to the open picker.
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
            self.dialog.getControl("FontCount").getModel().Label = (
                f"{self.top + 1}–{min(self.top + self.ROWS, len(self.filtered))} / {len(self.filtered)}"
                if self.filtered else self.tr(1))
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
        self.filter_fonts(text)

    def keyPressed(self, event):
        from com.sun.star.awt.Key import UP, DOWN, PAGEUP, PAGEDOWN, RETURN, ESCAPE, SPACE, F4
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
        if name == "FontSearch":
            # Focus with the placeholder showing clears it and restores
            # the real input colour, ready for typing.
            if self.placeholder:
                self._set_placeholder(False)
        elif name.startswith("FontRow"):
            self.active = self.top + int(name.removeprefix("FontRow"))
            if not self.rendering:
                self.render()
        elif name in ("FontCombo", "SizeCombo"):
            self.hide()

    def focusLost(self, event):
        name = event.Source.getModel().Name
        # Losing focus with an empty field restores the placeholder.
        if name == "FontSearch" and self.dialog and not event.Source.getText():
            self._set_placeholder(True)

    def disposing(self, event):
        pass
