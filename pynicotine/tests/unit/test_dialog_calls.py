# SPDX-FileCopyrightText: 2026 Souldigger Contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Every dialog is created with arguments it accepts. A wrong keyword (parent= instead of
application=) closed the program when pressing «Follow Someone» (PC test, 12-12)."""

import ast
import os

from unittest import TestCase

import pynicotine

# Found through the package, not this file: packaging (e.g. Debian) runs the tests from a copy of them
GTKGUI_FOLDER = os.path.join(os.path.dirname(pynicotine.__file__), "gtkgui")
DIALOG_CLASSES = ("Dialog", "MessageDialog", "OptionDialog", "EntryDialog")


def _get_accepted_arguments():

    with open(os.path.join(GTKGUI_FOLDER, "widgets", "dialogs.py"), encoding="utf-8") as file_handle:
        tree = ast.parse(file_handle.read())

    classes = {}

    for node in tree.body:
        if not isinstance(node, ast.ClassDef) or node.name not in DIALOG_CLASSES:
            continue

        base = node.bases[0].id if node.bases and isinstance(node.bases[0], ast.Name) else None

        for item in node.body:
            if isinstance(item, ast.FunctionDef) and item.name == "__init__":
                args = item.args
                names = {arg.arg for arg in args.args[1:] + args.kwonlyargs}
                classes[node.name] = (names, base if args.kwarg is not None else None)

    accepted = {}

    for class_name in classes:
        names = set()
        current = class_name

        while current in classes:
            own_names, base = classes[current]
            names |= own_names
            current = base

        accepted[class_name] = names

    return accepted


class DialogCallsTest(TestCase):

    def test_dialog_keywords(self):

        accepted = _get_accepted_arguments()
        self.assertTrue(accepted.get("EntryDialog"))
        errors = []

        for folder_path, _folders, file_names in os.walk(GTKGUI_FOLDER):
            for file_name in file_names:
                if not file_name.endswith(".py"):
                    continue

                file_path = os.path.join(folder_path, file_name)

                with open(file_path, encoding="utf-8") as file_handle:
                    tree = ast.parse(file_handle.read())

                for node in ast.walk(tree):
                    if not isinstance(node, ast.Call):
                        continue

                    func = node.func
                    name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", None)

                    if name not in accepted or name == "Dialog":
                        continue

                    for keyword in node.keywords:
                        if keyword.arg is not None and keyword.arg not in accepted[name]:
                            errors.append(f"{file_name}:{node.lineno} {name}({keyword.arg}=…)")

        self.assertEqual(errors, [])
