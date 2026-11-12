"""The icon theme where no platform theme chose one (Niri, Sway)."""

import pytest
from PySide6.QtGui import QIcon

from filehouse.integration import icon_theme


@pytest.fixture
def icons(tmp_path, qapp):
    """A folder of icon themes Qt searches, and Qt's choices put back afterwards."""
    saved = (QIcon.themeName(), QIcon.fallbackThemeName(), QIcon.themeSearchPaths())
    QIcon.setThemeSearchPaths([str(tmp_path)])
    QIcon.setThemeName("hicolor")
    QIcon.setFallbackThemeName("hicolor")

    def install(*names):
        for name in names:
            (tmp_path / name).mkdir()
            (tmp_path / name / "index.theme").write_text(f"[Icon Theme]\nName={name}\n")

    yield install
    QIcon.setThemeSearchPaths(saved[2])
    QIcon.setThemeName(saved[0])
    QIcon.setFallbackThemeName(saved[1])


def test_plasma_choice_comes_first(icons):
    icons("Papirus-Dark", "Adwaita", "breeze")
    assert icon_theme.choose(kde=lambda: "Papirus-Dark", gnome=lambda: "Adwaita") == "Papirus-Dark"
    assert QIcon.themeName() == "Papirus-Dark"
    assert QIcon.fallbackThemeName() == "breeze"


def test_gnome_choice_without_plasma(icons):
    icons("Yaru", "breeze")
    assert icon_theme.choose(kde=lambda: None, gnome=lambda: "Yaru") == "Yaru"


def test_a_theme_not_installed_is_passed_over(icons):
    icons("Adwaita")
    assert icon_theme.choose(kde=lambda: "Papirus", gnome=lambda: None) == "Adwaita"
    assert QIcon.fallbackThemeName() == "hicolor"


def test_nothing_installed_leaves_it(icons):
    assert icon_theme.choose(kde=lambda: "Papirus", gnome=lambda: None) is None
    assert QIcon.themeName() == "hicolor"


def test_a_platform_theme_choice_is_kept(icons):
    icons("Papirus", "breeze")
    QIcon.setThemeName("breeze")
    assert icon_theme.choose(kde=lambda: "Papirus", gnome=lambda: None) is None
    assert QIcon.themeName() == "breeze"


def test_kdeglobals_is_read(tmp_path, monkeypatch):
    user = tmp_path / "user"
    user.mkdir()
    (user / "kdeglobals").write_text("[KDE]\nAnimationDurationFactor=1\n")
    system = tmp_path / "system"
    system.mkdir()
    (system / "kdeglobals").write_text("[Icons]\nTheme=Papirus-Dark\n")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(user))
    monkeypatch.setenv("XDG_CONFIG_DIRS", str(system))
    assert icon_theme._kde_choice() == "Papirus-Dark"
    (user / "kdeglobals").write_text("[Icons]\nTheme=breeze-dark\n")
    assert icon_theme._kde_choice() == "breeze-dark"
