# SPDX-FileCopyrightText: 2026 Souldigger Contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Souldigger: wishes (D-068).

The wishlist of Nicotine+ keeps doing the searches. This component keeps the
state of each wish in Souldigger's database (Pending, Found, Downloaded,
Discarded), remembers who has it, downloads it automatically when the wish
says so, and searches wishes that we haven't found in 3 months once a day.
"""

import csv
import io
import time

from dataclasses import dataclass
from dataclasses import field

from pynicotine.core import core
from pynicotine.events import events
from pynicotine.logfacility import log
from pynicotine.sdowned import LOSSLESS_EXTENSIONS
from pynicotine.sdowned import get_quality_rank
from pynicotine.transfers import TransferStatus

PENDING = "pending"
FOUND = "found"
DOWNLOADED = "downloaded"
DISCARDED = "discarded"
ACTIVE_STATES = {PENDING, FOUND}

QUALITY_ANY = "any"
QUALITY_MP3_320 = "mp3_320"
QUALITY_FLAC = "flac"
QUALITIES = (QUALITY_ANY, QUALITY_MP3_320, QUALITY_FLAC)

AUDIO_EXTENSIONS = LOSSLESS_EXTENSIONS | {"mp3", "ogg", "opus", "m4a", "aac", "wma", "mpc"}


@dataclass(slots=True)
class WishSource:
    """A folder of someone that has the wish."""

    username: str
    folder_path: str
    files: list = field(default_factory=list)  # (virtual path, size, attributes)
    rank: int = 0
    file_format: str = ""
    locked: bool = False
    slot_available: bool = False
    num_queued_uploads: int = 0
    upload_speed: int = 0

    def sort_key(self):
        # Without lock first, then free slot or shorter queue, then faster (as D-065)
        return (self.locked, not self.slot_available, self.num_queued_uploads, -self.upload_speed)


def meets_quality(source: WishSource, min_quality: str) -> bool:

    if min_quality == QUALITY_FLAC:
        return source.rank >= 100000

    if min_quality == QUALITY_MP3_320:
        return source.rank >= 320

    return True


def parse_wishes_text(text: str) -> list[str]:
    """«Artist - Album» lines, a Discogs CSV export or a Souldigger CSV export."""

    lines = text.lstrip("﻿").splitlines()

    if not lines:
        return []

    header = [column.strip().lower() for column in next(csv.reader([lines[0]]), [])]
    wishes = []

    if "artist" in header and "title" in header:
        # Discogs: Catalog#, Artist, Title, Label, Format, Rating, Released, ...
        artist_index = header.index("artist")
        title_index = header.index("title")

        for row in csv.reader(io.StringIO("\n".join(lines[1:]))):
            if len(row) <= max(artist_index, title_index):
                continue

            # Discogs adds a number to artists with the same name: «Broadcast (2)»
            artist = row[artist_index].strip()

            if artist.endswith(")") and " (" in artist and artist.rpartition(" (")[2][:-1].isdigit():
                artist = artist.rpartition(" (")[0]

            wish = f"{artist} {row[title_index].strip()}".strip()

            if wish:
                wishes.append(wish)

    elif header and header[0] == "wish":
        # Souldigger: wish, minimum quality, download automatically, state
        for row in csv.reader(io.StringIO("\n".join(lines[1:]))):
            if row and row[0].strip():
                wishes.append(row[0].strip())

    else:
        for line in lines:
            line = line.strip()

            if not line or line.startswith("#"):
                continue

            artist, separator, album = line.partition(" - ")
            wishes.append(f"{artist.strip()} {album.strip()}" if separator else line)

    # Without repeated ones, keeping the order
    return list(dict.fromkeys(wishes))


class Wishes:
    __slots__ = ("sources", "_syncing", "_auto_timers")

    SLOW_AFTER = 90 * 24 * 60 * 60   # Not found in 3 months...
    SLOW_INTERVAL = 24 * 60 * 60     # ...searched once a day
    AUTO_DOWNLOAD_DELAY = 10         # Seconds to wait for more results before choosing
    MAX_SOURCES = 30

    def __init__(self):

        self.sources: dict[str, dict[tuple[str, str], WishSource]] = {}
        self._syncing = False
        self._auto_timers = {}

        for event_name, callback in (
            ("add-wish", self._wish_added),
            ("file-search-response", self._file_search_response),
            ("remove-wish", self._wish_removed),
            ("rename-wish", self._wish_renamed),
            ("souldigger-download-finished", self._download_finished),
            ("start", self._start)
        ):
            events.connect(event_name, callback)

    @property
    def db(self):

        souldigger = core.souldigger

        if souldigger is None or souldigger.db is None or not souldigger.db.is_open:
            return None

        return souldigger.db

    def _emit_changed(self, query=None):
        events.emit("souldigger-wishes-changed", query)

    # Keeping the wishlist of Nicotine+ and the database together #

    def _start(self):

        db = self.db

        if db is None or core.search is None:
            return

        self._syncing = True

        try:
            for term, search in list(core.search.wishlist.items()):
                db.add_wish(term, created_at=search.time_added)

            for row in db.get_wishes():
                query = row["query"]
                is_wish = core.search.is_wish(query)

                if row["state"] in ACTIVE_STATES and not is_wish:
                    core.search.add_wish(query)

                elif row["state"] not in ACTIVE_STATES and is_wish:
                    core.search.remove_wish(query)
        finally:
            self._syncing = False

        self._emit_changed()

    def _wish_added(self, wish, _search):

        db = self.db

        if self._syncing or db is None:
            return

        if not db.add_wish(wish):
            row = db.get_wish(wish)

            if row is not None and row["state"] not in ACTIVE_STATES:
                # Added again: we look for it again
                db.set_wish_state(wish, PENDING)
                db.set_wish_source(wish, None, None)

        self._emit_changed(wish)

    def _wish_removed(self, wish):

        db = self.db

        if self._syncing or db is None:
            return

        db.remove_wish(wish)
        self.sources.pop(wish, None)
        self._emit_changed(wish)

    def _wish_renamed(self, current_wish, new_wish, _search):

        db = self.db

        if db is None:
            return

        row = db.get_wish(current_wish)
        db.remove_wish(current_wish)
        db.add_wish(new_wish, auto_download=bool(row["auto_download"]) if row else False)
        self.sources.pop(current_wish, None)
        self._emit_changed()

    # What the screen does #

    def add(self, query, auto_download=False, min_quality=QUALITY_ANY, search_now=True):
        """Returns False if it was already a wish."""

        query = query.strip()
        db = self.db

        if not query or db is None:
            return False

        row = db.get_wish(query)
        is_new = row is None or row["state"] not in ACTIVE_STATES

        if row is None:
            db.add_wish(query, auto_download=auto_download)
            db.set_wish_min_quality(query, min_quality)

        core.search.add_wish(query)

        if is_new and search_now:
            self.search_now(query)

        self._emit_changed(query)
        return is_new

    def remove(self, query):

        if core.search.is_wish(query):
            core.search.remove_wish(query)
        else:
            self._wish_removed(query)

    def discard(self, query):
        self._set_inactive(query, DISCARDED)

    def restore(self, query):
        """A discarded or downloaded wish, back to the active ones."""

        db = self.db

        if db is None:
            return

        db.set_wish_state(query, PENDING)
        db.set_wish_source(query, None, None)
        self._syncing = True

        try:
            core.search.add_wish(query)
        finally:
            self._syncing = False

        self.search_now(query)
        self._emit_changed(query)

    def _set_inactive(self, query, state):

        db = self.db

        if db is None:
            return

        db.set_wish_state(query, state)
        self.sources.pop(query, None)
        self._syncing = True

        try:
            core.search.remove_wish(query)
        finally:
            self._syncing = False

        self._emit_changed(query)

    def set_auto_download(self, query, auto_download):

        db = self.db

        if db is None:
            return

        db.set_wish_auto_download(query, auto_download)

        if auto_download:
            self._schedule_auto_download(query, delay=0)

        self._emit_changed(query)

    def set_min_quality(self, query, min_quality):

        db = self.db

        if db is None or min_quality not in QUALITIES:
            return

        db.set_wish_min_quality(query, min_quality)
        self._emit_changed(query)

    def search_now(self, query):

        search = core.search.wishlist.get(query)

        if search is None:
            return

        core.search.search_wish_now(search)

    def get_sources(self, query, min_quality=None):

        sources = self.sources.get(query, {}).values()

        if min_quality:
            sources = [source for source in sources if meets_quality(source, min_quality)]

        return sorted(sources, key=WishSource.sort_key)

    def get_progress(self, row):
        """How much of the automatic download is done, from 0 to 1, or None."""

        username = row["source_user"]
        folder_path = row["source_folder"]

        if not username or not folder_path or core.downloads is None:
            return None

        prefix = folder_path + "\\"
        size = current_size = 0

        for transfer in core.downloads.transfers.values():
            if transfer.username != username or not transfer.virtual_path.startswith(prefix):
                continue

            size += transfer.size or 0
            current_size += (transfer.size or 0) if transfer.status == TransferStatus.FINISHED \
                else (transfer.current_byte_offset or 0)

        if size <= 0:
            return None

        return current_size / size

    def download(self, query, source):
        """Download a folder that has the wish. When it's whole, the wish is Downloaded."""

        db = self.db

        if db is None or source.locked:
            return

        destination = core.downloads.get_folder_destination(source.username, source.folder_path)

        for virtual_path, size, attributes in source.files:
            core.downloads.enqueue_download(
                source.username, virtual_path, folder_path=destination, size=size, file_attributes=attributes)

        db.set_wish_source(query, source.username, source.folder_path)

        if db.get_wish(query)["state"] == PENDING:
            db.set_wish_state(query, FOUND)

        log.add_transfer(_("Downloading wish %(wish)s from user %(user)s"), {"wish": query, "user": source.username})
        self._emit_changed(query)

    # Slow wishes (D-068) #

    def should_search(self, query, now=None):
        """Wishes we haven't found in 3 months are searched once a day."""

        db = self.db

        if db is None:
            return True

        row = db.get_wish(query)

        if row is None:
            return True

        if row["state"] not in ACTIVE_STATES:
            return False

        if self.is_slow(row, now):
            last_search_at = row["last_search_at"]
            now = now or time.time()
            return not last_search_at or now - last_search_at >= self.SLOW_INTERVAL

        return True

    def is_slow(self, row, now=None):
        now = now or time.time()
        return row["state"] == PENDING and now - row["created_at"] >= self.SLOW_AFTER

    def searched(self, query):

        db = self.db

        if db is not None:
            db.set_wish_searched(query)

    # Results #

    def _file_search_response(self, msg):

        from pynicotine.search import WishSearchRequest

        search = core.search.searches.get(msg.token) if core.search is not None else None
        db = self.db

        if db is None or not isinstance(search, WishSearchRequest):
            return

        query = search.term
        row = db.get_wish(query)

        if row is None or row["state"] not in ACTIVE_STATES:
            return

        sources = self.sources.setdefault(query, {})
        added = False

        for files, locked in ((msg.public_files, False), (msg.private_files, True)):
            for source in self._get_folders(msg, search, files, locked):
                if not meets_quality(source, row["min_quality"]):
                    continue

                if len(sources) >= self.MAX_SOURCES and (source.username, source.folder_path) not in sources:
                    continue

                sources[source.username, source.folder_path] = source
                added = True

        if not added:
            return

        if row["state"] == PENDING:
            db.set_wish_state(query, FOUND)
            events.emit("souldigger-wish-found", query)

        if row["auto_download"] and not row["source_user"]:
            self._schedule_auto_download(query)

        self._emit_changed(query)

    @staticmethod
    def _get_folders(msg, search, files, locked):

        folders = {}

        for file_data in files:
            file_path = file_data.path
            file_path_lower = file_path.lower()

            if any(word in file_path_lower for word in search.excluded_words):
                continue

            if not all(word in file_path_lower for word in search.included_words):
                continue

            folder_path, _separator, basename = file_path.rpartition("\\")
            extension = basename.rpartition(".")[2].lower()
            source = folders.get(folder_path)

            if source is None:
                folders[folder_path] = source = WishSource(
                    username=msg.username, folder_path=folder_path, locked=locked,
                    slot_available=bool(msg.slot_available), num_queued_uploads=msg.num_queued_uploads or 0,
                    upload_speed=msg.upload_speed or 0, rank=-1)

            source.files.append((file_path, file_data.size, file_data.attributes))

            if extension not in AUDIO_EXTENSIONS:
                continue

            attributes = file_data.attributes
            rank = get_quality_rank(
                basename, bitrate=attributes.bitrate if attributes else None,
                bit_depth=attributes.bit_depth if attributes else None,
                sample_rate=attributes.sample_rate if attributes else None)

            # A folder is as good as its worst file
            if source.rank < 0 or rank < source.rank:
                source.rank = rank
                source.file_format = extension.upper()

        for source in folders.values():
            source.rank = max(source.rank, 0)

        return [source for source in folders.values() if source.file_format]

    def _schedule_auto_download(self, query, delay=None):

        if query in self._auto_timers:
            return

        self._auto_timers[query] = events.schedule(
            delay=self.AUTO_DOWNLOAD_DELAY if delay is None else delay,
            callback=self._auto_download, callback_args=(query,))

    def _auto_download(self, query):

        self._auto_timers.pop(query, None)
        db = self.db

        if db is None:
            return

        row = db.get_wish(query)

        if row is None or not row["auto_download"] or row["source_user"] or row["state"] != FOUND:
            return

        sources = [source for source in self.get_sources(query, row["min_quality"]) if not source.locked]

        if sources:
            self.download(query, sources[0])

    def _download_finished(self, username, virtual_path, *_args):

        db = self.db

        if db is None:
            return

        for row in db.get_wishes(FOUND):
            folder_path = row["source_folder"]

            if row["source_user"] != username or not folder_path:
                continue

            prefix = folder_path + "\\"

            if not virtual_path.startswith(prefix):
                continue

            unfinished = any(
                transfer.username == username and transfer.virtual_path.startswith(prefix)
                and transfer.status != TransferStatus.FINISHED
                for transfer in core.downloads.transfers.values()
            )

            if not unfinished:
                self._set_inactive(row["query"], DOWNLOADED)
                events.emit("souldigger-wish-downloaded", row["query"])

    # Import and export #

    def import_wishes(self, wishes, auto_download=False):
        """Only adds what's missing (as D-242). Returns how many were added."""

        db = self.db

        if db is None:
            return 0

        num_added = 0

        for wish in wishes:
            if db.get_wish(wish) is not None:
                continue

            db.add_wish(wish, auto_download=auto_download)
            core.search.add_wish(wish)
            num_added += 1

        self._emit_changed()
        return num_added

    def export_wishes(self):

        db = self.db
        output = io.StringIO()
        writer = csv.writer(output, lineterminator="\n")
        writer.writerow(("wish", "min_quality", "auto_download", "state"))

        for row in db.get_wishes() if db is not None else ():
            writer.writerow((row["query"], row["min_quality"], int(row["auto_download"]), row["state"]))

        return output.getvalue()
