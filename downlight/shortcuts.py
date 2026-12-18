"""The keyboard shortcuts window."""

from gi.repository import Gtk

GROUPS = [
    ("Tabs and Windows", [
        ("<Ctrl>t", "New tab"), ("<Ctrl>w", "Close tab"), ("<Ctrl>n", "New window"),
        ("<Alt>1...9", "Go to tab"), ("<Ctrl>Page_Down", "Next tab"), ("<Ctrl>Page_Up", "Previous tab"),
        ("<Ctrl>q", "Quit"),
    ]),
    ("Opening", [
        ("<Ctrl>o", "Open files"), ("<Ctrl><Shift>o", "Open folder"), ("<Ctrl>l", "Open URL"),
        ("<Ctrl><Shift>g", "Open GitHub repository"),
    ]),
    ("Document", [
        ("<Alt>Left", "Back"), ("<Alt>Right", "Forward"), ("<Ctrl>r", "Reload"), ("<Ctrl>f", "Find"),
        ("<Ctrl>u", "Show source"), ("<Ctrl>plus", "Zoom in"), ("<Ctrl>minus", "Zoom out"),
        ("<Ctrl>0", "Reset zoom"), ("<Ctrl>p", "Print or save as PDF"), ("<Ctrl><Shift>s", "Export as HTML"),
        ("<Ctrl><Shift>c", "Copy location"),
    ]),
    ("Sidebar", [
        ("F9", "Show or hide the sidebar"), ("<Ctrl><Shift>e", "Go to the file tree"), ("<Ctrl><Shift>l", "Go to the outline"),
    ]),
]


def shortcuts_window() -> Gtk.ShortcutsWindow:
    groups = []
    for title, items in GROUPS:
        shortcuts = "".join(
            f'<child><object class="GtkShortcutsShortcut"><property name="accelerator">{accel.replace("<", "&lt;").replace(">", "&gt;")}</property>'
            f'<property name="title">{label}</property></object></child>' for accel, label in items)
        groups.append(f'<child><object class="GtkShortcutsGroup"><property name="title">{title}</property>{shortcuts}</object></child>')
    ui = ('<interface><object class="GtkShortcutsWindow" id="w"><property name="modal">1</property>'
          '<child><object class="GtkShortcutsSection"><property name="section-name">main</property>'
          + "".join(groups) + "</object></child></object></interface>")
    builder = Gtk.Builder.new_from_string(ui, -1)
    return builder.get_object("w")
