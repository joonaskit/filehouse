"""The icon theme where no platform theme chose one.

Qt picks a platform theme by `XDG_CURRENT_DESKTOP`: on Plasma it loads KDE's, which
reads the icon theme from kdeglobals, and on GNOME its own. Under a desktop it does
not know (Niri, Sway, Hyprland) there is none, and Qt's icon theme is `hicolor`,
which has almost none of the named icons the app asks for: every button and list
row is then empty. This chooses one as Plasma or GNOME would have.
"""

import os
from pathlib import Path

from gi.repository import Gio, GLib
from PySide6.QtGui import QIcon

# Themes that hold application icons only, and a name for no theme at all
_NO_THEME = {"", "hicolor"}
# Where none is chosen anywhere, or the chosen one lacks an icon: the first installed
_DEFAULTS = ("breeze", "Adwaita")
_GNOME_SCHEMA = "org.gnome.desktop.interface"


def _kde_choice():
    """The icon theme in Plasma's settings, the user's before the system's, or None."""
    home = os.environ.get("XDG_CONFIG_HOME") or os.path.join(GLib.get_home_dir(), ".config")
    system = os.environ.get("XDG_CONFIG_DIRS") or "/etc/xdg"
    for folder in [home, *system.split(":")]:
        if not folder:
            continue
        settings = GLib.KeyFile()
        try:
            settings.load_from_file(os.path.join(folder, "kdeglobals"), GLib.KeyFileFlags.NONE)
            name = settings.get_string("Icons", "Theme").strip()
        except GLib.Error:
            continue
        if name:
            return name
    return None


def _gnome_choice():
    """The icon theme in GNOME's settings, or None where its schema is not installed."""
    source = Gio.SettingsSchemaSource.get_default()
    if source is None or source.lookup(_GNOME_SCHEMA, True) is None:
        return None
    return Gio.Settings.new(_GNOME_SCHEMA).get_string("icon-theme") or None


def _installed(name):
    return any(
        (Path(folder) / name / "index.theme").is_file()
        for folder in QIcon.themeSearchPaths()
        if not folder.startswith(":")
    )


def choose(kde=_kde_choice, gnome=_gnome_choice):
    """Set the icon theme, and a fallback for the icons it lacks, unless the platform
    theme already did. Call once the QApplication exists and before any icon is made.
    Returns the theme set, or None when it was left as it was."""
    if QIcon.themeName() not in _NO_THEME:
        return None
    chosen = next(
        (name for name in (kde(), gnome(), *_DEFAULTS) if name and _installed(name)), None
    )
    if chosen is None:
        return None
    QIcon.setThemeName(chosen)
    # A theme that inherits nothing useful (or Adwaita, which is symbolic icons now)
    # lacks some names: Breeze has them, as it does on Plasma
    if QIcon.fallbackThemeName() in _NO_THEME:
        fallback = next((name for name in _DEFAULTS if name != chosen and _installed(name)), None)
        if fallback:
            QIcon.setFallbackThemeName(fallback)
    return chosen
