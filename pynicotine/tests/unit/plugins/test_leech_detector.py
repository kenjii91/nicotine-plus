# SPDX-FileCopyrightText: 2026 Nicotine+ Contributors
# SPDX-License-Identifier: GPL-3.0-or-later

from types import SimpleNamespace
from unittest import TestCase

from pynicotine.plugins.leech_detector import Plugin
from pynicotine.slskmessages import TransferRejectReason


class FakeUploads:

    def __init__(self):
        self.active_users = {}
        self.queued_users = {}
        self.failed_users = {}
        self.cleared = []

    def clear_uploads(self, uploads=None, _statuses=None, denied_message=None):
        self.cleared.append((list(uploads), denied_message))

        for upload in uploads:
            self.queued_users.get(upload.username, {}).pop(upload.virtual_path, None)


class LeechDetectorTest(TestCase):

    def setUp(self):

        self.uploads = FakeUploads()
        core = SimpleNamespace(
            uploads=self.uploads,
            buddies=SimpleNamespace(users={}),
            users=SimpleNamespace(watched={}, request_user_stats=lambda user: None),
            userbrowse=SimpleNamespace(request_user_shares=lambda user: None)
        )
        self.plugin = Plugin()
        self.plugin.core = core
        self.plugin.log = lambda *_args, **_kwargs: None
        self.sent_messages = []
        self.plugin.send_private = lambda user, line, **_kwargs: self.sent_messages.append((user, line))

    def queue(self, user, virtual_path="Music\\song.flac"):
        transfer = SimpleNamespace(username=user, virtual_path=virtual_path)
        self.uploads.queued_users.setdefault(user, {})[virtual_path] = transfer
        self.plugin.upload_queued_notification(user, virtual_path, "/real/path")
        return transfer

    def stats(self, user, files, dirs, source="server"):
        self.plugin.user_stats_notification(user, {"files": files, "dirs": dirs, "source": source})

    def test_leecher_is_denied_and_messaged_once(self):

        transfer = self.queue("leecher")
        self.stats("leecher", files=0, dirs=0)

        # Zero files according to the server: shares are requested from the peer first
        self.assertEqual(self.uploads.cleared, [])

        self.stats("leecher", files=0, dirs=0, source="peer")

        self.assertEqual(self.uploads.cleared, [([transfer], TransferRejectReason.FILE_NOT_SHARED)])
        self.assertEqual(len(self.sent_messages), 1)
        self.assertIn("leecher", self.plugin.settings["detected_leechers"])

        # A new request in the same session is denied right away, without a new message
        second_transfer = self.queue("leecher", "Music\\other.flac")

        self.assertEqual(self.uploads.cleared[-1], ([second_transfer], TransferRejectReason.FILE_NOT_SHARED))
        self.assertEqual(len(self.sent_messages), 1)

    def test_sharing_user_is_accepted(self):

        self.queue("sharer")
        self.stats("sharer", files=500, dirs=20)

        self.assertEqual(self.uploads.cleared, [])
        self.assertEqual(self.sent_messages, [])

    def test_buddy_is_never_denied(self):

        self.plugin.core.buddies.users["friend"] = {}
        self.queue("friend")
        self.stats("friend", files=0, dirs=0, source="peer")

        self.assertEqual(self.uploads.cleared, [])

    def test_known_leecher_from_previous_session_is_denied_without_message(self):

        self.plugin.settings["detected_leechers"].append("oldleecher")
        transfer = self.queue("oldleecher")
        self.stats("oldleecher", files=2, dirs=0)

        self.assertEqual(self.uploads.cleared, [([transfer], TransferRejectReason.FILE_NOT_SHARED)])
        self.assertEqual(self.sent_messages, [])

    def test_message_only_mode_keeps_original_behaviour(self):

        self.plugin.settings["deny_leechers"] = False
        self.queue("leecher")
        self.stats("leecher", files=0, dirs=0)
        self.stats("leecher", files=0, dirs=0, source="peer")

        self.assertEqual(self.uploads.cleared, [])
        self.assertEqual(self.sent_messages, [])

        self.plugin.upload_finished_notification("leecher", "Music\\song.flac", "/real/path")

        self.assertEqual(len(self.sent_messages), 1)

    def test_default_minimum_is_ten_files(self):

        transfer = self.queue("smallsharer")
        self.stats("smallsharer", files=5, dirs=2)

        self.assertEqual(self.uploads.cleared, [([transfer], TransferRejectReason.FILE_NOT_SHARED)])
        self.assertEqual(self.sent_messages, [
            ("smallsharer", "Hey, Soulseek works because we all share. Share at least 10 files "
                            "and my music is yours. Cheers!")
        ])

    def test_minimum_is_configurable(self):

        self.plugin.settings["num_files"] = 3

        self.queue("smallsharer")
        self.stats("smallsharer", files=5, dirs=2)

        self.assertEqual(self.uploads.cleared, [])
        self.assertEqual(self.sent_messages, [])

    def test_zero_minimum_works_like_original_soulseek(self):
        """With a minimum of 0 files, nobody is checked, denied or messaged,
        not even users who share nothing or were detected as leechers before."""

        self.plugin.settings["num_files"] = 0
        self.plugin.settings["detected_leechers"].append("oldleecher")
        self.plugin.loaded_notification()

        for user in ("nothing", "oldleecher"):
            self.queue(user)
            self.stats(user, files=0, dirs=0)
            self.stats(user, files=0, dirs=0, source="peer")

        self.assertEqual(self.uploads.cleared, [])
        self.assertEqual(self.sent_messages, [])
        self.assertEqual(self.plugin.settings["num_files"], 0)

    def test_lowering_minimum_unblocks_previous_leecher(self):

        self.plugin.settings["detected_leechers"].append("smallsharer")
        self.plugin.settings["num_files"] = 3

        self.queue("smallsharer")
        self.stats("smallsharer", files=5, dirs=2)

        self.assertEqual(self.uploads.cleared, [])
        self.assertNotIn("smallsharer", self.plugin.settings["detected_leechers"])
