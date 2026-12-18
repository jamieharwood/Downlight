"""Where Markdown comes from: local files, web URLs and GitHub repositories.

Nothing in this module imports GTK, so it can be tested on its own.
Network calls are blocking; the window runs them on a worker thread.
"""

from __future__ import annotations

import json
import os
import posixpath
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field

from . import __version__, removable

MARKDOWN_EXTENSIONS = (
    ".md", ".markdown", ".mdown", ".mkd", ".mkdn", ".mdwn", ".mdtxt", ".mdtext", ".mdx", ".rmd",
)
README_NAMES = ("readme.md", "readme.markdown", "index.md", "readme.mdown", "readme", "readme.txt")
MAX_BYTES = 20 * 1024 * 1024
USER_AGENT = f"Downlight/{__version__} (+https://snapcraft.io/downlight)"
TIMEOUT = 20

_GH_SHORTHAND = re.compile(
    r"^(?:gh:|github:)?(?P<owner>[A-Za-z0-9](?:[A-Za-z0-9-]{0,38}))/(?P<repo>[A-Za-z0-9._-]+?)"
    r"(?:\.git)?(?:@(?P<ref>[^/\s]+))?(?P<path>/\S*)?$"
)


class SourceError(Exception):
    """A document could not be loaded. The message is shown to the reader."""


class NoReadme(SourceError):
    """A folder or repository opened fine but has no README to show."""


class RemovableMediaBlocked(SourceError):
    """The document is on a drive under /media and the snap's removable-media plug isn't connected."""


def is_markdown_name(name: str) -> bool:
    return name.lower().endswith(MARKDOWN_EXTENSIONS)


@dataclass(frozen=True)
class Location:
    """A place a document (or folder) can be read from.

    kind is one of:
      * "file"   - ``path`` is an absolute local path (file or folder)
      * "url"    - ``url`` is an http(s) URL
      * "github" - ``owner``/``repo`` at ``ref`` (empty = default branch), ``path`` inside the repo
    """

    kind: str
    path: str = ""
    url: str = ""
    owner: str = ""
    repo: str = ""
    ref: str = ""

    # ---- construction -------------------------------------------------

    @staticmethod
    def file(path: str) -> "Location":
        return Location("file", path=os.path.abspath(os.path.expanduser(path)))

    @staticmethod
    def web(url: str) -> "Location":
        return Location("url", url=url)

    @staticmethod
    def github(owner: str, repo: str, ref: str = "", path: str = "") -> "Location":
        return Location("github", owner=owner, repo=repo, ref=ref, path=path.strip("/"))

    @staticmethod
    def parse(text: str, *, check_local: bool = True) -> "Location":
        """Turn what someone typed or dropped into a Location.

        Accepts local paths (``~`` expanded), ``file://`` URIs, http(s) URLs, GitHub web URLs
        (repo, ``tree`` and ``blob`` pages), raw.githubusercontent.com URLs, and the shorthand
        ``owner/repo[@ref][/path]`` (optionally prefixed with ``gh:``).
        """
        text = (text or "").strip()
        if not text:
            raise SourceError("Nothing to open")

        if text.startswith("file://"):
            parsed = urllib.parse.urlparse(text)
            return Location.file(urllib.parse.unquote(parsed.path))

        if re.match(r"^https?://", text, re.I):
            gh = _parse_github_url(text)
            return gh if gh else Location.web(text)

        if text.startswith(("gh:", "github:")):
            m = _GH_SHORTHAND.match(text)
            if not m:
                raise SourceError(f"Not a GitHub repository: {text}")
            return _from_shorthand(m)

        if text.startswith(("/", "~", ".")):
            return Location.file(text)

        if check_local and os.path.exists(os.path.expanduser(text)):
            return Location.file(text)

        m = _GH_SHORTHAND.match(text)
        if m:
            return _from_shorthand(m)

        if re.match(r"^(www\.)?[A-Za-z0-9.-]+\.[A-Za-z]{2,}(/|$)", text):
            url = "https://" + text
            return _parse_github_url(url) or Location.web(url)

        return Location.file(text)

    # ---- describing ---------------------------------------------------

    @property
    def name(self) -> str:
        if self.kind == "file":
            return os.path.basename(self.path.rstrip("/")) or self.path
        if self.kind == "url":
            p = urllib.parse.urlparse(self.url)
            return posixpath.basename(p.path.rstrip("/")) or p.netloc
        return posixpath.basename(self.path) if self.path else self.repo

    def display(self) -> str:
        if self.kind == "file":
            home = os.path.expanduser("~")
            return "~" + self.path[len(home):] if self.path.startswith(home + os.sep) else self.path
        if self.kind == "url":
            return self.url
        ref = f"@{self.ref}" if self.ref else ""
        path = f"/{self.path}" if self.path else ""
        return f"{self.owner}/{self.repo}{ref}{path}"

    def key(self) -> str:
        """A string that round-trips through :meth:`parse` (used for history and recents)."""
        if self.kind == "file":
            return self.path
        if self.kind == "url":
            return self.url
        ref = "@" + urllib.parse.quote(self.ref, safe="") if self.ref else ""
        path = "/" + urllib.parse.quote(self.path, safe="/") if self.path else ""
        return f"gh:{self.owner}/{self.repo}{ref}{path}"

    def web_url(self) -> str:
        """A URL a browser can open for this location."""
        if self.kind == "file":
            return "file://" + urllib.parse.quote(self.path)
        if self.kind == "url":
            return self.url
        base = f"https://github.com/{self.owner}/{self.repo}"
        if not self.path and not self.ref:
            return base
        ref = self.ref or "HEAD"
        kind = "blob" if is_markdown_name(self.path) or "." in posixpath.basename(self.path) else "tree"
        return f"{base}/{kind}/{_q(ref)}/{_q(self.path)}".rstrip("/")

    def is_markdown(self) -> bool:
        if self.kind == "file":
            return is_markdown_name(self.path)
        if self.kind == "url":
            return is_markdown_name(urllib.parse.urlparse(self.url).path)
        return is_markdown_name(self.path)

    def same_document(self, other: "Location | None") -> bool:
        return other is not None and self.key() == other.key()

    def workspace_root(self) -> "Location | None":
        """The folder or repository a file browser for this location should show."""
        if self.kind == "file":
            return self if os.path.isdir(self.path) else Location.file(os.path.dirname(self.path))
        if self.kind == "github":
            return Location.github(self.owner, self.repo, self.ref)
        return None


def _q(path: str) -> str:
    return urllib.parse.quote(path, safe="/")


def _from_shorthand(m: re.Match) -> Location:
    path = urllib.parse.unquote((m.group("path") or "").strip("/"))
    ref = urllib.parse.unquote(m.group("ref") or "")
    return Location.github(m.group("owner"), m.group("repo"), ref, path)


def _parse_github_url(url: str) -> Location | None:
    p = urllib.parse.urlparse(url)
    host = p.netloc.lower()
    parts = [urllib.parse.unquote(s) for s in p.path.split("/") if s]
    if host in ("github.com", "www.github.com"):
        if len(parts) < 2 or parts[0] in ("orgs", "settings", "topics", "search", "marketplace", "sponsors"):
            return None
        owner, repo = parts[0], parts[1].removesuffix(".git")
        if len(parts) == 2:
            return Location.github(owner, repo)
        if len(parts) >= 4 and parts[2] in ("blob", "tree", "raw"):
            return Location.github(owner, repo, parts[3], "/".join(parts[4:]))
        return None  # issues, pulls, wiki ... are web pages, not documents
    if host == "raw.githubusercontent.com" and len(parts) >= 4:
        ref_parts = parts[2:]
        if ref_parts[:2] == ["refs", "heads"] and len(ref_parts) > 2:
            ref_parts = ref_parts[2:]
        return Location.github(parts[0], parts[1], ref_parts[0], "/".join(ref_parts[1:]))
    return None


# ---------------------------------------------------------------------------
# Links inside documents
# ---------------------------------------------------------------------------

def resolve_link(current: Location, href: str) -> Location | None:
    """Resolve a link written in ``current`` to a Location, or None for links that are not ours
    (mailto:, a different scheme, a same-page #anchor)."""
    href = (href or "").strip()
    if not href or href.startswith("#"):
        return None
    scheme = urllib.parse.urlparse(href).scheme.lower()
    if scheme in ("http", "https", "file"):
        return Location.parse(href, check_local=False)
    if scheme and len(scheme) > 1:  # mailto:, tel:, ... (one letter would be a Windows drive)
        return None
    target = urllib.parse.unquote(href.split("#", 1)[0].split("?", 1)[0])
    if not target:
        return None
    if current.kind == "file":
        base = current.path if os.path.isdir(current.path) else os.path.dirname(current.path)
        return Location.file(os.path.normpath(os.path.join(base, target)))
    if current.kind == "url":
        return Location.web(urllib.parse.urljoin(current.url, href.split("#", 1)[0]))
    base_dir = posixpath.dirname(current.path) if current.is_markdown() else current.path
    joined = target.lstrip("/") if target.startswith("/") else posixpath.join(base_dir, target)
    norm = posixpath.normpath(joined)
    if norm in (".", "/"):
        norm = ""
    if norm == ".." or norm.startswith("../"):
        return None
    return Location.github(current.owner, current.repo, current.ref, norm)


def resolve_resource(current: Location, src: str) -> str:
    """Absolute URL for an image or other embedded resource referenced from ``current``."""
    src = (src or "").strip()
    if not src or re.match(r"^[a-z][a-z0-9+.-]*:", src, re.I) or src.startswith("//"):
        return src
    if current.kind == "file":
        base = current.path if os.path.isdir(current.path) else os.path.dirname(current.path)
        src = src.split("#", 1)[0].split("?", 1)[0]
        if src.startswith("/"):
            return "file://" + urllib.parse.quote(src)
        return "file://" + urllib.parse.quote(os.path.normpath(os.path.join(base, urllib.parse.unquote(src))))
    if current.kind == "url":
        return urllib.parse.urljoin(current.url, src)
    path_part, _, query = src.partition("?")
    base_dir = posixpath.dirname(current.path)
    joined = path_part.lstrip("/") if path_part.startswith("/") else posixpath.join(base_dir, path_part)
    norm = posixpath.normpath(urllib.parse.unquote(joined)).lstrip("/")
    ref = current.ref or "HEAD"
    return f"https://raw.githubusercontent.com/{current.owner}/{current.repo}/{_q(ref)}/{_q(norm)}"


def absolute_href(current: Location, href: str) -> str:
    """Rewrite a link written in ``current`` to an absolute URI the viewer can route.

    GitHub resolves ``/docs/x.md`` against the repository root, which a plain base URI can't express,
    so every relative link is rewritten before the page is shown."""
    href = (href or "").strip()
    if not href or href.startswith("#") or re.match(r"^[a-z][a-z0-9+.-]+:", href, re.I) or href.startswith("//"):
        return href
    fragment = "#" + href.split("#", 1)[1] if "#" in href else ""
    loc = resolve_link(current, href)
    if loc is None:
        return href
    if loc.kind == "url":
        return loc.url + fragment
    if loc.kind == "file":
        return "file://" + urllib.parse.quote(loc.path) + fragment
    if not loc.path:
        return f"https://github.com/{loc.owner}/{loc.repo}/tree/{_q(loc.ref or 'HEAD')}" + fragment
    return loc.web_url() + fragment


def is_viewable(loc: Location) -> bool:
    """True for things Downlight should open itself rather than hand to another app."""
    if loc.kind == "file":
        return loc.is_markdown() or os.path.isdir(loc.path)
    if loc.kind == "url":
        return loc.is_markdown()
    return loc.is_markdown() or "." not in posixpath.basename(loc.path)


def base_uri(loc: Location) -> str:
    """The URI a rendered page should use as its base, so relative links resolve against it."""
    if loc.kind == "file":
        return "file://" + urllib.parse.quote(loc.path)
    if loc.kind == "url":
        return loc.url
    return f"https://github.com/{loc.owner}/{loc.repo}/blob/{_q(loc.ref or 'HEAD')}/{_q(loc.path)}"


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------

@dataclass
class Document:
    location: Location          # where it was actually read from (README found, ref resolved ...)
    text: str
    mtime: float | None = None  # local files only


@dataclass
class TreeEntry:
    name: str
    location: Location
    is_dir: bool
    children: list["TreeEntry"] = field(default_factory=list)


def decode(data: bytes) -> str:
    if data.startswith(b"\xef\xbb\xbf"):
        data = data[3:]
    for enc in ("utf-8", "utf-16") if data[:2] in (b"\xff\xfe", b"\xfe\xff") else ("utf-8",):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            pass
    return data.decode("latin-1")


def http_get(url: str, headers: dict | None = None, limit: int = MAX_BYTES) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            data = resp.read(limit + 1)
    except urllib.error.HTTPError as e:
        raise _http_error(url, e) from None
    except urllib.error.URLError as e:
        raise SourceError(f"Could not reach {urllib.parse.urlparse(url).netloc}: {e.reason}") from None
    except TimeoutError:
        raise SourceError(f"{urllib.parse.urlparse(url).netloc} took too long to answer") from None
    if len(data) > limit:
        raise SourceError(f"The document is larger than {limit // (1024 * 1024)} MB")
    return data


def _http_error(url: str, e: urllib.error.HTTPError) -> SourceError:
    host = urllib.parse.urlparse(url).netloc
    if e.code == 404:
        return SourceError(f"Not found (404): {url}")
    if e.code in (401, 403) and "github" in host:
        remaining = e.headers.get("X-RateLimit-Remaining") if e.headers else None
        if remaining == "0":
            return SourceError(
                "GitHub's rate limit for anonymous requests has been reached. "
                "Add a personal access token in Preferences to raise it."
            )
        return SourceError("GitHub refused the request. Private repositories need a token in Preferences.")
    return SourceError(f"{host} answered {e.code} {e.reason}")


def load_local(loc: Location) -> Document:
    path = loc.path
    if removable.blocked(path):
        raise RemovableMediaBlocked(removable.message(loc.display()))
    if os.path.isdir(path):
        readme = find_readme_local(path)
        if not readme:
            raise NoReadme(f"No README in {loc.display()}. Pick a file from the sidebar.")
        path = readme
    try:
        st = os.stat(path)
        if st.st_size > MAX_BYTES:
            raise SourceError(f"{os.path.basename(path)} is larger than {MAX_BYTES // (1024 * 1024)} MB")
        with open(path, "rb") as fh:
            data = fh.read()
    except FileNotFoundError:
        raise SourceError(f"File not found: {loc.display()}") from None
    except PermissionError:
        raise SourceError(
            f"Permission denied: {loc.display()}. Under the snap, files outside your home folder "
            "need to be opened with the Open dialog."
        ) from None
    except IsADirectoryError:
        raise SourceError(f"{loc.display()} is a folder") from None
    return Document(Location.file(path), decode(data), st.st_mtime)


def find_readme_local(folder: str) -> str | None:
    try:
        names = {n.lower(): n for n in os.listdir(folder)}
    except OSError:
        return None
    for candidate in README_NAMES:
        if candidate in names and os.path.isfile(os.path.join(folder, names[candidate])):
            return os.path.join(folder, names[candidate])
    mds = sorted(n for n in names.values() if is_markdown_name(n) and os.path.isfile(os.path.join(folder, n)))
    return os.path.join(folder, mds[0]) if len(mds) == 1 else None


def list_local_dir(folder: str, show_all: bool = False) -> list[TreeEntry]:
    """Folders and Markdown files directly inside ``folder``, folders first."""
    entries: list[TreeEntry] = []
    try:
        with os.scandir(folder) as it:
            for e in it:
                if e.name.startswith(".") or e.name in ("node_modules", "__pycache__"):
                    continue
                try:
                    is_dir = e.is_dir()
                except OSError:
                    continue
                if is_dir or show_all or is_markdown_name(e.name):
                    entries.append(TreeEntry(e.name, Location.file(e.path), is_dir))
    except OSError:
        return []
    entries.sort(key=lambda t: (not t.is_dir, t.name.lower()))
    return entries


def load_url(loc: Location) -> Document:
    return Document(loc, decode(http_get(loc.url)))


class GitHub:
    """A small GitHub client: default branch, repository tree and raw file contents."""

    API = "https://api.github.com"

    def __init__(self, token: str | None = None):
        self.token = (token or os.environ.get("GITHUB_TOKEN") or "").strip()
        self._branches: dict[tuple[str, str], str] = {}
        self._trees: dict[tuple[str, str, str], list[dict]] = {}

    def _headers(self, api: bool) -> dict:
        h = {"Accept": "application/vnd.github+json"} if api else {}
        if self.token:
            h["Authorization"] = f"Bearer {self.token}"
        return h

    def _api(self, path: str):
        return json.loads(http_get(self.API + path, self._headers(True)))

    def default_branch(self, owner: str, repo: str) -> str:
        key = (owner.lower(), repo.lower())
        if key not in self._branches:
            try:
                info = self._api(f"/repos/{_q(owner)}/{_q(repo)}")
            except SourceError as e:
                if "404" in str(e):
                    raise SourceError(
                        f"Repository {owner}/{repo} was not found (or it is private and no token is set)"
                    ) from None
                raise
            self._branches[key] = info.get("default_branch") or "main"
        return self._branches[key]

    def resolve(self, loc: Location) -> Location:
        """Fill in the default branch."""
        if loc.ref:
            return loc
        return Location.github(loc.owner, loc.repo, self.default_branch(loc.owner, loc.repo), loc.path)

    def tree(self, loc: Location) -> list[dict]:
        loc = self.resolve(loc)
        key = (loc.owner.lower(), loc.repo.lower(), loc.ref)
        if key not in self._trees:
            data = self._api(f"/repos/{_q(loc.owner)}/{_q(loc.repo)}/git/trees/{_q(loc.ref)}?recursive=1")
            self._trees[key] = data.get("tree", [])
        return self._trees[key]

    def build_tree(self, root: Location, show_all: bool = False) -> list[TreeEntry]:
        """The repository as nested TreeEntry objects (folders holding Markdown, and Markdown files)."""
        root = self.resolve(root)
        nodes: dict[str, TreeEntry] = {"": TreeEntry(root.repo, root, True)}
        keep_dirs: set[str] = {""}
        items = self.tree(root)
        for item in items:
            path = item.get("path", "")
            if item.get("type") == "blob" and (show_all or is_markdown_name(path)):
                d = posixpath.dirname(path)
                while True:
                    keep_dirs.add(d)
                    if not d:
                        break
                    d = posixpath.dirname(d)
        for item in sorted(items, key=lambda i: i.get("path", "")):
            path = item.get("path", "")
            is_dir = item.get("type") == "tree"
            if is_dir and path not in keep_dirs:
                continue
            if not is_dir and (item.get("type") != "blob" or not (show_all or is_markdown_name(path))):
                continue
            parent = nodes.get(posixpath.dirname(path))
            if parent is None:
                continue
            entry = TreeEntry(posixpath.basename(path), Location.github(root.owner, root.repo, root.ref, path), is_dir)
            parent.children.append(entry)
            if is_dir:
                nodes[path] = entry
        for node in nodes.values():
            node.children.sort(key=lambda t: (not t.is_dir, t.name.lower()))
        return nodes[""].children

    def forget(self, loc: Location) -> None:
        """Drop cached tree data so a reload sees new commits."""
        for key in [k for k in self._trees if k[:2] == (loc.owner.lower(), loc.repo.lower())]:
            del self._trees[key]

    def raw(self, loc: Location) -> str:
        url = f"https://raw.githubusercontent.com/{_q(loc.owner)}/{_q(loc.repo)}/{_q(loc.ref)}/{_q(loc.path)}"
        return decode(http_get(url, self._headers(False)))

    def load(self, loc: Location) -> Document:
        loc = self.resolve(loc)
        if not is_markdown_name(loc.path):
            # A folder (or the repository root, or a file without an extension): find its README.
            paths = {i["path"]: i.get("type") for i in self.tree(loc)}
            if paths.get(loc.path) == "blob":
                return Document(loc, self.raw(loc))
            prefix = loc.path + "/" if loc.path else ""
            children = {p[len(prefix):].lower(): p for p, t in paths.items()
                        if t == "blob" and p.startswith(prefix) and "/" not in p[len(prefix):]}
            for candidate in README_NAMES:
                if candidate in children:
                    loc = Location.github(loc.owner, loc.repo, loc.ref, children[candidate])
                    break
            else:
                where = f"{loc.owner}/{loc.repo}" + (f"/{loc.path}" if loc.path else "")
                raise NoReadme(f"No README in {where}. Pick a file from the sidebar.")
        return Document(loc, self.raw(loc))


def load(loc: Location, github: GitHub) -> Document:
    if loc.kind == "file":
        return load_local(loc)
    if loc.kind == "url":
        return load_url(loc)
    return github.load(loc)
