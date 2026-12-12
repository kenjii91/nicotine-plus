# SPDX-FileCopyrightText: 2026 Souldigger Contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Souldigger: «Send Them a Folder» (D-093, in the v1 by D-286).

Built on Nicotine+'s «Upload Folder To User»: you choose one of the folders you
share and its files go to that person's queue. Locked files only go if they
already have access. The other person decides: Souldigger only accepts files
from the people in your groups (D-260); other programs have their own option.
"""

import os

from pynicotine.core import core


def _iter_shared_files(folder_path):
    """Real and virtual paths of the shared files under a folder, and whether each is locked."""

    folder_path = os.path.normpath(folder_path)
    prefix = folder_path.rstrip(os.sep) + os.sep

    for destination, is_locked in (("public_files", False), ("buddy_files", True), ("trusted_files", True)):
        shared_files = core.shares.share_dbs.get(destination)

        if not shared_files:
            continue

        for real_path, file_info in shared_files.items():
            if real_path.startswith(prefix):
                yield real_path, file_info[0], is_locked


def send_folder(username, folder_path):
    """Queues the shared files of a folder (and its subfolders) to a user.
    Returns (files sent, locked files left out, whether the folder is shared at all)."""

    if not username or not folder_path or core.shares is None:
        return 0, 0, False

    num_sent = num_locked = 0
    is_shared = False
    granted_paths = core.shares.get_granted_paths(username)

    for real_path, virtual_path, is_locked in sorted(_iter_shared_files(folder_path)):
        is_shared = True

        if is_locked and not core.shares.path_is_granted(real_path, granted_paths):
            num_locked += 1
            continue

        core.uploads.enqueue_upload(username, virtual_path)
        num_sent += 1

    return num_sent, num_locked, is_shared
