# SPDX-FileCopyrightText: 2026 Nicotine+ Contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""The activity center, the bell (D-150)."""

import os
import shutil
import tempfile

from unittest import TestCase

from pynicotine.config import config
from pynicotine.core import core
from pynicotine.events import events
from pynicotine.sdactivity import is_kind_enabled
from pynicotine.slskmessages import MessageUser


class ActivityTest(TestCase):

    def setUp(self):

        self.temp_path = tempfile.mkdtemp()
        config.set_data_folder(os.path.join(self.temp_path, "data"))
        config.set_config_file(os.path.join(self.temp_path, "data", "config"))

        core.init_components(enabled_components={"souldigger", "activity", "users", "notifications"})
        config.load_config(isolated_mode=True)
        config.sections["souldigger"]["backup_folder"] = os.path.join(self.temp_path, "Còpies")
        events.emit("start")

    def tearDown(self):
        core.quit()
        shutil.rmtree(self.temp_path)

    def test_messages_while_away_are_one_item_per_person(self):

        for _number in range(3):
            core.activity._message_user(  # pylint: disable=protected-access
                MessageUser(username="vinil_bcn", message="hola", is_new_message=False, timestamp=100))

        # A message that arrives while connected doesn't go to the bell
        core.activity._message_user(  # pylint: disable=protected-access
            MessageUser(username="pere.k", message="ei", is_new_message=True))

        items = core.activity.get_items()
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["data"]["count"], 3)
        self.assertEqual(core.activity.count_unseen(), 1)

        core.activity.mark_all_seen()
        self.assertEqual(core.activity.count_unseen(), 0)

    def test_leecher_once_a_day(self):

        core.activity.leecher_blocked("xavi_lp", 3, 10)
        core.activity.leecher_blocked("xavi_lp", 3, 10)
        self.assertEqual([item["kind"] for item in core.activity.get_items()], ["leech"])

    def test_default_kinds(self):

        self.assertTrue(is_kind_enabled("request"))
        self.assertFalse(is_kind_enabled("leech"))

        config.sections["notifications"]["sd_kinds"] = {"request": False}
        self.assertFalse(is_kind_enabled("request"))
