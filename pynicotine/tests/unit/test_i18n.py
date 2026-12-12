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

    def test_no_nicotine_name_in_catalan(self):
        """Souldigger (D-294): the program never calls itself Nicotine+ in Catalan. The name may only
        appear where we talk about Nicotine+ itself: bringing your data over from it, the credits and
        the first-run assistant. AppStream files (data/) and the classic assistant aren't used in
        Souldigger on Windows."""

        allowed_sources = (
            "data/", "pynicotine/gtkgui/ui/dialogs/fastconfigure.ui", "pynicotine/gtkgui/sdimportdialog.py",
            "pynicotine/gtkgui/sdsettings.py", "pynicotine/gtkgui/sdwizard.py"
        )
        offending = []
        sources = []
        msgstr_lines = []
        reading_msgstr = False

        def check_entry():
            text = "".join(msgstr_lines)

            if "Nicotine" in text and not all(source.startswith(allowed_sources) for source in sources):
                offending.append((sources[:], text))

        with open(os.path.join(BASE_PATH, "po", "ca.po"), encoding="utf-8") as file_handle:
            for line in file_handle:
                line = line.strip()

                if not line:
                    if msgstr_lines:
                        check_entry()

                    sources.clear()
                    msgstr_lines.clear()
                    reading_msgstr = False

                elif line.startswith("#:"):
                    sources.extend(reference.rpartition(":")[0] for reference in line[2:].split())

                elif line.startswith("#~"):
                    continue

                elif line.startswith("msgstr"):
                    reading_msgstr = True
                    msgstr_lines.append(line.partition(" ")[2].strip('"'))

                elif line.startswith('"') and reading_msgstr:
                    msgstr_lines.append(line.strip('"'))

                elif line.startswith("msgid"):
                    reading_msgstr = False

        if msgstr_lines:
            check_entry()

        self.assertFalse(offending, offending)
