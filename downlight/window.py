"""The main window: tabs, the Outline / Files sidebar, header bar and actions."""

from __future__ import annotations

import os
import threading

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, GObject, Gtk  # noqa: E402

from . import APP_ID, sources  # noqa: E402
from . import file_portal  # noqa: E402
from .night_filter import NightFilter  # noqa: E402
from .sources import Location, SourceError  # noqa: E402
from .tab import DocumentTab  # noqa: E402

MARKDOWN_PATTERNS = ["*.md", "*.markdown", "*.mdown", "*.mkd", "*.mkdn", "*.mdwn", "*.mdtxt", "*.mdtext",
                     "*.mdx", "*.rmd", "*.MD", "*.Md", "README*", "*.txt"]


class FileItem(GObject.Object):
    def __init__(self, entry: sources.TreeEntry):
        super().__init__()
        self.entry = entry


class DownlightWindow(Adw.ApplicationWindow):
    def __init__(self, app, restore: bool = False):
        super().__init__(application=app, title="Downlight", width_request=360, height_request=300)
        self.app = app
        s = app.settings
        self.set_default_size(s.get("window_width"), s.get("window_height"))
        self._closing = False
        self._outline_rows: dict[str, Gtk.ListBoxRow] = {}
        self._handlers: dict[DocumentTab, list[tuple[GObject.Object, int]]] = {}

        # ---- tabs
        self.tab_view = Adw.TabView(vexpand=True)
        self.tab_view.connect("notify::selected-page", self._on_selected_page)
        self.tab_view.connect("notify::selected-page", lambda *_: self._schedule_remember_tabs())
        self.tab_view.connect("notify::n-pages", lambda *_: self._schedule_remember_tabs())
        self._remember_id = 0
        self._restoring = False
        self.tab_view.connect("page-attached", self._on_page_attached)
        self.tab_view.connect("page-detached", self._on_page_detached)
        self.tab_view.connect("create-window", self._on_create_window)
        self.tab_view.connect("setup-menu", self._on_setup_tab_menu)
        tab_menu = Gio.Menu()
        tab_menu.append("Duplicate Tab", "win.duplicate-tab")
        tab_menu.append("Move to New Window", "win.tab-new-window")
        tab_menu.append("Close Other Tabs", "win.close-other-tabs")
        tab_menu.append("Close Tab", "win.close-tab")
        self.tab_view.set_menu_model(tab_menu)
        self._menu_page: Adw.TabPage | None = None
        self._file_menu_entry: sources.TreeEntry | None = None
        self.tab_bar = Adw.TabBar(view=self.tab_view, autohide=False, expand_tabs=False)

        # ---- header bar
        header = Adw.HeaderBar()
        self.sidebar_button = Gtk.ToggleButton(icon_name="sidebar-show-symbolic", tooltip_text="Sidebar (F9)")
        header.pack_start(self.sidebar_button)
        nav = Gtk.Box(css_classes=["linked"])
        nav.append(Gtk.Button(icon_name="go-previous-symbolic", action_name="win.back", tooltip_text="Back (Alt+←)"))
        nav.append(Gtk.Button(icon_name="go-next-symbolic", action_name="win.forward", tooltip_text="Forward (Alt+→)"))
        header.pack_start(nav)
        header.pack_start(Gtk.Button(icon_name="view-refresh-symbolic", action_name="win.reload",
                                     tooltip_text="Reload (Ctrl+R)"))
        self.window_title = Adw.WindowTitle(title="Downlight")
        header.set_title_widget(self.window_title)

        main_menu = Gio.Menu()
        sec = Gio.Menu()
        sec.append("New Window", "app.new-window")
        sec.append("New Tab", "win.new-tab")
        main_menu.append_section(None, sec)
        sec = Gio.Menu()
        sec.append("Open File…", "win.open-file")
        sec.append("Open Folder…", "win.open-folder")
        sec.append("Open URL…", "win.open-url")
        sec.append("Open GitHub Repository…", "win.open-github")
        main_menu.append_section(None, sec)
        sec = Gio.Menu()
        sec.append("Follow System Style", "app.style::system")
        sec.append("Light", "app.style::light")
        sec.append("Dark", "app.style::dark")
        sec.append("Night Reading", "app.night-mode")
        main_menu.append_section(None, sec)
        sec = Gio.Menu()
        sec.append("Find…", "win.find")
        sec.append("Show Source", "win.view-source")
        zoom = Gio.Menu()
        zoom.append("Zoom In", "win.zoom-in")
        zoom.append("Zoom Out", "win.zoom-out")
        zoom.append("Reset Zoom", "win.zoom-reset")
        sec.append_submenu("Zoom", zoom)
        main_menu.append_section(None, sec)
        sec = Gio.Menu()
        sec.append("Copy Location", "win.copy-location")
        sec.append("Open in Browser", "win.open-in-browser")
        sec.append("Export as HTML…", "win.export-html")
        sec.append("Print / Save as PDF…", "win.print")
        main_menu.append_section(None, sec)
        sec = Gio.Menu()
        sec.append("Clear Recent Documents", "app.clear-recent")
        sec.append("Preferences", "app.preferences")
        sec.append("Keyboard Shortcuts", "win.show-help-overlay")
        sec.append("About Downlight", "app.about")
        main_menu.append_section(None, sec)
        header.pack_end(Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=main_menu,
                                       primary=True, tooltip_text="Main Menu"))
        open_menu = Gio.Menu()
        open_menu.append("Open File…", "win.open-file")
        open_menu.append("Open Folder…", "win.open-folder")
        open_menu.append("Open URL…", "win.open-url")
        open_menu.append("Open GitHub Repository…", "win.open-github")
        open_btn = Adw.SplitButton(label="Open", menu_model=open_menu, action_name="win.open-file",
                                   tooltip_text="Open a Markdown file (Ctrl+O)")
        header.pack_end(Gtk.ToggleButton(icon_name="weather-clear-night-symbolic", action_name="app.night-mode",
                                         tooltip_text="Night Reading (Ctrl+Shift+N)"))
        header.pack_end(open_btn)
        header.pack_end(Gtk.Button(icon_name="tab-new-symbolic", action_name="win.new-tab",
                                   tooltip_text="New Tab (Ctrl+T)"))
        header.pack_end(Gtk.Button(icon_name="edit-find-symbolic", action_name="win.find",
                                   tooltip_text="Find (Ctrl+F)"))

        self.toasts = Adw.ToastOverlay(child=self.tab_view)
        content = Adw.ToolbarView(content=self.toasts)
        content.add_top_bar(header)
        content.add_top_bar(self.tab_bar)

        # ---- sidebar
        self.outline_list = Gtk.ListBox(css_classes=["navigation-sidebar"])
        self.outline_list.connect("row-activated", self._on_outline_activated)
        self.outline_empty = Adw.StatusPage(icon_name="view-list-symbolic", title="No Headings",
                                            css_classes=["compact"])
        self.outline_stack = Gtk.Stack(vexpand=True)
        self.outline_stack.add_named(Gtk.ScrolledWindow(child=self.outline_list, vexpand=True), "list")
        self.outline_stack.add_named(self.outline_empty, "empty")
        outline_head = Gtk.Box(margin_top=8, margin_bottom=8, margin_end=6)
        outline_head.append(Gtk.Image(icon_name="view-list-symbolic", margin_start=12))
        outline_head.append(Gtk.Label(label="Outline", xalign=0, css_classes=["heading"], margin_start=8,
                                      hexpand=True))
        outline_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        outline_box.append(outline_head)
        outline_box.append(Gtk.Separator())
        outline_box.append(self.outline_stack)

        self.files_title = Gtk.Label(xalign=0, ellipsize=3, css_classes=["heading"], margin_start=8,
                                     margin_end=6, hexpand=True)
        files_head = Gtk.Box(margin_top=2, margin_bottom=2, margin_end=6)
        files_head.append(Gtk.Image(icon_name="folder-symbolic", margin_start=12))
        files_head.append(self.files_title)
        files_head.append(Gtk.Button(icon_name="folder-open-symbolic", action_name="win.open-folder",
                                     css_classes=["flat"], tooltip_text="Open Folder…"))
        # One click selects, a double click (or Enter) opens in a new tab, right-click offers a menu.
        self.files_view = Gtk.ListView(css_classes=["navigation-sidebar"], single_click_activate=False)
        factory = Gtk.SignalListItemFactory()
        factory.connect("setup", self._file_row_setup)
        factory.connect("bind", self._file_row_bind)
        self.files_view.set_factory(factory)
        self.files_view.connect("activate", self._on_file_activated)
        self.files_stack = Gtk.Stack(vexpand=True)
        self.files_stack.add_named(Gtk.ScrolledWindow(child=self.files_view, vexpand=True), "list")
        self.files_stack.add_named(Gtk.Spinner(spinning=True, halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER,
                                               width_request=24, height_request=24), "loading")
        files_none = Adw.StatusPage(icon_name="folder-symbolic", title="No Folder", css_classes=["compact"],
                                    description="Open a folder or a GitHub repository to browse its documents.")
        self.files_status = files_none
        self.files_stack.add_named(files_none, "empty")
        files_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        files_box.append(files_head)
        files_box.append(Gtk.Separator())
        files_box.append(self.files_stack)

        # Files on top, the outline underneath; the divider between them can be dragged.
        self.side_paned = Gtk.Paned(orientation=Gtk.Orientation.VERTICAL, start_child=files_box,
                                    end_child=outline_box, resize_start_child=True, resize_end_child=True,
                                    shrink_start_child=False, shrink_end_child=False, wide_handle=True)
        self.side_paned.set_position(s.get("sidebar_split"))
        side_header = Adw.HeaderBar(show_end_title_buttons=False, show_start_title_buttons=False)
        side_header.set_title_widget(Gtk.Label(label="Downlight", css_classes=["heading"]))
        sidebar = Adw.ToolbarView(content=self.side_paned)
        sidebar.add_top_bar(side_header)

        self.split = Adw.OverlaySplitView(sidebar=sidebar, content=content, min_sidebar_width=220,
                                          max_sidebar_width=340, sidebar_width_fraction=0.24)
        self.split.set_show_sidebar(s.get("sidebar_visible"))
        self.split.bind_property("show-sidebar", self.sidebar_button, "active",
                                 GObject.BindingFlags.SYNC_CREATE | GObject.BindingFlags.BIDIRECTIONAL)
        self.night_filter = NightFilter(self.split)
        self.set_content(self.night_filter)
        self.night_filter.active = app.theme == "night"
        self.night_filter.set_brightness(app.night_dim)

        bp = Adw.Breakpoint.new(Adw.BreakpointCondition.parse("max-width: 720sp"))
        bp.add_setter(self.split, "collapsed", True)
        self.add_breakpoint(bp)

        # ---- drag and drop files, folders and links onto the window
        drop = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY)
        drop.set_gtypes([Gdk.FileList, GObject.TYPE_STRING])
        drop.connect("drop", self._on_drop)
        self.add_controller(drop)

        self._install_actions()
        self.connect("close-request", self._on_close_request)
        app.settings.connect(self._on_setting)

        if restore and s.get("restore_tabs") and s.get("open_tabs"):
            self._restoring = True
            saved = [k for k in s.get("open_tabs") if isinstance(k, str)]
            index = s.get("open_tab_selected")
            front = saved[index] if isinstance(index, int) and 0 <= index < len(saved) else None
            for key in dict.fromkeys(saved):  # each document once, in order
                try:
                    self.open_location(Location.parse(key), new_tab=True)
                except SourceError:
                    pass
            if self.tab_view.get_n_pages():
                page = None
                if front:
                    try:
                        page = self.page_showing(Location.parse(front))
                    except SourceError:
                        page = None
                self.tab_view.set_selected_page(page or self.tab_view.get_nth_page(0))
            self._restoring = False
        if self.tab_view.get_n_pages() == 0:
            self.new_tab()

    # ================================================================== tabs

    @property
    def tab(self) -> DocumentTab | None:
        page = self.tab_view.get_selected_page()
        return page.get_child() if page else None

    def new_tab(self, select: bool = True) -> DocumentTab:
        tab = DocumentTab(self.app, self._make_welcome)
        tab.set_theme(self.app.theme)
        tab.set_view_source(False)
        page = self.tab_view.append(tab)
        page.set_title(tab.title)
        if select:
            self.tab_view.set_selected_page(page)
        return tab

    def open_location(self, loc: Location, new_tab: bool = False, anchor: str = "", folder: bool = False) -> None:
        tab = self.tab
        if new_tab and not (tab and tab.is_blank()):
            tab = self.new_tab()
        elif tab is None:
            tab = self.new_tab()
        if folder:
            tab.open_folder(loc)
        else:
            tab.open(loc, anchor)

    def _on_page_attached(self, _view, page, _pos) -> None:
        tab: DocumentTab = page.get_child()
        tab.set_theme(self.app.theme, self.app.night_dim)
        ids = [
            (tab, tab.connect("changed", self._on_tab_changed)),
            (tab, tab.connect("outline-changed", self._on_tab_outline)),
            (tab, tab.connect("workspace-changed", self._on_tab_workspace)),
            (tab, tab.connect("active-heading", self._on_active_heading)),
            (tab, tab.connect("open-request", self._on_open_request)),
            (tab, tab.connect("toast", lambda t, msg: self.toast(msg))),
        ]
        self._handlers[tab] = ids
        self._sync_page(tab)

    def _on_page_detached(self, _view, page, _pos) -> None:
        tab = page.get_child()
        for obj, hid in self._handlers.pop(tab, []):
            obj.disconnect(hid)
        if self.tab_view.get_n_pages() == 0 and not self._closing:
            GLib.idle_add(lambda: (self.tab_view.get_n_pages() == 0 and not self._closing and self.new_tab()) and False)

    def _on_create_window(self, _view):
        """A tab dragged out of the window gets a new window of its own."""
        win = DownlightWindow(self.app, restore=False)
        blank = win.tab_view.get_selected_page()

        def arrived(view, page, _pos):
            view.disconnect(hid)
            if page is not blank:
                view.close_page(blank)
        hid = win.tab_view.connect("page-attached", arrived)
        win.present()
        return win.tab_view

    def _on_setup_tab_menu(self, _view, page) -> None:
        self._menu_page = page

    def _page_for_action(self) -> Adw.TabPage | None:
        return self._menu_page or self.tab_view.get_selected_page()

    def _sync_page(self, tab: DocumentTab) -> None:
        page = self.tab_view.get_page(tab)
        if not page:
            return
        page.set_title(tab.title)
        loc = tab.current_location()
        page.set_tooltip(GLib.markup_escape_text(loc.display()) if loc else "")
        page.set_loading(tab.loading)
        icon = None
        if loc:
            icon = {"file": "text-x-generic-symbolic", "url": "web-browser-symbolic",
                    "github": "folder-remote-symbolic"}[loc.kind]
        page.set_icon(Gio.ThemedIcon.new(icon) if icon else None)
        if tab is self.tab:
            self._sync_header()

    # Restore Tabs: the open tabs are saved as they change (not only at close), so they survive
    # logging out or shutting down with Downlight still open.
    def _schedule_remember_tabs(self) -> None:
        if self._restoring or self._closing_all() or self._remember_id:
            return
        self._remember_id = GLib.timeout_add(1000, self._remember_tabs)

    def _closing_all(self) -> bool:
        return getattr(self, "_closing", False)

    def _remember_tabs(self) -> bool:
        self._remember_id = 0
        s = self.app.settings
        if not s.get("restore_tabs") or self._closing_all():
            return False
        wins = self.app.windows()
        # With several windows, the one in front is the one that comes back.
        if len(wins) > 1 and self.app.get_active_window() is not self:
            return False
        selected = self.tab_view.get_selected_page()
        s.data["open_tabs"] = self.open_tab_keys()
        s.data["open_tab_selected"] = self.tab_view.get_page_position(selected) if selected else 0
        s.save()
        return False

    def _on_tab_changed(self, tab) -> None:
        self._schedule_remember_tabs()
        self._sync_page(tab)

    def _on_selected_page(self, *_args) -> None:
        self._sync_header()
        self._rebuild_outline()
        self._rebuild_files()
        tab = self.tab
        if tab:
            self.lookup_action("view-source").set_state(GLib.Variant.new_boolean(tab.view_source))

    def _sync_header(self) -> None:
        tab = self.tab
        if not tab:
            return
        loc = tab.current_location()
        self.window_title.set_title(tab.doc_title if loc else "Downlight")
        self.window_title.set_subtitle(loc.display() if loc else "")
        self.set_title(f"{tab.doc_title} — Downlight" if loc else "Downlight")
        has_doc = tab.document is not None
        for name, enabled in (("back", tab.can_go_back()), ("forward", tab.can_go_forward()),
                              ("reload", loc is not None), ("find", has_doc), ("print", has_doc),
                              ("export-html", has_doc), ("copy-location", loc is not None),
                              ("open-in-browser", loc is not None), ("view-source", has_doc)):
            self.lookup_action(name).set_enabled(enabled)

    def _on_open_request(self, _tab, target, new_tab: bool) -> None:
        loc, anchor = target
        if new_tab:
            current = self.tab_view.get_selected_page()
            tab = DocumentTab(self.app, self._make_welcome)
            page = self.tab_view.add_page(tab, current)  # opens next to its parent, in the background
            page.set_title(loc.name)
            tab.open(loc, anchor)
        else:
            self.open_location(loc, anchor=anchor)

    # ================================================================== outline

    def _on_tab_outline(self, tab) -> None:
        if tab is self.tab:
            self._rebuild_outline()

    def _rebuild_outline(self) -> None:
        self.outline_list.remove_all()
        self._outline_rows = {}
        tab = self.tab
        outline = tab.outline if tab else []
        if not outline:
            self.outline_empty.set_description(
                "This document has no headings." if tab and tab.document else "Open a document to see its outline.")
            self.outline_stack.set_visible_child_name("empty")
            return
        top = min(h.level for h in outline)
        for h in outline:
            label = Gtk.Label(label=h.title or "(untitled)", xalign=0, ellipsize=3,
                              margin_start=8 + 14 * (h.level - top), tooltip_text=h.title)
            if h.level == top:
                label.add_css_class("heading")
            row = Gtk.ListBoxRow(child=label)
            row.anchor = h.anchor
            self.outline_list.append(row)
            if h.anchor and h.anchor not in self._outline_rows:
                self._outline_rows[h.anchor] = row
        self.outline_stack.set_visible_child_name("list")

    def _on_outline_activated(self, _list, row) -> None:
        if self.tab and row.anchor:
            self.tab.scroll_to(row.anchor)
            if self.split.get_collapsed():
                self.split.set_show_sidebar(False)

    def _on_active_heading(self, tab, anchor: str) -> None:
        if tab is self.tab and anchor in self._outline_rows:
            self.outline_list.select_row(self._outline_rows[anchor])

    # ================================================================== files

    def _on_tab_workspace(self, tab) -> None:
        if tab is self.tab:
            self._rebuild_files()

    def _rebuild_files(self) -> None:
        tab = self.tab
        ws = tab.workspace if tab else None
        if ws is None:
            self.files_title.set_text("Files")
            self.files_view.set_model(None)
            self.files_stack.set_visible_child_name("empty")
            return
        self.files_title.set_text(ws.display() if ws.kind == "github" else (ws.name or ws.path))
        self.files_title.set_tooltip_text(ws.display())
        show_all = self.app.settings.get("show_all_files")
        if ws.kind == "file":
            self._set_tree(sources.list_local_dir(ws.path, show_all), local=True)
            return
        if tab.tree_entries is not None:
            self._set_tree(tab.tree_entries, local=False)
            return
        self.files_stack.set_visible_child_name("loading")
        github = self.app.github

        def work():
            try:
                entries, err = github.build_tree(ws, show_all), None
            except SourceError as e:
                entries, err = None, str(e)
            GLib.idle_add(done, entries, err)

        def done(entries, err):
            if tab.workspace is not ws:
                return False
            if err:
                self.files_status.set_title("Couldn't List Files")
                self.files_status.set_description(err)
                self.files_stack.set_visible_child_name("empty")
                return False
            tab.tree_entries = entries
            if tab is self.tab:
                self._set_tree(entries, local=False)
            return False

        threading.Thread(target=work, daemon=True).start()

    def _set_tree(self, entries: list[sources.TreeEntry], local: bool) -> None:
        self.files_status.set_title("No Folder")
        self.files_status.set_description("Open a folder or a GitHub repository to browse its documents.")
        root = Gio.ListStore(item_type=FileItem)
        for e in entries:
            root.append(FileItem(e))
        show_all = self.app.settings.get("show_all_files")

        def children(item: FileItem):
            if not item.entry.is_dir:
                return None
            store = Gio.ListStore(item_type=FileItem)
            kids = sources.list_local_dir(item.entry.location.path, show_all) if local else item.entry.children
            for e in kids:
                store.append(FileItem(e))
            return store

        tree = Gtk.TreeListModel.new(root, False, False, children)
        selection = Gtk.SingleSelection(autoselect=False, can_unselect=True)
        selection.set_model(tree)  # after autoselect is off, or the first row starts selected
        selection.set_selected(Gtk.INVALID_LIST_POSITION)
        self.files_view.set_model(selection)
        if not entries:
            self.files_status.set_title("No Markdown Files")
            self.files_status.set_description("There are no Markdown files here.")
            self.files_stack.set_visible_child_name("empty")
        else:
            self.files_stack.set_visible_child_name("list")

    def _file_row_setup(self, _factory, item) -> None:
        box = Gtk.Box(spacing=6)
        box.append(Gtk.Image())
        box.append(Gtk.Label(xalign=0, ellipsize=3))
        expander = Gtk.TreeExpander(child=box)
        click = Gtk.GestureClick(button=2)
        click.connect("released", self._on_file_middle_click, item)
        expander.add_controller(click)
        select_click = Gtk.GestureClick(button=1)
        select_click.connect("released", self._on_file_single_click, item)
        expander.add_controller(select_click)
        menu_click = Gtk.GestureClick(button=3)
        menu_click.connect("pressed", self._on_file_right_click, item, expander)
        expander.add_controller(menu_click)
        long_press = Gtk.GestureLongPress(touch_only=True)
        long_press.connect("pressed", lambda g, x, y: self._on_file_right_click(g, 1, x, y, item, expander))
        expander.add_controller(long_press)
        item.set_child(expander)

    def _file_row_bind(self, _factory, item) -> None:
        row: Gtk.TreeListRow = item.get_item()
        expander: Gtk.TreeExpander = item.get_child()
        expander.set_list_row(row)
        entry = row.get_item().entry
        box = expander.get_child()
        icon, label = box.get_first_child(), box.get_last_child()
        icon.set_from_icon_name("folder-symbolic" if entry.is_dir else
                                "text-x-generic-symbolic" if sources.is_markdown_name(entry.name)
                                else "text-x-preview-symbolic")
        label.set_text(entry.name)
        expander.set_tooltip_text(entry.location.display())

    def _on_file_activated(self, view, position) -> None:
        """A double click or Enter: folders open and close, documents open in a new tab."""
        row = view.get_model().get_item(position)
        entry = row.get_item().entry
        if entry.is_dir:
            row.set_expanded(not row.get_expanded())
            return
        self._open_entry(entry, new_tab=True)

    def _on_file_single_click(self, _gesture, n_press, _x, _y, list_item) -> None:
        """One click on a document that already has a tab brings that tab to the front."""
        row = list_item.get_item()
        if n_press != 1 or row is None or row.get_item().entry.is_dir:
            return
        page = self.page_showing(row.get_item().entry.location)
        if page is not None and page is not self.tab_view.get_selected_page():
            self.tab_view.set_selected_page(page)

    def page_showing(self, loc: Location) -> Adw.TabPage | None:
        key = loc.key()
        for i in range(self.tab_view.get_n_pages()):
            page = self.tab_view.get_nth_page(i)
            shown = page.get_child().current_location()
            if shown is not None and shown.key() == key:
                return page
        return None

    def page_showing_folder(self, folder: Location) -> Adw.TabPage | None:
        """A tab already browsing ``folder``: showing it, or with it as its file tree's root."""
        page = self.page_showing(folder)
        if page is not None:
            return page
        key = folder.key()
        for i in range(self.tab_view.get_n_pages()):
            page = self.tab_view.get_nth_page(i)
            ws = page.get_child().workspace
            if ws is not None and ws.key() == key:
                return page
        return None

    def _on_file_right_click(self, gesture, _n, x, y, list_item, widget) -> None:
        row = list_item.get_item()
        if row is None:
            return
        entry = row.get_item().entry
        gesture.set_state(Gtk.EventSequenceState.CLAIMED)
        self.files_view.get_model().select_item(list_item.get_position(), True)
        self._file_menu_entry = entry
        menu = Gio.Menu()
        if entry.is_dir:
            menu.append("Collapse" if row.get_expanded() else "Expand", "win.file-toggle")
            if entry.location.kind == "file":
                menu.append("Open README in New Tab", "win.file-open-new-tab")
        else:
            menu.append("Open in New Tab", "win.file-open-new-tab")
            menu.append("Open in This Tab", "win.file-open-here")
        section = Gio.Menu()
        section.append("Copy Location", "win.file-copy-location")
        menu.append_section(None, section)
        self._file_menu_row = row
        popover = Gtk.PopoverMenu.new_from_model(menu)
        popover.set_has_arrow(False)
        popover.set_halign(Gtk.Align.START)
        popover.set_parent(widget)
        rect = Gdk.Rectangle()
        rect.x, rect.y, rect.width, rect.height = int(x), int(y), 1, 1
        popover.set_pointing_to(rect)
        popover.connect("closed", lambda p: GLib.idle_add(p.unparent))
        popover.popup()

    def _file_menu_open(self, new_tab: bool) -> None:
        entry = self._file_menu_entry
        if entry is None:
            return
        if entry.is_dir:
            self.open_location(entry.location, new_tab=True, folder=True)
        else:
            self._open_entry(entry, new_tab=new_tab)

    def _file_menu_toggle(self) -> None:
        row = getattr(self, "_file_menu_row", None)
        if row is not None:
            row.set_expanded(not row.get_expanded())

    def _file_menu_copy(self) -> None:
        entry = self._file_menu_entry
        if entry:
            loc = entry.location
            self.get_clipboard().set(loc.path if loc.kind == "file" else loc.web_url())
            self.toast("Location copied")

    def _on_file_middle_click(self, _gesture, _n, _x, _y, list_item) -> None:
        row = list_item.get_item()
        if row and not row.get_item().entry.is_dir:
            self._open_entry(row.get_item().entry, new_tab=True)

    def _open_entry(self, entry: sources.TreeEntry, new_tab: bool) -> None:
        if not sources.is_markdown_name(entry.name) and entry.location.kind == "file":
            Gtk.FileLauncher.new(Gio.File.new_for_path(entry.location.path)).launch(self, None, None)
            return
        if new_tab:
            self.open_location(entry.location, new_tab=True)  # selected, so you see it straight away
        else:
            self.tab.open(entry.location)
            if self.split.get_collapsed():
                self.split.set_show_sidebar(False)

    # ================================================================== welcome

    def _make_welcome(self, tab: DocumentTab) -> Gtk.Widget:
        page = Adw.StatusPage(icon_name=APP_ID, title="Downlight",
                              description="Read Markdown from your files, the web and GitHub.")
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=24)
        buttons = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, halign=Gtk.Align.CENTER,
                              column_spacing=12, row_spacing=12, max_children_per_line=4, homogeneous=True)
        for label, icon, action in (("Open File", "document-open-symbolic", "win.open-file"),
                                    ("Open Folder", "folder-open-symbolic", "win.open-folder"),
                                    ("Open URL", "web-browser-symbolic", "win.open-url"),
                                    ("GitHub Repository", "folder-remote-symbolic", "win.open-github")):
            content = Adw.ButtonContent(label=label, icon_name=icon)
            buttons.append(Gtk.Button(child=content, action_name=action, css_classes=["pill"]))
        box.append(buttons)

        recent_title = Gtk.Label(label="Recent", xalign=0, css_classes=["heading"])
        recent = Gtk.ListBox(css_classes=["boxed-list"], selection_mode=Gtk.SelectionMode.NONE)
        recent_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        recent_box.append(recent_title)
        recent_box.append(recent)
        box.append(recent_box)
        hint = Gtk.Label(label="Drop files, folders or links here", css_classes=["dim-label", "caption"])
        box.append(hint)

        def fill(*_a):
            recent.remove_all()
            items = self.app.settings.get("recent")
            recent_box.set_visible(bool(items))
            for r in items[:8]:
                try:
                    loc = Location.parse(r["key"], check_local=False)
                except (SourceError, KeyError):
                    continue
                row = Adw.ActionRow(title=GLib.markup_escape_text(loc.name or r["key"]),
                                    subtitle=GLib.markup_escape_text(r.get("label", r["key"])),
                                    activatable=True, subtitle_lines=1)
                row.add_prefix(Gtk.Image(icon_name={"file": "text-x-generic-symbolic", "url": "web-browser-symbolic",
                                                    "github": "folder-remote-symbolic"}[loc.kind]))
                row.add_suffix(Gtk.Image(icon_name="go-next-symbolic"))
                row.connect("activated", lambda _r, l=loc: tab.open(l))
                recent.append(row)

        page.connect("map", fill)
        page.set_child(Adw.Clamp(maximum_size=560, child=box))
        return page

    # ================================================================== actions

    def _install_actions(self) -> None:
        def add(name, cb, accels=(), param=None):
            action = Gio.SimpleAction.new(name, param)
            action.connect("activate", lambda a, p: cb())
            self.add_action(action)
            if accels:
                self.app.set_accels_for_action(f"win.{name}", list(accels))
            return action

        add("new-tab", self.new_tab, ["<Ctrl>t"])
        add("close-tab", self._close_tab, ["<Ctrl>w"])
        add("close-other-tabs", self._close_other_tabs)
        add("duplicate-tab", self._duplicate_tab)
        add("tab-new-window", self._tab_to_new_window)
        add("open-file", self._open_file_dialog, ["<Ctrl>o"])
        add("open-folder", self._open_folder_dialog, ["<Ctrl><Shift>o"])
        add("open-url", lambda: self._open_location_dialog("url"), ["<Ctrl>l"])
        add("open-github", lambda: self._open_location_dialog("github"), ["<Ctrl><Shift>g"])
        add("reload", lambda: self.tab and self.tab.reload(), ["<Ctrl>r", "F5"])
        add("back", lambda: self.tab and self.tab.go_back(), ["<Alt>Left", "BackSpace"])
        add("forward", lambda: self.tab and self.tab.go_forward(), ["<Alt>Right"])
        add("find", lambda: self.tab and self.tab.show_find(), ["<Ctrl>f"])
        add("zoom-in", lambda: self._zoom(+0.1), ["<Ctrl>plus", "<Ctrl>equal", "<Ctrl>KP_Add"])
        add("zoom-out", lambda: self._zoom(-0.1), ["<Ctrl>minus", "<Ctrl>KP_Subtract"])
        add("zoom-reset", lambda: self._zoom(0), ["<Ctrl>0"])
        add("print", lambda: self.tab and self.tab.print_document(self), ["<Ctrl>p"])
        add("export-html", lambda: self.tab and self.tab.export_html(self), ["<Ctrl><Shift>s"])
        add("copy-location", self._copy_location, ["<Ctrl><Shift>c"])
        add("open-in-browser", self._open_in_browser)
        add("toggle-sidebar", lambda: self.split.set_show_sidebar(not self.split.get_show_sidebar()), ["F9"])
        add("show-outline", lambda: (self.split.set_show_sidebar(True), self.outline_list.grab_focus()),
            ["<Ctrl><Shift>l"])
        add("show-files", lambda: (self.split.set_show_sidebar(True), self.files_view.grab_focus()),
            ["<Ctrl><Shift>e"])
        add("file-open-new-tab", lambda: self._file_menu_open(True))
        add("file-open-here", lambda: self._file_menu_open(False))
        add("file-toggle", self._file_menu_toggle)
        add("file-copy-location", self._file_menu_copy)
        add("show-help-overlay", self._show_shortcuts, ["<Ctrl>question"])

        vs = Gio.SimpleAction.new_stateful("view-source", None, GLib.Variant.new_boolean(False))
        vs.connect("activate", self._toggle_source)
        self.add_action(vs)
        self.app.set_accels_for_action("win.view-source", ["<Ctrl>u"])

        for i in range(1, 10):
            act = Gio.SimpleAction.new(f"tab-{i}", None)
            act.connect("activate", lambda a, p, n=i: self._select_tab(n))
            self.add_action(act)
            self.app.set_accels_for_action(f"win.tab-{i}", [f"<Alt>{i}"])

    def _select_tab(self, n: int) -> None:
        count = self.tab_view.get_n_pages()
        if count:
            self.tab_view.set_selected_page(self.tab_view.get_nth_page(count - 1 if n == 9 else min(n, count) - 1))

    def _close_tab(self) -> None:
        page = self._page_for_action()
        self._menu_page = None
        if page:
            if self.tab_view.get_n_pages() == 1 and page.get_child().is_blank():
                self.close()
                return
            self.tab_view.close_page(page)

    def _close_other_tabs(self) -> None:
        page = self._page_for_action()
        self._menu_page = None
        if page:
            self.tab_view.close_other_pages(page)

    def _duplicate_tab(self) -> None:
        page = self._page_for_action()
        self._menu_page = None
        if page and page.get_child().current_location():
            self._on_open_request(page.get_child(), (page.get_child().current_location(), ""), True)

    def _tab_to_new_window(self) -> None:
        page = self._page_for_action()
        self._menu_page = None
        if not page or self.tab_view.get_n_pages() < 2:
            return
        win = DownlightWindow(self.app, restore=False)
        blank = win.tab_view.get_selected_page()
        self.tab_view.transfer_page(page, win.tab_view, 0)
        win.tab_view.close_page(blank)
        win.present()

    def _toggle_source(self, action, _param) -> None:
        state = not action.get_state().get_boolean()
        action.set_state(GLib.Variant.new_boolean(state))
        if self.tab:
            self.tab.set_view_source(state)

    def _zoom(self, delta: float) -> None:
        level = 1.0 if delta == 0 else max(0.3, min(3.0, round(self.app.settings.get("zoom") + delta, 2)))
        self.app.settings.set("zoom", level)
        self.toast(f"Zoom {round(level * 100)}%")

    def _copy_location(self) -> None:
        loc = self.tab.current_location() if self.tab else None
        if loc:
            text = loc.path if loc.kind == "file" else loc.web_url()
            self.get_clipboard().set(text)
            self.toast("Location copied")

    def _open_in_browser(self) -> None:
        loc = self.tab.current_location() if self.tab else None
        if loc:
            Gtk.UriLauncher.new(loc.web_url()).launch(self, None, None)

    def toast(self, message: str) -> None:
        self.toasts.add_toast(Adw.Toast(title=GLib.markup_escape_text(message), timeout=2))

    # ---- dialogs

    def _open_file_dialog(self) -> None:
        current = self.tab.current_location() if self.tab else None
        start = os.path.dirname(current.path) if current and current.kind == "file" else None
        if self.app.use_file_portal:
            def chosen(paths: list[str]) -> None:
                for path in paths:
                    self.open_location(Location.file(path), new_tab=True)
            file_portal.open_files(self, "Open Markdown Files",
                                   [("Markdown", MARKDOWN_PATTERNS), ("All Files", ["*"])], start, chosen)
            return
        dialog = Gtk.FileDialog(title="Open Markdown Files")
        filters = Gio.ListStore(item_type=Gtk.FileFilter)
        md = Gtk.FileFilter(name="Markdown")
        md.add_mime_type("text/markdown")
        md.add_mime_type("text/x-markdown")
        for p in MARKDOWN_PATTERNS:
            md.add_pattern(p)
        everything = Gtk.FileFilter(name="All Files")
        everything.add_pattern("*")
        filters.append(md)
        filters.append(everything)
        dialog.set_filters(filters)
        dialog.set_default_filter(md)
        if start:
            dialog.set_initial_folder(Gio.File.new_for_path(start))

        def done(d, res):
            try:
                files = d.open_multiple_finish(res)
            except GLib.Error:
                return
            for i in range(files.get_n_items()):
                path = files.get_item(i).get_path()
                if path:
                    self.open_location(Location.file(path), new_tab=True)
        dialog.open_multiple(self, None, done)

    def _open_folder_dialog(self) -> None:
        def open_folder(path: str | None) -> None:
            if path:
                self.open_location(Location.file(path), new_tab=True, folder=True)
                self.split.set_show_sidebar(True)
        if self.app.use_file_portal:
            file_portal.open_folder(self, "Open Folder", open_folder)
            return
        dialog = Gtk.FileDialog(title="Open Folder")

        def done(d, res):
            try:
                folder = d.select_folder_finish(res)
            except GLib.Error:
                return
            if folder:
                open_folder(folder.get_path())
        dialog.select_folder(self, None, done)

    def _open_location_dialog(self, kind: str) -> None:
        if kind == "github":
            heading, body = "Open GitHub Repository", (
                "Type <b>owner/repo</b>, optionally with <b>@branch</b> and a path, or paste a github.com link.")
            placeholder = "e.g. torvalds/linux or owner/repo@main/docs"
        else:
            heading, body = "Open URL", "A link to a Markdown file, a GitHub page, or a local path."
            placeholder = "https://…"
        dialog = Adw.AlertDialog(heading=heading, body=body, body_use_markup=True)
        entry = Adw.EntryRow(title=placeholder, activates_default=True)
        box = Gtk.ListBox(css_classes=["boxed-list"], selection_mode=Gtk.SelectionMode.NONE)
        box.append(entry)
        dialog.set_extra_child(box)
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("open", "Open")
        dialog.add_response("open-tab", "Open in New Tab")
        dialog.set_response_appearance("open-tab", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response("open-tab")
        dialog.set_close_response("cancel")

        def on_response(_d, response):
            if response not in ("open", "open-tab"):
                return
            text = entry.get_text().strip()
            if kind == "github" and text and not text.startswith(("http", "gh:", "github:", "/", "~")):
                text = "gh:" + text
            try:
                loc = Location.parse(text)
            except SourceError as e:
                self.toast(str(e))
                return
            folder = loc.kind == "github" and not loc.is_markdown()
            self.open_location(loc, new_tab=response == "open-tab", folder=folder)
            if folder:
                self.split.set_show_sidebar(True)

        dialog.connect("response", on_response)

        # Prefill from the clipboard when it holds something that looks right.
        def got_clip(clip, res):
            try:
                text = (clip.read_text_finish(res) or "").strip()
            except GLib.Error:
                return
            if text and "\n" not in text and len(text) < 500 and (
                    text.startswith(("http://", "https://")) if kind == "url" else "github.com/" in text):
                entry.set_text(text)
        self.get_clipboard().read_text_async(None, got_clip)
        dialog.present(self)
        GLib.idle_add(lambda: entry.grab_focus() and False)

    def _show_shortcuts(self) -> None:
        from .shortcuts import show_shortcuts
        show_shortcuts(self)

    # ================================================================== misc

    def _on_drop(self, _target, value, _x, _y) -> bool:
        locs = []
        if isinstance(value, str):
            for line in value.splitlines():
                line = line.strip()
                if line and not line.startswith("#"):
                    try:
                        locs.append(Location.parse(line))
                    except SourceError:
                        pass
        else:
            for f in value.get_files():
                if f.get_path():
                    locs.append(Location.file(f.get_path()))
                elif f.get_uri():
                    locs.append(Location.parse(f.get_uri()))
        for loc in locs:
            folder = loc.kind == "file" and os.path.isdir(loc.path)
            self.open_location(loc, new_tab=True, folder=folder)
        return bool(locs)

    def _on_setting(self, key, value) -> None:
        if key == "zoom":
            for i in range(self.tab_view.get_n_pages()):
                self.tab_view.get_nth_page(i).get_child().set_zoom(value)
        elif key == "live_reload":
            for i in range(self.tab_view.get_n_pages()):
                self.tab_view.get_nth_page(i).get_child().set_live_reload(value)
        elif key == "show_all_files":
            for i in range(self.tab_view.get_n_pages()):
                self.tab_view.get_nth_page(i).get_child().tree_entries = None
            self._rebuild_files()

    def apply_theme(self, theme: str, night_dim: float = 0.7) -> None:
        self.night_filter.active = theme == "night"
        self.night_filter.set_brightness(night_dim)
        for i in range(self.tab_view.get_n_pages()):
            self.tab_view.get_nth_page(i).get_child().set_theme(theme, night_dim)


    def open_tab_keys(self) -> list[str]:
        keys = []
        for i in range(self.tab_view.get_n_pages()):
            loc = self.tab_view.get_nth_page(i).get_child().current_location()
            if loc:
                keys.append(loc.key())
        return keys

    def _on_close_request(self, _win) -> bool:
        self._closing = True
        s = self.app.settings
        width, height = self.get_default_size()
        s.data.update(window_width=width, window_height=height, sidebar_visible=self.split.get_show_sidebar(),
                      sidebar_split=self.side_paned.get_position())
        if self._remember_id:
            GLib.source_remove(self._remember_id)
            self._remember_id = 0
        others = [w for w in self.app.get_windows() if isinstance(w, DownlightWindow) and w is not self]
        if not others and s.get("restore_tabs"):  # the last window's tabs come back next time
            selected = self.tab_view.get_selected_page()
            s.data["open_tabs"] = self.open_tab_keys()
            s.data["open_tab_selected"] = self.tab_view.get_page_position(selected) if selected else 0
        s.save()
        return False

