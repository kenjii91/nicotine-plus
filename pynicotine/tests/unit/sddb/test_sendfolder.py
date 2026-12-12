# SPDX-FileCopyrightText: 2026 Nicotine+ Contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""«Send Them a Folder» (D-093, D-286)."""

import os

from unittest import TestCase
from unittest.mock import MagicMock
from unittest.mock import patch

from pynicotine.core import core
from pynicotine.sdsend import send_folder

MUSIC = os.path.join(os.sep, "music")
ALBUM = os.path.join(MUSIC, "Album")


class SendFolderTest(TestCase):

    def setUp(self):

        shares = MagicMock()

        def info(*parts):
            return {os.path.join(MUSIC, *parts): ["Music\\" + "\\".join(parts), 1000, None, None]}

        shares.share_dbs = {
            "public_files": {**info("Album", "01.flac"), **info("Album", "CD2", "02.flac"),
                             **info("Album 2", "01.flac")},
            "buddy_files": info("Album", "rare.flac")
        }
        shares.get_granted_paths.return_value = []
        shares.path_is_granted.return_value = False

        self.uploads = MagicMock()
        self.patches = [patch.object(core, "shares", shares), patch.object(core, "uploads", self.uploads)]

        for patcher in self.patches:
            patcher.start()

    def tearDown(self):

        for patcher in self.patches:
            patcher.stop()

    def test_sends_shared_files_and_subfolders_but_not_locked_ones(self):

        self.assertEqual(send_folder("vinil_bcn", ALBUM), (2, 1, True))

        sent = sorted(call.args[1] for call in self.uploads.enqueue_upload.call_args_list)
        self.assertEqual(sent, ["Music\\Album\\01.flac", "Music\\Album\\CD2\\02.flac"])

    def test_locked_files_go_if_they_have_access(self):

        core.shares.path_is_granted.return_value = True
        self.assertEqual(send_folder("vinil_bcn", ALBUM), (3, 0, True))

    def test_a_folder_you_dont_share(self):
        self.assertEqual(send_folder("vinil_bcn", os.path.join(os.sep, "elsewhere")), (0, 0, False))
