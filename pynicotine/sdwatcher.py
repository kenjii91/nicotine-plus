# SPDX-FileCopyrightText: 2026 Nicotine+ Contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Souldigger: folder watcher for the shared folders (D-151), and locks that
follow a folder when it's moved or renamed (D-030).

There's no «Reescaneja» button: a watcher notices changes and rescans, and the
daily rescan of Nicotine+ catches the rest (for example, new tags in a file,
which don't change its folder).

The watcher compares the modification time of every shared folder every few
minutes. A folder's time changes when something inside it is added, removed
or renamed. This works the same on every system, also without the GUI, and
doesn't need one system watch per folder.
"""

import os
import threading

from pynicotine.config import config
from pynicotine.core import core
from pynicotine.events import events
from pynicotine.logfacility import log
from pynicotine.utils import encode_path


def take_snapshot(root_paths) -> dict[str, float]:
    """{folder path: modification time} of every folder inside the root folders."""

    snapshot = {}
    folder_paths = list(root_paths)

    while folder_paths:
        folder_path = folder_paths.pop()

        try:
            snapshot[folder_path] = os.stat(encode_path(folder_path)).st_mtime

            with os.scandir(encode_path(folder_path, prefix=False)) as entries:
                for entry in entries:
                    if entry.is_dir(follow_symlinks=False):
                        folder_paths.append(os.path.join(folder_path, entry.name.decode("utf-8", "replace")))

        except OSError:
            continue

    return snapshot


def list_files(folder_path: str) -> dict[str, int]:
    """{file name: size} of the files directly inside a folder."""

    files = {}

    try:
        with os.scandir(encode_path(folder_path, prefix=False)) as entries:
            for entry in entries:
                if entry.is_file():
                    files[entry.name.decode("utf-8", "replace")] = entry.stat().st_size

    except OSError:
        pass

    return files


def find_moved_paths(database, old_snapshot, new_snapshot, shared_files) -> list[tuple[str, str]]:
    """(old path, new path) of folders and files with rules that disappeared and
    appeared somewhere else with the same name and the same files (D-030).

    shared_files: {real path: [virtual path, size, ...]} of the last scan, to know
    what a folder that no longer exists had inside."""

    gone_folders = set(old_snapshot) - set(new_snapshot)
    new_folders = set(new_snapshot) - set(old_snapshot)

    if old_snapshot == new_snapshot:
        return []

    paths_with_rules = database.get_paths_with_rules()
    moves = []

    # Folders: same name, or same files (renamed)
    for gone_folder in sorted(gone_folders):
        normalized_gone_folder = database.normalize_path(gone_folder)

        if not any(database.is_inside(path, normalized_gone_folder) for path in paths_with_rules):
            continue

        if any(database.is_inside(normalized_gone_folder, database.normalize_path(old)) for old, _new in moves):
            # Inside a folder that was already moved
            continue

        old_files = {
            os.path.basename(real_path): file_data[1] for real_path, file_data in shared_files.items()
            if os.path.dirname(real_path) == gone_folder
        }
        candidates = []

        for new_folder in new_folders:
            same_files = bool(old_files) and list_files(new_folder) == old_files
            same_name = os.path.basename(new_folder) == os.path.basename(gone_folder)

            if same_files or (same_name and not old_files):
                candidates.append(new_folder)

        if len(candidates) == 1:
            moves.append((gone_folder, candidates[0]))

    # Single files with a rule, moved to another folder that still exists
    for rule_path in paths_with_rules:
        if any(database.is_inside(rule_path, database.normalize_path(old)) for old, _new in moves):
            continue

        for real_path, file_data in shared_files.items():
            if database.normalize_path(real_path) != rule_path or os.path.exists(encode_path(real_path)):
                continue

            basename = os.path.basename(real_path)
            candidates = [
                os.path.join(folder_path, basename) for folder_path in new_snapshot
                if old_snapshot.get(folder_path) != new_snapshot[folder_path]
                and list_files(folder_path).get(basename) == file_data[1]
            ]

            if len(candidates) == 1:
                moves.append((real_path, candidates[0]))
            break

    return moves


class FolderWatcher:

    __slots__ = ("_snapshot", "_timer_id", "_is_checking")

    def __init__(self):

        self._snapshot = None
        self._timer_id = None
        self._is_checking = False

        for event_name, callback in (
            ("quit", self._quit),
            ("shares-ready", self._shares_ready),
            ("souldigger-folders-changed", self.folders_changed)
        ):
            events.connect(event_name, callback)

    @staticmethod
    def _get_root_paths():
        return [folder_path for shares in core.shares.get_shared_folders() for _name, folder_path, *_unused in shares]

    def _shares_ready(self, _successful: bool) -> None:

        if self._timer_id is None:
            interval = config.sections["souldigger"]["watch_interval"]

            if interval > 0:
                self._timer_id = events.schedule(delay=interval, callback=self.check, repeat=True)

        # A fresh picture after every scan
        root_paths = self._get_root_paths()
        threading.Thread(target=self._set_snapshot, args=(root_paths,), name="SouldiggerWatcher",
                         daemon=True).start()

    def _set_snapshot(self, root_paths) -> None:
        self._snapshot = take_snapshot(root_paths)

    def _quit(self) -> None:
        events.cancel_scheduled(self._timer_id)
        self._timer_id = None

    def check(self) -> None:
        """Look for changes without blocking the program."""

        if self._is_checking or self._snapshot is None or core.shares.rescanning:
            return

        self._is_checking = True
        threading.Thread(target=self._check_thread, args=(self._get_root_paths(), self._snapshot),
                         name="SouldiggerWatcher", daemon=True).start()

    def _check_thread(self, root_paths, old_snapshot) -> None:

        try:
            new_snapshot = take_snapshot(root_paths)
        finally:
            self._is_checking = False

        if new_snapshot != old_snapshot:
            events.emit_main_thread("souldigger-folders-changed", old_snapshot, new_snapshot)

    def folders_changed(self, old_snapshot, new_snapshot) -> None:
        """In the main thread: move rules of moved folders, then rescan."""

        database = core.souldigger.db if core.souldigger is not None else None

        if database is not None:
            shared_files = {}

            for destination in ("public_files", "buddy_files", "trusted_files"):
                files = core.shares.share_dbs.get(destination, {})
                shared_files.update((real_path, files[real_path]) for real_path in files)

            for old_path, new_path in find_moved_paths(database, old_snapshot, new_snapshot, shared_files):
                database.move_path(old_path, new_path)
                log.add(_("Moved locks and access from %(old)s to %(new)s"), {"old": old_path, "new": new_path})

        self._snapshot = new_snapshot
        core.shares.rescan_shares()
