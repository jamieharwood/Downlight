"""Night Reading: red-on-black colours that leave dark-adapted eyes alone.

Rod cells barely respond to deep red light, so the whole app is drawn with no green or blue at
all. ``chrome_css`` recolours the GTK/libadwaita interface; the document page has its own rules
in ``downlight.css`` (``:root[data-night]``). Nothing here imports GTK, so it can be unit-tested.
"""

MIN_DIM, MAX_DIM, DEFAULT_DIM = 0.2, 1.0, 0.7

def clamp_dim(value) -> float:
    try:
        value = float(value)
    except (TypeError, ValueError):
        return DEFAULT_DIM
    return min(MAX_DIM, max(MIN_DIM, value))


def red(dim: float, share: float = 1.0) -> str:
    """Pure red at ``dim`` brightness (times ``share``): green and blue are always zero."""
    level = round(255 * clamp_dim(dim) * share)
    return f"rgb({level},0,0)"


def red_alpha(dim: float, alpha: float) -> str:
    level = round(255 * clamp_dim(dim))
    return f"rgba({level},0,0,{alpha})"


def palette(dim: float) -> dict[str, str]:
    """libadwaita's named colours for Night Reading."""
    fg = red(dim)
    black, near_black = "rgb(0,0,0)", red(dim, 0.06)
    shade = "rgba(0,0,0,0.6)"
    return {
        "window_bg_color": black, "window_fg_color": fg,
        "view_bg_color": black, "view_fg_color": fg,
        "headerbar_bg_color": near_black, "headerbar_fg_color": fg,
        "headerbar_border_color": fg, "headerbar_backdrop_color": black, "headerbar_shade_color": shade,
        "headerbar_darker_shade_color": shade,
        "sidebar_bg_color": near_black, "sidebar_fg_color": fg, "sidebar_backdrop_color": near_black,
        "sidebar_shade_color": shade, "sidebar_border_color": red_alpha(dim, 0.25),
        "secondary_sidebar_bg_color": black, "secondary_sidebar_fg_color": fg,
        "secondary_sidebar_backdrop_color": black, "secondary_sidebar_shade_color": shade,
        "secondary_sidebar_border_color": red_alpha(dim, 0.25),
        "card_bg_color": red_alpha(dim, 0.07), "card_fg_color": fg, "card_shade_color": shade,
        "dialog_bg_color": near_black, "dialog_fg_color": fg,
        "popover_bg_color": near_black, "popover_fg_color": fg, "popover_shade_color": shade,
        "thumbnail_bg_color": near_black, "thumbnail_fg_color": fg,
        "accent_color": fg, "accent_bg_color": red(dim, 0.75), "accent_fg_color": black,
        "destructive_color": fg, "destructive_bg_color": red(dim, 0.75), "destructive_fg_color": black,
        "success_color": fg, "success_bg_color": red(dim, 0.75), "success_fg_color": black,
        "warning_color": fg, "warning_bg_color": red(dim, 0.75), "warning_fg_color": black,
        "error_color": fg, "error_bg_color": red(dim, 0.75), "error_fg_color": black,
        "shade_color": shade, "scrollbar_outline_color": "rgba(0,0,0,0.5)",
        "borders": red_alpha(dim, 0.2),
    }


def chrome_css(dim: float, css_variables: bool) -> str:
    """GTK CSS for the app's own interface.

    libadwaita 1.6 and later read CSS variables (``--window-bg-color``); 1.5 reads
    ``@define-color``. ``css_variables`` picks the form this libadwaita understands.
    """
    colours = palette(dim)
    if css_variables:
        body = "".join(f"  --{name.replace('_', '-')}: {value};\n" for name, value in colours.items())
        head = f":root {{\n{body}}}\n"
    else:
        head = "".join(f"@define-color {name} {value};\n" for name, value in colours.items())
    fg, dark = red(dim), red(dim, 0.08)
    # Widgets libadwaita draws in fixed white or grey, whatever the palette says.
    return head + f"""
tooltip, tooltip.background, .osd, toast {{ background-color: {dark}; color: {fg}; }}
switch > slider {{ background-color: {red(dim, 0.85)}; }}
switch:checked {{ background-color: {red(dim, 0.45)}; }}
selection, text selection {{ background-color: {red_alpha(dim, 0.35)}; color: {fg}; }}
text, textview text {{ caret-color: {fg}; }}
separator, paned > separator {{ background-color: {red_alpha(dim, 0.2)}; }}
tabbar .box {{ box-shadow: inset 0 -1px {red_alpha(dim, 0.2)}; }}
.sidebar-pane, .content-pane {{ border-color: {red_alpha(dim, 0.2)}; box-shadow: none; }}
.top-bar, .bottom-bar, headerbar, tabbar, toolbarview > revealer > windowhandle {{ box-shadow: none; }}
"""
