# SPDX-FileCopyrightText: 2026 Nicotine+ Contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""The database opens with the program, closes with it, and makes the weekly backup (D-155)."""

import os
import shutil
import tempfile
import time

from unittest import TestCase

from pynicotine.config import config
from pynicotine.core import core
from pynicotine.events import events
from pynicotine.sddb import DAY
from pynicotine.sddb import SouldiggerDatabase


class SouldiggerComponentTest(TestCase):

    def setUp(self):

        self.temp_path = tempfile.mkdtemp()
        config.set_data_folder(os.path.join(self.temp_path, "data"))
        config.set_config_file(os.path.join(self.temp_path, "data", "config"))

        core.init_components(enabled_components={"souldigger"})
        config.load_config(isolated_mode=True)
        config.sections["souldigger"]["backup_folder"] = os.path.join(self.temp_path, "Còpies")
        events.emit("start")

    def tearDown(self):
        core.quit()
        shutil.rmtree(self.temp_path)

    def test_open_and_first_backup(self):

        self.assertTrue(core.souldigger.db.is_open)
        self.assertTrue(os.path.isfile(os.path.join(config.data_folder_path, "souldigger.db")))

        # First start: there's no copy yet, so one is made
        backups = SouldiggerDatabase.list_backups(config.sections["souldigger"]["backup_folder"])
        self.assertEqual(len(backups), 1)

        self.assertFalse(core.souldigger.is_backup_due())
        self.assertTrue(core.souldigger.is_backup_due(now=time.time() + 7 * DAY))

    def test_people_i_follow_search(self):
        """«People I Follow» (D-064) searches Souldigger's follows."""

        from pynicotine.search import Search  # pylint: disable=import-outside-toplevel

        core.souldigger.db.follow("laia_m")
        self.assertEqual(Search.get_followed_users(), ["laia_m"])

    def test_backup_now(self):

        file_path = core.souldigger.backup_now()
        self.assertTrue(os.path.isfile(file_path))

    def test_public_interest_and_marker(self):
        """D-172, D-173: the public interest is off by default; who uses Souldigger is
        remembered."""

        from types import SimpleNamespace
        from pynicotine.slskmessages import AddThingILike

        sent = []
        events.connect("queue-network-message", sent.append)
        login = SimpleNamespace(success=True)

        self.assertFalse(config.sections["souldigger"]["public_interest"])
        events.emit("server-login", login)
        self.assertEqual(sent, [])

        config.sections["souldigger"]["public_interest"] = True
        events.emit("server-login", login)
        self.assertIsInstance(sent[0], AddThingILike)
        self.assertEqual(sent[0].item, "souldigger")

        core.souldigger.set_public_interest(False)  # Offline: nothing to send
        self.assertEqual(len(sent), 1)
        self.assertFalse(config.sections["souldigger"]["public_interest"])

        core.souldigger.user_seen_with_marker("laia_m")
        self.assertTrue(core.souldigger.uses_souldigger("laia_m"))
        self.assertFalse(core.souldigger.uses_souldigger("anna"))
