"""Night Reading: colours with no green or blue, and the page markup that carries the filter."""

import re
import unittest

from downlight import night
from downlight.render import Rendered, export_page, page

RGB = re.compile(r"rgba?\((\d+),(\d+),(\d+)")


class PaletteTest(unittest.TestCase):
    def test_no_green_or_blue_in_any_colour(self):
        for dim in (0.2, 0.7, 1.0):
            for name, value in night.palette(dim).items():
                r, g, b = (int(x) for x in RGB.match(value).groups())
                self.assertEqual((g, b), (0, 0), f"{name} = {value} at {dim}")

    def test_chrome_css_has_no_green_or_blue(self):
        for modern in (True, False):
            css = night.chrome_css(0.7, modern)
            for r, g, b in RGB.findall(css):
                self.assertEqual((g, b), ("0", "0"), css)

    def test_css_form_follows_libadwaita(self):
        self.assertIn("--window-bg-color: rgb(0,0,0);", night.chrome_css(0.7, True))
        self.assertIn("@define-color window_bg_color rgb(0,0,0);", night.chrome_css(0.7, False))

    def test_brightness_is_clamped(self):
        self.assertEqual(night.clamp_dim(5), night.MAX_DIM)
        self.assertEqual(night.clamp_dim(0), night.MIN_DIM)
        self.assertEqual(night.clamp_dim("nonsense"), night.DEFAULT_DIM)
        self.assertEqual(night.red(1.0), "rgb(255,0,0)")
        self.assertEqual(night.red(0.5), "rgb(128,0,0)")


class NightPageTest(unittest.TestCase):
    def setUp(self):
        self.rendered = Rendered("<p>Hello</p>", title="Hi")

    def test_night_page_is_dark_with_filter(self):
        html = page(self.rendered, theme="night", night_dim=0.45)
        self.assertIn('data-theme="dark" data-night="" style="--night-dim:0.45"', html)
        self.assertIn('<div class="night-filter" aria-hidden="true"></div>', html)
        self.assertIn('"theme": "night"', html)

    def test_day_pages_have_no_night_attribute(self):
        for theme in ("light", "dark"):
            tag = page(self.rendered, theme=theme).split("<head>")[0]
            self.assertIn(f'data-theme="{theme}"', tag)
            self.assertNotIn("data-night", tag)

    def test_night_dim_is_clamped_in_markup(self):
        self.assertIn("--night-dim:0.20", page(self.rendered, theme="night", night_dim=0.01))

    def test_export_never_carries_the_filter(self):
        html = export_page("<p>Hello</p>", theme="night", title="Hi")
        tag, body = html.split("<head>")[0], html.split("</head>")[1]
        self.assertIn('data-theme="dark"', tag)
        self.assertNotIn("data-night", tag)
        self.assertNotIn("night-filter", body)

    def test_print_uses_light_colours(self):
        html = page(self.rendered, theme="night")
        print_css = html[html.index("@media print {\n  :root"):]
        self.assertIn("--bg: #ffffff", print_css)
        self.assertIn(".night-filter { display: none !important; }", print_css)


if __name__ == "__main__":
    unittest.main()
