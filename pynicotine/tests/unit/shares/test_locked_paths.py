# SPDX-FileCopyrightText: 2026 Nicotine+ Contributors
# SPDX-License-Identifier: GPL-3.0-or-later

import os
import shutil
import tempfile
import zlib

from unittest import TestCase

from pynicotine.config import config
from pynicotine.core import core
from pynicotine.shares import PermissionLevel
from pynicotine.slskmessages import MessageParser
from pynicotine.slskmessages import SharedFileListResponse


class LockedPathsTest(TestCase):
    """Lock single files and subfolders inside a public shared folder."""

    def setUp(self):

        self.temp_path = tempfile.mkdtemp()
        data_folder_path = os.path.join(self.temp_path, "data")
        self.music_path = os.path.join(self.temp_path, "Music")
        self.album_a_path = os.path.join(self.music_path, "Artist", "Album A")
        self.album_b_path = os.path.join(self.music_path, "Artist", "Album B")

        for folder_path in (data_folder_path, self.album_a_path, self.album_b_path):
            os.makedirs(folder_path)

        for folder_path, basename in (
            (self.album_a_path, "01 Song.mp3"),
            (self.album_a_path, "02 Bonus.mp3"),
            (self.album_b_path, "01 Hit.mp3"),
            (self.music_path, "loose.mp3")
        ):
            with open(os.path.join(folder_path, basename), "wb") as file_handle:
                file_handle.write(b"\0" * 100)

        config.set_data_folder(data_folder_path)
        config.set_config_file(os.path.join(data_folder_path, "temp_config"))
        core.init_components(enabled_components={"shares", "buddies"})

        config.sections["transfers"]["shared"] = [("Music", self.music_path)]
        config.sections["transfers"]["buddyshared"] = []
        config.sections["transfers"]["trustedshared"] = []
        config.sections["transfers"]["locked_paths"] = {
            # Whole album only for buddies, except the bonus track which stays public
            self.album_a_path: "buddy",
            os.path.join(self.album_a_path, "02 Bonus.mp3"): "public",
            # A single file only for trusted buddies
            os.path.join(self.music_path, "loose.mp3"): "trusted"
        }

        self.rescan()

    def tearDown(self):
        core.quit()
        shutil.rmtree(self.temp_path)

    def rescan(self):
        core.shares.rescan_shares(rebuild=True, use_thread=False)
        core.shares.load_shares(core.shares.share_dbs, core.shares.share_db_paths)

    def get_files(self, permission_level):
        return set(core.shares.share_dbs[f"{permission_level}_files"])

    def test_files_end_up_in_their_permission_level(self):

        song = os.path.join(self.album_a_path, "01 Song.mp3")
        bonus = os.path.join(self.album_a_path, "02 Bonus.mp3")
        hit = os.path.join(self.album_b_path, "01 Hit.mp3")
        loose = os.path.join(self.music_path, "loose.mp3")

        self.assertEqual(self.get_files(PermissionLevel.PUBLIC), {bonus, hit})
        self.assertEqual(self.get_files(PermissionLevel.BUDDY), {song})
        self.assertEqual(self.get_files(PermissionLevel.TRUSTED), {loose})

        # Virtual paths stay the same, so the files appear in the same folders for everyone
        self.assertEqual(core.shares.share_dbs["buddy_files"][song][0], "Music\\Artist\\Album A\\01 Song.mp3")

    def test_upload_permission(self):

        song = os.path.join(self.album_a_path, "01 Song.mp3")
        bonus = os.path.join(self.album_a_path, "02 Bonus.mp3")

        is_shared, _size = core.shares.file_is_shared("stranger", "Music\\Artist\\Album A\\01 Song.mp3", song)
        self.assertFalse(is_shared)

        is_shared, _size = core.shares.file_is_shared("stranger", "Music\\Artist\\Album A\\02 Bonus.mp3", bonus)
        self.assertTrue(is_shared)

    def test_unlock_path(self):

        core.shares.set_locked_paths([self.album_a_path], permission_level=None, rescan=False)
        self.rescan()

        song = os.path.join(self.album_a_path, "01 Song.mp3")

        self.assertIn(song, self.get_files(PermissionLevel.PUBLIC))
        self.assertNotIn(song, self.get_files(PermissionLevel.BUDDY))

    def test_buddies_receive_each_folder_once(self):

        msg = SharedFileListResponse(
            public_shares=core.shares.share_dbs["public_streams"],
            buddy_shares=core.shares.share_dbs["buddy_streams"],
            trusted_shares=core.shares.share_dbs["trusted_streams"],
            permission_level=PermissionLevel.BUDDY
        )
        parser = MessageParser(memoryview(msg.pack()))
        received = SharedFileListResponse.unpack(parser)

        folder_paths = [folder_path for folder_path, _files in received.public_folders]
        self.assertEqual(len(folder_paths), len(set(folder_paths)))

        album_a_files = {
            shared_file.path for folder_path, files in received.public_folders
            if folder_path == "Music\\Artist\\Album A" for shared_file in files
        }
        self.assertEqual(album_a_files, {"01 Song.mp3", "02 Bonus.mp3"})

        # Strangers see the locked song as a private (locked) file
        msg = SharedFileListResponse(
            public_shares=core.shares.share_dbs["public_streams"],
            buddy_shares=core.shares.share_dbs["buddy_streams"],
            trusted_shares=core.shares.share_dbs["trusted_streams"],
            permission_level=PermissionLevel.PUBLIC
        )
        parser = MessageParser(memoryview(msg.pack()))
        received = SharedFileListResponse.unpack(parser)
        public_paths = {
            f"{folder_path}\\{shared_file.path}"
            for folder_path, files in received.public_folders for shared_file in files
        }

        self.assertNotIn("Music\\Artist\\Album A\\01 Song.mp3", public_paths)
        self.assertIn("Music\\Artist\\Album A\\02 Bonus.mp3", public_paths)
