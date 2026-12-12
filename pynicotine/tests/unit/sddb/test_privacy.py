# SPDX-FileCopyrightText: 2026 Nicotine+ Contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Privacy and data: the anonymous report, new versions and «Delete My Data» (D-271 to D-273, D-280)."""

import os
import shutil
import tempfile
import time

from unittest import TestCase

from pynicotine.config import config
from pynicotine.core import core
from pynicotine.events import events
from pynicotine.sdprivacy import ErrorLog
from pynicotine.sdprivacy import anonymize
from pynicotine.sdprivacy import build_report
from pynicotine.sdprivacy import delete_data
from pynicotine.sdprivacy import pick_new_version


class AnonymizeTest(TestCase):

    def test_names_ips_and_paths_go_away(self):

        text = anonymize(
            "Connected as victor91\n"
            "Download stopped: laia_m closed the connection 83.45.12.9:2234 "
            r"D:\Baixades\Souldigger\Stereolab - Dots\05 Cybele.flac"
            "\nlaia_m again, and pere.k, C:\\Users\\Victor\\AppData\\x.db /home/victor/Música/a.mp3",
            own_username="victor91", usernames=["laia_m", "pere.k"], windows_username="Victor")

        for private in ("victor91", "laia_m", "pere.k", "83.45.12.9", "Stereolab", "Cybele", "Victor", "Música"):
            self.assertNotIn(private, text)

        # In the language of the program (Catalan by default, D-296)
        self.assertIn(_("[you]"), text)
        self.assertEqual(text.count(_("[user-%s]") % 1), 2)
        self.assertIn(_("[user-%s]") % 2, text)
        self.assertIn("[IP]:2234", text)
        self.assertIn(_("[file]") + ".flac", text)
        self.assertIn(_("[file]") + ".mp3", text)

    def test_report_has_the_system_line(self):

        report = build_report("Downloads stop", ["[2026-12-12 01:00:00] Connected as victor91"],
                              own_username="victor91")
        self.assertIn("Downloads stop", report)
        self.assertIn("Souldigger ", report)
        self.assertNotIn("victor91", report)


class VersionTest(TestCase):

    def setUp(self):
        config.sections.setdefault("souldigger", {})["beta_updates"] = False

    def test_normal_versions_only_see_normal_versions(self):

        releases = [
            {"tag_name": "v0.3.0b1", "prerelease": True, "html_url": "https://github.com/x/1"},
            {"tag_name": "v0.2.0", "prerelease": False, "html_url": "https://github.com/x/2"},
            {"tag_name": "v0.4.0", "draft": True}
        ]
        self.assertEqual(pick_new_version(releases, "0.1.0"), ("v0.2.0", "https://github.com/x/2"))
        self.assertIsNone(pick_new_version(releases, "0.2.0"))

    def test_test_versions_see_test_versions(self):

        releases = [{"tag_name": "v0.1.0b2", "prerelease": True, "html_url": "u"},
                    {"tag_name": "v0.1.0", "prerelease": False, "html_url": "v"}]
        self.assertEqual(pick_new_version(releases, "0.1.0b1"), ("v0.1.0", "v"))
        self.assertEqual(pick_new_version(releases[:1], "0.1.0b1"), ("v0.1.0b2", "u"))


class DataTest(TestCase):

    def setUp(self):

        self.temp_path = tempfile.mkdtemp()
        config.set_data_folder(os.path.join(self.temp_path, "data"))
        config.set_config_file(os.path.join(self.temp_path, "data", "config"))
        core.init_components(enabled_components={"privacy"})
        config.load_config(isolated_mode=True)

    def tearDown(self):
        core.quit()
        shutil.rmtree(self.temp_path)

    def test_music_is_never_deleted(self):

        music = os.path.join(self.temp_path, "Music")
        data = os.path.join(self.temp_path, "data")
        downloads = os.path.join(data, "downloads")   # A download folder chosen inside the data
        config.sections["transfers"]["shared"] = [("Music", music)]
        config.sections["transfers"]["downloaddir"] = downloads

        for folder_path in (music, downloads, os.path.join(data, "logs")):
            os.makedirs(folder_path, exist_ok=True)

        with open(os.path.join(downloads, "song.flac"), "w", encoding="utf-8") as file_handle:
            file_handle.write("music")

        deleted = []
        safe = delete_data([music, data], deleted.append, register=lambda delete: delete())
        self.assertEqual(safe, [data])

        # The data folder is emptied around the music, which stays
        self.assertIn(os.path.join(data, "logs"), deleted)
        self.assertNotIn(music, deleted)
        self.assertNotIn(downloads, deleted)
        self.assertNotIn(data, deleted)

    def test_error_log_keeps_7_days_and_no_chats(self):

        error_log = core.privacy.error_log
        events.emit("log-message", None, "Rescan complete", None, "default")
        events.emit("log-message", None, "secret chat line", None, "chat")

        lines = error_log.get_last_lines()
        self.assertTrue(any("Rescan complete" in line for line in lines))
        self.assertFalse(any("secret" in line for line in lines))

        old_file = os.path.join(ErrorLog.get_folder_path(), "errors-2000-01-01.log")

        with open(old_file, "w", encoding="utf-8") as log_file:
            log_file.write("old\n")

        os.utime(old_file, (time.time() - 8 * 86400, time.time() - 8 * 86400))
        error_log.remove_old()
        self.assertFalse(os.path.exists(old_file))
