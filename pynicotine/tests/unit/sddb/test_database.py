# SPDX-FileCopyrightText: 2026 Nicotine+ Contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Souldigger's own database (D-152). The access cases are the ones checked
by hand in fitxa-dades.md (proves/dades/prova.py)."""

import os
import shutil
import sqlite3
import tempfile
import time

from contextlib import closing
from unittest import TestCase

from pynicotine.sddb import DAY
from pynicotine.sddb import SCHEMA_VERSION
from pynicotine.sddb import Access
from pynicotine.sddb import DatabaseError
from pynicotine.sddb import PathMode
from pynicotine.sddb import SouldiggerDatabase


class DatabaseTestCase(TestCase):

    case_insensitive_paths = False

    def setUp(self):
        self.temp_path = tempfile.mkdtemp()
        self.db = SouldiggerDatabase(os.path.join(self.temp_path, "data", "souldigger.db"),
                                     case_insensitive_paths=self.case_insensitive_paths)
        self.db.open()

    def tearDown(self):
        self.db.close()
        shutil.rmtree(self.temp_path)


class SchemaTest(DatabaseTestCase):

    def test_creates_file_and_schema(self):

        self.assertTrue(os.path.isfile(self.db.file_path))
        self.assertEqual(self.db.schema_version, SCHEMA_VERSION)

    def test_reopen_keeps_data(self):

        self.db.follow("laia_m")
        self.db.close()
        self.db.open()

        self.assertEqual(self.db.get_following(), ["laia_m"])
        self.assertEqual(self.db.schema_version, SCHEMA_VERSION)

    def test_upgrade_from_version_1(self):

        from pynicotine.sddb import SCHEMA_MIGRATIONS

        self.db.close()
        os.remove(self.db.file_path)

        with closing(sqlite3.connect(self.db.file_path)) as connection:
            connection.executescript(SCHEMA_MIGRATIONS[0])
            connection.execute("INSERT INTO access_requests (username, created_at) VALUES ('anna', 1)")
            connection.execute("INSERT INTO access_request_items (request_id, path) VALUES (1, '/a')")
            connection.execute("INSERT INTO path_rules (path, mode, public_note, updated_at) "
                               "VALUES ('/b', 'locked', 'Demana-m''ho', 1)")
            connection.execute("PRAGMA user_version = 1")
            connection.commit()

        self.db.open()

        self.assertEqual(self.db.schema_version, SCHEMA_VERSION)
        self.assertIsNone(self.db.get_access_request_items(1)[0]["name"])
        self.assertEqual(self.db.get_public_note("/b"), "Demana-m'ho")
        self.assertEqual(self.db.get_path_mode("/b"), PathMode.LOCKED)

    def test_newer_schema_is_refused(self):

        self.db.close()

        with closing(sqlite3.connect(self.db.file_path)) as connection:
            connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION + 1:d}")

        with self.assertRaises(DatabaseError):
            self.db.open()

        self.assertFalse(self.db.is_open)

    def test_transaction_rolls_back(self):

        with self.assertRaises(RuntimeError):
            with self.db.transaction():
                self.db.follow("laia_m")
                self.db.create_group("amics del vinil")
                raise RuntimeError

        self.assertEqual(self.db.get_following(), [])
        self.assertEqual(self.db.get_groups(), [])


class PeopleAndGroupsTest(DatabaseTestCase):

    def test_people(self):

        self.db.follow("laia_m", note="la del vinil", notify_status=True)
        self.db.set_stars("laia_m", 4)
        self.db.mark_souldigger("laia_m")

        person = self.db.get_person("laia_m")
        self.assertEqual(person["following"], 1)
        self.assertEqual(person["private_note"], "la del vinil")
        self.assertEqual(person["notify_status"], 1)
        self.assertEqual(person["stars"], 4)
        self.assertEqual(person["souldigger"], 1)

        self.db.unfollow("laia_m")
        self.assertEqual(self.db.get_following(), [])
        self.assertEqual(self.db.get_person("laia_m")["private_note"], "la del vinil")

        with self.assertRaises(ValueError):
            self.db.set_stars("laia_m", 6)

    def test_groups(self):

        group_id = self.db.create_group("amics del vinil")
        self.assertTrue(self.db.add_group_member(group_id, "laia_m"))
        self.assertFalse(self.db.add_group_member(group_id, "laia_m"))
        self.db.add_group_member(group_id, "pere.k", notified=True)

        self.assertEqual(self.db.get_group_members(group_id), ["laia_m", "pere.k"])
        self.assertEqual(self.db.get_groups()[0]["num_members"], 2)
        self.assertEqual(self.db.get_or_create_group("amics del vinil"), group_id)

        self.db.rename_group(group_id, "vinil")
        self.assertEqual(self.db.get_group_id("vinil"), group_id)

        self.db.grant("/música/Inèdits", group_id=group_id)
        self.db.delete_group(group_id)
        self.assertEqual(self.db.get_groups(), [])
        self.assertEqual(self.db.get_user_groups("laia_m"), [])
        self.assertEqual(self.db.get_grants(), [])


class AccessTest(DatabaseTestCase):
    """The six questions of fitxa-dades.md."""

    def setUp(self):

        super().setUp()

        now = int(time.time())
        music = os.path.join(self.temp_path, "Música")
        self.inedits = os.path.join(music, "Inèdits")
        self.stereolab = os.path.join(music, "Stereolab")

        group_id = self.db.create_group("amics del vinil")
        self.db.add_group_member(group_id, "laia_m")

        self.db.set_path_mode(self.inedits, PathMode.LOCKED)
        self.db.set_path_mode(os.path.join(self.inedits, "Sessions 2003"), PathMode.INVISIBLE)
        self.db.set_path_mode(self.stereolab, PathMode.PUBLIC, public_note="Demana-m'ho amb un intercanvi")
        self.db.grant(self.inedits, group_id=group_id)

        request_id = self.db.add_access_request(
            "vinil_bcn", [os.path.join(self.inedits, "Maqueta"), os.path.join(self.inedits, "Directe")],
            message="Em deixes?")
        self.db.answer_access_request(
            request_id, [os.path.join(self.inedits, "Maqueta")], reply="T'ho dono si em passes el Haha Sound",
            expires_at=now + 6 * DAY)

        self.db.ban("dj_ghost77", expires_at=now + 7 * DAY, note="leecher", hide_messages=True)

    def path(self, *parts):
        return os.path.join(self.inedits, *parts)

    def test_group_grant(self):
        self.assertEqual(self.db.check_access("laia_m", self.path("Directe", "01.flac")), Access.ALLOWED)

    def test_request_grant(self):
        self.assertEqual(self.db.check_access("vinil_bcn", self.path("Maqueta", "02.flac")), Access.ALLOWED)

    def test_denied_part_must_wait(self):

        self.assertEqual(self.db.check_access("vinil_bcn", self.path("Directe", "01.flac")), Access.WAIT)

        wait_until = self.db.must_wait_until("vinil_bcn", self.path("Directe", "01.flac"))
        self.assertAlmostEqual(wait_until, time.time() + 7 * DAY, delta=5)

        # After 7 days it's just locked again, and they can ask
        later = int(time.time()) + 8 * DAY
        self.assertEqual(self.db.check_access("vinil_bcn", self.path("Directe", "01.flac"), now=later),
                         Access.LOCKED)

    def test_public(self):

        self.assertEqual(self.db.check_access("anna", os.path.join(self.stereolab, "x.flac")), Access.ALLOWED)
        _folder, _mode, note = self.db.get_effective_rule(os.path.join(self.stereolab, "x.flac"))
        self.assertEqual(note, "Demana-m'ho amb un intercanvi")

    def test_invisible(self):
        self.assertEqual(self.db.check_access("anna", self.path("Sessions 2003", "a.flac")), Access.INVISIBLE)

    def test_locked(self):
        self.assertEqual(self.db.check_access("anna", self.path("Directe", "01.flac")), Access.LOCKED)

    def test_banned(self):

        self.assertEqual(self.db.check_access("dj_ghost77", os.path.join(self.stereolab, "x.flac")), Access.BANNED)

        later = int(time.time()) + 8 * DAY
        self.assertEqual(self.db.check_access("dj_ghost77", os.path.join(self.stereolab, "x.flac"), now=later),
                         Access.ALLOWED)

    def test_similar_folder_name_is_not_inside(self):
        """«Inèdits 2» is not inside «Inèdits»: comparing text would say it is."""
        self.assertEqual(self.db.check_access("anna", self.inedits + " 2" + os.sep + "a.flac"), Access.ALLOWED)

    def test_wildcards_are_not_wildcards(self):

        folder = os.path.join(self.temp_path, "100%_rare")
        self.db.set_path_mode(folder, PathMode.LOCKED)
        self.assertEqual(self.db.check_access("anna", os.path.join(self.temp_path, "100x_rare", "a.flac")),
                         Access.ALLOWED)
        self.assertEqual(self.db.check_access("anna", os.path.join(folder, "a.flac")), Access.LOCKED)

    def test_removing_rule_inherits_again(self):

        sessions = self.path("Sessions 2003")
        self.db.remove_path_rule(sessions)
        self.assertEqual(self.db.get_effective_rule(sessions)[1], PathMode.LOCKED)

    def test_single_use_grant(self):

        file_path = self.path("Rareses", "b.flac")
        self.db.grant(file_path, username="anna", single_use=True)
        self.assertEqual(self.db.check_access("anna", file_path), Access.ALLOWED)

        self.db.use_grant("anna", file_path)
        self.assertEqual(self.db.check_access("anna", file_path), Access.LOCKED)

    def test_who_has_access(self):

        grants = self.db.get_grants(self.path("Maqueta", "02.flac"))
        self.assertEqual({grant["username"] or grant["group_name"] for grant in grants},
                         {"amics del vinil", "vinil_bcn"})

    def test_request_items_results(self):

        request = self.db.get_access_requests(state="answered")[0]
        items = {os.path.basename(item["path"]): item["result"]
                 for item in self.db.get_access_request_items(request["id"])}
        self.assertEqual(items, {"Maqueta": "granted", "Directe": "denied"})

    def test_public_note_is_short(self):
        with self.assertRaises(ValueError):
            self.db.set_path_mode(self.stereolab, PathMode.PUBLIC, public_note="x" * 81)

    def test_public_note_keeps_inheriting(self):
        """A note doesn't need a lock rule, and changing the lock keeps the note (D-032)."""

        inside = os.path.join(self.stereolab, "Sessions")
        self.db.set_public_note(inside, "Demana-m'ho amb un intercanvi")
        self.assertIsNone(self.db.get_path_mode(inside))

        self.db.set_path_mode(self.stereolab, PathMode.INVISIBLE)
        self.assertEqual(self.db.get_effective_rule(inside)[1], PathMode.INVISIBLE)

        self.db.set_path_mode(inside, PathMode.LOCKED)
        self.assertEqual(self.db.get_public_note(inside), "Demana-m'ho amb un intercanvi")

        self.db.move_path(self.stereolab, self.stereolab + " (1997)")
        self.assertEqual(self.db.get_public_note(os.path.join(self.stereolab + " (1997)", "Sessions")),
                         "Demana-m'ho amb un intercanvi")

        self.db.set_public_note(os.path.join(self.stereolab + " (1997)", "Sessions"), "  ")
        self.assertEqual(list(self.db.get_public_notes()), [self.db.normalize_path(self.stereolab + " (1997)")])


class WindowsPathsTest(DatabaseTestCase):

    case_insensitive_paths = True

    def test_case_does_not_matter(self):

        self.db.set_path_mode("D:\\Música\\Inèdits", PathMode.LOCKED)

        self.assertEqual(self.db.get_effective_rule("d:\\MÚSICA\\inèdits\\a.flac")[1], PathMode.LOCKED)
        self.assertEqual(self.db.get_effective_rule("D:/Música/Inèdits/a.flac")[1], PathMode.LOCKED)
        self.assertEqual(self.db.get_effective_rule("D:\\Música\\Inèdits 2\\a.flac")[1], PathMode.PUBLIC)


class RequestsTest(DatabaseTestCase):

    def test_new_paths_join_pending_request(self):

        first_id = self.db.add_access_request("anna", ["/a"])
        second_id = self.db.add_access_request("anna", ["/b", "/a"], message="Si us plau")

        self.assertEqual(first_id, second_id)
        self.assertEqual(len(self.db.get_access_request_items(first_id)), 2)
        self.assertEqual(self.db.get_access_requests()[0]["message"], "Si us plau")

    def test_sent_requests(self):

        request_id = self.db.add_sent_request("laia_m", "@@abcde\\Inèdits")
        self.db.set_sent_request_state(request_id, "denied", retry_after=123)
        self.assertEqual(self.db.get_sent_requests()[0]["retry_after"], 123)


class OtherDataTest(DatabaseTestCase):

    def test_bans(self):

        self.db.ban("leech", ip_address="1.2.3.4")
        self.assertEqual(self.db.get_banned_ip_addresses(), {"1.2.3.4": "leech"})
        self.assertEqual(len(self.db.get_bans()), 1)

        with self.assertRaises(ValueError):
            self.db.ban("x", hide_messages=False, block_downloads=False)

        self.db.unban("leech")
        self.assertIsNone(self.db.get_ban("leech"))

    def test_wishes(self):

        self.assertTrue(self.db.add_wish("Stereolab Dots and Loops"))
        self.assertFalse(self.db.add_wish("Stereolab Dots and Loops"))
        self.assertFalse(self.db.add_wish("   "))

        self.db.set_wish_state("Stereolab Dots and Loops", "found")
        wish = self.db.get_wishes()[0]
        self.assertEqual(wish["state"], "found")
        self.assertIsNotNone(wish["found_at"])

        self.db.set_wish_auto_download("Stereolab Dots and Loops", True)
        self.assertEqual(self.db.get_wishes("found")[0]["auto_download"], 1)

        self.db.remove_wish("Stereolab Dots and Loops")
        self.assertEqual(self.db.get_wishes(), [])

    def test_history_tags_activity(self):

        self.db.add_transfer("down", "laia_m", "@@x\\a.flac", "done", quality="FLAC 16 bits · 44,1 kHz")
        self.db.add_transfer("up", "anna", "@@y\\b.flac", "denied", locked=True)
        self.assertEqual(len(self.db.get_transfers()), 2)
        self.assertEqual(self.db.get_transfers(direction="up")[0]["locked"], 1)
        self.assertEqual(self.db.count_finished_transfers("laia_m", "down"), 1)
        self.assertEqual(self.db.count_finished_transfers("anna", "up"), 0)

        self.db.add_tag("/música/a.flac", "to_listen")
        self.assertEqual(self.db.get_tagged("to_listen"), ["/música/a.flac"])

        self.db.add_activity("request", "{}")
        self.db.mark_activity_seen()
        self.assertEqual(self.db.get_activity()[0]["seen"], 1)

    def test_clean_up(self):

        now = int(time.time())
        self.db.grant("/a", username="anna", expires_at=now - 1)
        self.db.ban("leech", expires_at=now - 1)
        self.db.add_access_request("anna", ["/a"])
        self.db.add_activity("request", "{}")

        removed = self.db.clean_up(now=now + 31 * DAY)

        self.assertEqual(removed["grants"], 1)
        self.assertEqual(removed["bans"], 1)
        self.assertEqual(removed["activity"], 1)
        self.assertEqual(removed["expired_requests"], 1)
        self.assertEqual(self.db.get_access_requests(state="expired")[0]["username"], "anna")


class BackupTest(DatabaseTestCase):

    def test_backup_keeps_newest(self):

        folder = os.path.join(self.temp_path, "Còpies")
        start = time.time()

        for week in range(6):
            self.db.follow(f"user{week}")
            self.db.backup(folder, keep=4, now=start + week * 7 * DAY)

        backups = SouldiggerDatabase.list_backups(folder)
        self.assertEqual(len(backups), 4)

        # The newest copy has everyone
        with closing(sqlite3.connect(backups[-1])) as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM people").fetchone()[0], 6)

        self.assertFalse([name for name in os.listdir(folder) if name.endswith(".part")])

    def test_restore(self):

        folder = os.path.join(self.temp_path, "Còpies")
        self.db.follow("laia_m")
        backup_path = self.db.backup(folder)

        self.db.unfollow("laia_m")
        self.db.follow("anna")
        self.db.restore(backup_path)

        self.assertEqual(self.db.get_following(), ["laia_m"])

    def test_restore_refuses_other_files(self):

        not_a_backup = os.path.join(self.temp_path, "other.db")

        with closing(sqlite3.connect(not_a_backup)) as connection:
            connection.execute("CREATE TABLE x (y)")
            connection.commit()

        with self.assertRaises(DatabaseError):
            self.db.restore(not_a_backup)

        text_file = os.path.join(self.temp_path, "notes.txt")

        with open(text_file, "w", encoding="utf-8") as handle:
            handle.write("hola" * 100)

        with self.assertRaises(DatabaseError):
            self.db.restore(text_file)
