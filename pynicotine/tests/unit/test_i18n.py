# SPDX-FileCopyrightText: 2021-2025 Nicotine+ Contributors
# SPDX-License-Identifier: GPL-3.0-or-later

import os
import subprocess

from unittest import TestCase

from pynicotine.i18n import BASE_PATH


class I18nTest(TestCase):

    def test_po_files(self):
        """Verify that translation files don't contain errors."""

        po_file_found = False

        with os.scandir(os.path.join(BASE_PATH, "po")) as entries:
            for entry in entries:
                if not entry.is_file() or not entry.name.endswith(".po"):
                    continue

                po_file_found = True
                error_output = subprocess.check_output(
                    ["msgfmt", "--check", entry.path, "-o", "/dev/null"], stderr=subprocess.STDOUT)

                self.assertFalse(error_output)

        self.assertTrue(po_file_found)

    def test_complete_languages(self):
        """Souldigger (D-296): a language we offer must never mix in English. Every text in these
        files has to be translated and checked (no empty or fuzzy entries)."""

        complete_languages = ("ca",)

        for language in complete_languages:
            po_path = os.path.join(BASE_PATH, "po", f"{language}.po")
            output = subprocess.check_output(
                ["msgfmt", "--statistics", po_path, "-o", "/dev/null"], stderr=subprocess.STDOUT, text=True)

            self.assertNotIn("untranslated", output, f"{language}.po: {output}")
            self.assertNotIn("fuzzy", output, f"{language}.po: {output}")
