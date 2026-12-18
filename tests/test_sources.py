"""Tests for downlight.sources (no GTK, no network)."""

import email.message
import io
import json
import os
import tempfile
import unittest
import urllib.error
from unittest import mock

from downlight import sources
from downlight.sources import (
    GitHub, Location, NoReadme, SourceError, absolute_href, decode, find_readme_local,
    http_get, is_markdown_name, is_viewable, list_local_dir, load, load_local, resolve_link,
    resolve_resource,
)


class TempDirCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = os.path.realpath(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def write(self, rel, text="", data=None):
        path = os.path.join(self.dir, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as fh:
            fh.write(data if data is not None else text.encode("utf-8"))
        return path

    def mkdir(self, rel):
        path = os.path.join(self.dir, rel)
        os.makedirs(path, exist_ok=True)
        return path


# ---------------------------------------------------------------------------
# Location.parse
# ---------------------------------------------------------------------------

class ParseLocalTest(TempDirCase):
    def test_absolute_path(self):
        p = self.write("a.md", "# A")
        loc = Location.parse(p)
        self.assertEqual(loc.kind, "file")
        self.assertEqual(loc.path, p)

    def test_tilde_expanded(self):
        loc = Location.parse("~/notes/x.md")
        self.assertEqual(loc.kind, "file")
        self.assertEqual(loc.path, os.path.join(os.path.expanduser("~"), "notes", "x.md"))

    def test_dot_relative_path(self):
        cwd = os.getcwd()
        try:
            os.chdir(self.dir)
            loc = Location.parse("./sub/x.md")
            self.assertEqual(loc, Location("file", path=os.path.join(self.dir, "sub", "x.md")))
            loc = Location.parse("../y.md")
            self.assertEqual(loc.path, os.path.join(os.path.dirname(self.dir), "y.md"))
        finally:
            os.chdir(cwd)

    def test_bare_relative_existing_path_is_local(self):
        # "owner/repo"-shaped but it exists locally, so it is a file.
        self.write("owner/repo", "x")
        cwd = os.getcwd()
        try:
            os.chdir(self.dir)
            loc = Location.parse("owner/repo")
            self.assertEqual(loc.kind, "file")
            self.assertEqual(loc.path, os.path.join(self.dir, "owner", "repo"))
            # ...unless local checking is turned off
            self.assertEqual(Location.parse("owner/repo", check_local=False).kind, "github")
        finally:
            os.chdir(cwd)

    def test_file_uri_with_percent_escapes(self):
        loc = Location.parse("file:///tmp/my%20notes/read%20me.md")
        self.assertEqual(loc, Location("file", path="/tmp/my notes/read me.md"))

    def test_whitespace_stripped(self):
        self.assertEqual(Location.parse("  /tmp/x.md \n").path, "/tmp/x.md")

    def test_empty_raises(self):
        for text in ("", "   ", None):
            with self.subTest(text=text):
                with self.assertRaises(SourceError):
                    Location.parse(text)

    def test_unrecognised_falls_back_to_file(self):
        loc = Location.parse("just some words", check_local=False)
        self.assertEqual(loc.kind, "file")


class ParseWebAndGitHubTest(unittest.TestCase):
    def assertGitHub(self, text, owner, repo, ref="", path=""):
        loc = Location.parse(text, check_local=False)
        self.assertEqual(loc, Location("github", owner=owner, repo=repo, ref=ref, path=path), text)

    def test_http_and_https_urls(self):
        for url in ("http://example.com/a.md", "https://example.com/docs/a.md?x=1", "HTTPS://Example.com/"):
            with self.subTest(url=url):
                self.assertEqual(Location.parse(url), Location("url", url=url))

    def test_github_repo_url(self):
        self.assertGitHub("https://github.com/owner/repo", "owner", "repo")
        self.assertGitHub("https://www.github.com/owner/repo/", "owner", "repo")
        self.assertGitHub("https://github.com/owner/repo#readme", "owner", "repo")

    def test_github_repo_url_with_git_suffix(self):
        self.assertGitHub("https://github.com/owner/repo.git", "owner", "repo")

    def test_github_tree_url(self):
        self.assertGitHub("https://github.com/owner/repo/tree/main/docs/guide", "owner", "repo", "main", "docs/guide")
        self.assertGitHub("https://github.com/owner/repo/tree/v2", "owner", "repo", "v2", "")

    def test_github_blob_url(self):
        self.assertGitHub("https://github.com/owner/repo/blob/dev/docs/My%20Guide.md", "owner", "repo",
                          "dev", "docs/My Guide.md")

    def test_github_issues_is_plain_web(self):
        url = "https://github.com/owner/repo/issues"
        self.assertEqual(Location.parse(url), Location("url", url=url))
        url = "https://github.com/owner/repo/pull/3"
        self.assertEqual(Location.parse(url).kind, "url")

    def test_github_non_repo_pages_are_web(self):
        for url in ("https://github.com/owner", "https://github.com/orgs/foo/people", "https://github.com/settings/x"):
            with self.subTest(url=url):
                self.assertEqual(Location.parse(url).kind, "url")

    def test_raw_githubusercontent(self):
        self.assertGitHub("https://raw.githubusercontent.com/owner/repo/main/docs/a.md", "owner", "repo", "main", "docs/a.md")

    def test_raw_githubusercontent_refs_heads(self):
        self.assertGitHub("https://raw.githubusercontent.com/owner/repo/refs/heads/feature/docs/a.md",
                          "owner", "repo", "feature", "docs/a.md")

    def test_shorthand(self):
        self.assertGitHub("gh:owner/repo", "owner", "repo")
        self.assertGitHub("github:owner/repo", "owner", "repo")
        self.assertGitHub("gh:owner/repo@v1.2/docs/a.md", "owner", "repo", "v1.2", "docs/a.md")
        self.assertGitHub("gh:owner/repo/docs", "owner", "repo", "", "docs")
        self.assertGitHub("gh:owner/my.repo.git@main", "owner", "my.repo", "main", "")

    def test_bad_shorthand_raises(self):
        with self.assertRaises(SourceError):
            Location.parse("gh:not a repo")

    def test_bare_owner_repo_when_not_local(self):
        with tempfile.TemporaryDirectory() as d:
            cwd = os.getcwd()
            try:
                os.chdir(d)
                self.assertGitHub("someowner/somerepo", "someowner", "somerepo")
                self.assertEqual(Location.parse("someowner/somerepo").kind, "github")
                self.assertGitHub("someowner/somerepo@dev/README.md", "someowner", "somerepo", "dev", "README.md")
            finally:
                os.chdir(cwd)

    def test_bare_domain_becomes_https(self):
        self.assertEqual(Location.parse("example.com/readme.md", check_local=False),
                         Location("url", url="https://example.com/readme.md"))
        self.assertEqual(Location.parse("www.example.org", check_local=False),
                         Location("url", url="https://www.example.org"))

    def test_bare_github_domain_is_repository(self):
        self.assertGitHub("github.com/owner/repo", "owner", "repo")


# ---------------------------------------------------------------------------
# Location describing
# ---------------------------------------------------------------------------

class DescribeTest(unittest.TestCase):
    def test_key_round_trip(self):
        locs = [
            Location.file("/tmp/some folder/a.md"),
            Location.file("/tmp"),
            Location.web("https://example.com/a/b.md?x=1"),
            Location.web("https://github.com/owner/repo/issues"),
            Location.github("owner", "repo"),
            Location.github("owner", "repo", "main"),
            Location.github("owner", "repo", "", "docs/a.md"),
            Location.github("owner", "repo", "v1.0", "docs"),
        ]
        for loc in locs:
            with self.subTest(loc=loc):
                self.assertEqual(Location.parse(loc.key()), loc)
                self.assertTrue(loc.same_document(Location.parse(loc.key())))

    def test_key_round_trip_path_with_space(self):
        loc = Location.github("o", "r", "main", "my docs/a.md")
        self.assertEqual(Location.parse(loc.key()), loc)

    def test_key_round_trip_ref_with_slash(self):
        loc = Location.github("o", "r", "release/1.0", "README.md")
        self.assertEqual(Location.parse(loc.key()), loc)

    def test_display(self):
        home = os.path.expanduser("~")
        self.assertEqual(Location.file(os.path.join(home, "x", "a.md")).display(), "~/x/a.md")
        self.assertEqual(Location.file("/etc/a.md").display(), "/etc/a.md")
        self.assertEqual(Location.web("https://e.com/a").display(), "https://e.com/a")
        self.assertEqual(Location.github("o", "r").display(), "o/r")
        self.assertEqual(Location.github("o", "r", "dev", "/d/a.md").display(), "o/r@dev/d/a.md")
        self.assertEqual(Location.github("o", "r", "", "d").key(), "gh:o/r/d")

    def test_name(self):
        self.assertEqual(Location.file("/tmp/x/a.md").name, "a.md")
        self.assertEqual(Location.file("/").name, "/")
        self.assertEqual(Location.web("https://e.com/docs/").name, "docs")
        self.assertEqual(Location.web("https://e.com").name, "e.com")
        self.assertEqual(Location.github("o", "r").name, "r")
        self.assertEqual(Location.github("o", "r", "", "docs/a.md").name, "a.md")

    def test_web_url(self):
        self.assertEqual(Location.file("/tmp/a b.md").web_url(), "file:///tmp/a%20b.md")
        self.assertEqual(Location.web("https://e.com/a").web_url(), "https://e.com/a")
        self.assertEqual(Location.github("o", "r").web_url(), "https://github.com/o/r")
        self.assertEqual(Location.github("o", "r", "main").web_url(), "https://github.com/o/r/tree/main")
        self.assertEqual(Location.github("o", "r", "", "docs").web_url(), "https://github.com/o/r/tree/HEAD/docs")
        self.assertEqual(Location.github("o", "r", "v1", "docs/My Doc.md").web_url(),
                         "https://github.com/o/r/blob/v1/docs/My%20Doc.md")

    def test_is_markdown(self):
        self.assertTrue(Location.web("https://e.com/a.markdown?x").is_markdown())
        self.assertFalse(Location.web("https://e.com/a.html").is_markdown())
        self.assertTrue(Location.github("o", "r", "", "A.MD").is_markdown())

    def test_workspace_root(self):
        with tempfile.TemporaryDirectory() as d:
            d = os.path.realpath(d)
            f = os.path.join(d, "a.md")
            open(f, "w").close()
            self.assertEqual(Location.file(f).workspace_root(), Location.file(d))
            self.assertEqual(Location.file(d).workspace_root(), Location.file(d))
        self.assertEqual(Location.github("o", "r", "dev", "docs/a.md").workspace_root(), Location.github("o", "r", "dev"))
        self.assertIsNone(Location.web("https://e.com/a.md").workspace_root())


# ---------------------------------------------------------------------------
# Links and resources
# ---------------------------------------------------------------------------

class ResolveLinkTest(TempDirCase):
    def test_file_relative(self):
        doc = Location.file(self.write("docs/a.md"))
        self.assertEqual(resolve_link(doc, "b.md"), Location.file(os.path.join(self.dir, "docs", "b.md")))
        self.assertEqual(resolve_link(doc, "../README.md#x"), Location.file(os.path.join(self.dir, "README.md")))
        self.assertEqual(resolve_link(doc, "my%20file.md?q=1"), Location.file(os.path.join(self.dir, "docs", "my file.md")))

    def test_file_relative_from_folder(self):
        folder = Location.file(self.mkdir("docs"))
        self.assertEqual(resolve_link(folder, "b.md"), Location.file(os.path.join(self.dir, "docs", "b.md")))

    def test_not_ours(self):
        doc = Location.file("/tmp/a.md")
        for href in ("", "#section", "mailto:me@example.com", "tel:123", "?only-query"):
            with self.subTest(href=href):
                self.assertIsNone(resolve_link(doc, href))

    def test_absolute_urls_parsed(self):
        doc = Location.file("/tmp/a.md")
        self.assertEqual(resolve_link(doc, "https://github.com/o/r/blob/main/x.md"), Location.github("o", "r", "main", "x.md"))
        self.assertEqual(resolve_link(doc, "https://e.com/x"), Location.web("https://e.com/x"))

    def test_url_kind_uses_urljoin(self):
        doc = Location.web("https://e.com/a/b/c.md")
        self.assertEqual(resolve_link(doc, "../d.md#frag"), Location.web("https://e.com/a/d.md"))
        self.assertEqual(resolve_link(doc, "/root.md"), Location.web("https://e.com/root.md"))
        self.assertEqual(resolve_link(doc, "e.md?x=1"), Location.web("https://e.com/a/b/e.md?x=1"))

    def test_github_relative(self):
        doc = Location.github("o", "r", "main", "docs/a.md")
        self.assertEqual(resolve_link(doc, "b.md"), Location.github("o", "r", "main", "docs/b.md"))
        self.assertEqual(resolve_link(doc, "./sub/c.md"), Location.github("o", "r", "main", "docs/sub/c.md"))
        self.assertEqual(resolve_link(doc, "../README.md"), Location.github("o", "r", "main", "README.md"))
        self.assertEqual(resolve_link(doc, ".."), Location.github("o", "r", "main", ""))

    def test_github_root_relative(self):
        doc = Location.github("o", "r", "main", "deep/er/a.md")
        self.assertEqual(resolve_link(doc, "/docs/x.md"), Location.github("o", "r", "main", "docs/x.md"))

    def test_github_from_folder_and_root(self):
        self.assertEqual(resolve_link(Location.github("o", "r", "", "docs"), "a.md"), Location.github("o", "r", "", "docs/a.md"))
        self.assertEqual(resolve_link(Location.github("o", "r"), "a.md"), Location.github("o", "r", "", "a.md"))

    def test_github_escaping_root_is_none(self):
        doc = Location.github("o", "r", "main", "docs/a.md")
        self.assertIsNone(resolve_link(doc, "../../x.md"))
        self.assertIsNone(resolve_link(Location.github("o", "r"), "../x.md"))

    def test_github_dotdot_prefixed_name(self):
        self.assertEqual(resolve_link(Location.github("o", "r"), "..foo.md"), Location.github("o", "r", "", "..foo.md"))


class AbsoluteHrefTest(TempDirCase):
    def test_unchanged(self):
        doc = Location.github("o", "r", "main", "a.md")
        for href in ("", "#top", "mailto:a@b.c", "https://e.com/x", "//cdn.example/x"):
            with self.subTest(href=href):
                self.assertEqual(absolute_href(doc, href), href)

    def test_github(self):
        doc = Location.github("o", "r", "", "docs/a.md")
        self.assertEqual(absolute_href(doc, "b.md#sec"), "https://github.com/o/r/blob/HEAD/docs/b.md#sec")
        self.assertEqual(absolute_href(doc, "/x/y.md"), "https://github.com/o/r/blob/HEAD/x/y.md")
        self.assertEqual(absolute_href(doc, "../"), "https://github.com/o/r/tree/HEAD")
        self.assertEqual(absolute_href(doc, "img dir/"), "https://github.com/o/r/tree/HEAD/docs/img%20dir")
        self.assertEqual(absolute_href(doc, "../../escape.md"), "../../escape.md")
        doc = Location.github("o", "r", "v2", "a.md")
        self.assertEqual(absolute_href(doc, "b.md"), "https://github.com/o/r/blob/v2/b.md")

    def test_file(self):
        doc = Location.file(self.write("docs/a.md"))
        self.assertEqual(absolute_href(doc, "my b.md#s"), "file://" + os.path.join(self.dir, "docs", "my%20b.md") + "#s")

    def test_url(self):
        doc = Location.web("https://e.com/a/b.md")
        self.assertEqual(absolute_href(doc, "../c.md#s"), "https://e.com/c.md#s")
        self.assertEqual(absolute_href(doc, "c.md?x=1#s"), "https://e.com/a/c.md?x=1#s")


class ResolveResourceTest(TempDirCase):
    def test_absolute_passthrough(self):
        doc = Location.github("o", "r", "", "a.md")
        for src in ("", "https://e.com/i.png", "data:image/png;base64,AAAA", "//cdn.e.com/x.png"):
            with self.subTest(src=src):
                self.assertEqual(resolve_resource(doc, src), src)

    def test_file(self):
        doc = Location.file(self.write("docs/a.md"))
        self.assertEqual(resolve_resource(doc, "img/my pic.png"), "file://" + os.path.join(self.dir, "docs", "img", "my%20pic.png"))
        self.assertEqual(resolve_resource(doc, "../x%20y.png"), "file://" + os.path.join(self.dir, "x%20y.png"))
        self.assertEqual(resolve_resource(doc, "/usr/share/a.png"), "file:///usr/share/a.png")
        folder = Location.file(os.path.join(self.dir, "docs"))
        self.assertEqual(resolve_resource(folder, "p.png"), "file://" + os.path.join(self.dir, "docs", "p.png"))

    def test_url(self):
        doc = Location.web("https://e.com/a/b.md")
        self.assertEqual(resolve_resource(doc, "img/x.png"), "https://e.com/a/img/x.png")
        self.assertEqual(resolve_resource(doc, "/x.png"), "https://e.com/x.png")

    def test_github_head_when_no_ref(self):
        doc = Location.github("o", "r", "", "docs/a.md")
        self.assertEqual(resolve_resource(doc, "img/x.png"), "https://raw.githubusercontent.com/o/r/HEAD/docs/img/x.png")
        self.assertEqual(resolve_resource(doc, "../logo.svg"), "https://raw.githubusercontent.com/o/r/HEAD/logo.svg")
        self.assertEqual(resolve_resource(doc, "/assets/x.png"), "https://raw.githubusercontent.com/o/r/HEAD/assets/x.png")

    def test_github_with_ref_and_spaces(self):
        doc = Location.github("o", "r", "dev", "a.md")
        self.assertEqual(resolve_resource(doc, "my pic.png"), "https://raw.githubusercontent.com/o/r/dev/my%20pic.png")
        self.assertEqual(resolve_resource(doc, "my%20pic.png"), "https://raw.githubusercontent.com/o/r/dev/my%20pic.png")


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

class HelpersTest(TempDirCase):
    def test_is_markdown_name(self):
        for n in ("a.md", "A.MD", "x.markdown", "y.mdx", "z.Rmd", "w.mkd"):
            self.assertTrue(is_markdown_name(n), n)
        for n in ("a.txt", "README", "md", "a.md.bak", "x.html"):
            self.assertFalse(is_markdown_name(n), n)

    def test_is_viewable(self):
        self.assertTrue(is_viewable(Location.file(self.write("a.md"))))
        self.assertTrue(is_viewable(Location.file(self.dir)))
        self.assertFalse(is_viewable(Location.file(self.write("a.png"))))
        self.assertTrue(is_viewable(Location.web("https://e.com/a.md")))
        self.assertFalse(is_viewable(Location.web("https://e.com/page")))
        self.assertTrue(is_viewable(Location.github("o", "r")))
        self.assertTrue(is_viewable(Location.github("o", "r", "", "docs")))
        self.assertTrue(is_viewable(Location.github("o", "r", "", "docs/a.md")))
        self.assertFalse(is_viewable(Location.github("o", "r", "", "src/main.py")))

    def test_decode(self):
        self.assertEqual(decode("héllo".encode("utf-8")), "héllo")
        self.assertEqual(decode(b"\xef\xbb\xbf# Title"), "# Title")
        self.assertEqual(decode("# Ünï".encode("utf-16")), "# Ünï")
        self.assertEqual(decode(b"\xff\xfe" + "hi".encode("utf-16-le")), "hi")
        self.assertEqual(decode(b"\xfe\xff" + "hi".encode("utf-16-be")), "hi")
        self.assertEqual(decode(b"caf\xe9"), "café")
        self.assertEqual(decode(b""), "")


class LoadLocalTest(TempDirCase):
    def test_file(self):
        p = self.write("a.md", "# Hello")
        doc = load_local(Location.file(p))
        self.assertEqual(doc.text, "# Hello")
        self.assertEqual(doc.location, Location.file(p))
        self.assertAlmostEqual(doc.mtime, os.stat(p).st_mtime)
        self.assertEqual(load(Location.file(p), GitHub(token="x")).text, "# Hello")

    def test_folder_finds_readme_case_insensitive(self):
        self.write("ReadMe.MD", "readme")
        self.write("other.md", "other")
        doc = load_local(Location.file(self.dir))
        self.assertEqual(doc.text, "readme")
        self.assertEqual(doc.location.path, os.path.join(self.dir, "ReadMe.MD"))

    def test_readme_priority(self):
        self.write("index.md", "index")
        self.write("README.markdown", "readme")
        self.assertEqual(find_readme_local(self.dir), os.path.join(self.dir, "README.markdown"))

    def test_readme_directory_ignored(self):
        self.mkdir("readme.md")
        self.write("guide.md", "g")
        self.assertEqual(find_readme_local(self.dir), os.path.join(self.dir, "guide.md"))

    def test_single_markdown_picked(self):
        self.write("guide.md", "guide")
        self.write("notes.txt", "x")
        self.assertEqual(load_local(Location.file(self.dir)).text, "guide")

    def test_folder_without_readme(self):
        self.write("a.md")
        self.write("b.md")
        with self.assertRaises(NoReadme):
            load_local(Location.file(self.dir))
        self.assertIsNone(find_readme_local(os.path.join(self.dir, "missing")))

    def test_empty_folder(self):
        with self.assertRaises(NoReadme) as cm:
            load_local(Location.file(self.mkdir("empty")))
        self.assertIsInstance(cm.exception, SourceError)

    def test_missing_file(self):
        with self.assertRaises(SourceError) as cm:
            load_local(Location.file(os.path.join(self.dir, "nope.md")))
        self.assertIn("not found", str(cm.exception))
        self.assertNotIsInstance(cm.exception, NoReadme)

    def test_too_big(self):
        p = self.write("big.md", "x" * 20)
        with mock.patch.object(sources, "MAX_BYTES", 10):
            with self.assertRaises(SourceError):
                load_local(Location.file(p))

    def test_list_local_dir(self):
        self.write("b.md")
        self.write("A.md")
        self.write("pic.png")
        self.write(".hidden.md")
        self.mkdir("zeta")
        self.mkdir("Alpha")
        self.mkdir(".git")
        self.mkdir("node_modules")
        self.mkdir("__pycache__")
        names = [(e.name, e.is_dir) for e in list_local_dir(self.dir)]
        self.assertEqual(names, [("Alpha", True), ("zeta", True), ("A.md", False), ("b.md", False)])
        entry = list_local_dir(self.dir)[0]
        self.assertEqual(entry.location, Location.file(os.path.join(self.dir, "Alpha")))
        all_names = [e.name for e in list_local_dir(self.dir, show_all=True)]
        self.assertEqual(all_names, ["Alpha", "zeta", "A.md", "b.md", "pic.png"])
        self.assertEqual(list_local_dir(os.path.join(self.dir, "missing")), [])


# ---------------------------------------------------------------------------
# HTTP and GitHub
# ---------------------------------------------------------------------------

class FakeHttp:
    """Stands in for sources.http_get: maps URLs (without query) to bytes or exceptions."""

    def __init__(self, routes):
        self.routes = routes
        self.calls = []

    def __call__(self, url, headers=None, limit=sources.MAX_BYTES):
        self.calls.append((url, headers or {}))
        if url not in self.routes:
            raise SourceError(f"Not found (404): {url}")
        value = self.routes[url]
        if isinstance(value, Exception):
            raise value
        if isinstance(value, (dict, list)):
            return json.dumps(value).encode()
        return value.encode() if isinstance(value, str) else value


API = "https://api.github.com"
RAW = "https://raw.githubusercontent.com"

TREE = [
    {"path": "README.md", "type": "blob"},
    {"path": "LICENSE", "type": "blob"},
    {"path": "docs", "type": "tree"},
    {"path": "docs/Guide.md", "type": "blob"},
    {"path": "docs/api", "type": "tree"},
    {"path": "docs/api/readme.md", "type": "blob"},
    {"path": "docs/img", "type": "tree"},
    {"path": "docs/img/a.png", "type": "blob"},
    {"path": "src", "type": "tree"},
    {"path": "src/main.py", "type": "blob"},
    {"path": "Notes", "type": "tree"},
    {"path": "Notes/z.md", "type": "blob"},
    {"path": "a.md", "type": "blob"},
    {"path": "sub", "type": "commit"},
]


def routes(**extra):
    r = {
        f"{API}/repos/o/r": {"default_branch": "trunk"},
        f"{API}/repos/o/r/git/trees/trunk?recursive=1": {"tree": TREE},
        f"{RAW}/o/r/trunk/README.md": "# Root readme",
        f"{RAW}/o/r/trunk/docs/api/readme.md": "# API",
        f"{RAW}/o/r/trunk/docs/Guide.md": "# Guide",
        f"{RAW}/o/r/trunk/LICENSE": "MIT",
    }
    r.update(extra)
    return r


class GitHubClientTest(unittest.TestCase):
    def setUp(self):
        env = mock.patch.dict(os.environ, {}, clear=False)
        env.start()
        os.environ.pop("GITHUB_TOKEN", None)
        self.addCleanup(env.stop)
        self.http = FakeHttp(routes())
        patcher = mock.patch.object(sources, "http_get", self.http)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.gh = GitHub()

    def test_default_branch_cached(self):
        self.assertEqual(self.gh.default_branch("o", "r"), "trunk")
        self.assertEqual(self.gh.default_branch("O", "R"), "trunk")
        self.assertEqual(len(self.http.calls), 1)
        self.assertEqual(self.http.calls[0][1].get("Accept"), "application/vnd.github+json")
        self.assertNotIn("Authorization", self.http.calls[0][1])

    def test_default_branch_fallback_main(self):
        self.http.routes[f"{API}/repos/o/empty"] = {}
        self.assertEqual(self.gh.default_branch("o", "empty"), "main")

    def test_token_header(self):
        gh = GitHub(token=" secret ")
        gh.default_branch("o", "r")
        self.assertEqual(self.http.calls[-1][1]["Authorization"], "Bearer secret")
        with mock.patch.dict(os.environ, {"GITHUB_TOKEN": "envtok"}):
            self.assertEqual(GitHub().token, "envtok")

    def test_resolve(self):
        self.assertEqual(self.gh.resolve(Location.github("o", "r", "", "x.md")), Location.github("o", "r", "trunk", "x.md"))
        loc = Location.github("o", "r", "v1", "x.md")
        self.assertIs(self.gh.resolve(loc), loc)
        self.assertEqual(self.http.calls[1:], [])

    def test_load_repo_root_finds_readme(self):
        doc = self.gh.load(Location.github("o", "r"))
        self.assertEqual(doc.text, "# Root readme")
        self.assertEqual(doc.location, Location.github("o", "r", "trunk", "README.md"))

    def test_load_folder_readme_case_insensitive(self):
        doc = self.gh.load(Location.github("o", "r", "", "docs/api"))
        self.assertEqual(doc.text, "# API")
        self.assertEqual(doc.location.path, "docs/api/readme.md")

    def test_load_markdown_file_skips_tree(self):
        doc = self.gh.load(Location.github("o", "r", "trunk", "docs/Guide.md"))
        self.assertEqual(doc.text, "# Guide")
        self.assertFalse(any("/git/trees/" in u for u, _ in self.http.calls))
        self.assertEqual(self.http.calls[-1][1], {})  # raw requests carry no API Accept header

    def test_load_extensionless_file(self):
        self.assertEqual(self.gh.load(Location.github("o", "r", "", "LICENSE")).text, "MIT")

    def test_load_folder_without_readme(self):
        with self.assertRaises(NoReadme) as cm:
            self.gh.load(Location.github("o", "r", "", "src"))
        self.assertIn("o/r/src", str(cm.exception))

    def test_module_load_dispatch(self):
        self.assertEqual(load(Location.github("o", "r"), self.gh).text, "# Root readme")
        self.http.routes["https://e.com/a.md"] = b"\xef\xbb\xbfweb"
        doc = load(Location.web("https://e.com/a.md"), self.gh)
        self.assertEqual((doc.text, doc.location), ("web", Location.web("https://e.com/a.md")))

    def test_build_tree(self):
        entries = self.gh.build_tree(Location.github("o", "r"))

        def shape(es):
            return [(e.name, e.is_dir, shape(e.children)) if e.is_dir else e.name for e in es]

        self.assertEqual(shape(entries), [
            ("docs", True, [("api", True, ["readme.md"]), "Guide.md"]),
            ("Notes", True, ["z.md"]),
            "a.md",
            "README.md",
        ])
        api = entries[0].children[0]
        self.assertEqual(api.location, Location.github("o", "r", "trunk", "docs/api"))
        self.assertEqual(api.children[0].location, Location.github("o", "r", "trunk", "docs/api/readme.md"))

    def test_build_tree_show_all(self):
        entries = self.gh.build_tree(Location.github("o", "r"), show_all=True)
        names = [e.name for e in entries]
        self.assertEqual(names, ["docs", "Notes", "src", "a.md", "LICENSE", "README.md"])
        docs = entries[0]
        self.assertIn("img", [c.name for c in docs.children])
        self.assertNotIn("sub", names)  # submodules are never listed

    def test_tree_cached_and_forget(self):
        root = Location.github("o", "r")
        self.gh.build_tree(root)
        self.gh.build_tree(root)
        tree_calls = lambda: sum("/git/trees/" in u for u, _ in self.http.calls)
        self.assertEqual(tree_calls(), 1)
        self.gh.forget(Location.github("O", "R", "anything"))
        self.assertEqual(self.gh._trees, {})
        self.gh.build_tree(root)
        self.assertEqual(tree_calls(), 2)

    def test_forget_only_that_repo(self):
        self.http.routes[f"{API}/repos/o/other"] = {"default_branch": "main"}
        self.http.routes[f"{API}/repos/o/other/git/trees/main?recursive=1"] = {"tree": []}
        self.gh.tree(Location.github("o", "r"))
        self.gh.tree(Location.github("o", "other"))
        self.gh.forget(Location.github("o", "r"))
        self.assertEqual(list(self.gh._trees), [("o", "other", "main")])

    def test_missing_repo_message(self):
        with self.assertRaises(SourceError) as cm:
            self.gh.load(Location.github("o", "missing"))
        msg = str(cm.exception)
        self.assertIn("o/missing", msg)
        self.assertIn("not found", msg)
        self.assertIn("token", msg)

    def test_other_errors_propagate(self):
        self.http.routes[f"{API}/repos/o/broken"] = SourceError("api.github.com answered 500 Oops")
        with self.assertRaises(SourceError) as cm:
            self.gh.default_branch("o", "broken")
        self.assertIn("500", str(cm.exception))


def _http_error(url, code, headers=None, reason="Err"):
    msg = email.message.Message()
    for k, v in (headers or {}).items():
        msg[k] = v
    return urllib.error.HTTPError(url, code, reason, msg, io.BytesIO(b""))


class HttpGetTest(unittest.TestCase):
    """Drives the real http_get with urllib.request.urlopen patched."""

    def urlopen_raising(self, exc):
        return mock.patch("urllib.request.urlopen", side_effect=exc)

    def test_rate_limit(self):
        with mock.patch.dict(os.environ, {"GITHUB_TOKEN": ""}):
            gh = GitHub()
        url = "https://api.github.com/repos/o/r"
        with self.urlopen_raising(_http_error(url, 403, {"X-RateLimit-Remaining": "0"}, "Forbidden")):
            with self.assertRaises(SourceError) as cm:
                gh.default_branch("o", "r")
        self.assertIn("rate limit", str(cm.exception))
        self.assertIn("token", str(cm.exception))

    def test_github_forbidden_without_rate_limit(self):
        url = "https://raw.githubusercontent.com/o/r/main/a.md"
        with self.urlopen_raising(_http_error(url, 403, {"X-RateLimit-Remaining": "12"})):
            with self.assertRaises(SourceError) as cm:
                http_get(url)
        self.assertIn("Private repositories", str(cm.exception))

    def test_404(self):
        url = "https://e.com/a.md"
        with self.urlopen_raising(_http_error(url, 404)):
            with self.assertRaises(SourceError) as cm:
                http_get(url)
        self.assertEqual(str(cm.exception), f"Not found (404): {url}")

    def test_404_through_github_client(self):
        with self.urlopen_raising(_http_error("https://api.github.com/repos/o/r", 404)):
            with self.assertRaises(SourceError) as cm:
                GitHub(token="t").default_branch("o", "r")
        self.assertIn("Repository o/r was not found", str(cm.exception))

    def test_other_status_and_non_github_403(self):
        with self.urlopen_raising(_http_error("https://e.com/x", 403, reason="Forbidden")):
            with self.assertRaises(SourceError) as cm:
                http_get("https://e.com/x")
        self.assertEqual(str(cm.exception), "e.com answered 403 Forbidden")

    def test_unreachable_and_timeout(self):
        with self.urlopen_raising(urllib.error.URLError("no route")):
            with self.assertRaisesRegex(SourceError, "Could not reach e.com: no route"):
                http_get("https://e.com/x")
        with self.urlopen_raising(TimeoutError()):
            with self.assertRaisesRegex(SourceError, "too long"):
                http_get("https://e.com/x")

    def test_success_headers_and_limit(self):
        resp = mock.MagicMock()
        resp.__enter__.return_value = resp
        resp.read.side_effect = lambda n: b"hello"[:n]
        with mock.patch("urllib.request.urlopen", return_value=resp) as uo:
            self.assertEqual(http_get("https://e.com/x", {"X-A": "1"}), b"hello")
            req = uo.call_args[0][0]
            self.assertEqual(req.get_header("User-agent"), sources.USER_AGENT)
            self.assertEqual(req.get_header("X-a"), "1")
            with self.assertRaisesRegex(SourceError, "larger than"):
                http_get("https://e.com/x", limit=3)


if __name__ == "__main__":
    unittest.main()
