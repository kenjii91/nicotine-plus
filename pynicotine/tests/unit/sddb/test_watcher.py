# SPDX-FileCopyrightText: 2026 Nicotine+ Contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Folder watcher (D-151), and locks that follow moved folders (D-030)."""

import os
import shutil
import tempfile

from unittest import TestCase

from pynicotine.sddb import PathMode
from pynicotine.sddb import SouldiggerDatabase
from pynicotine.sdwatcher import find_moved_paths
from pynicotine.sdwatcher import take_snapshot


class WatcherTest(TestCase):

    def setUp(self):

        self.temp_path = tempfile.mkdtemp()
        self.music_path = os.path.join(self.temp_path, "Music")
        self.album_path = os.path.join(self.music_path, "Inèdits")
        os.makedirs(os.path.join(self.album_path, "Maqueta"))

        for basename in ("01.flac", "02.flac"):
            with open(os.path.join(self.album_path, basename), "wb") as file_handle:
                file_handle.write(b"\0" * 100)

        self.db = SouldiggerDatabase(":memory:", case_insensitive_paths=False)
        self.db.open()
        self.db.set_path_mode(self.album_path, PathMode.LOCKED)
        self.db.grant(os.path.join(self.album_path, "Maqueta"), username="vinil_bcn")

        self.shared_files = {
            os.path.join(self.album_path, "01.flac"): ["Music\\Inèdits\\01.flac", 100],
            os.path.join(self.album_path, "02.flac"): ["Music\\Inèdits\\02.flac", 100]
        }

    def tearDown(self):
        self.db.close()
        shutil.rmtree(self.temp_path)

    def test_snapshot_sees_changes(self):

        before = take_snapshot([self.music_path])
        self.assertIn(os.path.join(self.album_path, "Maqueta"), before)

        os.rename(self.album_path, os.path.join(self.music_path, "Rareses"))
        self.assertNotEqual(take_snapshot([self.music_path]), before)

    def test_renamed_folder_keeps_lock_and_access(self):

        before = take_snapshot([self.music_path])
        new_path = os.path.join(self.music_path, "Rareses")
        os.rename(self.album_path, new_path)
        after = take_snapshot([self.music_path])

        moves = find_moved_paths(self.db, before, after, self.shared_files)
        self.assertEqual(moves, [(self.album_path, new_path)])

        for old_path, moved_path in moves:
            self.db.move_path(old_path, moved_path)

        self.assertEqual(self.db.get_effective_rule(os.path.join(new_path, "01.flac"))[1], PathMode.LOCKED)
        self.assertEqual(self.db.get_granted_paths("vinil_bcn"), [os.path.join(new_path, "Maqueta")])

    def test_moved_folder_keeps_lock(self):

        before = take_snapshot([self.music_path])
        os.makedirs(os.path.join(self.music_path, "Artista"))
        new_path = os.path.join(self.music_path, "Artista", "Inèdits")
        os.rename(self.album_path, new_path)
        after = take_snapshot([self.music_path])

        self.assertEqual(find_moved_paths(self.db, before, after, self.shared_files), [(self.album_path, new_path)])

    def test_deleted_folder_is_not_a_move(self):

        before = take_snapshot([self.music_path])
        shutil.rmtree(self.album_path)
        after = take_snapshot([self.music_path])

        self.assertEqual(find_moved_paths(self.db, before, after, self.shared_files), [])

    def test_moved_locked_file(self):

        file_path = os.path.join(self.album_path, "01.flac")
        self.db.set_path_mode(file_path, PathMode.INVISIBLE)

        before = take_snapshot([self.music_path])
        new_path = os.path.join(self.album_path, "Maqueta", "01.flac")
        os.rename(file_path, new_path)
        after = take_snapshot([self.music_path])

        self.assertEqual(find_moved_paths(self.db, before, after, self.shared_files), [(file_path, new_path)])
