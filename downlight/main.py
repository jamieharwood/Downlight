"""The application: command line, preferences, about, colour scheme."""

from __future__ import annotations

import os
import sys

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

from . import APP_ID, APP_NAME, __version__  # noqa: E402
from .render import ASSETS  # noqa: E402
from . import file_portal, night, single_instance  # noqa: E402
from .settings import Settings  # noqa: E402
from .sources import GitHub, Location, SourceError  # noqa: E402
from .tab import register_asset_scheme  # noqa: E402
from .window import DownlightWindow  # noqa: E402

SCHEMES = {"system": Adw.ColorScheme.DEFAULT, "light": Adw.ColorScheme.FORCE_LIGHT, "dark": Adw.ColorScheme.FORCE_DARK}


class DownlightApp(Adw.Application):
    def __init__(self):
        flags = Gio.ApplicationFlags.HANDLES_COMMAND_LINE
        if single_instance.in_snap():
            # See single_instance.py: the snap may not own its D-Bus name.
            flags |= Gio.ApplicationFlags.NON_UNIQUE
        super().__init__(application_id=APP_ID, flags=flags)
        self.listener = None
        self._use_file_portal: bool | None = None
        self.add_main_option("new-window", ord("n"), GLib.OptionFlags.NONE, GLib.OptionArg.NONE,
                             "Open a new window", None)
        self.add_main_option("version", ord("v"), GLib.OptionFlags.NONE, GLib.OptionArg.NONE,
                             "Show the version", None)
        self.settings: Settings | None = None
        self.github: GitHub | None = None

    # ---- life cycle

    def do_handle_local_options(self, options):
        if options.contains("version"):
            print(f"{APP_NAME} {__version__}")
            return 0
        return -1

    def do_startup(self):
        Adw.Application.do_startup(self)
        GLib.set_application_name(APP_NAME)
        self.settings = Settings()
        self.github = GitHub(self.settings.get("github_token"))
        Gtk.IconTheme.get_for_display(Gdk.Display.get_default()).add_search_path(os.path.join(ASSETS, "icons"))
        Gtk.Window.set_default_icon_name(APP_ID)
        register_asset_scheme()
        if single_instance.in_snap():
            try:
                self.listener = single_instance.Listener(self._on_forwarded)
            except GLib.Error as e:
                print(f"downlight: other launches will open their own window ({e.message})", file=sys.stderr)

        css = Gtk.CssProvider()
        css.load_from_string(".link-preview { padding: 4px 10px; border-radius: 6px; font-size: smaller; }")
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css,
                                                  Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

        self._night_provider: Gtk.CssProvider | None = None
        scheme = self.settings.get("color_scheme")
        style = Gio.SimpleAction.new_stateful("style", GLib.VariantType.new("s"),
                                              GLib.Variant("s", scheme if scheme in SCHEMES else "system"))
        style.connect("change-state", lambda a, v: self.set_style(v.get_string()))
        self.add_action(style)
        night_action = Gio.SimpleAction.new_stateful("night-mode", None,
                                                     GLib.Variant("b", bool(self.settings.get("night_mode"))))
        night_action.connect("change-state", lambda a, v: self.set_night(v.get_boolean()))
        self.add_action(night_action)
        self.set_accels_for_action("app.night-mode", ["<Ctrl><Shift>n"])
        Adw.StyleManager.get_default().connect("notify::dark", lambda *_: self._apply_theme())
        self._apply_style()

        for name, cb, accels in (("new-window", lambda: self.new_window(), ["<Ctrl>n"]),
                                 ("preferences", self.show_preferences, ["<Ctrl>comma"]),
                                 ("about", self.show_about, []),
                                 ("clear-recent", lambda: self.settings.clear_recent(), []),
                                 ("quit", self.quit_all, ["<Ctrl>q"])):
            action = Gio.SimpleAction.new(name, None)
            action.connect("activate", lambda a, p, f=cb: f())
            self.add_action(action)
            if accels:
                self.set_accels_for_action(f"app.{name}", accels)

    @property
    def theme(self) -> str:
        """The document theme: "light", "dark" or "night" (Night Reading)."""
        if self.settings.get("night_mode"):
            return "night"
        return "dark" if Adw.StyleManager.get_default().get_dark() else "light"

    @property
    def use_file_portal(self) -> bool:
        """Inside the snap, open and save through the portal directly (see file_portal)."""
        if self._use_file_portal is None:
            self._use_file_portal = single_instance.in_snap() and file_portal.available()
        return self._use_file_portal

    @property
    def night_dim(self) -> float:
        return night.clamp_dim(self.settings.get("night_brightness"))

    def set_style(self, key: str) -> None:
        """Follow System, Light or Dark. Picking one also leaves Night Reading."""
        if key not in SCHEMES:
            return
        self.settings.set("color_scheme", key)
        self.lookup_action("style").set_state(GLib.Variant("s", key))
        if self.settings.get("night_mode"):
            self.set_night(False)
        else:
            self._apply_style()

    def set_night(self, on: bool) -> None:
        self.settings.set("night_mode", bool(on))
        self.lookup_action("night-mode").set_state(GLib.Variant("b", bool(on)))
        self._apply_style()

    def set_night_brightness(self, value: float) -> None:
        self.settings.set("night_brightness", night.clamp_dim(value))
        if self.settings.get("night_mode"):
            self._apply_style()

    def _apply_style(self) -> None:
        sm = Adw.StyleManager.get_default()
        display = Gdk.Display.get_default()
        if self._night_provider is not None:
            Gtk.StyleContext.remove_provider_for_display(display, self._night_provider)
            self._night_provider = None
        if self.settings.get("night_mode"):
            sm.set_color_scheme(Adw.ColorScheme.FORCE_DARK)
            # libadwaita 1.6 moved its colours to CSS variables; 1.5 uses @define-color.
            modern = (Adw.get_major_version(), Adw.get_minor_version()) >= (1, 6)
            self._night_provider = Gtk.CssProvider()
            # Full-strength red here: the window's night filter applies the brightness to everything.
            self._night_provider.load_from_string(night.chrome_css(1.0, modern))
            Gtk.StyleContext.add_provider_for_display(display, self._night_provider,
                                                      Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 1)
        else:
            sm.set_color_scheme(SCHEMES.get(self.settings.get("color_scheme"), Adw.ColorScheme.DEFAULT))
        self._apply_theme()

    def _apply_theme(self) -> None:
        for w in self.get_windows():
            if isinstance(w, DownlightWindow):
                w.apply_theme(self.theme, self.night_dim)

    def windows(self) -> list[DownlightWindow]:
        return [w for w in self.get_windows() if isinstance(w, DownlightWindow)]

    def new_window(self, restore: bool = False) -> DownlightWindow:
        win = DownlightWindow(self, restore=restore)
        win.present()
        return win

    def do_activate(self):
        wins = self.windows()
        if wins:
            wins[0].present()
        else:
            self.new_window(restore=True)

    def do_open(self, files, _n, _hint):
        self._open_args([f.get_uri() for f in files], os.getcwd(), new_window=False)

    def do_command_line(self, cmdline):
        options = cmdline.get_options_dict().end().unpack()
        args = cmdline.get_arguments()[1:]
        self._open_args(args, cmdline.get_cwd() or os.getcwd(), new_window=bool(options.get("new-window")))
        return 0

    def _on_forwarded(self, args: list[str], cwd: str) -> None:
        new_window = any(a in ("--new-window", "-n") for a in args)
        self._open_args([a for a in args if not a.startswith("-")], cwd, new_window)

    def do_shutdown(self):
        if self.listener:
            self.listener.close()
        Adw.Application.do_shutdown(self)

    def _open_args(self, args: list[str], cwd: str, new_window: bool) -> None:
        locs: list[Location] = []
        for arg in args:
            try:
                candidate = arg if os.path.isabs(os.path.expanduser(arg)) else os.path.join(cwd, arg)
                locs.append(Location.file(candidate) if os.path.exists(candidate) and "://" not in arg
                            else Location.parse(arg))
            except SourceError as e:
                print(f"downlight: {e}", file=sys.stderr)
        wins = self.windows()
        if new_window or not wins:
            # The first window brings back last session's tabs (if Restore Tabs is on), even when
            # Downlight was started to open a file; the file then opens alongside them.
            win = self.new_window(restore=not new_window)
        else:
            win = self.get_active_window() if isinstance(self.get_active_window(), DownlightWindow) else wins[0]
            win.present()
        for loc in locs:
            folder = (loc.kind == "file" and os.path.isdir(loc.path)) or (loc.kind == "github" and not loc.is_markdown())
            page = win.page_showing_folder(loc) if folder else win.page_showing(loc)
            if page is not None:  # already open (restored, or opened before): show that tab
                win.tab_view.set_selected_page(page)
            else:
                win.open_location(loc, new_tab=True, folder=folder)

    def _restore_tabs_changed(self, on: bool) -> None:
        if on:  # start remembering straight away
            win = self.get_active_window()
            if isinstance(win, DownlightWindow):
                win._schedule_remember_tabs()
        else:  # forget the saved list, so nothing of it stays on disk
            self.settings.data.update(open_tabs=[], open_tab_selected=0)
            self.settings.save()

    def quit_all(self) -> None:
        for w in self.windows():
            w.close()
        self.quit()

    # ---- dialogs

    def show_about(self) -> None:
        about = Adw.AboutDialog(
            application_name=APP_NAME, application_icon=APP_ID, version=__version__,
            developer_name="Jamie Harwood", license_type=Gtk.License.MIT_X11,
            website="https://snapcraft.io/downlight",
            issue_url="https://github.com/jamieharwood/Downlight/issues",
            comments="A Markdown viewer for local files, web pages and GitHub repositories.",
            copyright="© 2026 Jamie Harwood")
        about.add_credit_section("Built with", ["GTK https://gtk.org", "libadwaita https://gnome.pages.gitlab.gnome.org/libadwaita/",
                                                "WebKitGTK https://webkitgtk.org", "markdown-it-py https://github.com/executablebooks/markdown-it-py",
                                                "Pygments https://pygments.org", "KaTeX https://katex.org",
                                                "Mermaid https://mermaid.js.org"])
        about.present(self.get_active_window())

    def show_preferences(self) -> None:
        s = self.settings
        dialog = Adw.PreferencesDialog(title="Preferences")
        page = Adw.PreferencesPage(title="General", icon_name="preferences-system-symbolic")
        dialog.add(page)

        look = Adw.PreferencesGroup(title="Appearance")
        scheme = Adw.ComboRow(title="Style", model=Gtk.StringList.new(["Follow System", "Light", "Dark"]))
        keys = ["system", "light", "dark"]
        scheme.set_selected(keys.index(s.get("color_scheme")) if s.get("color_scheme") in keys else 0)

        night_row = Adw.SwitchRow(title="Night Reading", active=bool(s.get("night_mode")),
                                  subtitle="Red on black, to keep your night vision (Ctrl+Shift+N)")
        dim_row = Adw.SpinRow.new_with_range(night.MIN_DIM * 100, night.MAX_DIM * 100, 5)
        dim_row.set_title("Night Brightness")
        dim_row.set_subtitle("Percent. Lower is kinder to dark-adapted eyes")
        dim_row.set_value(round(self.night_dim * 100))

        def scheme_changed(row, _p):
            self.set_style(keys[row.get_selected()])
            night_row.set_active(False)
        scheme.connect("notify::selected", scheme_changed)
        night_row.connect("notify::active", lambda r, _p: r.get_active() != bool(s.get("night_mode"))
                          and self.set_night(r.get_active()))
        dim_row.connect("notify::value", lambda r, _p: self.set_night_brightness(r.get_value() / 100))
        look.add(scheme)
        look.add(night_row)
        look.add(dim_row)
        zoom = Adw.SpinRow.new_with_range(30, 300, 10)
        zoom.set_title("Text Size")
        zoom.set_subtitle("Percent")
        zoom.set_value(round(s.get("zoom") * 100))
        zoom.connect("notify::value", lambda r, _p: s.set("zoom", r.get_value() / 100))
        look.add(zoom)
        page.add(look)

        behaviour = Adw.PreferencesGroup(title="Behaviour")
        for key, title, subtitle in (
                ("live_reload", "Reload on Change", "Refresh local documents when they are saved"),
                ("show_all_files", "Show All Files", "List every file in the sidebar, not just Markdown"),
                ("restore_tabs", "Restore Tabs", "Reopen your tabs, and the one you were reading, next time Downlight starts")):
            row = Adw.SwitchRow(title=title, subtitle=subtitle, active=bool(s.get(key)))
            row.connect("notify::active", lambda r, _p, k=key: s.set(k, r.get_active()))
            if key == "restore_tabs":
                row.connect("notify::active", lambda r, _p: self._restore_tabs_changed(r.get_active()))
            behaviour.add(row)
        page.add(behaviour)

        gh = Adw.PreferencesGroup(
            title="GitHub",
            description="A personal access token lets Downlight read private repositories and raises GitHub's "
                        "rate limit from 60 to 5,000 requests an hour. A fine-grained token with read-only "
                        "“Contents” access is enough. It is stored only on this computer.")
        token = Adw.PasswordEntryRow(title="Personal Access Token", text=s.get("github_token") or "")
        token.set_show_apply_button(True)

        def apply_token(row):
            s.set("github_token", row.get_text().strip())
            self.github = GitHub(s.get("github_token"))
            dialog.add_toast(Adw.Toast(title="Token saved"))
        token.connect("apply", apply_token)
        gh.add(token)
        link = Adw.ActionRow(title="Create a Token", activatable=True, subtitle="github.com/settings/tokens")
        link.add_suffix(Gtk.Image(icon_name="adw-external-link-symbolic"))
        link.connect("activated", lambda r: Gtk.UriLauncher.new(
            "https://github.com/settings/personal-access-tokens/new").launch(self.get_active_window(), None, None))
        gh.add(link)
        page.add(gh)
        dialog.present(self.get_active_window())


# Messages a strict snap prints that are about the sandbox, not about Downlight. Each is matched
# exactly, so anything else, including other warnings from the same libraries, is still shown.
#  * GTK's accessibility code asks org.freedesktop.portal.Flatpak for its version whenever it
#    runs sandboxed; that portal only exists under Flatpak.
SANDBOX_NOISE = (
    "Unable to retrieve the Flatpak portal version: GDBus.Error:org.freedesktop.DBus.Error.ServiceUnknown",
)


def _quiet_sandbox_noise() -> None:
    def writer(level, fields, _n_fields, _user_data):
        try:
            text = GLib.log_writer_format_fields(level, fields, False)
        except (TypeError, ValueError):
            text = ""
        if any(noise in text for noise in SANDBOX_NOISE):
            return GLib.LogWriterOutput.HANDLED
        return GLib.log_writer_default(level, fields, None)
    try:
        GLib.log_set_writer_func(writer, None)
    except (AttributeError, TypeError, GLib.Error):
        pass


def main() -> int:
    local_only = {"--version", "-v", "--help", "-h", "--help-all", "--help-gapplication"}
    if single_instance.in_snap() and not local_only & set(sys.argv[1:]):
        if single_instance.forward(sys.argv[1:], os.getcwd()):
            return 0
    if single_instance.in_snap():
        _quiet_sandbox_noise()
    app = DownlightApp()
    return app.run(sys.argv)
