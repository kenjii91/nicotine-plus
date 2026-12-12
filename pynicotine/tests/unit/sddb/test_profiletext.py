# SPDX-FileCopyrightText: 2026 Nicotine+ Contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""The text others read in your profile, with each block for whoever may see it (D-341)."""

import os
import shutil
import tempfile

from unittest import TestCase

from pynicotine.config import config
from pynicotine.core import core
from pynicotine.events import events
from pynicotine.sdprofiletext import build_profile_text
from pynicotine.sdprofiletext import split_rules


class ProfileTextTest(TestCase):

    def setUp(self):

        self.temp_path = tempfile.mkdtemp()
        config.set_data_folder(os.path.join(self.temp_path, "data"))
        config.set_config_file(os.path.join(self.temp_path, "data", "config"))

        core.init_components(enabled_components={"souldigger", "users"})
        config.load_config(isolated_mode=True)
        config.sections["souldigger"]["backup_folder"] = os.path.join(self.temp_path, "Còpies")
        events.emit("start")

        options = config.sections["souldigger"]
        config.sections["userinfo"]["descr"] = repr("Vinyl rips from Barcelona.")
        options["profile_rules"] = ["Ask before a whole discography.", "  "]
        options["profile_sections"] = [["Looking for", "Japanese jazz"], ["", ""]]
        options["profile_rules_visible"] = options["profile_sections_visible"] = "everyone"

    def tearDown(self):
        core.quit()
        shutil.rmtree(self.temp_path)

    def test_everyone_sees_everything_by_default(self):

        text = build_profile_text("stranger")
        self.assertEqual(text, ("Vinyl rips from Barcelona.\n\n" + _("My Rules")
                                + ":\n· Ask before a whole discography.\n\nLooking for: Japanese jazz"))

    def test_rules_only_for_people_you_follow(self):

        config.sections["souldigger"]["profile_rules_visible"] = "following"
        self.assertNotIn(_("My Rules"), build_profile_text("stranger"))

        core.souldigger.db.follow("vinil_bcn")
        self.assertIn(_("My Rules"), build_profile_text("vinil_bcn"))

    def test_hidden_sections_still_show_to_yourself(self):

        config.sections["souldigger"]["profile_sections_visible"] = "nobody"
        self.assertNotIn("Looking for", build_profile_text("vinil_bcn"))
        self.assertIn("Looking for", build_profile_text())

    def test_nothing_written_sends_an_empty_text(self):

        config.sections["userinfo"]["descr"] = ""
        config.sections["souldigger"]["profile_rules"] = []
        config.sections["souldigger"]["profile_sections"] = []
        self.assertEqual(build_profile_text("stranger"), "")

    def test_rules_read_back_from_someone_elses_text(self):

        text, rules = split_rules(build_profile_text("stranger"))
        self.assertEqual(rules, ["Ask before a whole discography."])
        self.assertEqual(text, "Vinyl rips from Barcelona.\n\nLooking for: Japanese jazz")

        # Any other text stays as it is
        self.assertEqual(split_rules("Hi!\n\nNo rules here:\nreally"), ("Hi!\n\nNo rules here:\nreally", []))
