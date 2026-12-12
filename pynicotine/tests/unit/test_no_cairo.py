# SPDX-FileCopyrightText: 2026 Souldigger Contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Nothing is drawn with cairo from Python. The Windows build has no cairo for Python, and the bar of formats
in Statistics made Souldigger close («Couldn't find foreign struct converter for 'cairo.Context'», PC test,
12-12)."""

import os

from unittest import TestCase

import pynicotine

# Found through the package, not this file: packaging (e.g. Debian) runs the tests from a copy of them
GTKGUI_FOLDER = os.path.join(os.path.dirname(pynicotine.__file__), "gtkgui")
FORBIDDEN = ("set_draw_func", "DrawingArea", "import cairo")


class NoCairoTest(TestCase):

    def test_no_cairo_drawing(self):

        found = []

        for folder_path, _folder_names, file_names in os.walk(GTKGUI_FOLDER):
            for file_name in file_names:
                if not file_name.endswith(".py"):
                    continue

                file_path = os.path.join(folder_path, file_name)

                with open(file_path, encoding="utf-8") as file_handle:
                    for line_number, line in enumerate(file_handle, start=1):
                        if any(word in line for word in FORBIDDEN):
                            found.append(f"{os.path.relpath(file_path, GTKGUI_FOLDER)}:{line_number}")

        self.assertEqual(found, [], "Draw with widgets and CSS instead of cairo")
