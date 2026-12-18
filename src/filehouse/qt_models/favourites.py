"""The user's favourite folders, as the app shows them.

One list for the process, kept in the places file Dolphin and KDE's file dialogs share
(`user-places.xbel`) where there is one, and otherwise in the GTK bookmarks that Files
(Nautilus) and GTK's file dialogs share. Read again when another app changes the file.
"""

import os
from dataclasses import dataclass, field

from gi.repository import Gio
from PySide6.QtCore import QFileSystemWatcher, QObject, QTimer, Signal

from filehouse.core import locations
from filehouse.integration import gtk_bookmarks, places

_SETTLE_MS = 150


@dataclass(frozen=True)
class Favourite:
    id: str
    title: str
    # Not compared: two reads of the same file make two objects for one folder
    location: Gio.File = field(compare=False)
    icon: str = "folder"

    @property
    def uri(self):
        return self.location.get_uri()


class Favourites(QObject):
    changed = Signal()

    def __init__(self, path=None, bookmarks_path=None, settle_ms=_SETTLE_MS, parent=None):
        super().__init__(parent)
        self._places = places.PlacesFile(path)
        self._bookmarks = gtk_bookmarks.GtkBookmarks(bookmarks_path)
        self._items = []
        self._watcher = QFileSystemWatcher(self)
        self._watcher.directoryChanged.connect(self._on_file_changed)
        self._watcher.fileChanged.connect(self._on_file_changed)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(settle_ms)
        self._timer.timeout.connect(self.reload)
        self._items = self._read()
        self._watch()

    @property
    def items(self):
        return list(self._items)

    @property
    def _file(self):
        """KDE's places file when it is there, the GTK bookmarks when it is not. Asked each
        time: a KDE installed later takes over at the next change of its file."""
        return self._places if self._places.exists else self._bookmarks

    @property
    def available(self):
        """Whether there is somewhere to keep favourites in."""
        return self._file.exists

    @property
    def path(self):
        """The file the favourites are kept in now."""
        return self._file.path

    def find(self, location):
        """The favourite for a folder, or None."""
        uri = location.get_uri()
        return next((item for item in self._items if _same(item.location, location, uri)), None)

    # Changes. Each says whether the file was written

    def add(self, location, title=None, index=None):
        """Add a folder at the end, or at `index` of the list where 0 is the first."""
        title = title or locations.display_name(location)
        done = self._file.add(location.get_uri(), title)
        if not done:
            return False
        self.reload()
        added = self.find(location)
        if index is not None and added is not None:
            # The folder is in already: failing to place it leaves it at the end
            self.move_to(added, index)
        return True

    def remove(self, favourite):
        return self._after(self._file.remove(favourite.id))

    def rename(self, favourite, title):
        return self._after(self._file.rename(favourite.id, title))

    def move(self, favourite, offset):
        return self._after(self._file.move(favourite.id, offset))

    def move_to(self, favourite, index):
        """Put a favourite at `index` of the list, where 0 is the first."""
        return self._after(self._file.reorder(favourite.id, index))

    def _after(self, done):
        if done:
            self.reload()
        return done

    # The file

    def reload(self):
        self._watch()
        items = self._read()
        if items != self._items:
            self._items = items
            self.changed.emit()

    def _read(self):
        found = self._file.read() or []
        return [
            Favourite(place.id, place.title or _name(place.uri), _location(place.uri), place.icon)
            for place in found
            if place.uri
        ]

    def _watch(self):
        """Both files, and their folders: a file that is replaced is a new one to the
        watcher, and KDE's being made moves the list over to it."""
        paths = [self._places.path, self._bookmarks.path]
        candidates = [os.path.dirname(path) for path in paths] + paths
        wanted = list(dict.fromkeys(path for path in candidates if os.path.exists(path)))
        watched = set(self._watcher.directories() + self._watcher.files())
        stale = [path for path in watched if path not in wanted]
        if stale:
            self._watcher.removePaths(stale)
        missing = [path for path in wanted if path not in watched]
        if missing:
            self._watcher.addPaths(missing)

    def _on_file_changed(self, _path):
        self._timer.start()


def _location(uri):
    return Gio.File.new_for_uri(uri)


def _name(uri):
    return locations.display_name(_location(uri))


def _same(a, b, uri):
    return a.get_uri() == uri or a.equal(b)
