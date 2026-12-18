"""One running Downlight under the snap, without owning a D-Bus name.

A strictly confined snap may only own a session bus name it declares as a dbus slot, and a
dbus slot sends every store upload to manual review. So under the snap the GApplication runs
NON_UNIQUE, and a second launch hands its arguments to the running instance over a Unix
socket in the snap's private runtime folder (only this snap can reach it). The running
instance then opens them as tabs, as GApplication would on a normal desktop.
"""

from __future__ import annotations

import json
import os
import socket

from gi.repository import Gio, GLib

SOCKET_NAME = "downlight.sock"


def in_snap() -> bool:
    return bool(os.environ.get("SNAP"))


def socket_path() -> str:
    return os.path.join(GLib.get_user_runtime_dir(), SOCKET_NAME)


def forward(args: list[str], cwd: str) -> bool:
    """Send the command line to a running instance. True if one took it."""
    path = socket_path()
    if not os.path.exists(path):
        return False
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(3)
            s.connect(path)
            s.sendall(json.dumps({"args": args, "cwd": cwd}).encode("utf-8") + b"\n")
            return s.recv(16).startswith(b"ok")
    except OSError:
        return False


class Listener:
    """Accepts command lines from later launches and passes them to ``on_args(args, cwd)``."""

    def __init__(self, on_args):
        self.on_args = on_args
        self.service = Gio.SocketService()
        path = socket_path()
        try:
            os.unlink(path)  # left behind by an instance that didn't shut down cleanly
        except FileNotFoundError:
            pass
        self.service.add_address(Gio.UnixSocketAddress.new(path), Gio.SocketType.STREAM,
                                 Gio.SocketProtocol.DEFAULT, None)
        self.service.connect("incoming", self._incoming)
        self.service.start()
        self.path = path

    def _incoming(self, _service, conn, _source) -> bool:
        stream = Gio.DataInputStream.new(conn.get_input_stream())

        def got_line(s, res):
            try:
                line, _length = s.read_line_finish_utf8(res)
                msg = json.loads(line or "{}")
                conn.get_output_stream().write_all(b"ok\n", None)
            except (GLib.Error, ValueError):
                msg = {}
            conn.close(None)
            if isinstance(msg.get("args"), list):
                self.on_args([str(a) for a in msg["args"]], str(msg.get("cwd") or os.getcwd()))

        stream.read_line_async(GLib.PRIORITY_DEFAULT, None, got_line)
        return True

    def close(self) -> None:
        self.service.stop()
        try:
            os.unlink(self.path)
        except OSError:
            pass
