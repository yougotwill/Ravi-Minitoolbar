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
    def __init__(self, picker):
        self.picker = picker
        self.hwnd = None
        self.remainder = 0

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


class FontPicker(unohelper.Base, XMouseListener, XAdjustmentListener, XKeyListener, XTextListener, XFocusListener, XCallback):
    ROWS = 7
    # macOS combo/edit text renders top-anchored; the picker rows were
    # tuned for Windows. Grow them slightly on darwin (see ensure_dialog).
    ROW_HEIGHT = 28 if sys.platform == "darwin" else 26
    WIDTH = 190

    def __init__(self, owner):
        self.owner = owner
        self.dialog = None
        self.fonts = self.filtered = ()
        self.top, self.active = 0, -1
        self.ctrl = self.selection = None
        self.rendering = False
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

    def ensure_dialog(self):
        if self.dialog:
            return
        theme = self.owner._theme()
        model = self.create("com.sun.star.awt.UnoControlDialogModel")
        model.Title = "FontPick"
        model.Width, model.Height = self.WIDTH, 32 + self.ROWS * self.ROW_HEIGHT + 12 + self.owner._titlebar_pad_units()
        model.BackgroundColor = theme["toolbar_bg"]
        model.Closeable = model.Moveable = model.Sizeable = False

        def add(kind, name, x, y, w, h, **values):
            item = model.createInstance("com.sun.star.awt.UnoControl" + kind + "Model")
            item.Name, item.PositionX, item.PositionY = name, x, y
            item.Width, item.Height = w, h
            self.owner._set_model_values(item, values)
            model.insertByName(name, item)

        # 16 pt in 11 units is snug (macOS text is top-anchored): the label
        # grows to 11 units and moves up one so its 1-unit gap to the
        # search field below survives; Windows sizes stay untouched.
        add("FixedText", "SearchLabel", 5, 2 if sys.platform == "darwin" else 3, 180,
            11 if sys.platform == "darwin" else 9, Label=self.tr(0),
            FontHeight=self.fh(8), TextColor=theme["button_text"])
        add("Edit", "FontSearch", 5, 14, 180, 16 if sys.platform == "darwin" else 14,
            Border=0, TabIndex=0, Tabstop=True,
            FontHeight=self.fh(9), BackgroundColor=theme["input_bg"], TextColor=theme["input_text"],
            HelpText=self.tr(0))
        for row in range(self.ROWS):
            y = 32 + row * self.ROW_HEIGHT
            # Keep the name readable even for symbol fonts; the larger line
            # below is drawn by VCL in the actual installed font.
            add("FixedText", f"FontLabel{row}", 6, y, 168,
                10 if sys.platform == "darwin" else 9,
                FontHeight=self.fh(7), TextColor=theme["button_text"])
            add("Edit", f"FontRow{row}", 4, y + (10 if sys.platform == "darwin" else 9),
                172, 17 if sys.platform == "darwin" else 16,
                Border=0, ReadOnly=True, FontHeight=self.fh(12), Align=0, Tabstop=True, TabIndex=row + 1,
                VerticalAlign=1,
                BackgroundColor=theme["toolbar_bg"], TextColor=theme["button_text"])
        add("ScrollBar", "FontScroll", 179, 32, 7, self.ROWS * self.ROW_HEIGHT,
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
            try:
                search.getPeer().setProperty("AccessibleName", self.tr(0))
            except Exception:
                pass
            dialog.getControl("FontScroll").addAdjustmentListener(self)
            for row in range(self.ROWS):
                button = dialog.getControl(f"FontRow{row}")
                button.addMouseListener(self)
                dialog.getControl(f"FontLabel{row}").addMouseListener(self)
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
            self.rendering = True
            try:
                self.dialog.getControl("FontSearch").setText("")
            finally:
                self.rendering = False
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
                label = self.dialog.getControl(f"FontLabel{row}")
                self.owner._set_model_values(button.getModel(), {
                    "Text": font, "FontName": font or "Segoe UI", "HelpText": font,
                    "Enabled": bool(font),
                    "BackgroundColor": theme["active_bg"] if selected else theme["toolbar_bg"],
                    "TextColor": theme["active_text"] if selected else theme["button_text"],
                })
                label.getModel().Label = font
                label.getModel().BackgroundColor = theme["active_bg"] if selected else theme["toolbar_bg"]
                label.getModel().TextColor = theme["active_text"] if selected else theme["button_text"]
                button.setVisible(bool(font))
                label.setVisible(bool(font))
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
        return self.top + int(name.removeprefix("FontRow").removeprefix("FontLabel"))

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
        if not self.rendering:
            self.filter_fonts(event.Source.getText())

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
