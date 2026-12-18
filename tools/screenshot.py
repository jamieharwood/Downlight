#!/usr/bin/env python3
"""Save a PNG of the Downlight window, for the Snap Store listing.

    tools/screenshot.py --out shot.png [--dark] [--night] [--size 1400x880] [--sidebar outline|files]
                        [--select N] [--anchor ID] [--delay 6] LOCATION...

Runs the real app (any GDK backend, e.g. GDK_BACKEND=broadway) with a throwaway config,
opens the locations in tabs, waits, renders the window to a texture and quits.
"""
import argparse
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), ".."))

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Graphene", "1.0")
gi.require_version("Gsk", "4.0")
from gi.repository import Adw, GLib, Graphene, Gsk, Gtk  # noqa: E402

p = argparse.ArgumentParser()
p.add_argument("--out", required=True)
p.add_argument("--dark", action="store_true")
p.add_argument("--night", action="store_true", help="Night Reading")
p.add_argument("--gpu", action="store_true", help="draw with the window's own renderer, as on screen")
p.add_argument("--size", default="1400x880")
p.add_argument("--sidebar", default="outline")
p.add_argument("--select", type=int, default=-1)
p.add_argument("--anchor", default="")
p.add_argument("--delay", type=float, default=6)
p.add_argument("--zoom", type=float, default=1.0)
p.add_argument("locations", nargs="*")
args = p.parse_args()

width, height = (int(v) for v in args.size.split("x"))
cfg = tempfile.mkdtemp()
os.makedirs(os.path.join(cfg, "downlight"))
with open(os.path.join(cfg, "downlight", "settings.json"), "w") as fh:
    json.dump({"color_scheme": "dark" if args.dark else "light", "window_width": width,
               "window_height": height, "restore_tabs": False, "zoom": args.zoom,
               "night_mode": args.night}, fh)
os.environ["XDG_CONFIG_HOME"] = cfg

from downlight.main import DownlightApp  # noqa: E402
from downlight import single_instance  # noqa: E402

# Inside the snap the app listens on a socket for second launches; a screenshot run must not take
# that socket from a Downlight the user has open.
single_instance.Listener = lambda *_a, **_k: (_ for _ in ()).throw(GLib.Error("screenshot run: no listener"))

app = DownlightApp()


def shoot():
    win = app.get_active_window()
    win.set_default_size(width, height)
    win.maximize()
    if args.sidebar == "files":
        win.activate_action("win.show-files")
    if args.select >= 0:
        win.tab_view.set_selected_page(win.tab_view.get_nth_page(args.select))
    if args.anchor:
        GLib.timeout_add(600, lambda: win.tab.scroll_to(args.anchor) or False)
    GLib.timeout_add(3000, lambda: capture(win) or False)
    return False


def capture(win):
    content = win.get_content()
    w, h = content.get_width(), content.get_height()
    paintable = Gtk.WidgetPaintable.new(content)
    snap = Gtk.Snapshot()
    # Header bars are see-through: the window's own background normally shows behind them.
    found, bg = win.get_style_context().lookup_color("window_bg_color")
    if args.night:  # libadwaita 1.6+ no longer reports CSS-variable colours through lookup_color
        found = bg.parse("#000000")
    if found:
        snap.append_color(bg, Graphene.Rect().init(0, 0, w, h))
    paintable.snapshot(snap, w, h)
    node = snap.to_node()
    rect = Graphene.Rect().init(0, 0, w, h)
    try:
        if args.gpu:
            texture = win.get_renderer().render_texture(node, rect)
        else:
            renderer = Gsk.CairoRenderer()
            renderer.realize_for_display(win.get_display())
            try:
                texture = renderer.render_texture(node, rect)
            finally:
                renderer.unrealize()
        texture.save_to_png(args.out)
        print(f"saved {args.out} ({w}x{h})", flush=True)
    finally:
        app.quit()


def started(_app):
    Gtk.Settings.get_default().set_property("gtk-xft-dpi", 96 * 1024)  # Broadway reports a low DPI
    if args.dark and not args.night:
        Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.FORCE_DARK)
    GLib.timeout_add(int(args.delay * 1000), shoot)


app.connect("startup", started)
sys.exit(app.run([sys.argv[0], *args.locations]))
