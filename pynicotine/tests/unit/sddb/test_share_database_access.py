# SPDX-FileCopyrightText: 2026 Souldigger Contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""The scanned shares are Database objects, not dicts: they have no items(). Selecting a folder in Shared
Folders closed Souldigger (AttributeError, PC test of 45d9feb)."""

import os
import tempfile

from unittest import TestCase
from unittest.mock import patch

from pynicotine.shares import Database


class ShareDatabaseAccessTest(TestCase):

    def setUp(self):

        self.temp_folder = tempfile.mkdtemp()
        self.root = os.path.join(self.temp_folder, "music")
        self.databases = {}

        for destination, items in (
            ("public_files", {
                os.path.join(self.root, "Album A", "01.flac"): ["music\\Album A\\01.flac", 1000, None, None],
                os.path.join(self.root, "Album A", "02.flac"): ["music\\Album A\\02.flac", 500, None, None],
                os.path.join(self.root, "single.mp3"): ["music\\single.mp3", 70, None, None]
            }),
            ("buddy_files", {
                os.path.join(self.root, "Album B", "01.flac"): ["music\\Album B\\01.flac", 300, None, None]
            }),
            ("trusted_files", {})
        ):
            database = Database(os.path.join(self.temp_folder, destination).encode())
            database.update(items)
            self.databases[destination] = database

        self.shares = type("Shares", (), {"share_dbs": self.databases})()

    def tearDown(self):

        for database in self.databases.values():
            database.close()

    def test_folder_sizes(self):

        from pynicotine import sdsend  # pylint: disable=import-outside-toplevel

        with patch.object(sdsend.core, "shares", self.shares):
            sizes = sdsend.get_folder_sizes(self.root)

        self.assertEqual(sizes, {"Album A": 1500, "Album B": 300})

    def test_send_folder_files(self):

        from pynicotine import sdsend  # pylint: disable=import-outside-toplevel

        with patch.object(sdsend.core, "shares", self.shares):
            files = sorted(sdsend._iter_shared_files(self.root))  # pylint: disable=protected-access

        self.assertEqual([(virtual_path, locked) for _real_path, virtual_path, locked in files], [
            ("music\\Album A\\01.flac", False), ("music\\Album A\\02.flac", False),
            ("music\\Album B\\01.flac", True), ("music\\single.mp3", False)])
