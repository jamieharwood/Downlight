"""Tests for downlight.render (no GTK)."""

import re
import unittest

from downlight import render as render_mod
from downlight.render import ALERTS, LinkContext, Rendered, export_page, page, render
from downlight.sources import Location, absolute_href, resolve_resource

COPY_BUTTON = '<button class="copy" type="button" title="Copy">Copy</button>'


class GfmTest(unittest.TestCase):
    def test_table(self):
        body = render("| a | b |\n|---|:-:|\n| 1 | 2 |").body
        self.assertIn("<table>", body)
        self.assertIn("<th>a</th>", body)
        self.assertIn('<td style="text-align:center">2</td>', body)

    def test_strikethrough(self):
        self.assertIn("<s>gone</s>", render("~~gone~~").body)

    def test_task_list(self):
        body = render("- [x] done\n- [ ] todo").body
        self.assertIn('class="contains-task-list"', body)
        self.assertEqual(body.count('type="checkbox"'), 2)
        self.assertEqual(body.count('checked="checked"'), 1)
        self.assertEqual(body.count('disabled="disabled"'), 2)

    def test_footnotes(self):
        body = render("Text[^1].\n\n[^1]: The note.").body
        self.assertIn('class="footnote-ref"', body)
        self.assertIn('<section class="footnotes">', body)
        self.assertIn("The note.", body)

    def test_definition_list(self):
        self.assertIn("<dt>Term</dt>", render("Term\n: definition").body)

    def test_autolink(self):
        self.assertIn('<a href="https://example.com">', render("see https://example.com now").body)

    def test_front_matter_table(self):
        body = render("---\ntitle: Hello <b>\nauthor: 'Me'\n---\n# Doc").body
        self.assertIn('<table class="front-matter">', body)
        self.assertIn("<th>title</th><th>author</th>", body)
        self.assertIn("<td>Hello &lt;b&gt;</td><td>Me</td>", body)
        self.assertNotIn("---", body)

    def test_front_matter_not_key_value_is_pre(self):
        body = render("---\n- a list\n- of items\n---\ntext").body
        self.assertIn('<pre class="front-matter"><code>- a list', body)


class AlertTest(unittest.TestCase):
    def test_all_kinds_marker_alone(self):
        for kind, label in ALERTS.items():
            with self.subTest(kind=kind):
                body = render(f"> [!{kind.upper()}]\n> Body text").body
                self.assertIn(f'<div class="alert alert-{kind}"><p class="alert-title">', body)
                self.assertIn(f"{label}</p>", body)
                self.assertIn("<p>Body text</p>", body)
                self.assertNotIn("[!", body)
                self.assertNotIn("<blockquote>", body)
                self.assertTrue(body.rstrip().endswith("</div>"))

    def test_marker_followed_by_text(self):
        for kind in ALERTS:
            with self.subTest(kind=kind):
                body = render(f"> [!{kind.upper()}] Inline text").body
                self.assertIn(f"alert-{kind}", body)
                self.assertIn("<p>Inline text</p>", body)

    def test_lowercase_marker(self):
        self.assertIn("alert-note", render("> [!note]\n> x").body)

    def test_plain_blockquote_untouched(self):
        body = render("> just a quote").body
        self.assertIn("<blockquote>", body)
        self.assertNotIn("alert", body)

    def test_unknown_marker_is_plain(self):
        self.assertIn("<blockquote>", render("> [!DANGER]\n> x").body)

    def test_nested_blockquote_kept(self):
        body = render("> [!WARNING]\n> outer\n>\n> > inner\n>\n> after").body
        self.assertEqual(body.count("<blockquote>"), 1)
        self.assertEqual(body.count("</blockquote>"), 1)
        self.assertEqual(body.count("</div>"), 1)
        self.assertLess(body.index("</blockquote>"), body.index("<p>after</p>"))
        self.assertLess(body.index("<p>after</p>"), body.index("</div>"))

    def test_two_alerts(self):
        body = render("> [!NOTE]\n> a\n\n> [!TIP]\n> b").body
        self.assertIn("alert-note", body)
        self.assertIn("alert-tip", body)
        self.assertEqual(body.count("</div>"), 2)


class EmojiTest(unittest.TestCase):
    def test_known_and_unknown(self):
        body = render("Hi :rocket: :+1: :not_an_emoji:").body
        self.assertIn("🚀", body)
        self.assertIn("👍", body)
        self.assertIn(":not_an_emoji:", body)

    def test_not_in_code(self):
        self.assertIn("<code>:rocket:</code>", render("`:rocket:`").body)

    def test_time_not_mangled(self):
        self.assertIn("12:30:45", render("at 12:30:45").body)


class CodeTest(unittest.TestCase):
    def test_fenced_code_highlighted(self):
        body = render("```python\nprint('<x>')\n```").body
        self.assertIn('<div class="code-block">', body)
        self.assertIn('<span class="code-lang">python</span>', body)
        self.assertIn(COPY_BUTTON, body)
        self.assertIn('<pre class="highlight"><code>', body)
        self.assertIn('<span class="nb">print</span>', body)
        self.assertNotIn("<x>", body)

    def test_alias(self):
        self.assertIn('<span class="', render("```py\nimport os\n```").body.split("<code>", 1)[1])

    def test_unknown_language_escaped(self):
        body = render("```nosuchlang\n<b>&amp;</b>\n```").body
        self.assertIn('<span class="code-lang">nosuchlang</span>', body)
        self.assertIn("<code>&lt;b&gt;&amp;amp;&lt;/b&gt;\n</code>", body)
        self.assertIn(COPY_BUTTON, body)

    def test_no_language_plain_text(self):
        body = render("```\nhello <world>\n```").body
        self.assertIn('<span class="code-lang"></span>', body)
        self.assertIn("hello &lt;world&gt;", body)

    def test_indented_code(self):
        self.assertIn("&lt;tag&gt;", render("    <tag>\n").body)

    def test_mermaid(self):
        r = render("```mermaid\ngraph TD; A-->B\n```")
        self.assertIn('<pre class="mermaid">graph TD; A--&gt;B\n</pre>', r.body)
        self.assertTrue(r.has_mermaid)
        self.assertNotIn(COPY_BUTTON, r.body)
        self.assertFalse(render("text").has_mermaid)


class MathTest(unittest.TestCase):
    def test_math_fence(self):
        r = render("```math\nx < y\n```")
        self.assertIn('<div class="math block">x &lt; y\n</div>', r.body)
        self.assertTrue(r.has_math)

    def test_inline_dollar(self):
        r = render("Area $a+b$ here")
        self.assertIn('<span class="math inline">a+b</span>', r.body)
        self.assertTrue(r.has_math)

    def test_block_dollar(self):
        r = render("$$\nx^2\n$$")
        self.assertRegex(r.body, r'<div class="math block">\s*x\^2\s*</div>')
        self.assertTrue(r.has_math)

    def test_inline_double_dollar(self):
        r = render("so $$e=mc^2$$ ok")
        self.assertIn("math", r.body)
        self.assertTrue(r.has_math)

    def test_money_not_math(self):
        for text in ("$5 and $6", "It costs $5 and $10 later", "price: $ 3 $"):
            with self.subTest(text=text):
                r = render(text)
                self.assertFalse(r.has_math)
                self.assertNotIn("math", r.body)

    def test_plain_has_no_math(self):
        self.assertFalse(render("# Title\n\ntext").has_math)


class OutlineTest(unittest.TestCase):
    def test_levels_ids_titles(self):
        r = render("# Hello **world** `x` [link](u)\n\n## Two :rocket:\n\n### *Three*\n\n## Two :rocket:")
        self.assertEqual([(h.level, h.title, h.anchor) for h in r.outline], [
            (1, "Hello world x link", "hello-world-x-link"),
            (2, "Two 🚀", "two-rocket"),
            (3, "Three", "three"),
            (2, "Two 🚀", "two-rocket-1"),
        ])
        self.assertIn('<h1 id="hello-world-x-link">', r.body)
        self.assertIn('<h2 id="two-rocket-1">', r.body)
        self.assertIn('class="header-anchor" href="#two-rocket"', r.body)

    def test_image_in_heading(self):
        self.assertEqual(render("## ![logo](l.png) Name").outline[0].title, "logo Name")

    def test_setext_heading(self):
        r = render("Big\n===\n\nSmall\n-----")
        self.assertEqual([(h.level, h.title) for h in r.outline], [(1, "Big"), (2, "Small")])

    def test_title_is_first_h1(self):
        self.assertEqual(render("## Intro\n\n# Real Title\n\n# Second").title, "Real Title")

    def test_title_falls_back_to_first_heading(self):
        self.assertEqual(render("## Only h2\n### h3").title, "Only h2")
        self.assertEqual(render("no headings").title, "")

    def test_title_keeps_literal_underscores(self):
        # 2*3*4 is emphasis in CommonMark (2<em>3</em>4), so its visible text is "234".
        self.assertEqual(render("# use_the_force and 2*3*4").outline[0].title, "use_the_force and 234")


class LinkRewriteTest(unittest.TestCase):
    ctx = LinkContext(resolve_href=lambda h: "H:" + h, resolve_src=lambda s: "S:" + s)

    def test_markdown_links_and_images(self):
        body = render("[a](x.md) ![i](p.png)", self.ctx).body
        self.assertIn('<a href="H:x.md">a</a>', body)
        self.assertIn('src="S:p.png"', body)
        self.assertIn('loading="lazy"', body)

    def test_raw_html(self):
        body = render('<img src="q.png" alt=x> <a href="y.md">y</a>\n\n<div><img src=\'z.png\'></div>\n\n'
                      '<video poster="v.jpg"></video>', self.ctx).body
        self.assertIn('<img src="S:q.png" alt=x>', body)
        self.assertIn('<a href="H:y.md">y</a>', body)
        self.assertIn("<img src='S:z.png'>", body)
        self.assertIn('poster="S:v.jpg"', body)

    def test_raw_html_entities_round_trip(self):
        seen = []
        ctx = LinkContext(resolve_href=lambda h: seen.append(h) or h)
        body = render('<a href="a.md?x=1&amp;y=2">z</a>', ctx).body
        self.assertEqual(seen, ["a.md?x=1&y=2"])
        self.assertIn('href="a.md?x=1&amp;y=2"', body)

    def test_default_context_is_identity(self):
        self.assertIn('<a href="x.md">', render("[a](x.md)").body)

    def test_with_real_github_resolvers(self):
        doc = Location.github("o", "r", "", "docs/a.md")
        ctx = LinkContext(resolve_href=lambda h: absolute_href(doc, h), resolve_src=lambda s: resolve_resource(doc, s))
        body = render("# T\n\n[b](b.md#s) [root](/README.md) [m](mailto:x@y.z)\n\n![x](img/a b.png)\n\n"
                      "![y](<img/a b.png>)", ctx).body
        self.assertIn('href="https://github.com/o/r/blob/HEAD/docs/b.md#s"', body)
        self.assertIn('href="https://github.com/o/r/blob/HEAD/README.md"', body)
        self.assertIn('href="mailto:x@y.z"', body)
        self.assertIn('href="#t"', body)  # heading permalinks stay on-page
        self.assertIn('src="https://raw.githubusercontent.com/o/r/HEAD/docs/img/a%20b.png"', body)


class PageTest(unittest.TestCase):
    def test_raw_script_passed_through(self):
        r = render("<script>alert(1)</script>")
        self.assertIn("<script>alert(1)</script>", r.body)

    def test_csp_and_nonce(self):
        html = page(render("# Hi\n\n<script>alert(1)</script>"), theme="dark", base="file:///tmp/a.md", restore_y=12.5)
        m = re.search(r'<meta http-equiv="Content-Security-Policy" content="([^"]*)">', html)
        self.assertIsNotNone(m)
        csp = m.group(1)
        self.assertIn("default-src 'none'", csp)
        self.assertIn("object-src 'none'", csp)
        nonce = re.search(r"script-src 'nonce-([A-Za-z0-9_-]+)'", csp).group(1)
        self.assertNotIn("'unsafe-inline'", csp.split("script-src", 1)[1])
        nonced = re.findall(r'<script nonce="([^"]+)">', html)
        self.assertEqual(nonced, [nonce])
        self.assertIn('"restoreY": 12.5', html)
        self.assertIn('"theme": "dark"', html)
        self.assertIn('<html data-theme="dark">', html)
        self.assertIn('<base href="file:///tmp/a.md">', html)
        self.assertIn("<title>Hi</title>", html)
        # the document's own script has no nonce, so the CSP blocks it
        self.assertIn("<script>alert(1)</script>", html)

    def test_nonce_changes(self):
        r = render("x")
        get = lambda h: re.search(r"'nonce-([^']+)'", h).group(1)
        self.assertNotEqual(get(page(r)), get(page(r)))

    def test_title_escaped_and_fallback(self):
        self.assertIn("<title>Downlight</title>", page(render("text")))
        self.assertIn("<title>a &lt; b</title>", page(render("text"), title="a < b"))

    def test_vendor_scripts_only_when_bundled(self):
        r = render("$a+b$\n\n```mermaid\nA\n```")
        html = page(r)
        has_katex = render_mod.vendor_available("katex")
        has_mermaid = render_mod.vendor_available("mermaid")
        self.assertEqual("katex.min.js" in html, has_katex)
        self.assertEqual("mermaid.min.js" in html, has_mermaid)

    def test_for_export(self):
        html = page(render("# Hi"), for_export=True)
        self.assertNotIn("Content-Security-Policy", html)
        self.assertNotIn("<script", html)
        self.assertNotIn("DOWNLIGHT", html)
        self.assertIn('<article class="markdown-body">', html)
        self.assertIn("<style>", html)

    def test_pygments_css(self):
        css = render_mod.pygments_css()
        self.assertIn(':root[data-theme="light"] .highlight', css)
        self.assertIn(':root[data-theme="dark"] .highlight', css)

    def test_export_page(self):
        body = render("```python\nx = 1\n```").body
        self.assertIn(COPY_BUTTON, body)
        out = export_page(body, theme="dark", title="My <Doc>")
        self.assertNotIn(COPY_BUTTON, out)
        self.assertIn("script-src 'none'", out)  # the document's own raw HTML must not run
        self.assertNotIn("<script", out)
        self.assertIn("<title>My &lt;Doc&gt;</title>", out)
        self.assertIn('<html data-theme="dark">', out)
        self.assertIn('<span class="code-lang">python</span>', out)

    def test_rendered_defaults(self):
        r = Rendered("<p>x</p>")
        self.assertEqual((r.outline, r.title, r.has_math, r.has_mermaid), ([], "", False, False))


if __name__ == "__main__":
    unittest.main()
