"""Maps the shell's theme to Qt: palette, font, sizes, icons and a stylesheet.

Colours and fonts go through `QPalette` and `QFont`. The stylesheet is for
shapes: rounded groups, cards, rows and menus.
"""

import math
from functools import cache
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontDatabase,
    QIcon,
    QPainter,
    QPainterPath,
    QPalette,
    QPixmap,
    QRegion,
)
from PySide6.QtWidgets import QApplication, QStyle

from filehouse import APP_ID
from filehouse.integration import blur
from filehouse.integration import theme as theme_reader

BASE_FONT_PX = 13
# The space a tab leaves to its right and below, unscaled, and the close button's
# distance from the tab's right edge
TAB_GAP = 4
TAB_CLOSE_INSET = 8
# Between a segmented choice's well and its buttons (the settings' Dark or Light)
SEGMENT_PADDING = 3

# How much of a tile its glyph fills, and how strong the tile's own colour is
_GLYPH_SHARE = 0.56
_TILE_ALPHA = 0.20

# The kinds of widget a platform theme may give a font of its own
_CLASS_FONTS = (
    "QAbstractItemView",
    "QHeaderView",
    "QListView",
    "QTreeView",
    "QToolButton",
    "QPushButton",
    "QCheckBox",
    "QRadioButton",
    "QComboBox",
    "QStatusBar",
    "QLabel",
    "QLineEdit",
    "QMenu",
    "QMenuBar",
    "QMessageBox",
    "QTipLabel",
    "QDockWidget",
    "QGroupBox",
)

# The theme in use. Complete defaults until apply() runs, so sizes work in tests.
_theme = theme_reader.merge(theme_reader.DEFAULTS, {})
# Whether the glass has the desktop blurred behind it: asked as a theme is applied
_blurred = False
# Goes up each time a theme is applied
generation = 0


class _Themed(QObject):
    # A theme was applied while the app runs: whatever holds an icon or a colour
    # made from the old one has to make it again
    changed = Signal()


themed = _Themed()


def px(size):
    """An unscaled pixel size at the user's UI scale."""
    return theme_reader.scaled(_theme, size)


# How much room the lists and the sidebar take. Chosen at the start (it is set before
# apply() and the widgets read it as they are made, like the scale), not a setting of the
# theme: the shell has none. Unscaled pixels, like every size here
DENSITIES = ("comfortable", "compact")
_DENSITY_SIZES = {
    "comfortable": {
        "row_padding": 6,
        "list_icon": 28,
        "grid_icon": 64,
        "grid_width": 116,
        "grid_height": 112,
        "grid_spacing": 4,
        "sidebar_row": 42,
        "sidebar_heading": 36,
        "sidebar_icon": 28,
        # Height of a button in the toolbar's groups: icon buttons and breadcrumbs alike
        "control_height": 36,
        # Space between a toolbar group's edge and its buttons
        "group_padding": 4,
        # Height of a button that stands alone, like Open in the details card
        "button_height": 40,
        "tab_padding": 6,
        "menu_padding": 8,
        "card_margin": 16,
        "card_spacing": 12,
        "row_spacing": 10,
        "permissions_spacing": 14,
        "job_padding": 6,
    },
    "compact": {
        "row_padding": 3,
        "list_icon": 20,
        "grid_icon": 48,
        "grid_width": 84,
        "grid_height": 84,
        "grid_spacing": 2,
        "sidebar_row": 32,
        "sidebar_heading": 28,
        "sidebar_icon": 20,
        "control_height": 30,
        "group_padding": 3,
        "button_height": 32,
        "tab_padding": 4,
        "menu_padding": 5,
        "card_margin": 12,
        "card_spacing": 8,
        "row_spacing": 6,
        "permissions_spacing": 9,
        "job_padding": 3,
    },
}
_density = "comfortable"


def set_density(name):
    """Use a density from now on: before apply() and before any widget is made."""
    global _density
    _density = name if name in _DENSITY_SIZES else "comfortable"


def dense(key):
    """A size that depends on the density, unscaled; `px()` it where it is used."""
    return _DENSITY_SIZES[_density][key]


def font_px(size):
    """An unscaled font size in pixels at the user's font and UI scale."""
    return theme_reader.font_scaled(_theme, size)


def color(name):
    return QColor(_theme["colors"][name])


# The window's layers, as the shell's own windows are built (its clipboard history, for
# one): the window is the theme's `surface`, not its `background`, which is pitch black
# in the dark scheme and harsh behind a whole window. What lies on the window is that
# colour with a little of the text colour mixed in, so the light scheme follows by itself.
_LAYERS = {"window": 0.0, "card": 0.04, "raised": 0.10}
# The hairline around a card: it is what sets a card apart from the window
_CARD_BORDER = 0.06


def layer(name):
    """The colour of one of the window's layers: "window", the "card"s on it (sidebar,
    details, toolbar groups, menus) or the "raised" controls on a card. On glass they
    are translucent: the window is the glass, the others white tints that let it through."""
    if glass():
        return _glass(name)
    base, text, share = color("surface"), color("textPrimary"), _LAYERS[name]
    return QColor(
        round(base.red() + (text.red() - base.red()) * share),
        round(base.green() + (text.green() - base.green()) * share),
        round(base.blue() + (text.blue() - base.blue()) * share),
    )


# The glass style (the shell's `docs/GLASS.md`): frosted glass, white on light and
# smoked on dark, with the desktop blurred behind it. The values are the shell's
# (`services/Theme.qml`), as `appearance.py` has its schemes: the window is its menus'
# glass, at their opacity, and the light on the glass is its `GlassSurface`'s.
_GLASS_OPACITY = 0.8
# Without a blur behind, the glass is more solid, and a neutral grey on light, so the
# text stays readable over a sharp background
_GLASS_FILL = {
    ("light", True): (0.975, 0.975, 0.98),
    ("light", False): (0.91, 0.91, 0.92),
    ("dark", True): (0.10, 0.10, 0.12),
    ("dark", False): (0.09, 0.09, 0.11),
}
# White at these opacities, light and dark: much fainter on dark, where it would glare
_GLASS_WHITE = {
    "card": (0.5, 0.07),
    "raised": (0.78, 0.13),
    # A sheen lit from above, fading out before the middle
    "sheen": (0.38, 0.035),
    "sheenLow": (0.06, 0.02),
    # The rim, brightest along the top, and the softer band inside it
    "rimTop": (0.95, 0.3),
    "rimSide": (0.22, 0.06),
    "rimBottom": (0.6, 0.14),
    "bandTop": (0.3, 0.06),
    "bandBottom": (0.18, 0.04),
}


def glass():
    """Whether the glass style is in use (chosen in the settings, `appearance`)."""
    return _theme.get("style") == "glass"


def _light_scheme():
    return _theme.get("scheme") == "light"


def _glass(name):
    """A colour of the glass: a layer, or the light on it (`_GLASS_WHITE`)."""
    light = _light_scheme()
    if name == "window":
        alpha = _GLASS_OPACITY if _blurred else _GLASS_OPACITY + (1 - _GLASS_OPACITY) * 0.6
        return QColor.fromRgbF(*_GLASS_FILL[("light" if light else "dark", _blurred)], alpha)
    if name == "hairline":
        # What parts the glass from the background: dark on light, light on dark
        return QColor.fromRgbF(0, 0, 0, 0.09) if light else QColor.fromRgbF(1, 1, 1, 0.1)
    on_light, on_dark = _GLASS_WHITE[name]
    return QColor.fromRgbF(1, 1, 1, on_light if light else on_dark)


def glass_light():
    """The light on a body of glass, as colours to paint with: the sheen's top and
    bottom, the rim's top, sides and bottom, and the band's top and bottom."""
    names = ("sheen", "sheenLow", "rimTop", "rimSide", "rimBottom", "bandTop", "bandBottom")
    return {name: _glass(name) for name in names}


def _over(top, bottom):
    """`top` painted over `bottom`."""
    alpha = top.alphaF() + bottom.alphaF() * (1 - top.alphaF())
    if alpha <= 0:
        return QColor(0, 0, 0, 0)

    def mix(a, b):
        return (a * top.alphaF() + b * bottom.alphaF() * (1 - top.alphaF())) / alpha

    return QColor.fromRgbF(
        mix(top.redF(), bottom.redF()),
        mix(top.greenF(), bottom.greenF()),
        mix(top.blueF(), bottom.blueF()),
        alpha,
    )


def _solid(name):
    """A layer as it shows over the window, and the window over the theme's surface:
    opaque, for what is drawn with no glass under it (the palette's tooltips and the
    popups of a combo box)."""
    window = _over(layer("window"), color("surface"))
    return window if name == "window" else _over(layer(name), window)


def _css(colour):
    return _rgba(colour, round(colour.alphaF(), 3))


def _sheen(fill):
    """A stylesheet background of `fill` with the glass's sheen over it."""
    light = glass_light()
    top, low = (_css(_over(light[name], fill)) for name in ("sheen", "sheenLow"))
    return (
        f"qlineargradient(x1: 0, y1: 0, x2: 0, y2: 1, stop: 0 {top}, "
        f"stop: 0.45 {_css(fill)}, stop: 1 {low})"
    )


def palette_color(name):
    """One of the theme's eight decoration colours: "green", "blue", "orange", …"""
    return QColor(_theme["colors"]["palette"][name])


def radius(name):
    """`small`, `medium` or `large`, in pixels. Follows the shell's corner roundness."""
    return px(_theme["radius"][name])


def radius_within(name, height):
    """A radius for something `height` unscaled pixels tall: never more than half of it.
    A stylesheet draws square corners when the radius doesn't fit, so with the shell
    set to "Round" a low button would lose its corners altogether."""
    return min(radius(name), px(height) // 2)


def overlay(alpha):
    """The text colour at `alpha`: for hover, dividers and the like.
    From the text colour, not white, so it works on a light background too."""
    return _rgba(color("textPrimary"), alpha)


_DIVIDER = 0.10
# From the left edge of a toolbar group to the text of its first breadcrumb, besides the
# group's padding: the group's border, the button's padding and the style's own margin
_CRUMB_TEXT_INSET = 12


def divider_color():
    """The line between columns, as a colour to paint with: `overlay` for a stylesheet."""
    colour = color("textPrimary")
    colour.setAlphaF(_DIVIDER)
    return colour


def tint(name, alpha):
    """A theme colour at `alpha`, for a stylesheet."""
    return _rgba(color(name), alpha)


def _rgba(colour, alpha):
    return f"rgba({colour.red()}, {colour.green()}, {colour.blue()}, {alpha})"


def apply(app, theme, live=False):
    """Style the whole application. Call before creating any window.

    With `live`, the app is already running with an earlier theme: colours and corner
    radii change at once, but the scales and the fonts stay as they are, because sizes
    and fonts are fixed in the widgets when they are made. Returns whether anything
    changed; `themed.changed` is emitted when it did."""
    global _theme, _blurred, generation
    if live:
        theme = {**theme, "scale": _theme["scale"], "fonts": _theme["fonts"]}
        if theme == _theme:
            return False
    _theme = theme
    _blurred = glass() and blur.available()
    generation += 1
    app.setPalette(_palette())
    font = _font()
    app.setFont(font)
    app.setStyleSheet(_stylesheet())
    # The desktop's platform theme gives some kinds of widget a font of its own (Plasma's
    # system font, in points), which would win over the app's font for exactly the lists,
    # the toolbar and the status bar: they are told to use the shell's too. After the
    # style sheet, which is a new style, and a new style makes Qt read the platform's again
    for name in _CLASS_FONTS:
        app.setFont(font, name)
    app.styleHints().setShowShortcutsInContextMenus(True)
    for widget in app.topLevelWidgets():
        if widget.property("translucent") and widget.isVisible():
            _blur_behind(widget)
    if live:
        themed.changed.emit()
    return True


def translucent(widget, rounded=False):
    """Make a window that can be glass: call before it is first shown, since a window
    is made opaque or not once. It is filled with the window's layer (opaque in the
    solid style), and on glass the desktop is blurred behind it: all of it, or with
    `rounded` inside the corners of a menu, which draws its own background."""
    widget.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    widget.setProperty("translucent", True)
    widget.setProperty("rounded", rounded)
    widget.installEventFilter(_blur_follower())


class _BlurFollower(QObject):
    """Fills a translucent window, and blurs behind it as it is shown or resized while
    on glass."""

    def eventFilter(self, watched, event):
        kind = event.type()
        if kind in (QEvent.Type.Show, QEvent.Type.Resize) and watched.isVisible():
            _blur_behind(watched)
        elif kind == QEvent.Type.Paint and not watched.property("rounded"):
            # Before the window paints and its children do. Not a stylesheet background,
            # which Qt paints twice in a translucent window: once for the window, once
            # for the widget
            painter = QPainter(watched)
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
            painter.fillRect(event.rect(), layer("window"))
            painter.end()
        return False


@cache
def _blur_follower():
    return _BlurFollower(QApplication.instance())


def _blur_behind(widget):
    if not widget.property("rounded"):
        blur.behind(widget, _blurred)
        return
    path = QPainterPath()
    path.addRoundedRect(QRectF(widget.rect()), radius("large"), radius("large"))
    blur.behind(widget, _blurred, QRegion(path.toFillPolygon().toPolygon()))


# Icons
#
# Drawn once, as ordinary pixmaps in the sizes the app uses. (A custom icon engine
# would follow the theme by itself, but Qt can outlive Python at exit and then
# calls into an engine that is gone.) Icons are made after apply(), and
# `generation` tells caches when the theme they were made for is no longer in use.

_ICON_SIZES = (16, 20, 24, 28, 32, 48, 64, 128)
# A one-colour icon is for a button or a menu entry: the largest it is shown, unscaled
_GLYPH_LARGEST = 24
# Glyphs the icon themes in use do not have (Breeze has no lightning bolt), by the
# name a theme would give one: a theme that has it wins
_OWN_ICONS = Path(__file__).with_name("icons")


def _sizes(largest):
    """The sizes an icon needs that is shown no larger than `largest` pixels. Each one
    is a search of the icon theme and a drawing of its own, and a window has some
    seventy icons: the sizes nothing asks for were most of the time a start took."""
    needed = []
    for side in _ICON_SIZES:
        needed.append(side)
        # Qt makes a larger one smaller, never a smaller one larger
        if side >= largest:
            break
    return needed


# The icon names the app asks for are Breeze's, and other themes have some of these
# icons under another name: Adwaita, the theme of GNOME and of a session without a
# desktop (niri, Sway), has a "view-grid" and no "view-list-icons". Asked for when the
# theme has none of the names given, the symbolic one first.
_ALIASES = {
    "archive-extract": ("package-x-generic",),
    "archive-insert": ("package-x-generic",),
    "document-export": ("go-jump", "document-send"),
    "documentinfo": ("dialog-information",),
    "edit-clear-history": ("edit-clear-all",),
    "edit-copy-path": ("edit-copy",),
    "edit-duplicate": ("edit-copy",),
    "edit-entry": ("document-edit",),
    "edit-link": ("insert-link",),
    "edit-rename": ("document-edit",),
    "edit-select-invert": ("selection-mode", "edit-select"),
    "object-locked": ("changes-prevent",),
    "transform-move": ("go-jump",),
    "trash-empty": ("user-trash-full", "edit-clear-all"),
    "view-hidden": ("view-reveal",),
    "view-list-details": ("view-list",),
    "view-list-icons": ("view-grid",),
    "view-preview": ("document-print-preview",),
    "view-private": ("view-conceal",),
    "view-right-close": ("sidebar-show-right",),
    "view-sort": ("view-sort-ascending",),
    "view-split-left-right": ("view-dual",),
}


def _aliases(names):
    found = []
    for name in names:
        for alias in _ALIASES.get(name.removesuffix("-symbolic"), ()):
            for candidate in (alias + "-symbolic", alias):
                if candidate not in found:
                    found.append(candidate)
    return found


def _theme_icon(names):
    for name in (*names, *_aliases(names)):
        if QIcon.hasThemeIcon(name):
            return QIcon.fromTheme(name)
    for name in names:
        own = _OWN_ICONS / f"{name}.svg"
        if own.is_file():
            return QIcon(str(own))
    return QIcon()


def _tinted(source, side, colour):
    """`source` at `side` pixels with every pixel in `colour`, keeping its shape."""
    pixmap = source.pixmap(QSize(side, side))
    if pixmap.isNull():
        return pixmap
    painter = QPainter(pixmap)
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
    painter.fillRect(pixmap.rect(), colour)
    painter.end()
    return pixmap


def _glyph(source, side, colour):
    return _tinted(source, side, colour)


def _tile(source, side, colour):
    pixmap = QPixmap(side, side)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    back = QColor(colour)
    back.setAlphaF(_TILE_ALPHA)
    painter.setBrush(back)
    corner = side * 0.28
    painter.drawRoundedRect(QRectF(0, 0, side, side), corner, corner)
    inner = round(side * _GLYPH_SHARE)
    glyph = _tinted(source, inner, colour)
    if not glyph.isNull():
        painter.drawPixmap((side - inner) // 2, (side - inner) // 2, glyph)
    painter.end()
    return pixmap


def _build(draw, names, colour, sizes):
    source = _theme_icon(names)
    made = QIcon()
    for mode, shade in ((QIcon.Mode.Normal, colour), (QIcon.Mode.Disabled, color("textTertiary"))):
        for side in sizes:
            pixmap = draw(source, side, shade)
            if not pixmap.isNull():
                made.addPixmap(pixmap, mode)
    return made


def app_icon():
    """The app's own icon, for its windows and the tray: the lighthouse `install.sh`
    puts in the user's icons under the app's name, or the icon theme's file manager
    where that was not run."""
    return QIcon.fromTheme(APP_ID if QIcon.hasThemeIcon(APP_ID) else "system-file-manager")


def icon(*names, colour="textPrimary", menu=False):
    """A one-colour icon: the first of `names` the icon theme has, in a theme colour.
    `colour` is a name from the theme's colours. For buttons and menus: it is not
    made in the sizes a list or a preview would ask for, and with `menu` only in the
    one size a menu shows it at."""
    if menu:
        sizes = (QApplication.style().pixelMetric(QStyle.PixelMetric.PM_SmallIconSize),)
    else:
        sizes = _sizes(px(_GLYPH_LARGEST))
    return _build(_glyph, names, color(colour), sizes)


def tile(*names, colour, side=None):
    """An icon on a rounded tile, both in one of the palette colours ("green", "blue", …).
    `side` is the one size it is shown at, unscaled, for a tile with only one: without
    it the tile is made in every size."""
    if side is None:
        sizes = _ICON_SIZES
    else:
        # A tile is made of the screen's own pixels, and a dense screen has more of them
        # to the size: Qt asks for the larger one there, and does not make one larger
        sizes = sorted({px(side), math.ceil(px(side) * _pixel_ratio())})
    return _build(_tile, names, palette_color(colour), sizes)


def _pixel_ratio():
    # Of the densest screen there is
    return QApplication.instance().devicePixelRatio()


# Palette, font, stylesheet


def _palette():
    palette = QPalette()
    roles = {
        QPalette.ColorRole.WindowText: "textPrimary",
        QPalette.ColorRole.Text: "textPrimary",
        QPalette.ColorRole.ButtonText: "textPrimary",
        QPalette.ColorRole.ToolTipText: "textPrimary",
        QPalette.ColorRole.PlaceholderText: "textSecondary",
        QPalette.ColorRole.Highlight: "accent",
        QPalette.ColorRole.HighlightedText: "onAccent",
        QPalette.ColorRole.Link: "accent",
    }
    for role, name in roles.items():
        palette.setColor(role, color(name))
    layers = {
        QPalette.ColorRole.Window: "window",
        QPalette.ColorRole.Base: "window",
        QPalette.ColorRole.AlternateBase: "card",
        QPalette.ColorRole.Button: "raised",
        QPalette.ColorRole.ToolTipBase: "raised",
    }
    for role, name in layers.items():
        palette.setColor(role, _solid(name))
    for role in (
        QPalette.ColorRole.WindowText,
        QPalette.ColorRole.Text,
        QPalette.ColorRole.ButtonText,
    ):
        palette.setColor(QPalette.ColorGroup.Disabled, role, color("textTertiary"))
    return palette


def _font():
    installed = set(QFontDatabase.families())
    font = QFontDatabase.systemFont(QFontDatabase.SystemFont.GeneralFont)
    for family in _theme["fonts"]["families"]:
        if family in installed:
            font = QFont(family)
            break
    font.setPixelSize(theme_reader.font_scaled(_theme, BASE_FONT_PX))
    return font


def fixed_font():
    """The system's fixed-width font at the theme's size: for permissions and the like."""
    return _fixed_font(generation)


@cache
def _fixed_font(_theme_generation):
    font = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
    font.setPixelSize(theme_reader.font_scaled(_theme, BASE_FONT_PX - 1))
    return font


def _stylesheet():
    colors = _theme["colors"]
    small, medium, large = radius("small"), radius("medium"), radius("large")
    hover, pressed, divider = overlay(0.08), overlay(0.14), overlay(_DIVIDER)
    selected = tint("accent", 0.22)
    window, card, raised = (_css(layer(name)) for name in ("window", "card", "raised"))
    card_border = overlay(_CARD_BORDER)
    # What is drawn on a card, and what a card is drawn with: on glass, lit from above
    card_fill, bar, menu, menu_border = card, window, card, divider
    if glass():
        card_border = menu_border = _css(_glass("hairline"))
        card_fill, bar, menu = _sheen(layer("card")), "transparent", _sheen(layer("window"))
    small_font = theme_reader.font_scaled(_theme, 11)
    control, group = dense("control_height"), dense("group_padding")
    tab_padding, menu_padding = px(dense("tab_padding")), px(dense("menu_padding"))
    return f"""
        QToolBar {{
            border: none; spacing: {px(8)}px; padding: {px(8)}px;
            background: {bar};
        }}

        /* The rounded groups in the toolbar, the sidebar and the details card */
        #group, #card {{
            background: {card_fill}; border: 1px solid {card_border}; border-radius: {large}px;
        }}
        #group {{ border-radius: {radius_within("large", control + 2 * group)}px; }}
        #group QToolButton {{
            border-radius: {radius_within("medium", control)}px; padding: {px(7)}px;
        }}

        QToolButton {{
            border: none; border-radius: {small}px; padding: {px(5)}px;
            background: transparent;
        }}
        QToolButton:hover {{ background: {hover}; }}
        QToolButton:pressed {{ background: {pressed}; }}
        QToolButton:checked {{ background: {raised}; }}

        QLineEdit {{
            border: 1px solid {divider}; border-radius: {medium}px;
            padding: {px(4)}px {px(8)}px; background: {raised};
        }}
        QLineEdit:focus {{ border-color: {colors["accent"]}; }}

        QTreeView, QListView {{ border: none; outline: none; background: transparent; }}
        QTreeView::item {{ padding: {px(dense("row_padding"))}px {px(6)}px; border: none; }}
        QTreeView::item:hover, QListView::item:hover {{ background: {hover}; }}
        QTreeView::item:selected, QListView::item:selected {{
            background: {selected}; color: {colors["textPrimary"]};
        }}
        QTreeView::item:first, QTreeView::item:only-one {{
            border-top-left-radius: {medium}px; border-bottom-left-radius: {medium}px;
        }}
        QTreeView::item:last, QTreeView::item:only-one {{
            border-top-right-radius: {medium}px; border-bottom-right-radius: {medium}px;
        }}
        QListView::item {{ border-radius: {medium}px; padding: {px(4)}px; }}

        /* The list has a border around it, as the cards beside it have. A list beside
           another one: the active one has the accent colour */
        #pane {{
            border: 1px solid {card_border}; border-radius: {large}px; padding: {px(2)}px;
        }}
        #pane[split="true"][active="true"] {{ border-color: {colors["accent"]}; }}

        QTabBar {{ background: transparent; }}
        QTabBar::tab {{
            padding: {tab_padding}px {px(12)}px; margin: 0 {px(TAB_GAP)}px {px(TAB_GAP)}px 0;
            border: 1px solid transparent; background: transparent;
            border-radius: {radius_within("medium", control)}px;
            color: {colors["textSecondary"]};
        }}
        QTabBar::tab:hover {{ background: {hover}; }}
        QTabBar::tab:selected {{
            background: {card}; border-color: {card_border}; color: {colors["textPrimary"]};
        }}

        /* The settings' tabs: pills over a rounded card, as the menus' items. Not the
           window's tabs, which are cards themselves */
        #settingsTabs::pane {{
            border: 1px solid {card_border}; border-radius: {large}px; background: {card_fill};
            top: -1px;
        }}
        #settingsTabs > QTabBar::tab {{
            padding: {tab_padding}px {px(14)}px; margin: 0 {px(2)}px {px(6)}px 0;
            border: none; border-radius: {radius_within("medium", control)}px;
            background: transparent; color: {colors["textSecondary"]};
        }}
        #settingsTabs > QTabBar::tab:hover {{ background: {hover}; }}
        #settingsTabs > QTabBar::tab:selected {{
            background: {selected}; color: {colors["textPrimary"]};
        }}
        #settingsPage {{ background: transparent; }}
        #heading {{
            color: {colors["textSecondary"]}; font-size: {small_font}px; font-weight: 600;
        }}

        /* One of a few choices, as the shell has them: buttons in a rounded well, the
           one chosen raised. The well's corners are its buttons' and the padding, so
           the two are round about one centre */
        #segments {{
            background: {overlay(0.05)};
            border-radius: {radius_within("medium", control) + px(SEGMENT_PADDING)}px;
        }}
        #segments QPushButton {{
            border: none; background: transparent;
            border-radius: {radius_within("medium", control)}px;
            padding: {px(5)}px {px(12)}px;
        }}
        #segments QPushButton:hover {{ background: {hover}; }}
        #segments QPushButton:checked {{ background: {overlay(0.12)}; font-weight: 600; }}

        #sidebar {{
            padding: {px(8)}px; background: {card_fill}; border: 1px solid {card_border};
            border-radius: {large}px;
        }}
        QListWidget#sidebar::item {{ padding: 0 {px(6)}px; border-radius: {medium}px; }}
        QListWidget#sidebar::item:disabled {{ color: {colors["textSecondary"]}; }}

        QHeaderView {{ background: transparent; }}
        QHeaderView::section {{
            border: none; border-right: 1px solid {divider};
            padding: {px(6)}px {px(6)}px; background: {overlay(0.05)};
            color: {colors["textSecondary"]}; font-size: {small_font}px;
        }}
        /* The ends of the header follow the corners of the list's card, and its first text
           is in line with the first text of the path bar above it */
        QHeaderView::section:first {{
            border-top-left-radius: {large}px; padding-left: {px(group + _CRUMB_TEXT_INSET)}px;
        }}
        QHeaderView::section:last {{ border-top-right-radius: {large}px; }}
        QHeaderView::section:hover {{ background: {hover}; }}
        QHeaderView::section:pressed {{ background: {pressed}; }}
        QSplitter::handle {{ background: transparent; }}

        /* The details card */
        #secondary {{ color: {colors["textSecondary"]}; font-size: {small_font}px; }}
        #divider {{ background: {divider}; border: none; }}
        #card QPushButton {{
            border: none; border-radius: {radius_within("large", dense("button_height"))}px;
            padding: 0 {px(10)}px; background: {raised};
        }}
        #card QPushButton:hover {{ background: {hover}; }}
        #card QPushButton:pressed {{ background: {pressed}; }}

        QMenu {{
            background: {_css(_solid("card"))}; border: 1px solid {divider};
            border-radius: {large}px; padding: {px(6)}px;
        }}
        /* A menu with its corners shown, and on glass the desktop blurred behind it */
        QMenu[translucent="true"] {{ background: {menu}; border-color: {menu_border}; }}
        QMenu::item {{
            padding: {menu_padding}px {px(14)}px; border-radius: {medium}px; margin: 0 {px(2)}px;
        }}
        QMenu::item:selected {{ background: {hover}; color: {colors["textPrimary"]}; }}
        /* What is switched on: the menu draws no tick of its own with this style */
        QMenu::item:checked {{ background: {selected}; color: {colors["textPrimary"]}; }}
        QMenu::item:checked:selected {{ background: {tint("accent", 0.34)}; }}
        QMenu::item:disabled {{ color: {colors["textTertiary"]}; }}
        QMenu::icon {{ padding-left: {px(10)}px; }}
        QMenu::separator {{ height: 1px; background: {divider}; margin: {px(6)}px {px(8)}px; }}

        QScrollBar:vertical {{ background: transparent; width: {px(10)}px; margin: {px(2)}px; }}
        QScrollBar:horizontal {{ background: transparent; height: {px(10)}px; margin: {px(2)}px; }}
        QScrollBar::handle {{ background: {pressed}; border-radius: {px(3)}px; }}
        QScrollBar::handle:vertical {{ min-height: {px(28)}px; }}
        QScrollBar::handle:horizontal {{ min-width: {px(28)}px; }}
        QScrollBar::handle:hover {{ background: {overlay(0.3)}; }}
        QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
        QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}

        QStatusBar, QStatusBar QLabel {{ color: {colors["textSecondary"]}; }}
        QStatusBar QLabel {{ padding: 0 {px(8)}px; }}
        QStatusBar::item {{ border: none; }}
        #jobStatus {{ border-radius: {radius_within("small", 24)}px; padding: 0; }}
        #operations {{ border-top: 1px solid {divider}; }}
        #operationsHeader {{ border-radius: 0; padding: {px(6)}px {px(10)}px; }}
        QProgressBar {{
            border: none; border-radius: {px(3)}px; background: {raised};
        }}
        QProgressBar::chunk {{ border-radius: {px(3)}px; background: {colors["accent"]}; }}
    """
