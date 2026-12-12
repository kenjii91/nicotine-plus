# SPDX-FileCopyrightText: 2026 Souldigger Contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Where the data comes from: a Nicotine+ folder or backup, and SoulseekQt (W-Importa, D-245)."""

import copy
import json
import os
import shutil
import struct
import tarfile
import tempfile

from unittest import TestCase

from pynicotine.sddb import SouldiggerDatabase
from pynicotine.sdimport import SoulseekQtFileError
from pynicotine.sdimport import bring_nicotine
from pynicotine.sdimport import import_soulseekqt
from pynicotine.sdimport import load_nicotine_backup
from pynicotine.sdimport import load_nicotine_folder
from pynicotine.sdimport import parse_nicotine_config
from pynicotine.sdimport import parse_soulseekqt
from pynicotine.sdimport import summarize_nicotine
from pynicotine.sdimport import summarize_soulseekqt

DEFAULTS = {
    "server": {"login": "", "passw": "", "userlist": [], "banlist": [], "autojoin": [], "portrange": (2234, 2234),
               "upnp": True, "autosearch": []},
    "transfers": {"shared": [], "buddyshared": [], "downloaddir": "", "incompletedir": "", "uploaddir": "",
                  "uploadslots": 3, "uploadallowed": 3},
    "userinfo": {"descr": "''", "pic": ""},
    "interests": {"likes": [], "dislikes": []},
    "souldigger": {"last_import": "", "groups_no_limits": False}
}

CONFIG_TEXT = """[server]
login = victor
passw = secret = with equals
userlist = [['laia_m', 'la del vinil', True, False, True], ['pere.k', '', False, False, False]]
banlist = ['leech1']
autojoin = ['nicotine', 'electronica']
portrange = (2240, 2240)
upnp = True
unknown_option = not python

[transfers]
shared = [('Música', '{music}'), ('Vinils', '{missing}')]
buddyshared = [('Inèdits', '{friends}')]
downloaddir = {downloads}
incompletedir = ${{NICOTINE_DATA_HOME}}/incomplete
uploadslots = 5

[interests]
likes = ['krautrock']
"""


def soulseekqt_file(tables, links, num_tables=None):
    """A file laid out like SoulseekQt's export: tables of (key, bytes), then links."""

    data = struct.pack("<i", len(tables) if num_tables is None else num_tables)

    for name, items in tables:
        data += struct.pack("<i", len(name)) + name.encode() + struct.pack("<i", len(items))

        for key, value in items:
            value = value.encode() if isinstance(value, str) else value
            data += struct.pack("<ii", key, len(value)) + value

    data += struct.pack("<i", len(links))

    for key_a, key_b in links:
        data += struct.pack("<ii", key_a, key_b)

    return data


class NicotineSourceTest(TestCase):

    def setUp(self):

        self.temp_path = tempfile.mkdtemp()
        self.db = SouldiggerDatabase(":memory:", case_insensitive_paths=False)
        self.db.open()

        self.music = os.path.join(self.temp_path, "Música")
        self.friends = os.path.join(self.temp_path, "Inèdits")
        self.missing = os.path.join(self.temp_path, "Vinils")
        self.downloads = os.path.join(self.temp_path, "Baixades")

        for folder_path in (self.music, self.friends):
            os.makedirs(folder_path)

        self.nicotine = os.path.join(self.temp_path, "nicotine")
        os.makedirs(os.path.join(self.nicotine, "config"))
        self.config_path = os.path.join(self.nicotine, "config", "config")

        with open(self.config_path, "w", encoding="utf-8") as handle:
            handle.write(CONFIG_TEXT.format(music=self.music, missing=self.missing, friends=self.friends,
                                            downloads=self.downloads))

        with open(os.path.join(self.nicotine, "wishlist.json"), "w", encoding="utf-8") as handle:
            json.dump([{"term": "Can Tago Mago"}], handle)

        with open(os.path.join(self.nicotine, "downloads.json"), "w", encoding="utf-8") as handle:
            json.dump([["laia_m", "@@abc\\Album\\01.flac", self.downloads, "Paused", 1000],
                       ["laia_m", "@@abc\\Album\\02.flac", self.downloads, "Finished", 1000]], handle)

    def tearDown(self):
        self.db.close()
        shutil.rmtree(self.temp_path)

    def test_parse_config(self):

        sections = parse_nicotine_config(CONFIG_TEXT.format(music="m", missing="v", friends="f", downloads="d"),
                                         DEFAULTS)

        self.assertEqual(sections["server"]["login"], "victor")
        self.assertEqual(sections["server"]["passw"], "secret = with equals")
        self.assertEqual(sections["server"]["portrange"], (2240, 2240))
        self.assertEqual(sections["server"]["unknown_option"], "not python")
        self.assertEqual(sections["transfers"]["uploadslots"], 5)

    def test_load_folder_and_backup(self):

        self.assertIsNone(load_nicotine_folder(self.temp_path + "-nothing", DEFAULTS))

        source = load_nicotine_folder(self.nicotine, DEFAULTS)
        self.assertEqual(source.data_folder, self.nicotine)
        self.assertEqual(load_nicotine_folder(os.path.join(self.nicotine, "config"), DEFAULTS).data_folder,
                         self.nicotine)

        backup_path = os.path.join(self.temp_path, "backup.tar.bz2")

        with tarfile.open(backup_path, "w:bz2") as tar:
            tar.add(self.config_path, arcname="home/victor/.config/nicotine/config")

        backup = load_nicotine_backup(backup_path, DEFAULTS)
        self.assertIsNone(backup.data_folder)
        self.assertEqual(backup.sections["server"]["login"], "victor")
        self.assertIsNone(load_nicotine_backup(self.config_path, DEFAULTS))

    def test_summary_and_bring(self):

        source = load_nicotine_folder(self.nicotine, DEFAULTS)
        self.db.follow("laia_m")
        items = summarize_nicotine(self.db, source, DEFAULTS)

        self.assertEqual(items["following"].total, 2)
        self.assertEqual(items["following"].new, 1)
        self.assertEqual(items["shares"].total, 3)
        self.assertEqual(items["shares"].missing, [self.missing])
        self.assertEqual(items["download_folders"].total, 1)  # The incomplete folder is Nicotine+'s default
        self.assertEqual(items["downloads"].total, 1)
        self.assertEqual(items["wishes"].total, 1)
        self.assertEqual(items["rooms"].total, 2)
        self.assertEqual(items["options"].total, 2)        # portrange and uploadslots
        self.assertIn("profile", items)

        target = copy.deepcopy(DEFAULTS)
        target["transfers"]["shared"] = [("Música", self.music)]
        queued = []

        class Downloads:
            transfers = {}

            @staticmethod
            def enqueue_download(username, virtual_path, folder_path=None, size=0, paused=False):
                queued.append((username, virtual_path, folder_path, size, paused))

        keys = {"account", "following", "bans", "shares", "wishes", "rooms", "downloads", "options"}
        result, done = bring_nicotine(self.db, target, DEFAULTS, source, keys, downloads=Downloads, now=100)

        self.assertEqual(target["server"]["login"], "victor")
        self.assertEqual(target["server"]["passw"], "secret = with equals")
        self.assertEqual([path for _name, path in target["transfers"]["shared"]],
                         [self.music, self.friends])
        self.assertEqual(target["server"]["autojoin"], ["nicotine", "electronica"])
        self.assertEqual(target["server"]["portrange"], (2240, 2240))
        self.assertEqual(target["transfers"]["downloaddir"], "")  # Not chosen
        self.assertEqual(target["interests"]["likes"], [])         # Not chosen
        self.assertEqual(target["souldigger"]["last_import"], "100|Nicotine+")
        self.assertEqual(done["shares"], 1)
        self.assertEqual(done["downloads"], 1)
        self.assertEqual(queued, [("laia_m", "@@abc\\Album\\01.flac", self.downloads, 1000, True)])
        self.assertEqual(result.following, 1)
        self.assertEqual(result.bans, 1)
        self.assertEqual(result.wishes, 1)
        self.assertEqual(self.db.get_person("laia_m")["private_note"], "la del vinil")

        # A second time, nothing is repeated
        result, done = bring_nicotine(self.db, target, DEFAULTS, source, keys, downloads=Downloads)
        self.assertEqual((result.following, result.bans, result.wishes, done["shares"], done["rooms"]),
                         (0, 0, 0, 0, 0))


class SoulseekQtTest(TestCase):

    def setUp(self):
        self.db = SouldiggerDatabase(":memory:", case_insensitive_paths=False)
        self.db.open()

    def tearDown(self):
        self.db.close()

    def test_parse_and_import(self):

        data = soulseekqt_file(
            tables=[
                ("settings", [(1, b"\x00\x01")]),
                ("user", [(10, "laia_m"), (11, "pere.k"), (12, "spammer"), (13, "leech1")]),
                ("in_user_list", [(20, b"1"), (21, b"1"), (22, b"1")]),   # 22 is a user group: skipped
                ("user_note", [(30, "la del vinil")]),
                ("user_online_alert", [(40, b"1")]),
                ("is_ignored", [(50, b"1")]),
                ("unshared", [(60, b"1")]),
                ("wish_list_item", [(70, "Can Tago Mago"), (71, " ")])
            ],
            links=[(20, 10), (21, 11), (30, 10), (40, 10), (50, 12), (13, 60), (12, 60)])

        parsed = parse_soulseekqt(data)

        self.assertEqual(parsed.following, ["laia_m", "pere.k"])
        self.assertEqual(parsed.notes, {"laia_m": "la del vinil"})
        self.assertEqual(parsed.notify, ["laia_m"])
        self.assertEqual(parsed.ignored, ["spammer"])
        self.assertEqual(parsed.unshared, ["leech1", "spammer"])
        self.assertEqual(parsed.wishes, ["Can Tago Mago"])

        items = summarize_soulseekqt(self.db, parsed)
        self.assertEqual(set(items), {"following", "ignored", "unshared", "wishes"})

        result = import_soulseekqt(self.db, parsed, keys={"following", "ignored", "unshared"})
        self.assertEqual((result.following, result.bans, result.wishes), (2, 2, 0))
        self.assertTrue(self.db.get_person("laia_m")["notify_status"])

        spammer = self.db.get_ban("spammer")
        self.assertTrue(spammer["hide_messages"])
        self.assertTrue(spammer["block_downloads"])
        self.assertFalse(self.db.get_ban("leech1")["hide_messages"])

    def test_bad_files(self):

        for data in (b"", b"not a soulseekqt file at all",
                     soulseekqt_file([("user", [(1, "a")])], [], num_tables=2),
                     soulseekqt_file([("user", [(1, "a")])], [(1, 2)]) + b"extra"):
            with self.assertRaises(SoulseekQtFileError):
                parse_soulseekqt(data)
