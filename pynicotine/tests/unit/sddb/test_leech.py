# SPDX-FileCopyrightText: 2026 Nicotine+ Contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Rules for people who don't share (D-041, D-042, D-176, D-177)."""

import os
import shutil
import tempfile
import time

from types import SimpleNamespace
from unittest import TestCase

from pynicotine.config import config
from pynicotine.core import core
from pynicotine.events import events
from pynicotine.sddb import DAY
from pynicotine.sddb import SouldiggerDatabase
from pynicotine.slskmessages import SetSlowedUsers
from pynicotine.slskmessages import TransferRejectReason


class FakeUploads:

    def __init__(self):
        self.active_users = {}
        self.queued_users = {}
        self.failed_users = {}
        self.cleared = []

    def clear_uploads(self, uploads=None, statuses=None, denied_message=None):  # pylint: disable=unused-argument

        self.cleared.append((list(uploads), denied_message))

        for upload in uploads:
            self.queued_users.get(upload.username, {}).pop(upload.virtual_path, None)


class LeechRulesTest(TestCase):

    def setUp(self):

        self.temp_path = tempfile.mkdtemp()
        config.set_data_folder(self.temp_path)
        config.set_config_file(os.path.join(self.temp_path, "temp_config"))

        core.init_components(enabled_components={"souldigger", "leechrules"})
        core.souldigger.db = SouldiggerDatabase(":memory:")
        core.souldigger.db.open()

        options = config.sections["souldigger"]
        options["min_shared_files"] = 10
        options["messaged_leechers"] = []
        options["heavy_downloaders"] = True
        options["heavy_downloaders_files"] = 50
        options["heavy_downloaders_action"] = "slow"

        self.uploads = core.uploads = FakeUploads()
        self.browsed = []
        core.userbrowse = SimpleNamespace(request_user_shares=self.browsed.append)
        self.messages = []
        core.privatechat = SimpleNamespace(send_message=lambda user, line: self.messages.append((user, line)))
        self.network_messages = []
        events.connect("queue-network-message", self.network_messages.append)

    def tearDown(self):

        core.uploads = core.userbrowse = core.privatechat = None
        core.souldigger.db.close()
        core.quit()
        events.process_thread_events()
        shutil.rmtree(self.temp_path)

    def queue(self, user, virtual_path="Music\\song.flac"):

        transfer = SimpleNamespace(username=user, virtual_path=virtual_path)
        self.uploads.queued_users.setdefault(user, {})[virtual_path] = transfer
        core.leechrules.upload_queued(user)
        return transfer

    def test_leecher_is_denied_and_messaged_once(self):

        transfer = self.queue("leecher")
        core.leechrules.user_stats("leecher", 0)

        # Zero files according to the server: the real list is checked first
        self.assertEqual(self.browsed, ["leecher"])
        self.assertEqual(self.uploads.cleared, [])

        core.leechrules.user_stats("leecher", 3, source="peer")

        self.assertEqual(self.uploads.cleared, [([transfer], TransferRejectReason.FILE_NOT_SHARED)])
        self.assertEqual(self.messages, [("leecher", "Hey, Soulseek works because we all share. Share at least 10 "
                                                     "files and my music is yours. Cheers!")])

        # A new request in the same session is denied right away, without a new message
        second_transfer = self.queue("leecher", "Music\\other.flac")
        self.assertEqual(self.uploads.cleared[-1], ([second_transfer], TransferRejectReason.FILE_NOT_SHARED))
        self.assertEqual(len(self.messages), 1)

    def test_block_lifts_by_itself(self):

        self.queue("leecher")
        core.leechrules.user_stats("leecher", 3, source="peer")
        self.assertIn("leecher", config.sections["souldigger"]["messaged_leechers"])

        # Next session they share enough
        core.leechrules._probed_users.clear()  # pylint: disable=protected-access
        self.queue("leecher", "Music\\other.flac")
        core.leechrules.user_stats("leecher", 200)

        self.assertEqual(len(self.uploads.cleared), 1)
        self.assertNotIn("leecher", config.sections["souldigger"]["messaged_leechers"])

    def test_zero_is_like_soulseek(self):

        config.sections["souldigger"]["min_shared_files"] = 0
        config.sections["souldigger"]["heavy_downloaders"] = False

        self.queue("anyone")
        core.leechrules.user_stats("anyone", 0, source="peer")

        self.assertEqual(self.uploads.cleared, [])
        self.assertEqual(self.messages, [])

    def test_my_groups_are_never_denied(self):

        database = core.souldigger.db
        database.add_group_member(database.create_group("Amics"), "marta_k")

        self.queue("marta_k")
        core.leechrules.user_stats("marta_k", 0, source="peer")

        self.assertEqual(self.uploads.cleared, [])
        self.assertEqual(self.messages, [])

    def test_heavy_downloader_is_slowed_then_released(self):

        config.sections["souldigger"]["min_shared_files"] = 0
        database = core.souldigger.db

        for number in range(51):
            database.add_transfer("up", "glutton", f"Music\\{number}.flac", "done")

        self.queue("glutton")
        core.leechrules.user_stats("glutton", 0, source="peer")

        self.assertTrue(core.leechrules.is_slowed("glutton"))
        slowed = [msg for msg in self.network_messages if isinstance(msg, SetSlowedUsers)]
        self.assertEqual(slowed[-1].usernames, frozenset({"glutton"}))
        self.assertEqual(self.uploads.cleared, [])

        # They start sharing: back to normal speed
        core.leechrules.user_stats("glutton", 30, source="peer")
        self.assertFalse(core.leechrules.is_slowed("glutton"))
        slowed = [msg for msg in self.network_messages if isinstance(msg, SetSlowedUsers)]
        self.assertEqual(slowed[-1].usernames, frozenset())

    def test_heavy_downloader_can_be_denied(self):

        config.sections["souldigger"]["min_shared_files"] = 0
        config.sections["souldigger"]["heavy_downloaders_action"] = "deny"
        database = core.souldigger.db

        for number in range(51):
            database.add_transfer("up", "glutton", f"Music\\{number}.flac", "done")

        transfer = self.queue("glutton")
        core.leechrules.user_stats("glutton", 0, source="peer")

        self.assertEqual(self.uploads.cleared, [([transfer], TransferRejectReason.FILE_NOT_SHARED)])
        self.assertFalse(core.leechrules.is_slowed("glutton"))

    def test_own_minimum_after_grace_period(self):

        core.shares = SimpleNamespace(get_num_shared_files=lambda: 4)
        self.addCleanup(setattr, core, "shares", None)
        now = time.time()

        # The first 30 days, nothing is blocked
        self.assertEqual(core.leechrules.get_own_grace_days_left(now), 30)
        self.assertFalse(core.leechrules.own_downloads_blocked(now))

        self.assertTrue(core.leechrules.own_downloads_blocked(now + 30 * DAY + 1))

        # Enough files, or a minimum of 0: never blocked
        core.shares = SimpleNamespace(get_num_shared_files=lambda: 10)
        self.assertFalse(core.leechrules.own_downloads_blocked(now + 31 * DAY))

        core.shares = SimpleNamespace(get_num_shared_files=lambda: 4)
        config.sections["souldigger"]["min_shared_files"] = 0
        self.assertFalse(core.leechrules.own_downloads_blocked(now + 31 * DAY))
