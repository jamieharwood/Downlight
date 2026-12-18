"""One tab: a document view with its own history, outline, find bar and live reload."""

from __future__ import annotations

import json
import os
import threading
import urllib.parse

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("WebKit", "6.0")
gi.require_version("Soup", "3.0")
from gi.repository import Adw, Gdk, Gio, GLib, GObject, Gtk, Soup, WebKit  # noqa: E402

from . import file_portal, removable, render, sources  # noqa: E402
from .sources import Location, NoReadme, RemovableMediaBlocked, SourceError  # noqa: E402

_scheme_registered = False


def register_asset_scheme() -> None:
    """Serve bundled scripts and fonts (KaTeX, Mermaid) at downlight://vendor/... ."""
    global _scheme_registered
    if _scheme_registered:
        return
    _scheme_registered = True
    ctx = WebKit.WebContext.get_default()
    sec = ctx.get_security_manager()
    sec.register_uri_scheme_as_secure("downlight")
    sec.register_uri_scheme_as_cors_enabled("downlight")
    ctx.register_uri_scheme("downlight", _serve_asset)


_MIME = {".js": "text/javascript", ".css": "text/css", ".woff2": "font/woff2", ".woff": "font/woff",
         ".ttf": "font/ttf", ".svg": "image/svg+xml", ".png": "image/png"}


def _serve_asset(request: WebKit.URISchemeRequest) -> None:
    parsed = urllib.parse.urlparse(request.get_uri())
    rel = os.path.normpath(urllib.parse.unquote(parsed.netloc + parsed.path)).lstrip("/")
    path = os.path.join(render.ASSETS, rel)
    if not os.path.abspath(path).startswith(os.path.abspath(render.VENDOR) + os.sep) or not os.path.isfile(path):
        request.finish_error(GLib.Error.new_literal(Gio.io_error_quark(), "Not found", Gio.IOErrorEnum.NOT_FOUND))
        return
    with open(path, "rb") as fh:
        data = fh.read()
    stream = Gio.MemoryInputStream.new_from_bytes(GLib.Bytes.new(data))
    response = WebKit.URISchemeResponse.new(stream, len(data))
    response.set_content_type(_MIME.get(os.path.splitext(path)[1], "application/octet-stream"))
    headers = Soup.MessageHeaders.new(Soup.MessageHeadersType.RESPONSE)
    headers.append("Access-Control-Allow-Origin", "*")
    response.set_http_headers(headers)
    request.finish_with_response(response)


def tab_title(loc: Location) -> str:
    """The file name, with its folder, repository or site in front when the name alone says little."""
    name = loc.name
    if os.path.splitext(name.lower())[0] not in ("readme", "index", "contributing", "changelog", "license"):
        return name
    if loc.kind == "file":
        parent = os.path.basename(os.path.dirname(loc.path))
    elif loc.kind == "github":
        parent = os.path.basename(os.path.dirname(loc.path)) or loc.repo
    else:
        parts = [p for p in urllib.parse.urlparse(loc.url).path.split("/") if p and p not in ("-", "raw", "blob")]
        parent = parts[-2] if len(parts) >= 2 else urllib.parse.urlparse(loc.url).netloc
    return f"{parent} › {name}" if parent else name


class DocumentTab(Gtk.Box):
    __gtype_name__ = "DownlightDocumentTab"

    __gsignals__ = {
        # location, open in a new tab?
        "open-request": (GObject.SignalFlags.RUN_FIRST, None, (object, bool)),
        "changed": (GObject.SignalFlags.RUN_FIRST, None, ()),           # title, location, history, loading
        "outline-changed": (GObject.SignalFlags.RUN_FIRST, None, ()),
        "workspace-changed": (GObject.SignalFlags.RUN_FIRST, None, ()),
        "active-heading": (GObject.SignalFlags.RUN_FIRST, None, (str,)),
        "toast": (GObject.SignalFlags.RUN_FIRST, None, (str,)),
    }

    def __init__(self, app, welcome_factory):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.app = app
        self.location: Location | None = None       # what the tab was asked to show
        self.document: sources.Document | None = None
        self.rendered: render.Rendered | None = None
        self.workspace: Location | None = None      # folder or repository in the Files sidebar
        self.tree_entries: list[sources.TreeEntry] | None = None
        self.history: list[Location] = []
        self.history_index = -1
        self.loading = False
        self.error: str | None = None
        self.view_source = False
        self._generation = 0
        self._pending_anchor = ""
        self._loading_base = ""
        self._monitor: Gio.FileMonitor | None = None
        self._reload_source = 0
        self._theme = "light"
        self._night_dim = 0.7

        # Find bar
        self.search_entry = Gtk.SearchEntry(placeholder_text="Find in document", hexpand=True)
        self.search_entry.connect("search-changed", lambda e: self.find(e.get_text()))
        self.search_entry.connect("activate", lambda e: self.find_next())
        self.search_entry.connect("next-match", lambda e: self.find_next())
        self.search_entry.connect("previous-match", lambda e: self.find_previous())
        self.search_entry.connect("stop-search", lambda e: self.search_bar.set_search_mode(False))
        self.match_label = Gtk.Label(css_classes=["dim-label", "numeric"])
        prev_btn = Gtk.Button(icon_name="go-up-symbolic", tooltip_text="Previous match (Shift+Enter)")
        prev_btn.connect("clicked", lambda b: self.find_previous())
        next_btn = Gtk.Button(icon_name="go-down-symbolic", tooltip_text="Next match (Enter)")
        next_btn.connect("clicked", lambda b: self.find_next())
        find_box = Gtk.Box(spacing=6)
        find_box.append(self.search_entry)
        find_box.append(self.match_label)
        nav = Gtk.Box(css_classes=["linked"])
        nav.append(prev_btn)
        nav.append(next_btn)
        find_box.append(nav)
        clamp = Adw.Clamp(maximum_size=560, child=find_box)
        self.search_bar = Gtk.SearchBar(child=clamp, show_close_button=True)
        self.search_bar.connect_entry(self.search_entry)
        self.search_bar.connect("notify::search-mode-enabled", self._on_search_mode)
        self.append(self.search_bar)

        # Web view
        ucm = WebKit.UserContentManager()
        ucm.register_script_message_handler("downlight", None)
        ucm.connect("script-message-received::downlight", self._on_script_message)
        self.webview = WebKit.WebView(user_content_manager=ucm, vexpand=True, hexpand=True)
        ws = self.webview.get_settings()
        ws.set_enable_developer_extras(bool(os.environ.get("DOWNLIGHT_DEBUG")))
        ws.set_enable_write_console_messages_to_stdout(bool(os.environ.get("DOWNLIGHT_DEBUG")))
        ws.set_javascript_can_open_windows_automatically(False)
        ws.set_enable_back_forward_navigation_gestures(False)
        ws.set_allow_file_access_from_file_urls(False)
        ws.set_allow_universal_access_from_file_urls(False)
        ws.set_enable_html5_database(False)
        ws.set_enable_html5_local_storage(False)
        self.webview.connect("decide-policy", self._on_decide_policy)
        self.webview.connect("load-changed", self._on_load_changed)
        self.webview.connect("mouse-target-changed", self._on_mouse_target)
        self.webview.connect("web-process-terminated", self._on_web_crash)
        self.webview.connect("context-menu", self._on_context_menu)
        self.webview.set_zoom_level(app.settings.get("zoom"))
        fc = self.webview.get_find_controller()
        fc.connect("counted-matches", lambda c, n: self.match_label.set_text(f"{n} match" + ("" if n == 1 else "es")))
        fc.connect("failed-to-find-text", lambda c: self.match_label.set_text("No matches"))

        # Source view
        self.source_buffer = Gtk.TextBuffer()
        source_view = Gtk.TextView(buffer=self.source_buffer, editable=False, monospace=True,
                                   wrap_mode=Gtk.WrapMode.WORD_CHAR, top_margin=16, bottom_margin=16,
                                   left_margin=16, right_margin=16, cursor_visible=False)
        source_scroll = Gtk.ScrolledWindow(child=source_view, vexpand=True)

        # States
        self.error_page = Adw.StatusPage(icon_name="dialog-warning-symbolic", title="Couldn't Open Document")
        retry = Gtk.Button(label="Try Again", halign=Gtk.Align.CENTER, css_classes=["pill", "suggested-action"])
        retry.connect("clicked", lambda b: self.reload())
        # Shown only when a drive under /media needs the snap's removable-media plug connected.
        self.copy_command = Gtk.Button(label="Copy Command", halign=Gtk.Align.CENTER, visible=False,
                                       css_classes=["pill"],
                                       tooltip_text=removable.COMMAND)
        self.copy_command.connect("clicked", self._copy_connect_command)
        buttons = Gtk.Box(spacing=12, halign=Gtk.Align.CENTER)
        buttons.append(self.copy_command)
        buttons.append(retry)
        self.error_page.set_child(buttons)
        self.empty_page = Adw.StatusPage(icon_name="folder-documents-symbolic", title="No README",
                                         description="Pick a Markdown file from the sidebar.")
        spinner = Gtk.Spinner(spinning=True, width_request=32, height_request=32,
                              halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
        self.spinner = spinner

        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, vexpand=True)
        self.welcome = welcome_factory(self)
        self.stack.add_named(self.welcome, "welcome")
        self.stack.add_named(self.webview, "web")
        self.stack.add_named(source_scroll, "source")
        self.stack.add_named(self.error_page, "error")
        self.stack.add_named(self.empty_page, "empty")
        self.stack.add_named(spinner, "loading")
        self.stack.set_visible_child_name("welcome")

        # Link preview and progress, over the content
        self.link_label = Gtk.Label(css_classes=["osd", "link-preview"], halign=Gtk.Align.START,
                                    valign=Gtk.Align.END, ellipsize=3, max_width_chars=90, visible=False,
                                    margin_start=6, margin_bottom=6, can_target=False)
        self.progress = Gtk.ProgressBar(css_classes=["osd"], valign=Gtk.Align.START, visible=False,
                                        can_target=False)
        overlay = Gtk.Overlay(child=self.stack, vexpand=True)
        overlay.add_overlay(self.link_label)
        overlay.add_overlay(self.progress)
        self.append(overlay)
        self._pulse_source = 0

    # ------------------------------------------------------------------ state

    @property
    def title(self) -> str:
        if self.loading and not self.document:
            return "Loading…"
        loc = self.document.location if self.document else self.location
        return tab_title(loc) if loc else "New Tab"

    @property
    def doc_title(self) -> str:
        if self.rendered and self.rendered.title:
            return self.rendered.title
        return self.title

    @property
    def outline(self) -> list[render.Heading]:
        return self.rendered.outline if self.rendered else []

    def can_go_back(self) -> bool:
        return self.history_index > 0

    def can_go_forward(self) -> bool:
        return self.history_index < len(self.history) - 1

    def is_blank(self) -> bool:
        return self.location is None and not self.loading

    def current_location(self) -> Location | None:
        return self.document.location if self.document else self.location

    # ------------------------------------------------------------------ loading

    def open(self, loc: Location, anchor: str = "", push: bool = True, keep_scroll: bool = False) -> None:
        if push:
            current = self.current_location()
            if current and current.same_document(loc) and not keep_scroll:
                if anchor:
                    self.scroll_to(anchor)
                return
            del self.history[self.history_index + 1:]
            self.history.append(loc)
            self.history_index = len(self.history) - 1
        self.location = loc
        self._pending_anchor = anchor
        self._generation += 1
        gen = self._generation
        self.loading = True
        self.error = None
        self._start_progress()
        if not self.document or not keep_scroll:
            self.stack.set_visible_child_name("loading")
        self.emit("changed")
        github = self.app.github
        theme = self._theme

        def work():
            try:
                doc = sources.load(loc, github)
                rendered = render.render(doc.text, self._link_context(doc.location))
                result = (doc, rendered, None, False)
            except NoReadme as e:
                result = (None, None, str(e), True)
            except RemovableMediaBlocked as e:
                result = (None, None, str(e), "removable")
            except SourceError as e:
                result = (None, None, str(e), False)
            except Exception as e:  # noqa: BLE001 - shown to the reader rather than lost
                result = (None, None, f"{type(e).__name__}: {e}", False)
            GLib.idle_add(self._loaded, gen, loc, theme, *result)

        if keep_scroll and self.document:
            def start_with_scroll(y):
                self._restore_y = y or 0
                threading.Thread(target=work, daemon=True).start()
            self._eval("window.downlight ? window.downlight.scrollY() : 0", start_with_scroll)
        else:
            self._restore_y = 0
            threading.Thread(target=work, daemon=True).start()

    def _copy_connect_command(self, button: Gtk.Button) -> None:
        self.get_clipboard().set(removable.COMMAND)
        button.set_label("Copied")
        GLib.timeout_add_seconds(2, lambda: (button.set_label("Copy Command"), False)[1])

    def _link_context(self, loc: Location) -> render.LinkContext:
        return render.LinkContext(resolve_href=lambda h: sources.absolute_href(loc, h),
                                  resolve_src=lambda s: sources.resolve_resource(loc, s))

    def _loaded(self, gen, requested: Location, theme, doc, rendered, error, no_readme) -> bool:
        if gen != self._generation:
            return False
        self.loading = False
        self._stop_progress()
        if error:
            self.document = None
            self.rendered = None
            self._watch(None)
            self.copy_command.set_visible(no_readme == "removable")
            self.error_page.set_title("Allow Access to Drives" if no_readme == "removable"
                                      else "Couldn't Open Document")
            if no_readme is True:
                self.empty_page.set_description(error)
                self.stack.set_visible_child_name("empty")
                self._set_workspace(requested.workspace_root() if requested.kind == "file"
                                    else self._resolved_github_root(requested))
            else:
                self.error = error
                self.error_page.set_description(GLib.markup_escape_text(error))
                self.stack.set_visible_child_name("error")
            self.emit("changed")
            self.emit("outline-changed")
            return False

        self.document = doc
        self.rendered = rendered
        if self.history and self.history_index >= 0:
            self.history[self.history_index] = doc.location
        self.app.settings.add_recent(doc.location.key(), doc.location.display())
        self._show_rendered(getattr(self, "_restore_y", 0))
        self.source_buffer.set_text(doc.text)
        self.stack.set_visible_child_name("source" if self.view_source else "web")
        self._watch(doc.location if doc.location.kind == "file" else None)
        self._update_workspace(doc.location)
        self.emit("changed")
        self.emit("outline-changed")
        return False

    def _resolved_github_root(self, loc: Location) -> Location | None:
        if loc.kind != "github":
            return None
        try:
            return self.app.github.resolve(Location.github(loc.owner, loc.repo, loc.ref))
        except SourceError:
            return Location.github(loc.owner, loc.repo, loc.ref)

    def _show_rendered(self, restore_y: float = 0) -> None:
        if not self.rendered or not self.document:
            return
        base = sources.base_uri(self.document.location)
        self._loading_base = base
        html = render.page(self.rendered, theme=self._theme, base=base, restore_y=restore_y,
                           title=self.doc_title)
        self.webview.load_html(html, base)

    def reload(self) -> None:
        loc = self.current_location()
        if loc:
            if loc.kind == "github":
                self.app.github.forget(loc)
            self.open(loc, push=False, keep_scroll=True)

    def go_back(self) -> None:
        if self.can_go_back():
            self.history_index -= 1
            self.open(self.history[self.history_index], push=False)

    def go_forward(self) -> None:
        if self.can_go_forward():
            self.history_index += 1
            self.open(self.history[self.history_index], push=False)

    def _start_progress(self) -> None:
        if self._pulse_source:
            return
        self.progress.set_visible(True)
        self._pulse_source = GLib.timeout_add(120, lambda: self.progress.pulse() or True)

    def _stop_progress(self) -> None:
        if self._pulse_source:
            GLib.source_remove(self._pulse_source)
            self._pulse_source = 0
        self.progress.set_visible(False)

    # ------------------------------------------------------------------ workspace

    def _update_workspace(self, loc: Location) -> None:
        if loc.kind == "file":
            ws = self.workspace
            folder = os.path.dirname(loc.path)
            if ws is None or ws.kind != "file" or not (folder + os.sep).startswith(ws.path.rstrip(os.sep) + os.sep):
                self._set_workspace(Location.file(folder))
        elif loc.kind == "github":
            root = Location.github(loc.owner, loc.repo, loc.ref)
            if self.workspace is None or self.workspace.key() != root.key():
                self._set_workspace(root)
        elif self.workspace is not None:
            self._set_workspace(None)

    def _set_workspace(self, ws: Location | None) -> None:
        if ws is not None and self.workspace is not None and ws.key() == self.workspace.key():
            return
        self.workspace = ws
        self.tree_entries = None
        self.emit("workspace-changed")

    def open_folder(self, folder: Location) -> None:
        """Show a folder (or repository) in the sidebar and its README, if any, in the tab."""
        if folder.kind == "file":
            self._set_workspace(folder)
        self.open(folder)

    # ------------------------------------------------------------------ live reload

    def _watch(self, loc: Location | None) -> None:
        if self._monitor:
            self._monitor.cancel()
            self._monitor = None
        if loc is None or not self.app.settings.get("live_reload"):
            return
        try:
            self._monitor = Gio.File.new_for_path(loc.path).monitor_file(Gio.FileMonitorFlags.WATCH_MOVES, None)
            self._monitor.connect("changed", self._on_file_changed)
        except GLib.Error:
            self._monitor = None

    def _on_file_changed(self, _mon, _file, _other, event) -> None:
        if event not in (Gio.FileMonitorEvent.CHANGES_DONE_HINT, Gio.FileMonitorEvent.CREATED,
                         Gio.FileMonitorEvent.RENAMED, Gio.FileMonitorEvent.MOVED_IN,
                         Gio.FileMonitorEvent.CHANGED):
            return
        if self._reload_source:
            GLib.source_remove(self._reload_source)
        self._reload_source = GLib.timeout_add(250, self._reload_after_change)

    def _reload_after_change(self) -> bool:
        self._reload_source = 0
        if self.document and not self.loading:
            self.open(self.document.location, push=False, keep_scroll=True)
        return False

    def set_live_reload(self, enabled: bool) -> None:
        loc = self.current_location()
        self._watch(loc if enabled and loc and loc.kind == "file" else None)

    # ------------------------------------------------------------------ view

    def set_theme(self, theme: str, night_dim: float = 0.7) -> None:
        """``theme`` is "light", "dark" or "night"."""
        if theme == self._theme:
            return
        diagrams_change = (theme == "light") != (self._theme == "light")
        self._theme, self._night_dim = theme, night_dim
        rgba = Gdk.RGBA()
        rgba.parse({"dark": "#1e1e1e", "night": "#000000"}.get(theme, "#ffffff"))
        self.webview.set_background_color(rgba)
        if diagrams_change and self.rendered and self.rendered.has_mermaid:
            self._eval("window.downlight.scrollY()", lambda y: self._show_rendered(y or 0))
        else:
            self._eval(f"window.downlight && window.downlight.setTheme({json.dumps(theme)})")

    def set_view_source(self, enabled: bool) -> None:
        self.view_source = enabled
        if self.document:
            self.stack.set_visible_child_name("source" if enabled else "web")

    def set_zoom(self, level: float) -> None:
        self.webview.set_zoom_level(level)

    def scroll_to(self, anchor: str) -> None:
        if os.environ.get("DOWNLIGHT_DEBUG"):
            print("scroll_to", anchor, flush=True)
        self._eval(f"window.downlight && window.downlight.scrollToAnchor({json.dumps(anchor)})")

    def _eval(self, script: str, callback=None) -> None:
        def done(view, result):
            try:
                value = view.evaluate_javascript_finish(result)
            except GLib.Error:
                value = None
            if callback:
                if value is None or value.is_undefined() or value.is_null():
                    callback(None)
                elif value.is_number():
                    callback(value.to_double())
                else:
                    callback(value.to_string())
        self.webview.evaluate_javascript(script, -1, None, None, None, done if callback else None)

    # ------------------------------------------------------------------ find

    def show_find(self) -> None:
        self.search_bar.set_search_mode(True)
        self.search_entry.grab_focus()
        self.search_entry.select_region(0, -1)

    def find(self, text: str) -> None:
        fc = self.webview.get_find_controller()
        if not text:
            fc.search_finish()
            self.match_label.set_text("")
            return
        opts = WebKit.FindOptions.CASE_INSENSITIVE | WebKit.FindOptions.WRAP_AROUND
        fc.count_matches(text, opts, 10000)
        fc.search(text, opts, 10000)

    def find_next(self) -> None:
        self.webview.get_find_controller().search_next()

    def find_previous(self) -> None:
        self.webview.get_find_controller().search_previous()

    def _on_search_mode(self, bar, _pspec) -> None:
        if not bar.get_search_mode():
            self.webview.get_find_controller().search_finish()
            self.match_label.set_text("")

    # ------------------------------------------------------------------ print / export

    def print_document(self, parent: Gtk.Window) -> None:
        op = WebKit.PrintOperation.new(self.webview)
        op.run_dialog(parent)

    def export_html(self, parent: Gtk.Window) -> None:
        if not self.document:
            return

        def got_article(article):
            if article is None:
                return
            out = render.export_page(article, theme=self._theme, title=self.doc_title)
            name = os.path.splitext(self.document.location.name)[0] + ".html"

            def write(f: Gio.File) -> None:
                try:
                    f.replace_contents(out.encode("utf-8"), None, False, Gio.FileCreateFlags.REPLACE_DESTINATION, None)
                    self.emit("toast", f"Exported {f.get_basename()}")
                except GLib.Error as e:
                    self.emit("toast", f"Could not save: {e.message}")

            if self.app.use_file_portal:
                file_portal.save_file(parent, "Export as HTML", name,
                                      lambda path: path and write(Gio.File.new_for_path(path)))
                return

            def saved(d, res):
                try:
                    write(d.save_finish(res))
                except GLib.Error:
                    return
            Gtk.FileDialog(title="Export as HTML", initial_name=name).save(parent, None, saved)

        self._eval("window.downlight.article()", got_article)

    # ------------------------------------------------------------------ web view signals

    def _on_script_message(self, _ucm, value) -> None:
        if os.environ.get("DOWNLIGHT_DEBUG"):
            print("script message:", value.to_string(), flush=True)
        try:
            msg = json.loads(value.to_string())
        except (ValueError, AttributeError):
            return
        if msg.get("type") == "copy":
            Gdk.Display.get_default().get_clipboard().set(msg.get("text", ""))
        elif msg.get("type") == "active" and msg.get("id"):
            self.emit("active-heading", msg["id"])

    def _on_load_changed(self, _view, event) -> None:
        if event == WebKit.LoadEvent.FINISHED and self._pending_anchor:
            anchor, self._pending_anchor = self._pending_anchor, ""
            GLib.timeout_add(80, lambda: self.scroll_to(anchor) or False)

    def _on_mouse_target(self, _view, hit, _mods) -> None:
        if hit.context_is_link():
            uri = hit.get_link_uri() or ""
            if uri.startswith("file://"):
                uri = urllib.parse.unquote(uri[7:])
            self.link_label.set_text(uri)
            self.link_label.set_visible(True)
        else:
            self.link_label.set_visible(False)

    def _on_web_crash(self, _view, _reason) -> None:
        self.error_page.set_description("The page renderer stopped unexpectedly.")
        self.stack.set_visible_child_name("error")

    def _on_context_menu(self, _view, menu, _hit) -> bool:
        # Remove entries that make no sense for a rendered document (reload, back/forward, ...).
        drop = {WebKit.ContextMenuAction.GO_BACK, WebKit.ContextMenuAction.GO_FORWARD,
                WebKit.ContextMenuAction.STOP, WebKit.ContextMenuAction.RELOAD,
                WebKit.ContextMenuAction.OPEN_LINK, WebKit.ContextMenuAction.OPEN_LINK_IN_NEW_WINDOW,
                WebKit.ContextMenuAction.OPEN_IMAGE_IN_NEW_WINDOW, WebKit.ContextMenuAction.OPEN_FRAME_IN_NEW_WINDOW,
                WebKit.ContextMenuAction.DOWNLOAD_LINK_TO_DISK, WebKit.ContextMenuAction.DOWNLOAD_IMAGE_TO_DISK,
                WebKit.ContextMenuAction.INSPECT_ELEMENT if not os.environ.get("DOWNLIGHT_DEBUG") else -1}
        for item in list(menu.get_items()):
            if item.get_stock_action() in drop:
                menu.remove(item)
        return False

    def _on_decide_policy(self, _view, decision, decision_type) -> bool:
        if decision_type == WebKit.PolicyDecisionType.RESPONSE:
            decision.use()
            return True
        action = decision.get_navigation_action()
        uri = action.get_request().get_uri() or ""
        nav = action.get_navigation_type()
        new_window = decision_type == WebKit.PolicyDecisionType.NEW_WINDOW_ACTION
        base = self._loading_base
        without_fragment = uri.split("#", 1)[0]

        if not new_window and nav != WebKit.NavigationType.LINK_CLICKED:
            # Our own load_html (or a same-page jump). Anything else, such as a dropped file, opens as a document.
            if not base or without_fragment == base or uri.startswith("about:"):
                decision.use()
                return True
            decision.ignore()
            self._route(uri, new_tab=False)
            return True

        new_tab = new_window or action.get_mouse_button() == 2 or bool(
            action.get_modifiers() & Gdk.ModifierType.CONTROL_MASK)
        if not new_tab and without_fragment == base:
            decision.use()  # an anchor on this page
            return True
        decision.ignore()
        self._route(uri, new_tab)
        return True

    def _route(self, uri: str, new_tab: bool) -> None:
        scheme = urllib.parse.urlparse(uri).scheme.lower()
        if scheme in ("http", "https", "file"):
            try:
                loc = Location.parse(uri, check_local=False)
            except SourceError:
                loc = None
            if loc and sources.is_viewable(loc):
                anchor = urllib.parse.unquote(uri.split("#", 1)[1]) if "#" in uri else ""
                if new_tab:
                    self.emit("open-request", (loc, anchor), True)
                else:
                    self.open(loc, anchor)
                return
            if scheme == "file":
                launcher = Gtk.FileLauncher.new(Gio.File.new_for_uri(uri))
                launcher.launch(self.get_root(), None, None)
                return
        if scheme in ("http", "https", "mailto", "file", "ftp", "tel", "irc", "ircs", "xmpp", "matrix"):
            Gtk.UriLauncher.new(uri).launch(self.get_root(), None, None)
