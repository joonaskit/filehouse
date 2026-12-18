"""The GTK bookmarks Files (Nautilus) keeps: read, changed, and made when they are not there."""

import os

import pytest

from filehouse.integration.gtk_bookmarks import GtkBookmarks

# What Files writes: a URI a line, and a name after it only when one was given
SAMPLE = (
    "file:///home/me/Downloads\n"
    "file:///home/me/code Code\n"
    "\n"
    "file:///home/me/My%20Pictures Holiday shots\n"
    "sftp://server/srv\n"
)


@pytest.fixture
def path(tmp_path):
    file = tmp_path / "gtk-3.0" / "bookmarks"
    file.parent.mkdir()
    file.write_text(SAMPLE)
    return str(file)


def entries(bookmarks):
    return [(place.uri, place.title) for place in bookmarks.read()]


def test_the_bookmarks_are_read_in_order_with_their_names(path):
    found = GtkBookmarks(path).read()

    assert all(p.id == p.uri and p.icon == "folder" for p in found)
    assert [(p.uri, p.title) for p in found] == [
        ("file:///home/me/Downloads", ""),
        ("file:///home/me/code", "Code"),
        ("file:///home/me/My%20Pictures", "Holiday shots"),
        ("sftp://server/srv", ""),
    ]


def test_without_a_file_there_are_none_and_the_first_add_makes_it(tmp_path):
    bookmarks = GtkBookmarks(str(tmp_path / "config" / "gtk-3.0" / "bookmarks"))

    assert bookmarks.exists
    assert bookmarks.read() == []
    assert bookmarks.add("file:///home/me/code", "code")

    assert open(bookmarks.path).read() == "file:///home/me/code\n"
    assert os.stat(bookmarks.path).st_mode & 0o777 == 0o644


def test_a_name_is_written_only_when_it_is_not_the_folders_own(path):
    bookmarks = GtkBookmarks(path)

    assert bookmarks.add("file:///home/me/My%20Music", "My Music")
    assert bookmarks.add("file:///home/me/x", "Something else")

    lines = open(path).read().splitlines()
    assert lines[-2:] == ["file:///home/me/My%20Music", "file:///home/me/x Something else"]


def test_a_bookmark_that_is_there_is_not_added_twice(path):
    bookmarks = GtkBookmarks(path)

    assert not bookmarks.add("file:///home/me/code", "Again")
    assert len(bookmarks.read()) == 4


def test_a_bookmark_is_renamed_and_removed_by_its_uri(path):
    bookmarks = GtkBookmarks(path)

    assert bookmarks.rename("file:///home/me/Downloads", "Loads")
    assert entries(bookmarks)[0] == ("file:///home/me/Downloads", "Loads")
    assert bookmarks.remove("file:///home/me/code")
    assert "file:///home/me/code" not in [uri for uri, _ in entries(bookmarks)]
    assert not bookmarks.remove("file:///home/me/code")
    assert not bookmarks.rename("file:///no/such", "x")


def test_bookmarks_are_moved_and_reordered(path):
    bookmarks = GtkBookmarks(path)

    def uris():
        return [uri.rsplit("/", 1)[-1] for uri, _ in entries(bookmarks)]

    assert bookmarks.move("file:///home/me/code", -1)
    assert uris() == ["code", "Downloads", "My%20Pictures", "srv"]
    assert not bookmarks.move("file:///home/me/code", -1)
    assert bookmarks.reorder("file:///home/me/code", 3)
    assert uris() == ["Downloads", "My%20Pictures", "srv", "code"]
    assert bookmarks.reorder("file:///home/me/code", 0)
    assert uris() == ["code", "Downloads", "My%20Pictures", "srv"]
    assert not bookmarks.reorder("file:///home/me/code", 0)


def test_the_file_is_written_back_as_files_writes_it(path):
    bookmarks = GtkBookmarks(path)
    os.chmod(path, 0o600)

    bookmarks.add("file:///home/me/x", "X")
    bookmarks.remove("file:///home/me/x")

    # The blank line is dropped, as GTK drops it; everything else is as it was
    assert open(path).read() == SAMPLE.replace("\n\n", "\n")
    assert os.stat(path).st_mode & 0o777 == 0o600


def test_a_file_that_cannot_be_read_is_left_alone(tmp_path):
    file = tmp_path / "bookmarks"
    file.write_bytes(b"\xff\xfe not text")
    bookmarks = GtkBookmarks(str(file))

    assert bookmarks.read() is None
    assert not bookmarks.add("file:///home/me/x", "X")
    assert file.read_bytes() == b"\xff\xfe not text"


def test_where_nothing_can_be_made_it_is_not_available(tmp_path):
    (tmp_path / "a-file").write_text("")
    bookmarks = GtkBookmarks(str(tmp_path / "a-file" / "gtk-3.0" / "bookmarks"))

    assert not bookmarks.exists
    assert not bookmarks.add("file:///home/me/x", "X")
