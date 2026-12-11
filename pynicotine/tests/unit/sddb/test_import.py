# SPDX-FileCopyrightText: 2026 Nicotine+ Contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Bring data from Nicotine+ (D-225)."""

import json
import os
import shutil
import tempfile

from unittest import TestCase

from pynicotine.sddb import Access
from pynicotine.sddb import PathMode
from pynicotine.sddb import SouldiggerDatabase
from pynicotine.sdimport import group_names
from pynicotine.sdimport import import_nicotine
from pynicotine.sdimport import load_nicotine_wishlist


class ImportNicotineTest(TestCase):

    def setUp(self):

        self.temp_path = tempfile.mkdtemp()
        self.db = SouldiggerDatabase(":memory:", case_insensitive_paths=False)
        self.db.open()

        self.friends_folder = os.path.join(self.temp_path, "Inèdits")
        self.trusted_folder = os.path.join(self.temp_path, "Maquetes")
        os.makedirs(self.friends_folder)

        self.sections = {
            "server": {
                "userlist": [
                    ["laia_m", "la del vinil", True, False, True, "Never seen", ""],
                    ["pere.k", "", False, True, False],
                    ["", "broken row"],
                    "not a row"
                ],
                "banlist": ["leech1", "both"],
                "ignorelist": ["spammer", "both"],
                "ipblocklist": {"1.2.3.4": "leech1", "5.6.7.8": ""},
                "ipignorelist": {}
            },
            "transfers": {
                "buddyshared": [["Inèdits", self.friends_folder]],
                "trustedshared": [["Maquetes", self.trusted_folder]],
                "reveal_buddy_shares": False
            }
        }

    def tearDown(self):
        self.db.close()
        shutil.rmtree(self.temp_path)

    def test_import(self):

        result = import_nicotine(self.db, self.sections, ["Stereolab Dots and Loops"])
        names = group_names()

        # Buddies → «Segueixes», with the note and the switch
        self.assertEqual(self.db.get_following(), ["laia_m", "pere.k"])
        self.assertEqual(self.db.get_person("laia_m")["private_note"], "la del vinil")
        self.assertEqual(self.db.get_person("laia_m")["notify_status"], 1)

        # Trusted and prioritized → groups
        trusted_id = self.db.get_group_id(names["trusted"])
        self.assertEqual(self.db.get_group_members(trusted_id), ["laia_m"])
        self.assertEqual(self.db.get_group_members(self.db.get_group_id(names["prioritized"])), ["pere.k"])
        self.assertEqual(self.db.get_group_members(self.db.get_group_id(names["buddies"])), ["laia_m", "pere.k"])

        # Bans and ignores
        self.assertEqual(self.db.get_ban("leech1")["block_downloads"], 1)
        self.assertEqual(self.db.get_ban("leech1")["hide_messages"], 0)
        self.assertEqual(self.db.get_ban("leech1")["ip_address"], "1.2.3.4")
        self.assertEqual(self.db.get_ban("spammer")["block_downloads"], 0)
        self.assertEqual(self.db.get_ban("spammer")["hide_messages"], 1)
        self.assertEqual(self.db.get_ban("both")["block_downloads"], 1)
        self.assertEqual(self.db.get_ban("both")["hide_messages"], 1)
        self.assertEqual(result.unknown_ip_addresses, ["5.6.7.8"])

        # Buddy folders → Invisible + access for the group
        file_path = os.path.join(self.friends_folder, "a.flac")
        self.assertEqual(self.db.get_effective_rule(file_path)[1], PathMode.INVISIBLE)
        self.assertEqual(self.db.check_access("pere.k", file_path), Access.ALLOWED)
        self.assertEqual(self.db.check_access("anna", file_path), Access.INVISIBLE)
        self.assertEqual(self.db.check_access("spammer", file_path), Access.INVISIBLE)

        trusted_file_path = os.path.join(self.trusted_folder, "b.flac")
        self.assertEqual(self.db.check_access("laia_m", trusted_file_path), Access.ALLOWED)
        self.assertEqual(self.db.check_access("pere.k", trusted_file_path), Access.INVISIBLE)
        self.assertEqual(result.missing_folders, [self.trusted_folder])

        # Wishes, pending and without automatic download
        wish = self.db.get_wishes()[0]
        self.assertEqual((wish["query"], wish["state"], wish["auto_download"]),
                         ("Stereolab Dots and Loops", "pending", 0))

        self.assertEqual(result.following, 2)
        self.assertEqual(result.bans, 3)
        self.assertEqual(result.folders, 2)
        self.assertEqual(result.wishes, 1)

    def test_revealed_buddy_shares_are_locked(self):

        self.sections["transfers"]["reveal_buddy_shares"] = True
        import_nicotine(self.db, self.sections)
        self.assertEqual(self.db.get_effective_rule(self.friends_folder)[1], PathMode.LOCKED)

    def test_buddy_queue_options(self):
        """D-256: «Prioritize buddies» and «No limits for buddies» put them in the «Friends» group."""

        self.sections["transfers"] = {"preferfriends": True, "friendsnolimits": True, "uploadallowed": 2}
        result = import_nicotine(self.db, self.sections)
        names = group_names()

        self.assertEqual(self.db.get_group_members(self.db.get_group_id(names["buddies"])), ["laia_m", "pere.k"])
        self.assertTrue(result.groups_no_limits)
        self.assertEqual(result.upload_allowed, 3)

    def test_plain_buddies_only_followed(self):
        """D-258: buddies with nothing special are only followed."""

        self.sections["transfers"] = {"uploadallowed": 0}
        result = import_nicotine(self.db, self.sections)

        self.assertIsNone(self.db.get_group_id(group_names()["buddies"]))
        self.assertFalse(result.groups_no_limits)
        self.assertEqual(result.upload_allowed, 0)

    def test_only_adds_what_is_missing(self):

        self.db.set_private_note("laia_m", "my own note")
        self.db.ban("leech1", expires_at=None, note="mine", hide_messages=True, block_downloads=False)
        self.db.set_path_mode(self.friends_folder, PathMode.PUBLIC)

        import_nicotine(self.db, self.sections)
        result = import_nicotine(self.db, self.sections, [])

        self.assertEqual(self.db.get_person("laia_m")["private_note"], "my own note")
        self.assertEqual(self.db.get_ban("leech1")["note"], "mine")
        self.assertEqual(self.db.get_effective_rule(self.friends_folder)[1], PathMode.PUBLIC)

        # The second time there's nothing new
        self.assertEqual((result.following, result.bans, result.folders), (0, 0, 0))

    def test_nothing_on_error(self):

        self.sections["server"]["banlist"] = ["leech1", 5]
        self.db.close()
        self.db.open()

        class Boom(Exception):
            pass

        def folder_exists(_path):
            raise Boom

        with self.assertRaises(Boom):
            import_nicotine(self.db, self.sections, folder_exists=folder_exists)

        self.assertEqual(self.db.get_following(), [])
        self.assertEqual(self.db.get_bans(), [])

    def test_load_wishlist(self):

        file_path = os.path.join(self.temp_path, "wishlist.json")

        with open(file_path, "w", encoding="utf-8") as handle:
            json.dump([{"term": "Broadcast", "auto_search": True}, {"term": "  "}, {"no": "term"}], handle)

        self.assertEqual(load_nicotine_wishlist(file_path), ["Broadcast"])
        self.assertEqual(load_nicotine_wishlist(os.path.join(self.temp_path, "missing.json")), [])
