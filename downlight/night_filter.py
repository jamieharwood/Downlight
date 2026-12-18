"""A widget that shows its child through a red filter during Night Reading.

The child is multiplied by pure red, so green and blue come out as zero whatever is drawn:
WebKit content, colour emoji, pictures, anything a theme paints in a fixed colour.
"""
from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gsk", "4.0")
gi.require_version("Graphene", "1.0")
from gi.repository import Gdk, Graphene, Gsk, Gtk  # noqa: E402

_BLACK = Gdk.RGBA(red=0.0, green=0.0, blue=0.0, alpha=1.0)


class NightFilter(Gtk.Widget):
    __gtype_name__ = "DownlightNightFilter"

    def __init__(self, child: Gtk.Widget):
        super().__init__(hexpand=True, vexpand=True)
        self.set_layout_manager(Gtk.BinLayout())
        self.child = child
        child.set_parent(self)
        self._active = False
        self._red = Gdk.RGBA(red=1.0, green=0.0, blue=0.0, alpha=1.0)

    @property
    def active(self) -> bool:
        return self._active

    @active.setter
    def active(self, value: bool) -> None:
        if value != self._active:
            self._active = value
            self.queue_draw()

    def set_brightness(self, level: float) -> None:
        """How bright full white becomes: 1.0 is pure red, lower is dimmer."""
        level = min(1.0, max(0.0, level))
        if level != self._red.red:
            self._red = Gdk.RGBA(red=level, green=0.0, blue=0.0, alpha=1.0)
            self.queue_draw()

    def do_snapshot(self, snapshot: Gtk.Snapshot) -> None:
        if not self._active:
            self.snapshot_child(self.child, snapshot)
            return
        rect = Graphene.Rect().init(0, 0, self.get_width(), self.get_height())
        snapshot.push_blend(Gsk.BlendMode.MULTIPLY)
        # bottom: the window as drawn, on black (see-through header bars would otherwise turn red)
        snapshot.append_color(_BLACK, rect)
        self.snapshot_child(self.child, snapshot)
        snapshot.pop()
        snapshot.append_color(self._red, rect)  # top: red at the chosen brightness
        snapshot.pop()

    def do_dispose(self) -> None:
        if self.child is not None:
            self.child.unparent()
            self.child = None
        Gtk.Widget.do_dispose(self)
