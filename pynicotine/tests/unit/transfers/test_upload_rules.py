# SPDX-FileCopyrightText: 2026 Nicotine+ Contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Souldigger: places per person, small files, stuck uploads, full queues and
«Frena les pujades» (D-049, D-050, D-178, D-179)."""

import os
import shutil
import time

from unittest import TestCase

from pynicotine.config import config
from pynicotine.core import core
from pynicotine.events import events
from pynicotine.sdslowdown import UploadSlowdown
from pynicotine.slskmessages import SetUploadLimit
from pynicotine.slskmessages import TransferRejectReason
from pynicotine.slskmessages import UploadDenied
from pynicotine.slskmessages import UserStatus
from pynicotine.slskmessages import initial_token
from pynicotine.transfers import Transfer
from pynicotine.transfers import TransferStatus

DATA_FOLDER_PATH = os.path.join(os.path.dirname(os.path.realpath(__file__)), "temp_data_upload_rules")


class UploadRulesTest(TestCase):

    # pylint: disable=protected-access

    def setUp(self):

        config.set_data_folder(DATA_FOLDER_PATH)
        config.set_config_file(os.path.join(DATA_FOLDER_PATH, "temp_config"))

        if not os.path.exists(DATA_FOLDER_PATH):
            os.makedirs(DATA_FOLDER_PATH)

        core.init_components(enabled_components={
            "users", "pluginhandler", "shares", "statistics", "uploads", "downloads", "buddies", "slowdown"}
        )
        config.sections["transfers"]["downloaddir"] = DATA_FOLDER_PATH
        config.sections["transfers"]["incompletedir"] = DATA_FOLDER_PATH
        config.sections["transfers"]["fifoqueue"] = False

        self.network_messages = []
        events.connect("queue-network-message", self._queue_network_message)

        core.start()
        core.uploads.transfers.clear()
        self.token = initial_token()

    def tearDown(self):
        core.quit()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(DATA_FOLDER_PATH)

    def _queue_network_message(self, msg):
        self.network_messages.append(msg)

    def queue(self, username, num_files):

        for _ in range(num_files):
            transfer = Transfer(username, f"{username}/{len(core.uploads.transfers)}", folder_path="", size=0)
            core.uploads._enqueue_transfer(transfer)
            core.uploads._append_transfer(transfer)
            core.uploads._update_transfer(transfer)

    def start_next(self):

        candidate, _has_active_uploads = core.uploads._get_upload_candidate()

        if candidate is None:
            return None

        self.token += 1
        core.uploads._dequeue_transfer(candidate)
        core.uploads._activate_transfer(candidate, self.token)
        return candidate.username

    # Places per person (D-050) #

    def test_two_places_per_person_by_turns(self):

        config.sections["souldigger"]["upload_slots_per_user"] = 2
        self.queue("anna", 5)
        self.queue("biel", 5)

        started = [self.start_next() for _ in range(5)]

        # By turns, and nobody gets more than two files at the same time
        self.assertEqual(started, ["anna", "biel", "anna", "biel", None])

    def test_one_place_per_person(self):

        config.sections["souldigger"]["upload_slots_per_user"] = 1
        self.queue("anna", 3)

        self.assertEqual([self.start_next(), self.start_next()], ["anna", None])

    def test_small_files_dont_wait(self):

        self.assertTrue(core.uploads.is_small_file(50 * 1024))
        self.assertFalse(core.uploads.is_small_file(100 * 1024))

        config.sections["souldigger"]["small_files_now"] = False
        self.assertFalse(core.uploads.is_small_file(50 * 1024))

    # Stuck uploads (D-049) #

    def test_stuck_uploads_are_tried_again_at_the_end(self):

        config.sections["souldigger"]["upload_slots_per_user"] = 1
        self.queue("anna", 1)
        self.queue("biel", 1)

        self.assertEqual(self.start_next(), "anna")
        upload = next(iter(core.uploads.active_users["anna"].values()))
        core.uploads._abort_transfer(upload, status=TransferStatus.CONNECTION_CLOSED)

        core.uploads._retry_failed_uploads()

        self.assertEqual(upload.status, TransferStatus.QUEUED)
        self.assertEqual([self.start_next(), self.start_next()], ["biel", "anna"])

    # Full queue on the other side (D-178) #

    def test_full_queue_goes_back_by_itself(self):

        config.sections["transfers"]["usernamesubfolders"] = False
        core.users.login_status = UserStatus.ONLINE
        core.users.statuses["carla"] = UserStatus.ONLINE

        for number in range(3):
            core.downloads.enqueue_download("carla", f"Music\\{number}.flac", DATA_FOLDER_PATH)

        for number in range(3):
            msg = UploadDenied(file_path=f"Music\\{number}.flac", reason=TransferRejectReason.TOO_MANY_FILES)
            msg.username = "carla"
            core.downloads._upload_denied(msg)

        # All three wait, without asking again straight away
        self.assertNotIn("carla", core.downloads.queued_users)
        self.assertEqual(len(core.downloads.failed_users["carla"]), 3)

        retry_time = core.downloads.get_queue_full_retry_time("carla")
        self.assertAlmostEqual(retry_time, time.time() + core.downloads.QUEUE_FULL_RETRY_DELAY, delta=5)

        # Not yet
        core.downloads._retry_queue_full_downloads()
        self.assertNotIn("carla", core.downloads.queued_users)

        # Time's up
        core.downloads._queue_full_retry_times["carla"] = time.time() - 1
        core.downloads._retry_queue_full_downloads()

        self.assertEqual(len(core.downloads.queued_users["carla"]), 3)
        self.assertIsNone(core.downloads.get_queue_full_retry_time("carla"))

    # «Frena les pujades» (D-051, D-053, D-054, D-179) #

    def test_schedule(self):

        def at(hours, minutes):
            return time.mktime((2026, 12, 11, hours, minutes, 0, 0, 0, -1))

        self.assertTrue(UploadSlowdown.is_in_schedule("09:00", "18:00", at(9, 0)))
        self.assertTrue(UploadSlowdown.is_in_schedule("09:00", "18:00", at(17, 59)))
        self.assertFalse(UploadSlowdown.is_in_schedule("09:00", "18:00", at(18, 0)))
        self.assertFalse(UploadSlowdown.is_in_schedule("09:00", "18:00", at(8, 30)))

        # Crossing midnight
        self.assertTrue(UploadSlowdown.is_in_schedule("18:00", "0:00", at(23, 30)))
        self.assertFalse(UploadSlowdown.is_in_schedule("18:00", "0:00", at(0, 30)))
        self.assertTrue(UploadSlowdown.is_in_schedule("22:00", "6:00", at(2, 0)))

        # Nonsense
        self.assertFalse(UploadSlowdown.is_in_schedule("9", "9", at(9, 0)))
        self.assertFalse(UploadSlowdown.is_in_schedule("abc", "18:00", at(12, 0)))

    def last_upload_limit(self):
        return [msg for msg in self.network_messages if isinstance(msg, SetUploadLimit)][-1]

    def test_slowdown_and_pause(self):

        options = config.sections["souldigger"]
        config.sections["transfers"]["use_upload_speed_limit"] = "unlimited"

        core.slowdown.check()
        self.assertIsNone(core.slowdown.get_limit())
        self.assertEqual(self.last_upload_limit().speed_limit, 0)

        # All day long, so that the test doesn't depend on the time
        options["slowdown_schedule"] = True
        options["slowdown_schedule_from"] = "0:00"
        options["slowdown_schedule_to"] = "23:59"
        options["slowdown_schedule_speed"] = 50
        core.slowdown.check()

        self.assertEqual(core.slowdown.get_active_reasons(), ("schedule",))
        self.assertEqual(self.last_upload_limit().speed_limit, 50)
        self.assertTrue(self.last_upload_limit().limit_by_total)

        # A lower normal limit wins
        config.sections["transfers"]["use_upload_speed_limit"] = "primary"
        config.sections["transfers"]["uploadlimit"] = 30
        config.sections["transfers"]["limitby"] = True
        core.uploads.update_transfer_limits()
        self.assertEqual(self.last_upload_limit().speed_limit, 30)

        # «Pausa les pujades»
        options["slowdown_schedule_speed"] = 0
        core.slowdown.check()

        self.assertTrue(core.slowdown.is_paused())
        self.assertEqual(self.last_upload_limit().speed_limit, UploadSlowdown.PAUSED_SPEED)
        self.assertFalse(core.uploads.is_new_upload_accepted(enforce_limits=False))

        options["slowdown_schedule"] = False
        core.slowdown.check()
        self.assertIsNone(core.slowdown.get_limit())
        self.assertEqual(self.last_upload_limit().speed_limit, 30)
