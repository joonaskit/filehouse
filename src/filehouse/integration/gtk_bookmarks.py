"""The GTK bookmarks: the favourites of Files (Nautilus), of GTK's file dialogs and of the
GTK file chooser portal, in `$XDG_CONFIG_HOME/gtk-3.0/bookmarks` (GTK 4 reads the same
file).

One bookmark a line: its URI, and after a space the name it was given, if it was given
one. The order of the lines is the order of the list. There are no system items and no
notes, so unlike KDE's places file this one can be made here when it is not there.

The same methods as `places.PlacesFile`, so `Favourites` can use either. A bookmark's id
is its URI: a URI is in the list once.
"""

import logging
import os
import tempfile
from urllib.parse import unquote, urlsplit

from gi.repository import GLib

from filehouse.integration.places import DEFAULT_ICON, Place

log = logging.getLogger(__name__)


def default_path():
    return os.path.join(GLib.get_user_config_dir(), "gtk-3.0", "bookmarks")


def _parse(line):
    """(uri, title) of a line, title "" when it has none; None for a blank line."""
    uri, _, title = line.strip().partition(" ")
    return (uri, title.strip()) if uri else None


def _line(uri, title):
    return f"{uri} {title}" if title else uri


def _base_name(uri):
    path = unquote(urlsplit(uri).path).rstrip("/")
    return os.path.basename(path)


class GtkBookmarks:
    def __init__(self, path=None):
        self.path = path or default_path()

    @property
    def exists(self):
        """Whether bookmarks can be kept: the file is there, or it can be made."""
        if os.path.isfile(self.path):
            return os.access(self.path, os.W_OK)
        if os.path.lexists(self.path):
            return False
        # The nearest folder that is there must let the rest be made in it
        folder = os.path.dirname(self.path)
        while not os.path.lexists(folder):
            parent = os.path.dirname(folder)
            if parent == folder:
                return False
            folder = parent
        return os.path.isdir(folder) and os.access(folder, os.W_OK | os.X_OK)

    def read(self):
        """The bookmarks in the order of the file: none when there is no file yet, None
        when it cannot be read."""
        lines = self._load()
        if lines is None:
            return None
        return [Place(id=uri, uri=uri, title=title, icon=DEFAULT_ICON) for uri, title in lines]

    # Changes. Each reads the file, changes it and writes it again; whether it did

    def add(self, uri, title, icon=DEFAULT_ICON):
        """Add a bookmark at the end, unless there is one for the uri. A title that is
        only the folder's own name is not written, as Files does not write one."""
        lines = self._load()
        if lines is None or any(found == uri for found, _ in lines):
            return False
        lines.append((uri, "" if title == _base_name(uri) else title))
        return self._save(lines)

    def remove(self, place_id):
        lines = self._load()
        index = self._index(lines, place_id)
        if index is None:
            return False
        del lines[index]
        return self._save(lines)

    def rename(self, place_id, title):
        lines = self._load()
        index = self._index(lines, place_id)
        if index is None:
            return False
        lines[index] = (place_id, title.strip())
        return self._save(lines)

    def move(self, place_id, offset):
        """Move a bookmark past the next (offset 1) or the previous (-1)."""
        lines = self._load()
        index = self._index(lines, place_id)
        if index is None:
            return False
        target = index + offset
        if not 0 <= target < len(lines):
            return False
        lines[index], lines[target] = lines[target], lines[index]
        return self._save(lines)

    def reorder(self, place_id, index):
        """Put a bookmark at `index` (0 is the first). Whether it changed."""
        lines = self._load()
        current = self._index(lines, place_id)
        if current is None:
            return False
        index = max(0, min(index, len(lines) - 1))
        if index == current:
            return False
        lines.insert(index, lines.pop(current))
        return self._save(lines)

    # The file

    @staticmethod
    def _index(lines, place_id):
        if lines is None or not place_id:
            return None
        return next((i for i, (uri, _) in enumerate(lines) if uri == place_id), None)

    def _load(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                text = f.read()
        except FileNotFoundError:
            return []
        except (OSError, UnicodeDecodeError) as error:
            log.debug("could not read %s: %s", self.path, error)
            return None
        return [parsed for parsed in map(_parse, text.splitlines()) if parsed]

    def _save(self, lines):
        text = "".join(_line(uri, title) + "\n" for uri, title in lines)
        folder = os.path.dirname(self.path)
        try:
            os.makedirs(folder, exist_ok=True)
            try:
                mode = os.stat(self.path).st_mode & 0o777
            except FileNotFoundError:
                mode = 0o644
            # Written under another name and moved into place, so nobody reads half a file
            handle, temporary = tempfile.mkstemp(dir=folder, prefix=".bookmarks-")
            try:
                with os.fdopen(handle, "w", encoding="utf-8") as f:
                    f.write(text)
                os.chmod(temporary, mode)
                os.replace(temporary, self.path)
            except BaseException:
                os.unlink(temporary)
                raise
        except OSError as error:
            log.debug("could not write %s: %s", self.path, error)
            return False
        return True
