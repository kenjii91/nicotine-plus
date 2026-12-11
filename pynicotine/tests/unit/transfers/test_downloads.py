# SPDX-FileCopyrightText: 2021-2026 Nicotine+ Contributors
# SPDX-License-Identifier: GPL-3.0-or-later

import os
import shutil

from unittest import TestCase

from pynicotine.config import config
from pynicotine.events import events
from pynicotine.core import core
from pynicotine.slskmessages import FileAttributes
from pynicotine.slskmessages import SharedFile
from pynicotine.transfers import TransferStatus
from pynicotine.userbrowse import BrowsedUser

CURRENT_FOLDER_PATH = os.path.dirname(os.path.realpath(__file__))
DATA_FOLDER_PATH = os.path.join(CURRENT_FOLDER_PATH, "temp_data")
TRANSFERS_BASENAME = "downloads.json"
TRANSFERS_FILE_PATH = os.path.join(CURRENT_FOLDER_PATH, TRANSFERS_BASENAME)
SAVED_TRANSFERS_FILE_PATH = os.path.join(DATA_FOLDER_PATH, TRANSFERS_BASENAME)


class DownloadsTest(TestCase):

    # pylint: disable=protected-access

    def setUp(self):

        config.set_data_folder(DATA_FOLDER_PATH)
        config.set_config_file(os.path.join(DATA_FOLDER_PATH, "temp_config"))

        if not os.path.exists(DATA_FOLDER_PATH):
            os.makedirs(DATA_FOLDER_PATH)

        shutil.copy(TRANSFERS_FILE_PATH, os.path.join(DATA_FOLDER_PATH, TRANSFERS_BASENAME))

        core.init_components(
            enabled_components={"users", "downloads", "userbrowse", "statistics", "pluginhandler", "notifications"})
        config.sections["transfers"]["downloaddir"] = DATA_FOLDER_PATH
        config.sections["transfers"]["incompletedir"] = DATA_FOLDER_PATH

        core.start()

    def tearDown(self):
        core.quit()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(DATA_FOLDER_PATH)

    def test_load_downloads(self):
        """Test loading a downloads.json file."""

        transfers = list(core.downloads.transfers.values())
        self.assertEqual(len(transfers), 17)

        transfer = transfers[16]

        self.assertEqual(transfer.username, "user17")
        self.assertEqual(transfer.virtual_path, "Downloaded\\Song17.mp3")
        self.assertEqual(transfer.status, TransferStatus.USER_LOGGED_OFF)
        self.assertEqual(transfer.size, 0)
        self.assertIsNone(transfer.current_byte_offset)
        self.assertIsNone(transfer.file_attributes.bitrate)
        self.assertIsNone(transfer.file_attributes.length)
        self.assertIsNone(transfer.file_attributes.vbr)
        self.assertIsNone(transfer.file_attributes.sample_rate)
        self.assertIsNone(transfer.file_attributes.bit_depth)

        transfer = transfers[0]

        self.assertEqual(transfer.username, "user1")
        self.assertEqual(transfer.virtual_path, "Downloaded\\Song1.mp3")
        self.assertEqual(transfer.status, TransferStatus.PAUSED)
        self.assertEqual(transfer.size, 10093741)
        self.assertEqual(transfer.current_byte_offset, 5000)
        self.assertEqual(transfer.file_attributes.bitrate, 320)
        self.assertEqual(transfer.file_attributes.length, 252)
        self.assertIsNone(transfer.file_attributes.vbr)
        self.assertIsNone(transfer.file_attributes.sample_rate)
        self.assertIsNone(transfer.file_attributes.bit_depth)

        # File attribute dictionary represented as string (downgrade from >=3.3.0 to earlier and upgrade again)
        transfer = transfers[15]

        self.assertEqual(transfer.file_attributes.bitrate, 256)
        self.assertEqual(transfer.file_attributes.length, 476)
        self.assertIsNone(transfer.file_attributes.vbr)
        self.assertIsNone(transfer.file_attributes.sample_rate)
        self.assertIsNone(transfer.file_attributes.bit_depth)

        # Legacy bitrate/duration strings (Nicotine+ <3.3.0)
        transfer = transfers[14]

        self.assertEqual(transfer.file_attributes.bitrate, 128)
        self.assertEqual(transfer.file_attributes.length, 290)
        self.assertIsNone(transfer.file_attributes.vbr)
        self.assertIsNone(transfer.file_attributes.sample_rate)
        self.assertIsNone(transfer.file_attributes.bit_depth)

        # Legacy bitrate/duration strings (vbr) (Nicotine+ <3.3.0)
        transfer = transfers[13]

        self.assertEqual(transfer.file_attributes.bitrate, 238)
        self.assertEqual(transfer.file_attributes.length, 173)
        self.assertEqual(transfer.file_attributes.vbr, 1)
        self.assertIsNone(transfer.file_attributes.sample_rate)
        self.assertIsNone(transfer.file_attributes.bit_depth)

        # Empty legacy bitrate/duration strings (Nicotine+ <3.3.0)
        transfer = transfers[12]

        self.assertIsNone(transfer.file_attributes.bitrate)
        self.assertIsNone(transfer.file_attributes.length)
        self.assertIsNone(transfer.file_attributes.vbr)
        self.assertIsNone(transfer.file_attributes.sample_rate)
        self.assertIsNone(transfer.file_attributes.bit_depth)

    def test_save_downloads(self):
        """Verify that the order of the download list at the end of the session
        is identical to the one we loaded.

        Ignore the last four transfers, since their missing properties
        will be added at the end of the session.
        """

        old_transfers = core.downloads._load_transfers_file(TRANSFERS_FILE_PATH)[:12]
        core.downloads._save_transfers()
        saved_transfers = core.downloads._load_transfers_file(SAVED_TRANSFERS_FILE_PATH)[:12]

        self.assertEqual(old_transfers, saved_transfers)

    def test_queue_download(self):
        """Verify that new downloads are prepended to the list."""

        config.sections["transfers"]["usernamesubfolders"] = False

        core.downloads.enqueue_download("newuser", "Hello\\Path\\File.mp3", "")
        transfer = list(core.downloads.transfers.values())[-1]

        self.assertEqual(transfer.username, "newuser")
        self.assertEqual(transfer.virtual_path, "Hello\\Path\\File.mp3")
        self.assertEqual(transfer.folder_path, config.data_folder_path)

    def test_empty_basename(self):
        """Verify that an appropriate basename is used if virtual path is empty."""

        username = "abc"
        virtual_path = ""
        finished_folder_path = os.path.join(os.sep, "path", "to", "somewhere", "downloads")

        # Incomplete download
        incomplete_file_path = core.downloads.get_incomplete_download_file_path(username, virtual_path)
        incomplete_basename = os.path.basename(incomplete_file_path)

        self.assertEqual(incomplete_basename, "INCOMPLETE900150983cd24fb0d6963f7d28e17f72_")

        # Finished download
        finished_basename = core.downloads.get_download_basename(virtual_path, finished_folder_path)
        self.assertEqual(finished_basename, "_")

    def test_long_basename(self):
        """Verify that the basename in download paths doesn't exceed 255 bytes.

        The basename can be shorter than 255 bytes when a truncated
        multi-byte character is discarded.
        """

        username = "abc"
        finished_folder_path = os.path.join(os.sep, "path", "to", "somewhere", "downloads")

        # Short file extension
        virtual_path = ("Music\\Test\\片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片"
                        "片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片"
                        "片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片.mp3")
        incomplete_file_path = core.downloads.get_incomplete_download_file_path(username, virtual_path)
        incomplete_basename = os.path.basename(incomplete_file_path)

        self.assertLessEqual(
            len(incomplete_basename.encode()),
            core.downloads.get_basename_byte_limit(config.data_folder_path)
        )
        self.assertTrue(incomplete_basename.startswith("INCOMPLETE42d26e9276e024cdaeac645438912b88"))
        self.assertTrue(incomplete_basename.endswith(".mp3"))

        # Long file extension
        virtual_path = ("Music\\Test\\abc123456.片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片"
                        "片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片"
                        "片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片")
        incomplete_file_path = core.downloads.get_incomplete_download_file_path(username, virtual_path)
        incomplete_basename = os.path.basename(incomplete_file_path)

        self.assertLessEqual(
            len(incomplete_basename.encode()),
            core.downloads.get_basename_byte_limit(config.data_folder_path)
        )
        self.assertTrue(incomplete_basename.startswith("INCOMPLETEf98e3f07a3fc60e114534045f26707d2."))
        self.assertTrue(incomplete_basename.endswith("片"))

        # Finished download
        basename = ("片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片"
                    "片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片"
                    "片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片.mp3")
        finished_basename = core.downloads.get_download_basename(basename, finished_folder_path)

        self.assertLessEqual(
            len(finished_basename.encode()),
            core.downloads.get_basename_byte_limit(config.data_folder_path)
        )
        self.assertTrue(finished_basename.startswith("片"))
        self.assertTrue(finished_basename.endswith(".mp3"))

        basename = ("abc123456.片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片"
                    "片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片"
                    "片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片片")
        finished_basename = core.downloads.get_download_basename(basename, finished_folder_path)

        self.assertLessEqual(
            len(finished_basename.encode()),
            core.downloads.get_basename_byte_limit(config.data_folder_path)
        )
        self.assertTrue(finished_basename.startswith(".片"))
        self.assertTrue(finished_basename.endswith("片"))

    def test_download_folder_destination(self):
        """Verify that the correct download destination is used."""

        base = os.path.abspath(".")
        username = "newuser"
        folder_path = "Hello\\Path"
        config.sections["transfers"]["usernamesubfolders"] = False
        destination_default = core.downloads.get_folder_destination(username, folder_path)

        destination_custom = core.downloads.get_folder_destination(
            username, folder_path, download_folder_path="Hello Test Path 2")

        config.sections["transfers"]["usernamesubfolders"] = True
        destination_user = core.downloads.get_folder_destination(username, folder_path)

        folder_path = "Hello"
        destination_root = core.downloads.get_folder_destination(username, folder_path)

        folder_path = "Hello\\Path\\Depth\\Hello Depth Test Path"
        destination_depth = core.downloads.get_folder_destination(username, folder_path)

        self.assertEqual(destination_default, os.path.join(config.data_folder_path, "Path"))
        self.assertEqual(destination_custom, os.path.join(base, "Hello Test Path 2", "Path"))
        self.assertEqual(destination_user, os.path.join(config.data_folder_path, "newuser", "Path"))
        self.assertEqual(destination_root, os.path.join(config.data_folder_path, "newuser", "Hello"))
        self.assertEqual(destination_depth, os.path.join(config.data_folder_path, "newuser", "Hello Depth Test Path"))

    def test_download_subfolders(self):
        """Verify that subfolders are downloaded to the correct location."""

        base = os.path.abspath(".")
        username = "random"
        browsed_user = core.userbrowse.users[username] = BrowsedUser(username)
        browsed_user.public_folders = dict([
            ("share", [
                SharedFile(code=1, path="root1.mp3", size=1000, extension=None, attributes=FileAttributes())
            ]),
            ("share\\Music", [
                SharedFile(code=1, path="music1.mp3", size=1000000, extension=None, attributes=FileAttributes()),
                SharedFile(code=1, path="music2.mp3", size=2000000, extension=None, attributes=FileAttributes())
            ]),
            ("share\\Soulseek", [
                SharedFile(code=1, path="file1.mp3", size=3000000, extension=None, attributes=FileAttributes()),
                SharedFile(code=1, path="file2.mp3", size=4000000, extension=None, attributes=FileAttributes())
            ]),
            ("share\\Soulseek\\folder1", [
                SharedFile(code=1, path="file3.mp3", size=5000000, extension=None, attributes=FileAttributes())
            ]),
            ("share\\Soulseek\\folder1\\sub1", [
                SharedFile(code=1, path="file4.mp3", size=6000000, extension=None, attributes=FileAttributes())
            ]),
            ("share\\Soulseek\\folder2", [
                SharedFile(code=1, path="file5.mp3", size=7000000, extension=None, attributes=FileAttributes())
            ]),
            ("share\\Soulseek\\folder2\\sub2", [
                SharedFile(code=1, path="file6.mp3", size=8000000, extension=None, attributes=FileAttributes())
            ]),
            ("share\\SoulseekSecond", [
                SharedFile(code=1, path="file7.mp3", size=9000000, extension=None, attributes=FileAttributes()),
                SharedFile(code=1, path="file8.mp3", size=10000000, extension=None, attributes=FileAttributes())
            ])
        ])

        # Share root
        target_folder_path = "share"

        core.downloads.transfers.clear()
        core.userbrowse.download_folder(username, target_folder_path, download_folder_path="test", recurse=True)

        transfers = list(core.downloads.transfers.values())
        self.assertEqual(len(transfers), 11)

        self.assertEqual(transfers[10].folder_path, os.path.join(base, "test", "share", "SoulseekSecond"))
        self.assertEqual(transfers[9].folder_path, os.path.join(base, "test", "share", "SoulseekSecond"))
        self.assertEqual(transfers[8].folder_path, os.path.join(base, "test", "share", "Soulseek", "folder2", "sub2"))
        self.assertEqual(transfers[7].folder_path, os.path.join(base, "test", "share", "Soulseek", "folder2"))
        self.assertEqual(transfers[6].folder_path, os.path.join(base, "test", "share", "Soulseek", "folder1", "sub1"))
        self.assertEqual(transfers[5].folder_path, os.path.join(base, "test", "share", "Soulseek", "folder1"))
        self.assertEqual(transfers[4].folder_path, os.path.join(base, "test", "share", "Soulseek"))
        self.assertEqual(transfers[3].folder_path, os.path.join(base, "test", "share", "Soulseek"))
        self.assertEqual(transfers[2].folder_path, os.path.join(base, "test", "share", "Music"))
        self.assertEqual(transfers[1].folder_path, os.path.join(base, "test", "share", "Music"))
        self.assertEqual(transfers[0].folder_path, os.path.join(base, "test", "share"))

        # Share subfolder
        target_folder_path = "share\\Soulseek"

        core.downloads.transfers.clear()
        core.userbrowse.download_folder(username, target_folder_path, download_folder_path="test2", recurse=True)

        transfers = list(core.downloads.transfers.values())
        self.assertEqual(len(transfers), 6)

        self.assertEqual(transfers[5].folder_path, os.path.join(base, "test2", "Soulseek", "folder2", "sub2"))
        self.assertEqual(transfers[4].folder_path, os.path.join(base, "test2", "Soulseek", "folder2"))
        self.assertEqual(transfers[3].folder_path, os.path.join(base, "test2", "Soulseek", "folder1", "sub1"))
        self.assertEqual(transfers[2].folder_path, os.path.join(base, "test2", "Soulseek", "folder1"))
        self.assertEqual(transfers[1].folder_path, os.path.join(base, "test2", "Soulseek"))
        self.assertEqual(transfers[0].folder_path, os.path.join(base, "test2", "Soulseek"))

    def test_large_folder_asks_first(self):
        """Souldigger (D-088): from the configured number of files on, ask before
        downloading a folder. 0 never asks."""

        username = "large"
        browsed_user = core.userbrowse.users[username] = BrowsedUser(username)
        browsed_user.public_folders = {
            "share": [SharedFile(code=1, path=f"{number}.mp3", size=1000, extension=None,
                                 attributes=FileAttributes()) for number in range(5)]
        }
        asked = []

        def on_large_folder(*args):
            asked.append(args)

        events.connect("download-large-folder", on_large_folder)

        try:
            config.sections["transfers"]["sd_large_folder_files"] = 5
            core.downloads.transfers.clear()
            core.userbrowse.download_folder(username, "share", download_folder_path="test3")

            self.assertEqual(len(asked), 1)
            self.assertEqual(asked[0][2], 5)
            self.assertEqual(len(core.downloads.transfers), 0)

            config.sections["transfers"]["sd_large_folder_files"] = 0
            core.userbrowse.download_folder(username, "share", download_folder_path="test3")

            self.assertEqual(len(asked), 1)
            self.assertEqual(len(core.downloads.transfers), 5)

        finally:
            events.disconnect("download-large-folder", on_large_folder)
            config.sections["transfers"]["sd_large_folder_files"] = 1000

    def _finish_with_file(self, transfer, content=b"x"):

        incomplete_file_path = os.path.join(DATA_FOLDER_PATH, "INCOMPLETE-" + transfer.virtual_path[-6:])

        with open(incomplete_file_path, "wb") as file_handle:
            file_handle.write(content)

        transfer.file_handle = open(incomplete_file_path.encode(), "ab")  # pylint: disable=consider-using-with
        core.downloads._finish_transfer(transfer)  # pylint: disable=protected-access

    def test_album_arrives_whole(self):
        """Souldigger (D-081, D-266): the files of a folder download wait aside, and
        the album moves to its folder when the last file is finished."""

        destination = os.path.join(DATA_FOLDER_PATH, "Whole Album")
        core.downloads.transfers.clear()

        for number in range(1, 4):
            core.downloads.enqueue_download("albumuser", f"music\\Album\\0{number}.mp3", folder_path=destination,
                                            size=1)

        transfers = list(core.downloads.transfers.values())
        self._finish_with_file(transfers[0])
        self._finish_with_file(transfers[1])

        self.assertFalse(os.path.isdir(destination))
        staging = core.downloads._get_album_staging_folder(destination)  # pylint: disable=protected-access
        self.assertEqual(len([name for name in os.listdir(staging) if name.endswith(".mp3")]), 2)

        self._finish_with_file(transfers[2])

        self.assertEqual(sorted(os.listdir(destination)), ["01.mp3", "02.mp3", "03.mp3"])
        self.assertFalse(os.path.isdir(staging))

    def test_album_moves_when_missing_files_are_removed(self):
        """If files are missing and you take them off the list, what's there moves."""

        destination = os.path.join(DATA_FOLDER_PATH, "Partial Album")
        core.downloads.transfers.clear()

        for number in range(1, 3):
            core.downloads.enqueue_download("albumuser", f"music\\Partial\\0{number}.mp3", folder_path=destination,
                                            size=1)

        transfers = list(core.downloads.transfers.values())
        finished, missing = transfers[0], transfers[1]
        self._finish_with_file(finished)
        self.assertFalse(os.path.isdir(destination))

        core.downloads.clear_downloads(downloads=[missing])
        self.assertEqual(os.listdir(destination), ["01.mp3"])

    def test_delete_stale_incomplete_downloads(self):
        """Verify that only files matching the pattern for incomplete downloads are deleted."""

        file_names = (
            ("test_file.txt", True),
            ("test_file.mp3", True),
            ("INCOMPLETEsomefilename.mp3", True),
            ("INCOMPLETE435ed7e9f07f740abf511a62c00eef6e", True),
            ("INCOMPLETE435ed7e9f07f740abf511a62c00eef6efile.mp3", False)
        )

        for basename, _exists in file_names:
            file_path = os.path.join(DATA_FOLDER_PATH, basename)

            with open(file_path, "wb"):
                pass

            self.assertTrue(os.path.isfile(file_path))

        core.downloads._delete_stale_incomplete_downloads()

        for basename, exists in file_names:
            self.assertEqual(os.path.isfile(os.path.join(DATA_FOLDER_PATH, basename)), exists)
