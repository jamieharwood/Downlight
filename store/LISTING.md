# Downlight — Snap Store listing

Everything for the listing page at https://snapcraft.io/downlight/listing (after `snapcraft register downlight`).
The title, summary, description, icon and links also come from `snap/snapcraft.yaml` on each upload;
the banner, screenshots and categories are set on the listing page.

## Title

Downlight

## Summary (68 of 78 characters)

Markdown, beautifully lit: files, web pages and GitHub repos in tabs

## Tagline (banner, social posts)

Markdown, beautifully lit.

## Description

Downlight is a calm, fast Markdown reader for the Linux desktop. Point it at a README on your disk, a folder of notes, a Markdown page on the web or a whole GitHub repository, and it shows them the way GitHub does, each in its own tab.

**Read from anywhere**

* Files and folders on your computer or a mounted drive, with a file tree and live reload as you save
* Any Markdown link on the web
* GitHub repositories: type owner/repo, pick a branch and browse every document. Private repositories work with a personal access token

**Rendered properly**

* GitHub-flavoured Markdown: tables, task lists, footnotes, alerts, emoji shortcodes and front matter
* Syntax highlighting for hundreds of languages
* Maths with KaTeX and diagrams with Mermaid, built in, with nothing loaded from a CDN
* Relative links and images work across files, folders and repositories

**Made for reading**

* Tabs, each with its own back and forward history. Middle-click or Ctrl-click a link to open it in a new one
* An outline of the headings that follows you as you scroll
* Night Reading: red on black, with no green or blue light anywhere in the window, to keep your night vision at the telescope or in a dark room
* Your tabs, and the one you were reading, come back next time (you can turn this off)
* Find in page, zoom, light and dark styles, and the raw source one keystroke away
* Print, save as PDF or export to HTML

**Private by design**

No account and no tracking. Downlight only goes online for the pages and repositories you open, and the documents it shows cannot run scripts of their own.

**Files and permissions**

Downlight reads files in your home folder straight away. To read USB drives, SD cards and other disks mounted under /media, /mnt and /run/media, allow it once with:

sudo snap connect downlight:removable-media

Downlight tells you this, with the command ready to copy, if you open a drive before it's connected. Anything elsewhere opens through the Open dialog, which grants access to that file or folder only.

## Images

| Field | File |
|---|---|
| Icon | `icon-512.png` (also `../data/io.github.jamieharwood.Downlight.svg`, shipped in the snap) |
| Banner (3:1) | `banner.png`, 1920 × 640. Source: `banner.html` |
| Screenshot 1 | `screenshots/1-light-document.png`: a document with its outline, alerts, task list and table |
| Screenshot 2 | `screenshots/2-dark-math-diagrams.png`: maths, diagrams and highlighted code in the dark style |
| Screenshot 3 | `screenshots/3-dark-github-repo.png`: browsing a GitHub repository |
| Screenshot 4 | `screenshots/4-night-reading.png`: Night Reading, red on black |

Screenshots are taken from the real app with `tools/screenshot.py` and the documents in `examples/`.

## Categories

* Primary: Productivity
* Secondary: Development

## Links

* Website / source: https://github.com/jamieharwood/Downlight
* Issues: https://github.com/jamieharwood/Downlight/issues
* Donations: https://ko-fi.com/jamieharwood, https://github.com/sponsors/jamieharwood
* License: MIT

## Search keywords

markdown, md, readme, github, viewer, reader, documentation, notes

## Brand

| | Colour |
|---|---|
| Night indigo (background) | `#2d3577` → `#141938` |
| Lamp amber | `#ffd35a` → `#f08a1c` |
| Lamplight (tagline) | `#ffd98a` |
| Page cream | `#fff3d1` |
