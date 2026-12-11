# SPDX-FileCopyrightText: 2026 Nicotine+ Contributors
# SPDX-License-Identifier: GPL-3.0-or-later

import os
import shutil
import tempfile

from unittest import TestCase

from pynicotine.config import config
from pynicotine.core import core
from pynicotine.sddb import Access
from pynicotine.sddb import SouldiggerDatabase
from pynicotine.shares import PermissionLevel
from pynicotine.shares import Scanner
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
        core.init_components(enabled_components={"users", "shares", "buddies", "network_filter", "souldigger"})
        core.souldigger.db = SouldiggerDatabase(":memory:")
        core.souldigger.db.open()
        config.sections["souldigger"]["requests_accept_groups"] = True

        config.sections["transfers"]["shared"] = [("Music", self.music_path)]
        config.sections["transfers"]["buddyshared"] = []
        config.sections["transfers"]["trustedshared"] = []

        # Whole album locked, except the bonus track which stays public
        core.shares.set_locked_paths([self.album_a_path], PermissionLevel.BUDDY, rescan=False)
        core.shares.set_locked_paths([os.path.join(self.album_a_path, "02 Bonus.mp3")], PermissionLevel.PUBLIC,
                                     rescan=False)
        # A single invisible file
        core.shares.set_locked_paths([os.path.join(self.music_path, "loose.mp3")], PermissionLevel.TRUSTED,
                                     rescan=False)

        self.rescan()

    def tearDown(self):
        core.souldigger.db.close()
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

    def test_grant_gives_access(self):

        song = os.path.join(self.album_a_path, "01 Song.mp3")
        loose = os.path.join(self.music_path, "loose.mp3")
        core.souldigger.db.grant(song, username="friend")

        is_shared, _size = core.shares.file_is_shared("friend", "Music\\Artist\\Album A\\01 Song.mp3", song)
        self.assertTrue(is_shared)

        is_shared, _size = core.shares.file_is_shared("friend", "Music\\loose.mp3", loose)
        self.assertFalse(is_shared)

        # Access through a group
        group_id = core.souldigger.db.create_group("amics del vinil")
        core.souldigger.db.add_group_member(group_id, "laia_m")
        core.souldigger.db.grant(loose, group_id=group_id)

        is_shared, _size = core.shares.file_is_shared("laia_m", "Music\\loose.mp3", loose)
        self.assertTrue(is_shared)

    def test_following_gives_no_access(self):
        """Following someone (a buddy in Nicotine+) doesn't unlock anything (D-014)."""

        from pynicotine.buddies import Buddy
        core.buddies.users["friend"] = Buddy(
            username="friend", note="", notify_status=False, is_prioritized=False, is_trusted=True,
            last_seen="", country="", status=0)
        song = os.path.join(self.album_a_path, "01 Song.mp3")

        permission_level, _reason = core.shares.check_user_permission("friend")
        is_shared, _size = core.shares.file_is_shared("friend", "Music\\Artist\\Album A\\01 Song.mp3", song)

        self.assertEqual(permission_level, PermissionLevel.PUBLIC)
        self.assertFalse(is_shared)

    def test_ban_in_database(self):

        core.souldigger.db.ban("leech", note="leecher")
        permission_level, _reason = core.shares.check_user_permission("leech")
        self.assertEqual(permission_level, PermissionLevel.BANNED)

        # «No vull veure els seus missatges» alone doesn't block downloads (D-022)
        core.souldigger.db.ban("chatty", hide_messages=True, block_downloads=False)
        permission_level, _reason = core.shares.check_user_permission("chatty")
        self.assertEqual(permission_level, PermissionLevel.PUBLIC)

    def test_old_config_locks_move_to_database(self):

        core.souldigger.db.remove_path_rule(self.album_a_path)
        config.sections["transfers"]["locked_paths"] = {self.album_a_path: "buddy"}

        core.shares._move_locked_paths_to_database()  # pylint: disable=protected-access

        self.assertEqual(config.sections["transfers"]["locked_paths"], {})
        self.assertEqual(core.shares.get_locked_path_level(self.album_a_path), PermissionLevel.BUDDY)

    def test_old_buddy_locks_give_access_to_friends(self):
        """D-256: an «Only Buddies» lock of the prototype gives access to the «Friends» group."""

        core.souldigger.db.remove_path_rule(self.album_a_path)
        config.sections["server"]["userlist"] = [["laia_m", "", False, False, False]]
        config.sections["transfers"]["locked_paths"] = {self.album_a_path: "buddy"}

        core.shares._move_locked_paths_to_database()  # pylint: disable=protected-access

        song = os.path.join(self.album_a_path, "01 Song.mp3")
        self.assertEqual(core.souldigger.db.check_access("laia_m", song), Access.ALLOWED)
        self.assertEqual(core.souldigger.db.check_access("anna", song), Access.LOCKED)

    def test_buddy_shares_become_rules(self):
        """D-256: shared folders «for buddies» become normal shared folders with a rule."""

        other_path = os.path.join(self.temp_path, "Demos")
        os.makedirs(other_path)
        config.sections["server"]["userlist"] = [["laia_m", "", False, False, True], ["pere.k", "", False, False]]
        config.sections["transfers"]["reveal_buddy_shares"] = True
        config.sections["transfers"]["trustedshared"] = [("Demos", other_path)]

        core.shares._move_buddy_shares_to_database()  # pylint: disable=protected-access

        self.assertEqual(config.sections["transfers"]["trustedshared"], [])
        self.assertIn(("Demos", other_path), config.sections["transfers"]["shared"])

        demo = os.path.join(other_path, "demo.flac")
        self.assertEqual(core.souldigger.db.check_access("laia_m", demo), Access.ALLOWED)
        self.assertEqual(core.souldigger.db.check_access("pere.k", demo), Access.LOCKED)

    def test_unlock_path(self):

        core.shares.set_locked_paths([self.album_a_path], permission_level=None, rescan=False)
        self.rescan()

        song = os.path.join(self.album_a_path, "01 Song.mp3")

        self.assertIn(song, self.get_files(PermissionLevel.PUBLIC))
        self.assertNotIn(song, self.get_files(PermissionLevel.BUDDY))

    def test_access_receives_each_folder_once(self):

        core.souldigger.db.grant(self.album_a_path, username="friend")
        msg = core.shares.create_shares_message_for(core.shares.get_granted_paths("friend"))
        parser = MessageParser(memoryview(msg.pack()))
        received = SharedFileListResponse.unpack(parser)

        folder_paths = [folder_path for folder_path, _files in received.public_folders]
        self.assertEqual(len(folder_paths), len(set(folder_paths)))

        album_a_files = {
            shared_file.path for folder_path, files in received.public_folders
            if folder_path == "Music\\Artist\\Album A" for shared_file in files
        }
        self.assertEqual(album_a_files, {"01 Song.mp3", "02 Bonus.mp3"})
        self.assertFalse(received.private_folders)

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


class WindowsPathsScanTest(TestCase):
    """On Windows, rules are stored without case. The scanner must still find
    the files and keep their real names in the virtual paths."""

    def setUp(self):

        self.temp_path = tempfile.mkdtemp()
        self.album_path = os.path.join(self.temp_path, "Music", "Artist", "Album A")
        os.makedirs(self.album_path)

    def tearDown(self):
        shutil.rmtree(self.temp_path)

    def test_real_case_path(self):

        root_path = os.path.join(self.temp_path, "Music")
        scanner = Scanner(writer=None, share_groups=([("Music", root_path)], [], []), share_db_paths={},
                          path_levels={os.path.join(root_path, "artist", "album a").casefold(): "buddy"},
                          casefold_paths=True)

        suffix = os.sep + os.path.join("artist", "album a")
        self.assertEqual(scanner.get_real_case_path(root_path, suffix.replace(os.sep, "\\")), self.album_path)
        self.assertIsNone(scanner.get_real_case_path(root_path, "\\artist\\nope"))
