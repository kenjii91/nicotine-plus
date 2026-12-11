# SPDX-FileCopyrightText: 2026 Nicotine+ Contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Bans with a duration, a note and two switches (D-019, D-022), kept in the database."""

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


class BansTest(TestCase):

    def setUp(self):

        self.temp_path = tempfile.mkdtemp()
        config.set_data_folder(self.temp_path)
        config.set_config_file(os.path.join(self.temp_path, "temp_config"))

        core.init_components(enabled_components={"network_filter", "souldigger", "users"})
        config.sections["server"]["banlist"] = ["old_leech"]
        config.sections["server"]["ignorelist"] = ["old_spammer", "old_leech"]

        core.souldigger.db = SouldiggerDatabase(":memory:")
        core.souldigger.db.open()
        core.network_filter._start()  # pylint: disable=protected-access

    def tearDown(self):
        core.souldigger.db.close()
        core.quit()
        events.process_thread_events()
        shutil.rmtree(self.temp_path)

    def test_config_bans_move_to_database_once(self):

        db = core.souldigger.db
        self.assertEqual(db.get_ban("old_leech")["block_downloads"], 1)
        self.assertEqual(db.get_ban("old_leech")["hide_messages"], 1)
        self.assertEqual(db.get_ban("old_spammer")["block_downloads"], 0)

        # Removed from the database: it doesn't come back from the config copy
        core.network_filter.remove_ban("old_spammer")
        core.network_filter.sync_bans_with_database()

        self.assertIsNone(db.get_ban("old_spammer"))
        self.assertFalse(core.network_filter.is_user_ignored("old_spammer"))
        self.assertNotIn("old_spammer", config.sections["server"]["ignorelist"])

    def test_ban_dialog(self):

        core.network_filter.ban("dj_ghost77", duration=7 * DAY, note="leecher", hide_messages=True)

        ban = core.souldigger.db.get_ban("dj_ghost77")
        self.assertEqual(ban["note"], "leecher")
        self.assertAlmostEqual(ban["expires_at"], time.time() + 7 * DAY, delta=5)
        self.assertTrue(core.network_filter.is_user_banned("dj_ghost77"))
        self.assertTrue(core.network_filter.is_user_ignored("dj_ghost77"))

    def test_switches_keep_the_rest_of_the_ban(self):

        core.network_filter.ban("dj_ghost77", duration=7 * DAY, note="leecher", hide_messages=True)
        core.network_filter.unignore_user("dj_ghost77")

        ban = core.souldigger.db.get_ban("dj_ghost77")
        self.assertEqual((ban["block_downloads"], ban["hide_messages"], ban["note"]), (1, 0, "leecher"))

        core.network_filter.unban_user("dj_ghost77")
        self.assertIsNone(core.souldigger.db.get_ban("dj_ghost77"))

        core.network_filter.ignore_user("chatty")
        ban = core.souldigger.db.get_ban("chatty")
        self.assertEqual((ban["block_downloads"], ban["hide_messages"]), (0, 1))

    def test_expired_ban_goes_away(self):

        core.network_filter.ban("dj_ghost77", duration=1)
        core.souldigger.db.clean_up(now=int(time.time()) + 10)
        core.network_filter.sync_bans_with_database()

        self.assertFalse(core.network_filter.is_user_banned("dj_ghost77"))
        self.assertNotIn("dj_ghost77", config.sections["server"]["banlist"])

    def test_ip_ban_ends_with_the_ban(self):
        """«Veta també la seva IP» (D-175): the IP ban goes away with the ban, but IP
        bans made elsewhere stay."""

        db = core.souldigger.db
        ipblocklist = config.sections["server"]["ipblocklist"]
        ipblocklist["10.0.0.9"] = "someone_else"

        core.network_filter.ban("dj_ghost77", duration=DAY, block_downloads=True, ban_ip=True)
        self.assertIn("dj_ghost77", ipblocklist.values())
        self.assertIsNotNone(db.get_ban("dj_ghost77")["ip_address"])

        # The ban expires
        with db.transaction() as connection:
            connection.execute("UPDATE bans SET expires_at = ? WHERE username = ?",
                               (int(time.time()) - 1, "dj_ghost77"))

        db.clean_up()
        core.network_filter.sync_bans_with_database()

        self.assertNotIn("dj_ghost77", ipblocklist.values())
        self.assertEqual(ipblocklist.get("10.0.0.9"), "someone_else")

        # Removing a ban by hand also removes its IP ban
        core.network_filter.ban("noise_kid88", ban_ip=True)
        core.network_filter.remove_ban("noise_kid88")
        self.assertNotIn("noise_kid88", ipblocklist.values())
