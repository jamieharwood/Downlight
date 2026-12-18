"""Open and save dialogs through the desktop's file chooser portal.

Inside the snap, Gtk.FileDialog still builds GTK's own file chooser behind the portal, and that
widget's list of drives reads /proc/self/mountinfo, which strict confinement refuses. Calling
org.freedesktop.portal.FileChooser ourselves shows the same desktop dialog without that.

The portal may hand back a document-portal copy (/run/user/<uid>/doc/<id>/name). Relative links
and the file tree need the real place, so such paths are mapped back with the Documents portal's
GetHostPaths when Downlight can read the original (its ``home`` and ``removable-media`` plugs).
"""
from __future__ import annotations

import os
import secrets
from typing import Callable

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gio, GLib, Gtk  # noqa: E402

PORTAL = "org.freedesktop.portal.Desktop"
PORTAL_PATH = "/org/freedesktop/portal/desktop"
CHOOSER = "org.freedesktop.portal.FileChooser"
REQUEST = "org.freedesktop.portal.Request"
DOCUMENTS = "org.freedesktop.portal.Documents"  # bus name and interface
DOCUMENTS_PATH = "/org/freedesktop/portal/documents"

Filter = tuple[str, list[str]]  # (name, glob patterns)


def available() -> bool:
    """True when the session bus offers the FileChooser portal."""
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        bus.call_sync(PORTAL, PORTAL_PATH, "org.freedesktop.DBus.Properties", "Get",
                      GLib.Variant("(ss)", (CHOOSER, "version")), None, Gio.DBusCallFlags.NONE, 2000, None)
        return True
    except GLib.Error:
        return False


def _with_parent_handle(window: Gtk.Window | None, then: Callable[[str], None]) -> None:
    """Calls ``then`` with the portal's parent-window string ("" when it can't be had)."""
    surface = window.get_surface() if window is not None else None
    if surface is None:
        then("")
        return
    try:
        gi.require_version("GdkWayland", "4.0")
        from gi.repository import GdkWayland
        if isinstance(surface, GdkWayland.WaylandToplevel):
            def exported(_toplevel, handle, *_):
                then(f"wayland:{handle}" if handle else "")
            if surface.export_handle(exported):
                return
    except (ImportError, ValueError, TypeError, AttributeError):
        pass
    try:
        gi.require_version("GdkX11", "4.0")
        from gi.repository import GdkX11
        if isinstance(surface, GdkX11.X11Surface):
            then(f"x11:{surface.get_xid():x}")
            return
    except (ImportError, ValueError, AttributeError):
        pass
    then("")


def _host_paths(paths: list[str]) -> list[str]:
    """Maps document-portal paths back to the original files when Downlight can read them."""
    doc_root = f"/run/user/{os.getuid()}/doc/"
    ids = {p: p[len(doc_root):].split("/", 1)[0] for p in paths if p.startswith(doc_root)}
    if not ids:
        return paths
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        reply = bus.call_sync(DOCUMENTS, DOCUMENTS_PATH, DOCUMENTS, "GetHostPaths",
                              GLib.Variant("(as)", (sorted(set(ids.values())),)), GLib.VariantType("(a{say})"),
                              Gio.DBusCallFlags.NONE, 3000, None)
        host = {k: bytes(v).rstrip(b"\0").decode("utf-8", "surrogateescape") for k, v in reply.unpack()[0].items()}
    except GLib.Error:
        return paths
    out = []
    for p in paths:
        doc_id = ids.get(p)
        original = host.get(doc_id) if doc_id else None
        if original:
            # doc/<id>/<name of the original>/... : the part after the id sits beside the original.
            relative = p[len(doc_root) + len(doc_id):].lstrip("/")
            candidate = os.path.join(os.path.dirname(original.rstrip("/")), relative)
            if os.access(candidate, os.R_OK):
                out.append(candidate)
                continue
        out.append(p)
    return out


def _request(window: Gtk.Window | None, method: str, title: str, options: dict[str, GLib.Variant],
             on_uris: Callable[[list[str]], None]) -> None:
    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    token = "downlight_" + secrets.token_hex(6)
    sender = bus.get_unique_name().lstrip(":").replace(".", "_")
    request_path = f"{PORTAL_PATH}/request/{sender}/{token}"
    sub = 0

    def on_response(_bus, _sender, _path, _iface, _signal, params, *_):
        bus.signal_unsubscribe(sub)
        response, results = params.unpack()
        on_uris(list(results.get("uris", [])) if response == 0 else [])

    sub = bus.signal_subscribe(PORTAL, REQUEST, "Response", request_path, None,
                               Gio.DBusSignalFlags.NO_MATCH_RULE, on_response)
    options = dict(options, handle_token=GLib.Variant("s", token), modal=GLib.Variant("b", True))

    def call(parent: str) -> None:
        def done(conn, res):
            try:
                conn.call_finish(res)
            except GLib.Error as e:
                bus.signal_unsubscribe(sub)
                print(f"downlight: file chooser portal: {e.message}")
                on_uris([])
        bus.call(PORTAL, PORTAL_PATH, CHOOSER, method, GLib.Variant("(ssa{sv})", (parent, title, options)),
                 GLib.VariantType("(o)"), Gio.DBusCallFlags.NONE, -1, None, done)

    _with_parent_handle(window, call)


def _paths(uris: list[str]) -> list[str]:
    paths = [Gio.File.new_for_uri(u).get_path() for u in uris]
    return _host_paths([p for p in paths if p])


def _bytes_path(path: str) -> GLib.Variant:
    return GLib.Variant("ay", os.fsencode(path) + b"\0")


def open_files(window: Gtk.Window | None, title: str, filters: list[Filter], start_folder: str | None,
               callback: Callable[[list[str]], None]) -> None:
    options = {"multiple": GLib.Variant("b", True)}
    if filters:
        variant_filters = [(name, [(0, p) for p in patterns]) for name, patterns in filters]
        options["filters"] = GLib.Variant("a(sa(us))", variant_filters)
        options["current_filter"] = GLib.Variant("(sa(us))", variant_filters[0])
    if start_folder:
        options["current_folder"] = _bytes_path(start_folder)
    _request(window, "OpenFile", title, options, lambda uris: callback(_paths(uris)))


def open_folder(window: Gtk.Window | None, title: str, callback: Callable[[str | None], None]) -> None:
    options = {"directory": GLib.Variant("b", True)}
    _request(window, "OpenFile", title, options, lambda uris: callback((_paths(uris) or [None])[0]))


def save_file(window: Gtk.Window | None, title: str, name: str, callback: Callable[[str | None], None]) -> None:
    options = {"current_name": GLib.Variant("s", name)}
    # A saved file may be a fresh document-portal entry; writing to that path is fine as it is.
    _request(window, "SaveFile", title, options,
             lambda uris: callback(([Gio.File.new_for_uri(u).get_path() for u in uris] or [None])[0]))
