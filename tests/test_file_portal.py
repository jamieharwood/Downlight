"""The parts of the file chooser portal client that don't need a desktop session."""

import os
import unittest
from unittest import mock

from downlight import file_portal


class HostPathTest(unittest.TestCase):
    def test_ordinary_paths_pass_through_without_a_bus_call(self):
        with mock.patch.object(file_portal.Gio, "bus_get_sync") as bus:
            self.assertEqual(file_portal._host_paths(["/home/a/notes.md"]), ["/home/a/notes.md"])
            bus.assert_not_called()

    def test_document_portal_path_maps_to_readable_original(self):
        here = os.path.abspath(__file__)
        doc = f"/run/user/{os.getuid()}/doc/abc123/{os.path.basename(here)}"
        reply = mock.Mock()
        reply.unpack.return_value = ({"abc123": list(here.encode()) + [0]},)
        bus = mock.Mock()
        bus.call_sync.return_value = reply
        with mock.patch.object(file_portal.Gio, "bus_get_sync", return_value=bus):
            self.assertEqual(file_portal._host_paths([doc]), [here])

    def test_document_portal_folder_keeps_the_part_inside_it(self):
        folder = os.path.dirname(os.path.abspath(__file__))
        name = os.path.basename(folder)
        doc = f"/run/user/{os.getuid()}/doc/f00/{name}/{os.path.basename(__file__)}"
        reply = mock.Mock()
        reply.unpack.return_value = ({"f00": list(folder.encode()) + [0]},)
        bus = mock.Mock()
        bus.call_sync.return_value = reply
        with mock.patch.object(file_portal.Gio, "bus_get_sync", return_value=bus):
            self.assertEqual(file_portal._host_paths([doc]), [os.path.join(folder, os.path.basename(__file__))])

    def test_unreadable_original_keeps_the_portal_copy(self):
        doc = f"/run/user/{os.getuid()}/doc/zz/secret.md"
        reply = mock.Mock()
        reply.unpack.return_value = ({"zz": list(b"/root/secret.md\0")},)
        bus = mock.Mock()
        bus.call_sync.return_value = reply
        with mock.patch.object(file_portal.Gio, "bus_get_sync", return_value=bus):
            self.assertEqual(file_portal._host_paths([doc]), [doc])

    def test_portal_without_gethostpaths_keeps_paths(self):
        doc = f"/run/user/{os.getuid()}/doc/zz/a.md"
        bus = mock.Mock()
        bus.call_sync.side_effect = file_portal.GLib.Error("No such method")
        with mock.patch.object(file_portal.Gio, "bus_get_sync", return_value=bus):
            self.assertEqual(file_portal._host_paths([doc]), [doc])


if __name__ == "__main__":
    unittest.main()
