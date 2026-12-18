"""Markdown to HTML, GitHub-flavoured.

Tables, strikethrough, autolinks, task lists, footnotes, definition lists, front matter,
heading anchors, GitHub alerts (``> [!NOTE]``), syntax highlighting (Pygments), math
(KaTeX, when bundled) and Mermaid diagrams (when bundled).

No GTK here: :func:`render` returns the body HTML and the outline, :func:`page` wraps it in
a complete document with styles and the (nonce-protected) page script.
"""

from __future__ import annotations

import html
import json
import os
import re
import secrets
from dataclasses import dataclass, field
from typing import Callable

from markdown_it import MarkdownIt
from markdown_it.token import Token
from mdit_py_plugins.anchors import anchors_plugin
from mdit_py_plugins.deflist import deflist_plugin
from mdit_py_plugins.dollarmath import dollarmath_plugin
from mdit_py_plugins.footnote import footnote_plugin
from mdit_py_plugins.front_matter import front_matter_plugin
from mdit_py_plugins.tasklists import tasklists_plugin
from pygments import highlight as pyg_highlight
from pygments.formatters import HtmlFormatter
from pygments.lexers import get_lexer_by_name, guess_lexer
from pygments.util import ClassNotFound

ASSETS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")
VENDOR = os.path.join(ASSETS, "vendor")

ALERTS = {
    "note": "Note", "tip": "Tip", "important": "Important", "warning": "Warning", "caution": "Caution",
}
_ALERT_RE = re.compile(r"^\[!(NOTE|TIP|IMPORTANT|WARNING|CAUTION)\]\s*", re.I)
_HTML_SRC_RE = re.compile(r"""(<(?:img|source|video|audio)\b[^>]*?\s(?:src|poster)\s*=\s*)(["'])(.*?)\2""", re.I | re.S)
_HTML_HREF_RE = re.compile(r"""(<a\b[^>]*?\shref\s*=\s*)(["'])(.*?)\2""", re.I | re.S)

EMOJI = {
    "smile": "😄", "laughing": "😆", "blush": "😊", "heart": "❤️", "+1": "👍", "thumbsup": "👍",
    "-1": "👎", "thumbsdown": "👎", "tada": "🎉", "rocket": "🚀", "warning": "⚠️", "bug": "🐛",
    "sparkles": "✨", "fire": "🔥", "star": "⭐", "white_check_mark": "✅", "x": "❌",
    "heavy_check_mark": "✔️", "memo": "📝", "bulb": "💡", "construction": "🚧", "lock": "🔒",
    "eyes": "👀", "wave": "👋", "zap": "⚡", "book": "📖", "books": "📚", "wrench": "🔧",
    "hammer": "🔨", "gear": "⚙️", "package": "📦", "link": "🔗", "pushpin": "📌", "question": "❓",
    "exclamation": "❗", "information_source": "ℹ️", "no_entry": "⛔", "stop_sign": "🛑",
    "computer": "💻", "penguin": "🐧", "moon": "🌙", "sunny": "☀️", "earth_africa": "🌍",
    "100": "💯", "ok_hand": "👌", "clap": "👏", "pray": "🙏", "thinking": "🤔", "muscle": "💪",
    "art": "🎨", "lipstick": "💄", "recycle": "♻️", "arrow_right": "➡️", "arrow_left": "⬅️",
    "arrow_up": "⬆️", "arrow_down": "⬇️", "heavy_plus_sign": "➕", "heavy_minus_sign": "➖",
    "chart_with_upwards_trend": "📈", "calendar": "📆", "clock": "🕐", "mag": "🔍", "key": "🔑",
    "globe_with_meridians": "🌐", "speech_balloon": "💬", "mailbox": "📫", "email": "📧",
    "telescope": "🔭", "coffee": "☕", "beer": "🍺", "pizza": "🍕", "snake": "🐍", "whale": "🐳", "crab": "🦀",
}
_EMOJI_RE = re.compile(r":([a-z0-9_+-]+):")


@dataclass
class Heading:
    level: int
    title: str
    anchor: str


@dataclass
class Rendered:
    body: str
    outline: list[Heading] = field(default_factory=list)
    title: str = ""
    has_math: bool = False
    has_mermaid: bool = False


@dataclass
class LinkContext:
    """How to turn relative links and image sources into absolute URLs for the current document."""
    resolve_href: Callable[[str], str] = lambda h: h
    resolve_src: Callable[[str], str] = lambda s: s


def _has_linkify() -> bool:
    try:
        import linkify_it  # noqa: F401
        return True
    except ImportError:
        return False


# ---------------------------------------------------------------------------
# Highlighting
# ---------------------------------------------------------------------------

_FORMATTER = HtmlFormatter(nowrap=True)
_LANG_ALIASES = {"sh": "bash", "shell": "bash", "zsh": "bash", "console": "console", "yml": "yaml",
                 "js": "javascript", "ts": "typescript", "py": "python", "rb": "ruby", "kt": "kotlin",
                 "rs": "rust", "golang": "go", "dockerfile": "docker", "jsonc": "json", "md": "markdown"}


def _highlight(code: str, lang: str, _attrs) -> str:
    lang = (lang or "").strip().split()[0].lower() if lang else ""
    if lang == "mermaid":
        return f'<pre class="mermaid">{html.escape(code)}</pre>'
    if lang in ("math", "latex-math", "katex"):
        return f'<div class="math block">{html.escape(code)}</div>'
    lexer = None
    if lang:
        try:
            lexer = get_lexer_by_name(_LANG_ALIASES.get(lang, lang), stripnl=False)
        except ClassNotFound:
            lexer = None
    elif 0 < len(code) < 20000:
        try:
            guessed = guess_lexer(code, stripnl=False)
            if getattr(guessed, "analyse_text", None) and guessed.name not in ("Text only", "Text output"):
                lexer = guessed if guessed.analyse_text(code) >= 0.3 else None
        except ClassNotFound:
            lexer = None
    body = pyg_highlight(code, lexer, _FORMATTER) if lexer else html.escape(code)
    label = html.escape(lang) if lang else ""
    return (f'<div class="code-block"><div class="code-head"><span class="code-lang">{label}</span>'
            f'<button class="copy" type="button" title="Copy">Copy</button></div>'
            f'<pre class="highlight"><code>{body}</code></pre></div>')


# ---------------------------------------------------------------------------
# Token post-processing
# ---------------------------------------------------------------------------

def _rewrite_links(tokens: list[Token], ctx: LinkContext) -> None:
    def fix_html(content: str) -> str:
        content = _HTML_SRC_RE.sub(lambda m: m.group(1) + m.group(2) + html.escape(ctx.resolve_src(html.unescape(m.group(3)))) + m.group(2), content)
        return _HTML_HREF_RE.sub(lambda m: m.group(1) + m.group(2) + html.escape(ctx.resolve_href(html.unescape(m.group(3)))) + m.group(2), content)

    def walk(toks: list[Token]) -> None:
        for t in toks:
            if t.type == "link_open":
                href = t.attrGet("href")
                if href is not None:
                    t.attrSet("href", ctx.resolve_href(str(href)))
            elif t.type == "image":
                src = t.attrGet("src")
                if src is not None:
                    t.attrSet("src", ctx.resolve_src(str(src)))
                t.attrSet("loading", "lazy")
            elif t.type in ("html_inline", "html_block"):
                t.content = fix_html(t.content)
            elif t.type == "text" and ":" in t.content:
                t.content = _EMOJI_RE.sub(lambda m: EMOJI.get(m.group(1), m.group(0)), t.content)
            if t.children:
                walk(t.children)
    walk(tokens)


def _mark_alerts(tokens: list[Token]) -> None:
    for i, tok in enumerate(tokens):
        if tok.type != "blockquote_open":
            continue
        if i + 2 >= len(tokens) or tokens[i + 1].type != "paragraph_open" or tokens[i + 2].type != "inline":
            continue
        inline = tokens[i + 2]
        m = _ALERT_RE.match(inline.content)
        if not m:
            continue
        kind = m.group(1).lower()
        tok.meta["alert"] = kind
        inline.content = inline.content[m.end():]
        children = inline.children or []
        if children and children[0].type == "text":
            first = children[0]
            first.content = _ALERT_RE.sub("", first.content, count=1)
            # "[!NOTE]" alone on its line is followed by a softbreak we don't want
            if not first.content and len(children) > 1 and children[1].type in ("softbreak", "hardbreak"):
                del children[1]
        depth = 0
        for j in range(i, len(tokens)):
            if tokens[j].type == "blockquote_open":
                depth += 1
            elif tokens[j].type == "blockquote_close":
                depth -= 1
                if depth == 0:
                    tokens[j].meta["alert"] = kind
                    break


_ALERT_ICONS = {
    "note": "ℹ️", "tip": "💡", "important": "📣", "warning": "⚠️", "caution": "🛑",
}


def _render_blockquote_open(self, tokens, idx, options, env):
    kind = tokens[idx].meta.get("alert")
    if kind:
        return (f'<div class="alert alert-{kind}"><p class="alert-title">'
                f'<span class="alert-icon">{_ALERT_ICONS[kind]}</span>{ALERTS[kind]}</p>\n')
    return self.renderToken(tokens, idx, options, env)


def _render_blockquote_close(self, tokens, idx, options, env):
    if tokens[idx].meta.get("alert"):
        return "</div>\n"
    return self.renderToken(tokens, idx, options, env)


def _render_front_matter(self, tokens, idx, options, env):
    content = tokens[idx].content
    rows = []
    for line in content.splitlines():
        m = re.match(r"^([A-Za-z0-9_.-]+)\s*:\s*(.*)$", line)
        if not m:
            rows = None
            break
        rows.append((m.group(1), m.group(2).strip().strip("'\"")))
    if rows:
        head = "".join(f"<th>{html.escape(k)}</th>" for k, _ in rows)
        cells = "".join(f"<td>{html.escape(v)}</td>" for _, v in rows)
        return f'<table class="front-matter"><thead><tr>{head}</tr></thead><tbody><tr>{cells}</tr></tbody></table>\n'
    return f'<pre class="front-matter"><code>{html.escape(content)}</code></pre>\n'


def _render_fence(self, tokens, idx, options, env):
    tok = tokens[idx]
    return _highlight(tok.content, tok.info, None) + "\n"


def build_parser() -> MarkdownIt:
    md = MarkdownIt("commonmark", {"html": True, "linkify": _has_linkify(), "highlight": _highlight})
    md.enable(["table", "strikethrough"])
    if _has_linkify():
        md.enable("linkify")
    md.use(front_matter_plugin)
    md.use(footnote_plugin)
    md.use(deflist_plugin)
    md.use(tasklists_plugin, enabled=False)
    md.use(dollarmath_plugin, allow_space=False, allow_digits=False, double_inline=True,
           renderer=lambda c, o: html.escape(c))
    md.use(anchors_plugin, min_level=1, max_level=6, permalink=True, permalinkSymbol="#", permalinkBefore=True)
    md.add_render_rule("blockquote_open", _render_blockquote_open)
    md.add_render_rule("blockquote_close", _render_blockquote_close)
    md.add_render_rule("front_matter", _render_front_matter)
    md.add_render_rule("fence", _render_fence)
    return md


_PARSER: MarkdownIt | None = None


def render(text: str, ctx: LinkContext | None = None) -> Rendered:
    global _PARSER
    if _PARSER is None:
        _PARSER = build_parser()
    md = _PARSER
    ctx = ctx or LinkContext()
    env: dict = {}
    tokens = md.parse(text, env)
    _mark_alerts(tokens)
    _rewrite_links(tokens, ctx)
    outline: list[Heading] = []
    for i, tok in enumerate(tokens):
        if tok.type == "heading_open" and i + 1 < len(tokens):
            inline = tokens[i + 1]
            parts = [c.content for c in (inline.children or [])
                     if c.type in ("text", "code_inline", "math_inline", "image")]
            title = " ".join("".join(parts).split()) if inline.children else inline.content.strip()
            outline.append(Heading(int(tok.tag[1]), title, str(tok.attrGet("id") or "")))
    body = md.renderer.render(tokens, md.options, env)
    types = {t.type for t in tokens}
    has_math = bool(types & {"math_block", "math_block_label", "amsmath"}) or 'class="math ' in body
    has_mermaid = 'class="mermaid"' in body
    title = next((h.title for h in outline if h.level == 1), outline[0].title if outline else "")
    return Rendered(body, outline, title, has_math, has_mermaid)


# ---------------------------------------------------------------------------
# Page
# ---------------------------------------------------------------------------

def _read_asset(name: str) -> str:
    with open(os.path.join(ASSETS, name), encoding="utf-8") as fh:
        return fh.read()


_PYGMENTS_CSS: str | None = None


def pygments_css() -> str:
    global _PYGMENTS_CSS
    if _PYGMENTS_CSS is None:
        light = HtmlFormatter(style="default").get_style_defs(':root[data-theme="light"] .highlight')
        try:
            dark_fmt = HtmlFormatter(style="github-dark")
        except ClassNotFound:
            dark_fmt = HtmlFormatter(style="monokai")
        dark = dark_fmt.get_style_defs(':root[data-theme="dark"] .highlight')
        # Paper is white whatever the screen shows, so printing always uses the light colours.
        printed = HtmlFormatter(style="default").get_style_defs(':root[data-theme] .highlight')
        # The block background comes from our own stylesheet.
        strip = re.compile(r"^.*\.highlight \{ background: [^}]*\}\s*$", re.M)
        _PYGMENTS_CSS = (strip.sub("", light) + "\n" + strip.sub("", dark) +
                         "\n@media print {\n" + strip.sub("", printed) + "\n}\n")
    return _PYGMENTS_CSS


def vendor_available(name: str) -> bool:
    return os.path.isdir(os.path.join(VENDOR, name))


def page(rendered: Rendered, *, theme: str = "light", base: str = "", restore_y: float = 0,
         title: str = "", for_export: bool = False, extra_css: str = "", night_dim: float = 0.7) -> str:
    """A complete HTML document for the WebView (or, with ``for_export``, a standalone file).

    ``theme`` is "light", "dark" or "night" (Night Reading: the dark page seen through a red filter).
    """
    night = theme == "night" and not for_export
    if theme == "night":
        theme = "dark"
    nonce = secrets.token_urlsafe(16)
    css = _read_asset("downlight.css") + "\n" + pygments_css() + "\n" + extra_css
    head = ['<meta charset="utf-8">']
    scripts = []
    if not for_export:
        head.insert(0, (
            '<meta http-equiv="Content-Security-Policy" content="'
            "default-src 'none'; img-src * data: blob: file:; media-src * data: file:; "
            "style-src 'unsafe-inline' downlight:; font-src downlight: data:; "
            f"script-src 'nonce-{nonce}' downlight:; frame-src 'none'; object-src 'none'; form-action 'none'"
            '">'))
        if rendered.has_math and vendor_available("katex"):
            head.append('<link rel="stylesheet" href="downlight://vendor/katex/katex.min.css">')
            scripts.append('<script src="downlight://vendor/katex/katex.min.js"></script>')
        if rendered.has_mermaid and vendor_available("mermaid"):
            scripts.append('<script src="downlight://vendor/mermaid/mermaid.min.js"></script>')
        config = json.dumps({"restoreY": restore_y, "theme": "night" if night else theme})
        scripts.append(f'<script nonce="{nonce}">window.DOWNLIGHT={config};\n{_read_asset("downlight.js")}</script>')
    if base:
        head.append(f'<base href="{html.escape(base)}">')
    head.append(f"<title>{html.escape(title or rendered.title or 'Downlight')}</title>")
    head.append(f"<style>{css}</style>")
    attrs = f'data-theme="{theme}"'
    if night:
        attrs += f' data-night="" style="--night-dim:{min(1.0, max(0.2, float(night_dim))):.2f}"'
    # The night filter sits over everything and multiplies by red, so no green or blue light gets out.
    overlay = "" if for_export else '<div class="night-filter" aria-hidden="true"></div>'
    return (f'<!DOCTYPE html>\n<html {attrs}><head>{"".join(head)}</head>'
            f'<body><article class="markdown-body">{rendered.body}</article>{overlay}{"".join(scripts)}'
            '</body></html>')


def export_page(article_html: str, *, theme: str, title: str) -> str:
    """A standalone HTML file from the live article (math and diagrams already drawn)."""
    extra = ""
    katex_css = os.path.join(VENDOR, "katex", "katex.min.css")
    if 'class="katex' in article_html and os.path.exists(katex_css):
        with open(katex_css, encoding="utf-8") as fh:
            extra = re.sub(r"@font-face\{[^}]*\}", "", fh.read())
    shell = Rendered(article_html, title=title)
    theme = "dark" if theme == "night" else theme  # an exported file never carries the red filter
    out = page(shell, theme=theme, title=title, for_export=True, extra_css=extra)
    # The document's own raw HTML may hold scripts; an exported file must not run them.
    out = out.replace('<meta charset="utf-8">', '<meta charset="utf-8"><meta http-equiv="Content-Security-Policy" '
                      'content="script-src \'none\'; object-src \'none\'; frame-src \'none\'">', 1)
    return out.replace('<button class="copy" type="button" title="Copy">Copy</button>', "")
