"""Preferences and recently opened locations, kept as JSON in the user's config folder."""

from __future__ import annotations

import json
import os

from gi.repository import GLib

MAX_RECENT = 20

DEFAULTS = {
    "color_scheme": "system",     # system | light | dark
    "zoom": 1.0,
    "live_reload": True,
    "show_all_files": False,
    "github_token": "",
    "restore_tabs": True,
    "open_tabs": [],
    "open_tab_selected": 0,
    "recent": [],
    "window_width": 1100,
    "window_height": 760,
    "sidebar_visible": True,
    "sidebar_split": 340,
    "night_mode": False,
    "night_brightness": 0.7,
}


class Settings:
    def __init__(self, path: str | None = None):
        self.path = path or os.path.join(GLib.get_user_config_dir(), "downlight", "settings.json")
        self.data = dict(DEFAULTS)
        try:
            with open(self.path, encoding="utf-8") as fh:
                loaded = json.load(fh)
            if isinstance(loaded, dict):
                self.data.update({k: v for k, v in loaded.items() if k in DEFAULTS})
        except (OSError, ValueError):
            pass
        self._listeners: list = []

    def get(self, key: str):
        return self.data.get(key, DEFAULTS.get(key))

    def set(self, key: str, value) -> None:
        if self.data.get(key) == value:
            return
        self.data[key] = value
        self.save()
        for fn in list(self._listeners):
            fn(key, value)

    def connect(self, fn) -> None:
        self._listeners.append(fn)

    def save(self) -> None:
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        tmp = self.path + ".tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)  # holds the GitHub token
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(self.data, fh, indent=2)
        os.replace(tmp, self.path)

    def add_recent(self, key: str, label: str) -> None:
        recent = [r for r in self.get("recent") if r.get("key") != key]
        recent.insert(0, {"key": key, "label": label})
        self.set("recent", recent[:MAX_RECENT])

    def clear_recent(self) -> None:
        self.set("recent", [])
