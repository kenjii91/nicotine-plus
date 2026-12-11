# SPDX-FileCopyrightText: 2026 Nicotine+ Contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Souldigger: upload queue levels (D-045, D-046, D-180)."""

import os
import shutil

from unittest import TestCase

from pynicotine.config import config
from pynicotine.core import core
from pynicotine.sddb import SouldiggerDatabase
from pynicotine.slskmessages import initial_token
from pynicotine.transfers import Transfer
from pynicotine.transfers import TransferStatus

DATA_FOLDER_PATH = os.path.join(os.path.dirname(os.path.realpath(__file__)), "temp_data_levels")


class QueueLevelsTest(TestCase):

    # pylint: disable=protected-access

    def setUp(self):

        config.set_data_folder(DATA_FOLDER_PATH)
        config.set_config_file(os.path.join(DATA_FOLDER_PATH, "temp_config"))

        core.init_components(enabled_components={
            "users", "pluginhandler", "shares", "statistics", "uploads", "buddies", "souldigger"}
        )
        core.start()
        core.souldigger.db = SouldiggerDatabase(":memory:")
        core.souldigger.db.open()
        database = core.souldigger.db
        database.add_group_member(database.create_group("Amics"), "marta_k")

        config.sections["souldigger"]["queue_order"] = "levels"
        config.sections["transfers"]["fifoqueue"] = False
        core.users.privileged = {"privileged"}
        core.uploads.transfers.clear()

    def tearDown(self):
        core.souldigger.db.close()
        core.quit()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(DATA_FOLDER_PATH)

    def queue(self, usernames):

        transfers = []

        for username in usernames:
            transfer = Transfer(username, f"{username}/{len(core.uploads.transfers)}", folder_path="", size=0)
            core.uploads._enqueue_transfer(transfer)
            core.uploads._append_transfer(transfer)
            core.uploads._update_transfer(transfer)
            transfers.append(transfer)

        return transfers

    def take_all(self):

        order = []
        token = initial_token()

        while True:
            candidate, _has_active_uploads = core.uploads._get_upload_candidate()

            if candidate is None:
                return order

            order.append(candidate.username)
            core.uploads._dequeue_transfer(candidate)
            core.uploads._activate_transfer(candidate, token)
            core.uploads._finish_transfer(candidate)
            core.uploads._clear_transfer(candidate)
            token += 1

    def test_privileged_then_groups_then_rest(self):

        self.queue(["anna", "anna", "marta_k", "marta_k", "privileged", "pere"])
        self.assertEqual(self.take_all(), ["privileged", "marta_k", "marta_k", "anna", "pere", "anna"])

    def test_status_and_position(self):

        transfers = self.queue(["anna", "marta_k", "privileged"])
        anna, marta = transfers[0], transfers[1]

        self.assertEqual(marta.status, TransferStatus.QUEUED_PRIORITIZED)
        self.assertEqual(anna.status, TransferStatus.QUEUED)

        # Everything of the higher levels goes first
        self.assertEqual(core.uploads.get_queue_position(marta), 1 + 1 + 1)
        self.assertEqual(core.uploads.get_queue_position(anna), 2 + 1 + 1)

    def test_like_soulseek(self):
        """Only Soulseek's privileged users go first."""

        config.sections["souldigger"]["queue_order"] = "soulseek"
        self.queue(["anna", "marta_k", "privileged"])
        self.assertEqual(self.take_all(), ["privileged", "anna", "marta_k"])

    def test_groups_without_queue_limits(self):
        """D-180: optional, off by default."""

        config.sections["souldigger"]["groups_no_limits"] = False
        self.assertTrue(core.uploads.queue_limits_apply("marta_k"))

        config.sections["souldigger"]["groups_no_limits"] = True
        self.assertFalse(core.uploads.queue_limits_apply("marta_k"))
        self.assertTrue(core.uploads.queue_limits_apply("anna"))
