# SPDX-FileCopyrightText: 2026 Nicotine+ Contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Wishes with states, minimum quality and automatic download (D-068)."""

import os
import shutil
import tempfile
import time

from types import SimpleNamespace
from unittest import TestCase

from pynicotine.config import config
from pynicotine.core import core
from pynicotine.events import events
from pynicotine.sdwishes import DISCARDED
from pynicotine.sdwishes import DOWNLOADED
from pynicotine.sdwishes import FOUND
from pynicotine.sdwishes import PENDING
from pynicotine.sdwishes import QUALITY_FLAC
from pynicotine.sdwishes import parse_wishes_text
from pynicotine.slskmessages import FileAttributes
from pynicotine.slskmessages import SharedFile
from pynicotine.transfers import TransferStatus


def make_response(token, username, folder, extension="flac", private=False, slot_available=True):

    attributes = FileAttributes(bitrate=320) if extension == "mp3" else FileAttributes(bit_depth=16, sample_rate=44100)
    files = [
        SharedFile(1, f"{folder}\\0{number} - Song {number}.{extension}", 1000, None, attributes)
        for number in (1, 2)
    ]
    files.append(SharedFile(1, f"{folder}\\cover.jpg", 50, None, FileAttributes()))

    return SimpleNamespace(
        token=token, username=username, slot_available=slot_available, upload_speed=100, num_queued_uploads=0,
        public_files=[] if private else files, private_files=files if private else [])


class WishesTest(TestCase):

    def setUp(self):

        self.temp_path = tempfile.mkdtemp()
        config.set_data_folder(os.path.join(self.temp_path, "data"))
        config.set_config_file(os.path.join(self.temp_path, "data", "config"))

        core.init_components(enabled_components={
            "souldigger", "search", "wishes", "users", "downloads", "statistics", "pluginhandler", "notifications"})
        config.load_config(isolated_mode=True)
        config.sections["souldigger"]["backup_folder"] = os.path.join(self.temp_path, "Còpies")
        config.sections["transfers"]["downloaddir"] = self.temp_path
        config.sections["transfers"]["incompletedir"] = self.temp_path
        config.sections["server"]["autosearch"] = []
        events.emit("start")

        self.db = core.souldigger.db

    def tearDown(self):
        core.quit()
        shutil.rmtree(self.temp_path)

    def token(self, query):
        return core.search.wishlist[query].token

    def test_add_keeps_both_lists_together(self):

        self.assertTrue(core.wishes.add("broadcast tender buttons", search_now=False))
        self.assertTrue(core.search.is_wish("broadcast tender buttons"))
        self.assertEqual(self.db.get_wish("broadcast tender buttons")["state"], PENDING)

        # Removed from the old wishlist window: also from the database
        core.search.remove_wish("broadcast tender buttons")
        self.assertIsNone(self.db.get_wish("broadcast tender buttons"))

    def test_found_and_discarded(self):

        core.wishes.add("can lost tapes", search_now=False)
        core.wishes._file_search_response(  # pylint: disable=protected-access
            make_response(self.token("can lost tapes"), "kraut_box", "Music\\Can\\Lost Tapes"))

        self.assertEqual(self.db.get_wish("can lost tapes")["state"], FOUND)
        sources = core.wishes.get_sources("can lost tapes")
        self.assertEqual(len(sources), 1)
        self.assertEqual(sources[0].file_format, "FLAC")
        self.assertEqual(len(sources[0].files), 3)

        core.wishes.discard("can lost tapes")
        self.assertEqual(self.db.get_wish("can lost tapes")["state"], DISCARDED)
        self.assertFalse(core.search.is_wish("can lost tapes"))

        core.wishes.restore("can lost tapes")
        self.assertEqual(self.db.get_wish("can lost tapes")["state"], PENDING)
        self.assertTrue(core.search.is_wish("can lost tapes"))

    def test_minimum_quality(self):

        core.wishes.add("pram sargasso sea", min_quality=QUALITY_FLAC, search_now=False)
        core.wishes._file_search_response(  # pylint: disable=protected-access
            make_response(self.token("pram sargasso sea"), "laia_m", "Pram\\Sargasso Sea", extension="mp3"))

        self.assertEqual(self.db.get_wish("pram sargasso sea")["state"], PENDING)
        self.assertEqual(core.wishes.get_sources("pram sargasso sea"), [])

    def test_automatic_download_and_downloaded(self):

        core.wishes.add("cluster zuckerzeit", auto_download=True, search_now=False)
        token = self.token("cluster zuckerzeit")
        core.wishes._file_search_response(  # pylint: disable=protected-access
            make_response(token, "locked_one", "Cluster\\Zuckerzeit", private=True))
        core.wishes._file_search_response(  # pylint: disable=protected-access
            make_response(token, "dubwise", "Cluster\\Zuckerzeit"))

        # The one without a lock is chosen
        core.wishes._auto_download("cluster zuckerzeit")  # pylint: disable=protected-access
        row = self.db.get_wish("cluster zuckerzeit")
        self.assertEqual(row["source_user"], "dubwise")

        transfers = [transfer for transfer in core.downloads.transfers.values() if transfer.username == "dubwise"]
        self.assertEqual(len(transfers), 3)

        for transfer in transfers:
            transfer.status = TransferStatus.FINISHED

        events.emit("souldigger-download-finished", "dubwise", transfers[0].virtual_path, "", 1000)
        self.assertEqual(self.db.get_wish("cluster zuckerzeit")["state"], DOWNLOADED)
        self.assertFalse(core.search.is_wish("cluster zuckerzeit"))

    def test_slow_wishes_once_a_day(self):

        old = int(time.time()) - 100 * 24 * 60 * 60
        self.db.add_wish("neu 75 bootleg", created_at=old)

        self.assertTrue(core.wishes.should_search("neu 75 bootleg"))
        self.db.set_wish_searched("neu 75 bootleg")
        self.assertFalse(core.wishes.should_search("neu 75 bootleg"))
        self.assertTrue(core.wishes.should_search("neu 75 bootleg", now=time.time() + 25 * 60 * 60))

    def test_import_and_export(self):

        discogs = ("Catalog#,Artist,Title,Label,Format,Rating,Released\n"
                   "WARP 1,Broadcast (2),The Noise Made by People,Warp,LP,,2000\n"
                   "DUH 1,Pram,Sargasso Sea,Domino,CD,,1995\n")
        self.assertEqual(parse_wishes_text(discogs), ["Broadcast The Noise Made by People", "Pram Sargasso Sea"])
        self.assertEqual(parse_wishes_text("Laika - Good Looking Blues\n\n# a comment\nSeefeel"),
                         ["Laika Good Looking Blues", "Seefeel"])

        core.wishes.add("Pram Sargasso Sea", search_now=False)
        self.assertEqual(core.wishes.import_wishes(parse_wishes_text(discogs)), 1)

        exported = core.wishes.export_wishes()
        self.assertEqual(sorted(parse_wishes_text(exported)),
                         ["Broadcast The Noise Made by People", "Pram Sargasso Sea"])
