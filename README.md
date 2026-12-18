# Downlight

A tabbed Markdown viewer for the Ubuntu desktop, built with Python, GTK4, libadwaita and WebKitGTK. Open a README on disk, a folder of notes, a Markdown page on the web or a whole GitHub repository, and read it rendered the way GitHub shows it.

## Features

- Tabs, each with its own back and forward history
- Local files and folders, with a file tree and live reload when a file changes
- Web URLs
- GitHub repositories (`owner/repo` or a github.com link), including branches, and private repositories with a token
- GitHub-flavoured Markdown: tables, task lists, footnotes, alerts, emoji shortcodes and syntax highlighting
- KaTeX maths and Mermaid diagrams
- A sidebar with the file tree on top and the document's outline underneath; double-click a file, or right-click it and choose Open in New Tab, to open it in a new tab
- Find in page and zoom
- Light and dark styles (or follow the desktop), from the main menu
- Night Reading: red on black, with no green or blue light anywhere in the window, to keep your night vision at the telescope or in a dark room. Turn it on with the moon button or Ctrl+Shift+N, and set its brightness in Preferences
- Your tabs, and the one you were reading, come back next time (you can turn this off)
- One click on a file in the tree brings its tab to the front if it is already open
- Print, save as PDF and export to HTML

## Running from source

Install the system libraries (Ubuntu 26.04 or later, for WebKitGTK 6.0 and libadwaita):

```bash
sudo apt install python3-gi gir1.2-adw-1 gir1.2-webkit-6.0
```

Create a virtual environment that can see the system PyGObject, install the Markdown plugins, and fetch KaTeX and Mermaid:

```bash
python3 -m venv --system-site-packages .venv
.venv/bin/pip install mdit-py-plugins linkify-it-py
tools/fetch-vendor.sh
```

Then run it with an optional file, folder, URL or GitHub repository:

```bash
.venv/bin/python bin/downlight [file|folder|url|owner/repo]
```

### GitHub tokens

Anonymous GitHub API calls are limited to 60 an hour. To read private repositories, or for a higher limit, set a personal access token in the `GITHUB_TOKEN` environment variable or in Preferences.

## Keyboard shortcuts

| Shortcut | Action |
|---|---|
| Ctrl+T | New tab |
| Ctrl+W | Close tab |
| Ctrl+O | Open file |
| Ctrl+Shift+O | Open folder |
| Ctrl+L | Open URL |
| Ctrl+Shift+G | Open GitHub repository |
| Ctrl+F | Find |
| Ctrl+R / F5 | Reload |
| Alt+← / Alt+→ | Back / forward |
| Ctrl+U | View source |
| Ctrl++ / Ctrl+− / Ctrl+0 | Zoom in / out / reset |
| Ctrl+Shift+N | Night Reading on or off |
| F9 | Show or hide the sidebar |
| Ctrl+Shift+E / Ctrl+Shift+L | Go to the file tree / the outline |
| Ctrl+P | Print (or save as PDF) |
| Ctrl+Shift+S | Export to HTML |
| Alt+1 … Alt+9 | Go to tab 1–9 |
| Middle-click / Ctrl+click a link | Open the link in a new tab |

## Snap

The snap (`snap/snapcraft.yaml`) uses `core26` with the `gnome` extension, which provides GTK4, libadwaita and WebKitGTK 6.0. KaTeX and Mermaid are downloaded from npm at build time.

It can read your home folder straight away. Drives mounted under `/media`, `/mnt` and `/run/media` need the `removable-media` interface, which the Snap Store doesn't connect on install. Connect it once:

```bash
sudo snap connect downlight:removable-media
```

If you open a drive before connecting it, Downlight says so and offers the command to copy (it checks with `snapctl is-connected removable-media`). Files elsewhere can be opened through the Open dialog, which grants access to just that file or folder.

### Publishing

```bash
snapcraft register downlight         # once
snapcraft                           # builds downlight_1.0.1_amd64.snap on an amd64 machine
snapcraft remote-build              # builds on Launchpad, including arm64
snapcraft upload --release=stable downlight_1.0.1_amd64.snap
```

Upload the `arm64` snap the same way. Bump the version in `downlight/__init__.py`, `snap/snapcraft.yaml` and the release list in `data/io.github.jamieharwood.Downlight.metainfo.xml` together.

## Licence

MIT. See [LICENSE](LICENSE).
