"""Contextual native Writer actions and collision-aware keyboard shortcuts."""
import uno
import unohelper
import time
import sys
from com.sun.star.frame import XStatusListener
from com.sun.star.awt import XActionListener, XItemListener

PREFIX = "org.ravic.minitoolbar.extension:"
WRITER = "com.sun.star.text.TextDocument"
KEYS = tuple("ABCDEFGHIJKLMNOPQRSTUVWXYZ") + tuple("F%d" % i for i in range(1, 13))
CUSTOM_COMMANDS = ("FocusToolbar", "MoreActions", "ToggleAutomatic")

MESSAGES = {
    "en": ("More actions", "Text", "Paragraph", "Links and review", "Open / focus toolbar", "Configure shortcuts…", "Automatic toolbar", "Shortcut", "Action", "Key", "Apply", "Cancel", "Remove shortcut", "Shortcut already assigned: ", "Use Ctrl, Alt or Command with a key.", "Select text in Writer first.", "Shortcut saved", "Could not save shortcut", "Styles"),
    "pt": ("Mais ações", "Texto", "Parágrafo", "Links e revisão", "Abrir / focar barra", "Configurar atalhos…", "Barra automática", "Atalho", "Ação", "Tecla", "Aplicar", "Cancelar", "Remover atalho", "Atalho já atribuído: ", "Use Ctrl, Alt ou Command com uma tecla.", "Selecione um trecho no Writer primeiro.", "Atalho salvo", "Não foi possível salvar o atalho", "Estilos"),
    "es": ("Más acciones", "Texto", "Párrafo", "Enlaces y revisión", "Abrir / enfocar barra", "Configurar atajos…", "Barra automática", "Atajo", "Acción", "Tecla", "Aplicar", "Cancelar", "Eliminar atajo", "Atajo ya asignado: ", "Use Ctrl, Alt o Command con una tecla.", "Seleccione texto en Writer primero.", "Atajo guardado", "No se pudo guardar el atajo", "Estilos"),
    "de": ("Weitere Aktionen", "Text", "Absatz", "Links und Überprüfung", "Leiste öffnen / fokussieren", "Tastenkürzel einrichten…", "Automatische Leiste", "Tastenkürzel", "Aktion", "Taste", "Anwenden", "Abbrechen", "Tastenkürzel entfernen", "Bereits zugewiesen: ", "Strg, Alt oder Command mit einer Taste verwenden.", "Zuerst Text in Writer auswählen.", "Tastenkürzel gespeichert", "Speichern fehlgeschlagen", "Vorlagen"),
    "fr": ("Plus d’actions", "Texte", "Paragraphe", "Liens et révision", "Ouvrir / cibler la barre", "Configurer les raccourcis…", "Barre automatique", "Raccourci", "Action", "Touche", "Appliquer", "Annuler", "Supprimer le raccourci", "Raccourci déjà attribué : ", "Utilisez Ctrl, Alt ou Command avec une touche.", "Sélectionnez du texte dans Writer.", "Raccourci enregistré", "Échec de l’enregistrement", "Styles"),
    "it": ("Altre azioni", "Testo", "Paragrafo", "Collegamenti e revisione", "Apri / attiva barra", "Configura scorciatoie…", "Barra automatica", "Scorciatoia", "Azione", "Tasto", "Applica", "Annulla", "Rimuovi scorciatoia", "Scorciatoia già assegnata: ", "Usa Ctrl, Alt o Command con un tasto.", "Seleziona prima del testo in Writer.", "Scorciatoia salvata", "Salvataggio non riuscito", "Stili"),
    "pl": ("Więcej działań", "Tekst", "Akapit", "Łącza i recenzja", "Otwórz / aktywuj pasek", "Konfiguruj skróty…", "Pasek automatyczny", "Skrót", "Działanie", "Klawisz", "Zastosuj", "Anuluj", "Usuń skrót", "Skrót już przypisany: ", "Użyj Ctrl, Alt lub Command z klawiszem.", "Najpierw zaznacz tekst w Writerze.", "Skrót zapisany", "Nie udało się zapisać skrótu", "Style"),
    "nl": ("Meer acties", "Tekst", "Alinea", "Links en revisie", "Werkbalk openen / focussen", "Sneltoetsen instellen…", "Automatische werkbalk", "Sneltoets", "Actie", "Toets", "Toepassen", "Annuleren", "Sneltoets verwijderen", "Sneltoets al toegewezen: ", "Gebruik Ctrl, Alt of Command met een toets.", "Selecteer eerst tekst in Writer.", "Sneltoets opgeslagen", "Opslaan mislukt", "Stijlen"),
    "ru": ("Другие действия", "Текст", "Абзац", "Ссылки и рецензирование", "Открыть / выбрать панель", "Настроить сочетания…", "Автоматическая панель", "Сочетание", "Действие", "Клавиша", "Применить", "Отмена", "Удалить сочетание", "Уже назначено: ", "Используйте Ctrl, Alt или Command с клавишей.", "Сначала выделите текст в Writer.", "Сочетание сохранено", "Не удалось сохранить сочетание", "Стили"),
    "ja": ("その他の操作", "テキスト", "段落", "リンクと校閲", "ツールバーを開く / フォーカス", "ショートカット設定…", "自動ツールバー", "ショートカット", "操作", "キー", "適用", "キャンセル", "ショートカットを削除", "割り当て済み: ", "Ctrl、Alt、Command とキーを組み合わせてください。", "先に Writer でテキストを選択してください。", "保存しました", "保存できませんでした", "スタイル"),
}
MESSAGE_KEYS = ("more", "text", "paragraph", "review", "focus", "configure", "automatic", "shortcut", "action", "key", "apply", "cancel", "remove", "conflict", "modifier", "selection", "saved", "failed", "styles")

# Labels and accelerator keys come from LibreOffice, including user overrides.
GROUPS = (
    ("text", ("ChangeCaseToUpper", "ChangeCaseToLower", "ChangeCaseToTitleCase", "ChangeCaseToSentenceCase", "ChangeCaseRotateCase")),
    ("paragraph", ("DefaultBullet", "DefaultNumbering", "RemoveBullets", None, "IncrementIndent", "DecrementIndent", None, "SpacePara1", "SpacePara15", "SpacePara2")),
    ("review", ("HyperlinkDialog", "RemoveHyperlink", None, "InsertAnnotation", "FormatPaintbrush", None, "ThesaurusDialog", "WordCountDialog")),
)
FALLBACK_LABELS = {
    "ChangeCaseToUpper": "UPPERCASE", "ChangeCaseToLower": "lowercase",
    "ChangeCaseToTitleCase": "Capitalize Every Word", "ChangeCaseToSentenceCase": "Sentence case",
    "ChangeCaseRotateCase": "Cycle case", "DefaultBullet": "Bullets", "DefaultNumbering": "Numbering",
    "RemoveBullets": "Remove list", "IncrementIndent": "Increase paragraph indent", "DecrementIndent": "Decrease paragraph indent",
    "SpacePara1": "Single line spacing", "SpacePara15": "1.5 line spacing", "SpacePara2": "Double line spacing",
    "HyperlinkDialog": "Insert / edit hyperlink…", "RemoveHyperlink": "Remove hyperlink",
    "InsertAnnotation": "Insert comment", "FormatPaintbrush": "Clone formatting",
    "ThesaurusDialog": "Thesaurus…", "WordCountDialog": "Word count…",
}
FOCUS_ACTIONS = frozenset(("HyperlinkDialog", "InsertAnnotation", "FormatPaintbrush", "ThesaurusDialog", "WordCountDialog"))


def command_url(command):
    url = uno.createUnoStruct("com.sun.star.util.URL")
    url.Complete = command
    url.Protocol, url.Path = command.split(":", 1)
    url.Protocol += ":"
    return url


def properties(**values):
    result = []
    for name, value in values.items():
        prop = uno.createUnoStruct("com.sun.star.beans.PropertyValue")
        prop.Name, prop.Value = name, value
        result.append(prop)
    return tuple(result)


class CommandState(unohelper.Base, XStatusListener):
    def __init__(self):
        self.enabled, self.state = False, None

    def statusChanged(self, event):
        self.enabled, self.state = event.IsEnabled, event.State

    def disposing(self, event):
        self.enabled = False


class DialogListener(unohelper.Base, XActionListener, XItemListener):
    def __init__(self, callback):
        self.callback = callback

    def actionPerformed(self, event):
        self.callback(event)

    def itemStateChanged(self, event):
        self.callback(event)

    def disposing(self, event):
        pass


class Actions:
    def __init__(self, owner):
        self.owner, self.ctx = owner, owner.ctx
        self.menu = None
        self.labels = {}
        self._shortcut_cache = None

    def tr(self, key):
        messages = MESSAGES.get(self.owner._language(), MESSAGES["en"])
        return messages[MESSAGE_KEYS.index(key)]

    def create(self, name):
        instance = self.ctx.ServiceManager.createInstanceWithContext(name, self.ctx)
        if name == "com.sun.star.awt.PopupMenu":
            instance.hideDisabledEntries(False)
        return instance

    def current_controller(self):
        doc = self.owner._get_desktop().getCurrentComponent()
        if doc and doc.supportsService(WRITER):
            return doc.getCurrentController()
        return None

    def label(self, command):
        if command.startswith(PREFIX):
            return self.tr(dict(zip(CUSTOM_COMMANDS, ("focus", "more", "automatic"))).get(command[len(PREFIX):], "shortcut"))
        if command not in self.labels:
            try:
                descriptions = self.create("com.sun.star.frame.UICommandDescription").getByName(WRITER)
                values = {p.Name: p.Value for p in descriptions.getByName(command)}
                label = values.get("PopupLabel") or values.get("Label")
                self.labels[command] = label.replace("~", "")
            except Exception:
                self.labels[command] = FALLBACK_LABELS.get(command.removeprefix(".uno:"), command)
        return self.labels[command]

    def accelerator_configs(self, ctrl):
        configs = []
        try:
            configs.append(ctrl.getModel().getUIConfigurationManager().getShortCutManager())
        except Exception:
            pass
        module = self.create("com.sun.star.ui.ModuleUIConfigurationManagerSupplier").getUIConfigurationManager(WRITER).getShortCutManager()
        configs.extend((module, self.create("com.sun.star.ui.GlobalAcceleratorConfiguration")))
        return configs, module

    def shortcuts(self, ctrl, commands):
        result = {}
        try:
            configs, _ = self.accelerator_configs(ctrl)
            for config in configs:
                values = config.getPreferredKeyEventsForCommandList(tuple(commands))
                for command, key in zip(commands, values):
                    if command in result or key is None or not key.KeyCode:
                        continue
                    # A higher-precedence configuration may reuse this key.
                    for higher in configs:
                        try:
                            bound = higher.getCommandByKeyEvent(key)
                        except Exception:
                            continue
                        if bound:
                            if bound == command:
                                result[command] = key
                            break
        except Exception:
            pass
        return result

    def state(self, ctrl, command):
        url, listener = command_url(command), CommandState()
        dispatch = ctrl.getFrame().queryDispatch(url, "", 0)
        if dispatch is not None:
            try:
                dispatch.addStatusListener(listener, url)
            finally:
                dispatch.removeStatusListener(listener, url)
        return listener

    @staticmethod
    def key_label(key):
        names = KEYS + tuple('NUM%d' % i for i in range(10))
        name = next((name for name in names if uno.getConstantByName('com.sun.star.awt.Key.' + name) == key.KeyCode), None)
        if not name:
            return ''
        from com.sun.star.awt.KeyModifier import MOD1, MOD2, MOD3, SHIFT
        modifiers = ((MOD1, '⌘' if sys.platform == 'darwin' else 'Ctrl'),
                     (MOD2, 'Option' if sys.platform == 'darwin' else 'Alt'), (SHIFT, 'Shift'),
                     (MOD3, 'Ctrl' if sys.platform == 'darwin' else 'Meta'))
        return '+'.join([label for bit, label in modifiers if key.Modifiers & bit] + [name.removeprefix('NUM')])

    def decorate_tooltips(self, ctrl):
        commands = {name: cmd for name, cmd in self.owner._btn_commands.items() if cmd.startswith('.uno:')}
        cache = self._shortcut_cache
        if not cache or cache[0] != ctrl or time.monotonic() - cache[1] > 5:
            cache = (ctrl, time.monotonic(), self.shortcuts(ctrl, list(commands.values())))
            self._shortcut_cache = cache
        for name, command in commands.items():
            key = cache[2].get(command)
            model = self.owner.dialog.getControl(name).getModel()
            # Refreshes of style state replace HelpText; other buttons keep it.
            label = model.HelpText.split(' (')[0]
            shortcut = self.key_label(key) if key else ''
            self.owner._set_model_values(model, {'HelpText': label + (' (' + shortcut + ')' if shortcut else '')})

    def focus(self):
        ctrl = self.current_controller()
        if ctrl is None or not self.owner._get_text_selection(ctrl)[1]:
            if ctrl:
                self.message(ctrl, self.tr("selection"))
            return False
        self.owner._pending_selection_ctrl = None
        self.owner.mouse_at = 0
        self.owner._a11y_cache = None
        self.owner._register()
        self.owner._show_toolbar(ctrl)
        if self.owner.dialog and self.owner.dialog.isVisible():
            self.owner._manual_visible = not self.owner._cfg.get("enabled", False)
            self.owner.dialog.getControl("FontCombo").setFocus()
            return True
        return False

    def message(self, ctrl, text):
        from com.sun.star.awt.MessageBoxType import INFOBOX
        box = self.create("com.sun.star.awt.Toolkit").createMessageBox(
            ctrl.getFrame().getContainerWindow(), INFOBOX, 1, "Mini ToolBar", text)
        try:
            box.execute()
        finally:
            box.dispose()

    def build_menu(self, ctrl):
        menu = self.create("com.sun.star.awt.PopupMenu")
        actions = {}
        next_id = 0
        all_commands = [".uno:" + name for _, names in GROUPS for name in names if name]
        keys = self.shortcuts(ctrl, all_commands)

        def item(parent, label, action=None, enabled=True, checked=None):
            nonlocal next_id
            next_id += 1
            item_id = next_id
            parent.insertItem(item_id, label, 1 if checked is not None else 0, parent.getItemCount())
            parent.enableItem(item_id, enabled)
            if checked is not None:
                parent.checkItem(item_id, checked)
            if action:
                actions[item_id] = action
            return item_id

        for group, commands in GROUPS:
            submenu = self.create("com.sun.star.awt.PopupMenu")
            menu.setPopupMenu(item(menu, self.tr(group)), submenu)
            for name in commands:
                if name is None:
                    submenu.insertSeparator(submenu.getItemCount())
                    continue
                command = ".uno:" + name
                state = self.state(ctrl, command)
                item_id = item(submenu, self.label(command), (command, ()), state.enabled,
                               state.state if isinstance(state.state, bool) else None)
                if command in keys:
                    submenu.setAcceleratorKeyEvent(item_id, keys[command])

        styles = self.create("com.sun.star.awt.PopupMenu")
        style_state = self.state(ctrl, ".uno:StyleApply")
        menu.setPopupMenu(item(menu, self.tr("styles"), enabled=style_state.enabled), styles)
        family = ctrl.getModel().getStyleFamilies().getByName("ParagraphStyles")
        for name in ("Text body", "Heading 1", "Heading 2", "Heading 3", "Title", "Subtitle"):
            if family.hasByName(name):
                style = family.getByName(name)
                item(styles, style.DisplayName, (".uno:StyleApply", properties(Style=name, FamilyName="ParagraphStyles")),
                     style_state.enabled, style_state.state == name)
        menu.insertSeparator(menu.getItemCount())
        item(menu, self.tr("automatic"), ("automatic", ()), checked=self.owner._cfg.get("enabled", False))
        item(menu, self.tr("configure"), ("configure", ()))
        return menu, actions

    def show(self):
        ctrl = self.current_controller()
        if ctrl is None or not self.owner._get_text_selection(ctrl)[1]:
            return False
        if not self.owner.dialog or not self.owner.dialog.isVisible() or self.owner.last_frame != ctrl.getFrame():
            if not self.focus():
                return False
        owner = self.owner
        selection = ctrl.getSelection()
        owner._hide_color_popup()
        owner._hide_align_popup()
        previous = owner._busy
        owner._busy = True
        owner._pending_selection_ctrl = None
        selected = 0
        try:
            self.menu, actions = self.build_menu(ctrl)
            anchor = owner.dialog.getControl("More").getPosSize()
            selected = self.menu.execute(owner.dialog.getPeer(), anchor, 0)
        finally:
            self.menu = None
            owner._busy = previous
        if selected:
            return self.run(ctrl, selection, *actions[selected])
        if owner.dialog and owner.dialog.isVisible() and self.current_controller() == ctrl:
            owner.dialog.getControl("More").setFocus()
        return False

    def same_selection(self, ctrl, selection):
        if self.current_controller() != ctrl:
            return False
        current, selected = self.owner._get_text_selection(ctrl)
        if not selected or current.getCount() != selection.getCount():
            return False
        try:
            for i in range(current.getCount()):
                a, b = current.getByIndex(i), selection.getByIndex(i)
                text = a.getText()
                if text.compareRegionStarts(a, b) or text.compareRegionEnds(a, b):
                    return False
            return True
        except Exception:
            return False

    def run(self, ctrl, selection, command, args=()):
        if not self.same_selection(ctrl, selection):
            self.owner._hide()
            return False
        if command == "configure":
            self.configure_shortcuts(ctrl)
            return True
        if command == "automatic":
            self.owner.trigger("activate")
            self.owner._update_all_menu_states()
            return True
        if not self.state(ctrl, command).enabled:
            return False
        previous = self.owner._busy
        self.owner._busy = True
        self.owner._pending_selection_ctrl = None
        try:
            self.owner._hide()
            ctrl.getFrame().getComponentWindow().setFocus()
            if command.removeprefix(".uno:") not in FOCUS_ACTIONS:
                args = args + properties(SynchronMode=True)
            if self.owner._dispatch_cmd(command, args, ctrl) is False:
                return False
            # Dialogs, comments and paintbrush own the focus after dispatch.
            if command.removeprefix(".uno:") not in FOCUS_ACTIONS:
                if self.current_controller() == ctrl and self.owner._get_text_selection(ctrl)[1]:
                    self.owner._show_toolbar(ctrl)
                    self.owner._manual_visible = not self.owner._cfg.get("enabled", False)
            return True
        finally:
            self.owner._busy = previous

    def shortcut_conflict(self, ctrl, key, command):
        configs, _ = self.accelerator_configs(ctrl)
        for config in configs:
            try:
                assigned = config.getCommandByKeyEvent(key)
            except Exception:
                continue
            if assigned and assigned != command:
                return assigned
        return None

    def save_shortcut(self, ctrl, key, command):
        if command not in tuple(PREFIX + name for name in CUSTOM_COMMANDS):
            raise ValueError("Unknown toolbar command")
        from com.sun.star.awt.KeyModifier import MOD1, MOD2, MOD3
        if key is not None:
            if not key.Modifiers & (MOD1 | MOD2 | MOD3):
                raise ValueError(self.tr("modifier"))
            conflict = self.shortcut_conflict(ctrl, key, command)
            if conflict:
                raise ValueError(self.tr("conflict") + self.label(conflict))
        _, module = self.accelerator_configs(ctrl)
        # Keep a rollback snapshot; a failed store must not discard old bindings.
        # Some LO builds leave the reverse command index stale after a save.
        # Enumerate the authoritative mapping only when editing shortcuts.
        previous = tuple(old for old in module.getAllKeyEvents()
                         if module.getCommandByKeyEvent(old) == command)
        try:
            for old in previous:
                module.removeKeyEvent(old)
            if key is not None:
                module.setKeyEvent(key, command)
            module.store()
            self._shortcut_cache = None
        except Exception:
            if key is not None:
                try:
                    if module.getCommandByKeyEvent(key) == command:
                        module.removeKeyEvent(key)
                except Exception:
                    pass
            for old in previous:
                module.setKeyEvent(old, command)
            raise

    def configure_shortcuts(self, ctrl=None):
        ctrl = ctrl or self.current_controller()
        if ctrl is None:
            return
        self.owner._pending_selection_ctrl = None
        previous = self.owner._busy
        self.owner._busy = True
        self.owner._hide()
        dialog = self.create("com.sun.star.awt.UnoControlDialog")
        try:
            listeners = self.build_shortcut_dialog(ctrl, dialog)
            dialog.execute()
        finally:
            dialog.dispose()
            self.owner._busy = previous
            if self.current_controller() == ctrl:
                ctrl.getFrame().getComponentWindow().setFocus()

    def build_shortcut_dialog(self, ctrl, dialog):
        from com.sun.star.awt.KeyModifier import MOD1, MOD2, MOD3, SHIFT
        modifiers = (("Ctrl", MOD3 if sys.platform == 'darwin' else MOD1), ("Alt", MOD2), ("Shift", SHIFT))
        if sys.platform == 'darwin':
            modifiers += (("Command", MOD1),)
        model = self.create("com.sun.star.awt.UnoControlDialogModel")
        model.Title, model.Width, model.Height = "Mini ToolBar — " + self.tr("shortcut"), 250, 156
        dialog.setModel(model)

        def control(kind, name, x, y, width, height, **values):
            child = model.createInstance("com.sun.star.awt.UnoControl" + kind + "Model")
            child.Name, child.PositionX, child.PositionY = name, x, y
            child.Width, child.Height = width, height
            for field, value in values.items():
                setattr(child, field, value)
            model.insertByName(name, child)

        control("FixedText", "ActionLabel", 8, 8, 234, 12, Label=self.tr("action"))
        control("ListBox", "Action", 8, 22, 234, 16, Dropdown=True, LineCount=3,
                StringItemList=tuple(self.label(PREFIX + name) for name in CUSTOM_COMMANDS), SelectedItems=(0,), TabIndex=0, HelpText=self.tr("action"))
        control("FixedText", "KeyLabel", 8, 44, 40, 12, Label=self.tr("key"))
        control("ListBox", "Key", 8, 58, 50, 16, Dropdown=True, LineCount=10,
                StringItemList=KEYS, SelectedItems=(12,), TabIndex=1, HelpText=self.tr("key"))
        for i, (name, value) in enumerate(modifiers):
            control("CheckBox", name, 67 + i * 43, 60, 43, 14, Label=name, State=1 if name in ("Ctrl", "Alt", "Shift") else 0, TabIndex=i + 2)
        control("FixedText", "Status", 8, 82, 234, 28, Label="", MultiLine=True)
        control("Button", "Remove", 8, 113, 234, 16, Label=self.tr("remove"), TabIndex=6)
        control("Button", "Apply", 100, 134, 68, 16, Label=self.tr("apply"), TabIndex=7, DefaultButton=True)
        control("Button", "Cancel", 174, 134, 68, 16, Label=self.tr("cancel"), TabIndex=8, PushButtonType=2)
        dialog.createPeer(self.create("com.sun.star.awt.Toolkit"), ctrl.getFrame().getContainerWindow())
        bounds = self.owner._frame_ui_rect(ctrl.getFrame())
        if bounds:
            from com.sun.star.awt import Point, Size
            from com.sun.star.util.MeasureUnit import APPFONT
            size = dialog.getPeer().convertSizeToPixel(Size(model.Width, model.Height), APPFONT)
            point = Point(bounds[0] + max(0, (bounds[2] - size.Width) // 2),
                          bounds[1] + max(0, (bounds[3] - size.Height) // 2))
            self.owner._position_dialog(dialog, point, size.Width, size.Height)

        def chosen():
            command = PREFIX + CUSTOM_COMMANDS[dialog.getControl("Action").getSelectedItemPos()]
            key = uno.createUnoStruct("com.sun.star.awt.KeyEvent")
            key.KeyCode = uno.getConstantByName("com.sun.star.awt.Key." + dialog.getControl("Key").getSelectedItem())
            key.Modifiers = sum(value for name, value in modifiers if dialog.getControl(name).getState())
            return command, key

        def changed(event=None):
            command, key = chosen()
            conflict = self.shortcut_conflict(ctrl, key, command)
            error = self.tr("modifier") if not key.Modifiers & (MOD1 | MOD2 | MOD3) else self.tr("conflict") + self.label(conflict) if conflict else ""
            dialog.getControl("Status").getModel().Label = error
            dialog.getControl("Apply").setEnable(not error)

        def load(event=None):
            command, _ = chosen()
            key = self.shortcuts(ctrl, [command]).get(command)
            if key:
                for index, name in enumerate(KEYS):
                    if uno.getConstantByName("com.sun.star.awt.Key." + name) == key.KeyCode:
                        dialog.getControl("Key").selectItemPos(index, True)
                        break
                for name, value in modifiers:
                    dialog.getControl(name).setState(int(bool(key.Modifiers & value)))
            changed()

        def save(event):
            command, key = chosen()
            try:
                self.save_shortcut(ctrl, None if event.Source.getModel().Name == "Remove" else key, command)
                dialog.endExecute()
            except Exception as error:
                dialog.getControl("Status").getModel().Label = str(error) or self.tr("failed")

        listeners = [DialogListener(changed), DialogListener(load), DialogListener(save)]
        dialog.getControl("Action").addItemListener(listeners[1])
        for name in ("Key", *(name for name, value in modifiers)):
            dialog.getControl(name).addItemListener(listeners[0])
        for name in ("Apply", "Remove"):
            dialog.getControl(name).addActionListener(listeners[2])
        load()
        return listeners
