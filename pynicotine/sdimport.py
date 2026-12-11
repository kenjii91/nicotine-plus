# SPDX-FileCopyrightText: 2026 Nicotine+ Contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Bring data from Nicotine+ into Souldigger's database (D-224, D-225).

Only adds what's missing: something that already exists in the database is
never overwritten. The program the data comes from is never touched: this
module only reads.

How each thing is converted (D-225):
- buddy → «Segueixes», with its note and its "notify me" switch
- trusted and prioritized buddies → groups with those names
- banned → ban forever with «No em pot baixar res»
- ignored → ban with «No vull veure els seus missatges»
- banned or ignored IP address → the ban of that person gets the IP
- folders shared with buddies or trusted buddies → Invisible (or locked, if
  Nicotine+ showed them to everyone) + access for the matching group
- wishlist → wishes, pending, without «Baixa automàticament»

Where the import starts from (the Nicotine+ folder, another folder, a
backup) and what the screen shows is decided in W-Importa; this module only
does the conversion.
"""

import json
import os

from dataclasses import dataclass, field

from pynicotine.sddb import PathMode
from pynicotine.sddb import SouldiggerDatabase
from pynicotine.utils import encode_path


@dataclass(slots=True)
class ImportResult:
    following: int = 0
    groups: dict[str, int] = field(default_factory=dict)      # group name: people added
    bans: int = 0
    folders: int = 0
    wishes: int = 0
    skipped: int = 0                                          # Already in the database
    missing_folders: list[str] = field(default_factory=list)  # «Carpeta perduda»
    unknown_ip_addresses: list[str] = field(default_factory=list)  # Banned IPs without a username
    groups_no_limits: bool = False                            # Turn on D-180 (it was on for buddies)
    upload_allowed: int | None = None                         # transfers › uploadallowed to set (D-260)


def group_names() -> dict[str, str]:
    return {
        "buddies": _("Friends"),
        "trusted": _("Trusted"),
        "prioritized": _("Prioritized")
    }


def parse_user_rows(rows) -> list[tuple[str, str, bool, bool, bool]]:
    """(username, note, notify, prioritized, trusted), following Buddies._start()."""

    def get(row, index, value_type, default):
        value = row[index] if len(row) > index else default
        return value if isinstance(value, value_type) else default

    users = []

    for row in rows or []:
        if not row or not isinstance(row, (list, tuple)) or not isinstance(row[0], str) or not row[0]:
            continue

        users.append((row[0], get(row, 1, str, ""), get(row, 2, bool, False), get(row, 3, bool, False),
                      get(row, 4, bool, False)))

    return users


def parse_shared_folders(folders) -> list[str]:
    """Real paths of a list of (virtual name, real path)."""

    paths = []

    for folder in folders or []:
        if isinstance(folder, (list, tuple)) and len(folder) >= 2 and isinstance(folder[1], str) and folder[1]:
            paths.append(folder[1])

    return paths


def load_nicotine_wishlist(file_path: str) -> list[str]:
    """The search terms of a Nicotine+ wishlist.json. Missing file: no wishes."""

    file_path_encoded = encode_path(file_path)

    if not os.path.isfile(file_path_encoded):
        return []

    with open(file_path_encoded, encoding="utf-8") as handle:
        items = json.load(handle)

    terms = []

    for item in items if isinstance(items, list) else []:
        term = item.get("term") if isinstance(item, dict) else item

        if isinstance(term, str) and term.strip():
            terms.append(term.strip())

    return terms


def convert_friend_folders(db: SouldiggerDatabase, entries, buddies, result: ImportResult | None = None,
                           folder_exists=None) -> None:
    """Folders that were only for buddies or trusted buddies in Nicotine+ (D-225, D-256):
    a lock rule plus access for the "Friends" or "Trusted" group, with those people in it.
    entries: (key, real folder path, mode), key "buddies" or "trusted". Call it inside a
    transaction. Folders that already have a rule are left as they are."""

    names = group_names()
    group_ids = {}
    existing_rules = {row["path"] for row in db.get_path_rules()}

    for key, folder_path, mode in entries:
        if key not in group_ids:
            group_ids[key] = group_id = db.get_or_create_group(names[key])
            members = [user[0] for user in buddies if key == "buddies" or user[4]]

            if result is not None:
                result.groups.setdefault(names[key], 0)

            for username in members:
                if db.add_group_member(group_id, username) and result is not None:
                    result.groups[names[key]] += 1

        if db.normalize_path(folder_path) in existing_rules:
            if result is not None:
                result.skipped += 1
            continue

        if folder_exists is not None and not folder_exists(encode_path(folder_path)) and result is not None:
            result.missing_folders.append(folder_path)

        db.set_path_mode(folder_path, mode)
        db.grant(folder_path, group_id=group_ids[key])
        existing_rules.add(db.normalize_path(folder_path))

        if result is not None:
            result.folders += 1


def import_nicotine(db: SouldiggerDatabase, sections: dict, wishlist_terms: list[str] | None = None,
                    folder_exists=os.path.isdir) -> ImportResult:
    """sections: the Nicotine+ config, as config.sections. Everything is written
    in one transaction: if something fails, nothing is imported."""

    result = ImportResult()
    server = sections.get("server", {})
    transfers = sections.get("transfers", {})
    names = group_names()

    with db.transaction():
        # People you follow, and the trusted and prioritized groups
        buddies = parse_user_rows(server.get("userlist"))
        group_ids = {}

        def group_id(key):
            if key not in group_ids:
                group_ids[key] = db.get_or_create_group(names[key])
                result.groups.setdefault(names[key], 0)
            return group_ids[key]

        for username, note, notify, prioritized, trusted in buddies:
            person = db.get_person(username)

            if person is not None and person["following"]:
                result.skipped += 1
            else:
                db.follow(username, notify_status=notify)
                result.following += 1

            if note and (person is None or not person["private_note"]):
                db.set_private_note(username, note)

            for key, is_member in (("trusted", trusted), ("prioritized", prioritized)):
                if is_member and db.add_group_member(group_id(key), username):
                    result.groups[names[key]] += 1

        # Bans and ignores
        new_bans = {}

        for username in server.get("banlist") or []:
            if isinstance(username, str) and username:
                new_bans.setdefault(username, {"block_downloads": False, "hide_messages": False, "ip": None})
                new_bans[username]["block_downloads"] = True

        for username in server.get("ignorelist") or []:
            if isinstance(username, str) and username:
                new_bans.setdefault(username, {"block_downloads": False, "hide_messages": False, "ip": None})
                new_bans[username]["hide_messages"] = True

        for list_name, switch in (("ipblocklist", "block_downloads"), ("ipignorelist", "hide_messages")):
            ip_list = server.get(list_name) or {}

            for ip_address, username in ip_list.items() if isinstance(ip_list, dict) else []:
                if not isinstance(username, str) or not username:
                    result.unknown_ip_addresses.append(ip_address)
                    continue

                new_bans.setdefault(username, {"block_downloads": False, "hide_messages": False, "ip": None})
                new_bans[username][switch] = True
                new_bans[username]["ip"] = ip_address

        for username, ban in new_bans.items():
            if db.get_ban(username) is not None:
                result.skipped += 1
                continue

            db.ban(username, hide_messages=ban["hide_messages"], block_downloads=ban["block_downloads"],
                   ip_address=ban["ip"])
            result.bans += 1

        # Folders for buddies and for trusted buddies
        mode = PathMode.LOCKED if transfers.get("reveal_buddy_shares") else PathMode.INVISIBLE
        entries = [(key, folder_path, mode)
                   for key, list_name in (("buddies", "buddyshared"), ("trusted", "trustedshared"))
                   for folder_path in parse_shared_folders(transfers.get(list_name))]
        convert_friend_folders(db, entries, buddies, result=result, folder_exists=folder_exists)

        # "Buddies first in the queue" and "No queue limits for buddies" (D-256): with
        # Souldigger, groups go first (D-045), so buddies go to the "Friends" group
        if transfers.get("preferfriends") or transfers.get("friendsnolimits"):
            for username, *_unused in buddies:
                if db.add_group_member(group_id("buddies"), username):
                    result.groups[names["buddies"]] += 1

        # The caller turns on "No queue limits for your groups" (D-180)
        result.groups_no_limits = bool(transfers.get("friendsnolimits"))

        # Who can send you files (D-260): "Buddies" or "Trusted buddies" → your groups
        if "uploadallowed" in transfers:
            result.upload_allowed = 0 if transfers["uploadallowed"] in {0, 1} else 3

        # Wishes
        for term in wishlist_terms or []:
            if db.add_wish(term, auto_download=False):
                result.wishes += 1
            else:
                result.skipped += 1

    return result
