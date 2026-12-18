import os
import subprocess
import unittest
from unittest import mock

from downlight import removable, sources
from downlight.sources import Location, RemovableMediaBlocked


def _snapctl(returncode):
    return mock.patch.object(removable.subprocess, "run",
                             return_value=subprocess.CompletedProcess([], returncode, b"", b""))


class RemovableTests(unittest.TestCase):
    def test_paths_on_removable_drives(self):
        for path in ("/media/jamie/USB/notes.md", "/mnt/disk", "/run/media/jamie/SD/a.md", "/media"):
            self.assertTrue(removable.on_removable(path), path)
        for path in ("/home/jamie/media/a.md", "/mediafiles/a.md", "/run/user/1000/doc/x/a.md", "", "/mntx"):
            self.assertFalse(removable.on_removable(path), path)

    def test_outside_a_snap_nothing_is_blocked(self):
        with mock.patch.dict(os.environ, {}, clear=True), mock.patch.object(removable.subprocess, "run") as run:
            self.assertIsNone(removable.connected())
            self.assertFalse(removable.blocked("/media/jamie/USB/a.md"))
            run.assert_not_called()

    def test_snapctl_answers(self):
        with mock.patch.dict(os.environ, {"SNAP": "/snap/downlight/x1"}):
            with _snapctl(0):
                self.assertTrue(removable.connected())
                self.assertFalse(removable.blocked("/media/jamie/USB/a.md"))
            with _snapctl(1) as run:
                self.assertFalse(removable.connected())
                self.assertTrue(removable.blocked("/media/jamie/USB/a.md"))
                self.assertFalse(removable.blocked("/home/jamie/a.md"))
                self.assertEqual(run.call_args.args[0][1:], ["is-connected", "removable-media"])
            with _snapctl(2):  # snapctl failed: don't claim the plug is missing
                self.assertIsNone(removable.connected())
                self.assertFalse(removable.blocked("/media/jamie/USB/a.md"))
            with mock.patch.object(removable.subprocess, "run", side_effect=OSError):
                self.assertIsNone(removable.connected())

    def test_load_explains_how_to_connect(self):
        with mock.patch.dict(os.environ, {"SNAP": "/snap/downlight/x1"}), _snapctl(1):
            with self.assertRaises(RemovableMediaBlocked) as cm:
                sources.load_local(Location.file("/media/jamie/USB/notes.md"))
        self.assertIn("sudo snap connect downlight:removable-media", str(cm.exception))
        self.assertIn("/media/jamie/USB/notes.md", str(cm.exception))
        self.assertIsInstance(cm.exception, sources.SourceError)


if __name__ == "__main__":
    unittest.main()
