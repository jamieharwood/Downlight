"""Drives under /media, /mnt and /run/media, and the snap's removable-media plug.

The Snap Store doesn't connect removable-media on install, so until the reader connects it the
sandbox refuses those paths. Rather than a bare "Permission denied", Downlight checks the plug
with ``snapctl is-connected`` (as the store asks snaps to do) and says how to connect it.
GTK-free so it can be tested on its own.
"""

from __future__ import annotations

import os
import shutil
import subprocess

PLUG = "removable-media"
COMMAND = "sudo snap connect downlight:removable-media"
ROOTS = ("/media", "/mnt", "/run/media")


def in_snap() -> bool:
    return bool(os.environ.get("SNAP"))


def on_removable(path: str) -> bool:
    """Whether ``path`` is on a drive the removable-media plug covers."""
    if not path:
        return False
    real = os.path.normpath(os.path.abspath(path))
    return any(real == root or real.startswith(root + "/") for root in ROOTS)


def connected() -> bool | None:
    """True or False from snapctl; None when it can't tell (not a snap, or snapctl failed)."""
    if not in_snap():
        return None
    snapctl = shutil.which("snapctl") or "/usr/bin/snapctl"
    try:
        result = subprocess.run([snapctl, "is-connected", PLUG], capture_output=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode == 0:
        return True
    if result.returncode == 1:
        return False
    return None


def blocked(path: str) -> bool:
    """Whether ``path`` can't be read because the plug isn't connected. Only ever true in a snap."""
    return in_snap() and on_removable(path) and connected() is False


def message(where: str) -> str:
    return (f"Downlight isn't allowed to read drives under /media yet, so it can't open {where}.\n\n"
            f"Allow it once by running this in a terminal, then choose Try Again:\n\n{COMMAND}")
