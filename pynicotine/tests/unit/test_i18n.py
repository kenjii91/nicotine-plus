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
        """Souldigger (D-296): a language we offer must never mix in English. Every text in the
        .po of each offered language has to be translated and checked (no empty or fuzzy entries)."""

        from pynicotine.i18n import OFFERED_LANGUAGES

        for language, _name in OFFERED_LANGUAGES:
            po_path = os.path.join(BASE_PATH, "po", f"{language}.po")
            output = subprocess.check_output(
                ["msgfmt", "--statistics", po_path, "-o", "/dev/null"], stderr=subprocess.STDOUT, text=True)

            self.assertNotIn("untranslated", output, f"{language}.po: {output}")
            self.assertNotIn("fuzzy", output, f"{language}.po: {output}")

    def test_no_nicotine_name_in_translations(self):
        """Souldigger (D-294): the program never calls itself Nicotine+, in any language we offer.
        The name may only appear in a text that talks about Nicotine+ itself (its English text names
        it too) and comes from one of these places: bringing your data over from it, the credits,
        the first-run assistant. AppStream files (data/) and the classic assistant (fastconfigure.ui)
        aren't used in Souldigger on Windows."""

        from pynicotine.i18n import OFFERED_LANGUAGES

        allowed_sources = (
            "data/", "pynicotine/gtkgui/ui/dialogs/fastconfigure.ui", "pynicotine/gtkgui/sdimportdialog.py",
            "pynicotine/gtkgui/sdsettings.py", "pynicotine/gtkgui/sdwizard.py"
        )
        offending = []

        for language, _name in OFFERED_LANGUAGES:
            for entry in self._read_po_entries(os.path.join(BASE_PATH, "po", f"{language}.po")):
                sources, msgid, msgstr = entry

                if "Nicotine" not in msgstr:
                    continue

                if "Nicotine" in msgid and all(source.startswith(allowed_sources) for source in sources):
                    continue

                offending.append((language, sources, msgstr))

        self.assertFalse(offending, offending)

    def test_no_nicotine_name_in_code(self):
        """Souldigger (D-294): texts that aren't translated, written straight in the code (.py) or
        in the windows (.ui), never say «Nicotine» either. Comments and docstrings don't count.
        Allowed: the credits and the licence, bringing your data over from Nicotine+, and internal
        names nobody sees."""

        import ast
        from xml.etree import ElementTree

        allowed_files = {
            "pynicotine/__init__.py",                  # copyright lines (credits)
            "pynicotine/gtkgui/dialogs/about.py",      # classic About: credits, not used in Souldigger
            "pynicotine/gtkgui/sdimportdialog.py",     # «Bring Your Data» from Nicotine+
            "pynicotine/gtkgui/sdsettings.py",         # Settings › About: credits and «Original project»
            "pynicotine/gtkgui/sdwizard.py",           # «Coming from Nicotine+?»
            "pynicotine/sdimport.py",                  # finds Nicotine+ on the computer
            "pynicotine/gtkgui/widgets/theme.py",      # internal icon theme name
            "pynicotine/gtkgui/widgets/trayicon.py",   # internal Windows class name
            "pynicotine/gtkgui/ui/dialogs/fastconfigure.ui"  # classic assistant, not used in Souldigger
        }
        offending = []

        for folder_path, _folders, file_names in os.walk(os.path.join(BASE_PATH, "pynicotine")):
            for file_name in file_names:
                file_path = os.path.join(folder_path, file_name)
                relative_path = os.path.relpath(file_path, BASE_PATH).replace(os.sep, "/")

                if relative_path.startswith("pynicotine/tests/") or relative_path in allowed_files:
                    continue

                if file_name.endswith(".py"):
                    with open(file_path, encoding="utf-8") as file_handle:
                        tree = ast.parse(file_handle.read())

                    docstrings = set()

                    for node in ast.walk(tree):
                        if (isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
                                and node.body and isinstance(node.body[0], ast.Expr)
                                and isinstance(node.body[0].value, ast.Constant)):
                            docstrings.add(id(node.body[0].value))

                    for node in ast.walk(tree):
                        if (isinstance(node, ast.Constant) and isinstance(node.value, str)
                                and "Nicotine" in node.value and id(node) not in docstrings):
                            offending.append((relative_path, node.lineno, node.value))

                elif file_name.endswith(".ui"):
                    # The XML parser leaves out comments (the licence header)
                    for element in ElementTree.parse(file_path).iter():
                        texts = [element.text or "", *element.attrib.values()]

                        if any("Nicotine" in text for text in texts):
                            offending.append((relative_path, element.tag, " ".join(texts).strip()))

        self.assertFalse(offending, offending)

    @staticmethod
    def _read_po_entries(po_path):
        """(sources, msgid, msgstr) of each entry of a .po file, without obsolete ones. Plural forms
        are joined."""

        entries = []
        sources = []
        texts = {"msgid": [], "msgstr": []}
        current = None

        def add_entry():
            if texts["msgid"] or texts["msgstr"]:
                entries.append((sources[:], "".join(texts["msgid"]), "".join(texts["msgstr"])))

            sources.clear()
            texts["msgid"].clear()
            texts["msgstr"].clear()

        with open(po_path, encoding="utf-8") as file_handle:
            for line in file_handle:
                line = line.strip()

                if not line:
                    add_entry()
                    current = None

                elif line.startswith("#:"):
                    sources.extend(reference.rpartition(":")[0] for reference in line[2:].split())

                elif line.startswith("#"):
                    continue

                elif line.startswith(("msgid", "msgstr")):
                    keyword, _separator, text = line.partition(" ")
                    current = "msgstr" if keyword.startswith("msgstr") else "msgid"
                    texts[current].append(text.strip('"'))

                elif line.startswith('"') and current:
                    texts[current].append(line.strip('"'))

        add_entry()
        return entries
