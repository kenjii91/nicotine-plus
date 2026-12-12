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

It also finds Nicotine+ (its own folder, another folder or a backup), says
what there is to bring and writes the parts that live in the config file
(W-Importa). The screen is gtkgui/sdimportdialog.py.
"""

import json
import os
import sys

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
                    folder_exists=os.path.isdir, keys: set[str] | None = None) -> ImportResult:
    """sections: the Nicotine+ config, as config.sections. keys: what was chosen
    («following», «groups», «bans», «shares», «wishes»); None is everything. Everything
    is written in one transaction: if something fails, nothing is imported."""

    keys = {"following", "groups", "bans", "shares", "wishes"} if keys is None else keys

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
            if "following" not in keys:
                if "groups" in keys:
                    for key, is_member in (("trusted", trusted), ("prioritized", prioritized)):
                        if is_member and db.add_group_member(group_id(key), username):
                            result.groups[names[key]] += 1
                continue

            person = db.get_person(username)

            if person is not None and person["following"]:
                result.skipped += 1
            else:
                db.follow(username, notify_status=notify)
                result.following += 1

            if note and (person is None or not person["private_note"]):
                db.set_private_note(username, note)

            for key, is_member in (("trusted", trusted), ("prioritized", prioritized)):
                if "groups" in keys and is_member and db.add_group_member(group_id(key), username):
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

        for username, ban in new_bans.items() if "bans" in keys else ():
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
        if "shares" in keys:
            convert_friend_folders(db, entries, buddies, result=result, folder_exists=folder_exists)

        # "Buddies first in the queue" and "No queue limits for buddies" (D-256): with
        # Souldigger, groups go first (D-045), so buddies go to the "Friends" group
        if "following" in keys and (transfers.get("preferfriends") or transfers.get("friendsnolimits")):
            for username, *_unused in buddies:
                if db.add_group_member(group_id("buddies"), username):
                    result.groups[names["buddies"]] += 1

        # The caller turns on "No queue limits for your groups" (D-180)
        result.groups_no_limits = bool(transfers.get("friendsnolimits"))

        # Who can send you files (D-260): "Buddies" or "Trusted buddies" → your groups
        if "uploadallowed" in transfers:
            result.upload_allowed = 0 if transfers["uploadallowed"] in {0, 1} else 3

        # Wishes
        for term in (wishlist_terms or []) if "wishes" in keys else ():
            if db.add_wish(term, auto_download=False):
                result.wishes += 1
            else:
                result.skipped += 1

    return result


# Where the data comes from (W-Importa) #

NICOTINE_OPTIONS = {
    # Options that mean the same in Souldigger. The rest stay out (D-224)
    "server": ("portrange", "upnp", "autoaway", "autoreply", "interface"),
    "transfers": ("usernamesubfolders", "share_filters", "uploadbandwidth", "use_upload_speed_limit",
                  "uploadlimit", "uploadlimitalt", "use_download_speed_limit", "downloadlimit",
                  "downloadlimitalt", "useupslots", "uploadslots", "fifoqueue", "limitby", "queuelimit",
                  "filelimit", "usecustomban", "customban", "geoblock", "geoblockcc", "usecustomgeoblock",
                  "customgeoblock", "enablefilters", "downloadfilters", "autoclear_downloads",
                  "autoclear_uploads", "rescanonstartup"),
    "words": ("censored", "autoreplaced", "censorwords", "replacewords"),
    "searches": ("maxresults", "enable_history", "history", "filterin", "filterout", "filtersize", "filterbr",
                 "filtertype", "filtercc", "filterlength"),
    "privatechat": ("store",),
    "logging": ("privatechat", "chatrooms", "transfers")
}
UNFINISHED_STATUSES_SKIPPED = {"Finished", "Filtered"}


@dataclass(slots=True)
class NicotineSource:
    """A Nicotine+ found on this computer, in a folder or in a backup (.tar.bz2)."""

    label: str                     # What the screen shows: a folder or a file
    sections: dict
    data_folder: str | None = None  # None for a backup: there's only the config file
    last_used: float | None = None  # When the config file was last saved


def nicotine_candidates() -> list[tuple[str, str]]:
    """(config file, data folder) where Nicotine+ keeps its data on this computer."""

    home = os.path.expanduser("~")

    if sys.platform == "win32":
        appdata = os.path.normpath(os.environ.get("APPDATA", os.path.join(home, "AppData", "Roaming")))
        folder_path = os.path.join(appdata, "nicotine")
        return [(os.path.join(folder_path, "config", "config"), folder_path)]

    def xdg_path(xdg, default):
        path = os.environ.get(xdg)
        return os.path.join(path.split(":")[0] if path else default, "nicotine")

    return [
        (os.path.join(xdg_path("XDG_CONFIG_HOME", os.path.join(home, ".config")), "config"),
         xdg_path("XDG_DATA_HOME", os.path.join(home, ".local", "share"))),
        # Very old versions
        (os.path.join(home, ".nicotine", "config"), os.path.join(home, ".nicotine"))
    ]


def parse_nicotine_config(text: str, defaults: dict | None = None) -> dict:
    """The sections of a Nicotine+ config file. Values are read like Nicotine+ does: as text
    when the default is text, evaluated otherwise. Values that can't be read are left out."""

    from ast import literal_eval
    from configparser import ConfigParser

    parser = ConfigParser(strict=False, interpolation=None, delimiters=("=",), comment_prefixes=None)
    parser.read_string(text)
    defaults = defaults or {}
    sections = {}

    for section_name in parser.sections():
        section = sections[section_name] = {}

        for key, value in parser.items(section_name, raw=True):
            default = defaults.get(section_name, {}).get(key)

            if isinstance(default, str):
                section[key] = value
                continue

            try:
                section[key] = literal_eval(value)

            except (ValueError, SyntaxError, MemoryError, RecursionError):
                if default is None:
                    section[key] = value

    return sections


def read_nicotine_config(file_path: str, defaults: dict | None = None) -> dict:

    with open(encode_path(file_path), encoding="utf-8") as handle:
        return parse_nicotine_config(handle.read(), defaults)


def find_nicotine(defaults: dict | None = None) -> NicotineSource | None:
    """The Nicotine+ installed on this computer, if there is one with a username."""

    for config_path, data_folder in nicotine_candidates():
        source = _load_source(config_path, data_folder, defaults)

        if source is not None and source.sections.get("server", {}).get("login"):
            return source

    return None


def _load_source(config_path, data_folder, defaults, label=None):

    if not os.path.isfile(encode_path(config_path)):
        return None

    try:
        sections = read_nicotine_config(config_path, defaults)

    except (OSError, ValueError):
        return None

    return NicotineSource(label=label or data_folder, sections=sections, data_folder=data_folder,
                          last_used=os.path.getmtime(encode_path(config_path)))


def load_nicotine_folder(folder_path: str, defaults: dict | None = None) -> NicotineSource | None:
    """A Nicotine+ folder chosen by hand: the normal one, a portable one or one from another
    computer. Also accepts the config folder itself."""

    candidates = (
        (os.path.join(folder_path, "config", "config"), folder_path),
        (os.path.join(folder_path, "portable", "data", "config", "config"),
         os.path.join(folder_path, "portable", "data")),
        (os.path.join(folder_path, "data", "config", "config"), os.path.join(folder_path, "data")),
        (os.path.join(folder_path, "config"), os.path.dirname(folder_path)),
        (os.path.join(folder_path, "config"), folder_path)
    )

    for config_path, data_folder in candidates:
        source = _load_source(config_path, data_folder, defaults, label=folder_path)

        if source is not None:
            return source

    return None


def load_nicotine_backup(file_path: str, defaults: dict | None = None) -> NicotineSource | None:
    """A backup made with Nicotine+ (File › Back Up Config): a .tar.bz2 with the config file."""

    import tarfile

    try:
        with tarfile.open(encode_path(file_path), "r:*") as tar:
            for member in tar.getmembers():
                if member.isfile() and os.path.basename(member.name) == "config" and member.size < 10_000_000:
                    text = tar.extractfile(member).read().decode("utf-8")
                    return NicotineSource(label=file_path, sections=parse_nicotine_config(text, defaults))

    except (OSError, tarfile.TarError, ValueError):
        pass

    return None


def is_nicotine_running() -> bool:
    """Whether Nicotine+ is open now. If we can't tell, we say no."""

    import subprocess

    try:
        if sys.platform == "win32":
            output = subprocess.run(
                ["tasklist", "/FI", "IMAGENAME eq Nicotine+.exe", "/NH"], capture_output=True, text=True,
                timeout=5, check=False, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
            return "nicotine+.exe" in output.lower()

        if not os.path.isdir("/proc"):
            return False

        own_pid = str(os.getpid())

        for pid in os.listdir("/proc"):
            if not pid.isdigit() or pid == own_pid:
                continue

            try:
                with open(f"/proc/{pid}/cmdline", "rb") as handle:
                    arguments = handle.read().split(b"\0")

            except OSError:
                continue

            if any(os.path.basename(argument) == b"nicotine" for argument in arguments[:2]):
                return True

    except (OSError, subprocess.SubprocessError):
        pass

    return False


# What can be brought, and how much of it (W-Importa, «Què et portes») #

@dataclass(slots=True)
class ImportItem:
    key: str
    total: int = 0
    new: int = 0          # Only for things that merge with what you have
    detail: str = ""      # Something to show: a username, a folder
    missing: list[str] = field(default_factory=list)


def pending_download_rows(data_folder: str | None) -> list:
    """Downloads that hadn't finished in Nicotine+ (its downloads.json)."""

    if not data_folder:
        return []

    file_path = encode_path(os.path.join(data_folder, "downloads.json"))

    try:
        with open(file_path, encoding="utf-8") as handle:
            rows = json.load(handle)

    except (OSError, ValueError):
        return []

    return [row for row in rows if isinstance(row, list) and len(row) >= 3 and isinstance(row[0], str)
            and isinstance(row[1], str) and (len(row) < 4 or row[3] not in UNFINISHED_STATUSES_SKIPPED)]


def nicotine_options(sections: dict, defaults: dict) -> dict:
    """{(section, key): value} of the options that exist in Souldigger with the same kind of value,
    and that aren't the default."""

    options = {}

    for section_name, keys in NICOTINE_OPTIONS.items():
        for key in keys:
            if key not in sections.get(section_name, {}) or key not in defaults.get(section_name, {}):
                continue

            value = sections[section_name][key]
            default = defaults[section_name][key]

            if type(value) is type(default) and value != default:
                options[section_name, key] = value

    return options


def summarize_nicotine(db: SouldiggerDatabase, source: NicotineSource, defaults: dict,
                       folder_exists=os.path.isdir) -> dict[str, ImportItem]:
    """What there is to bring, and how much of it is new. Only items that have something."""

    server = source.sections.get("server", {})
    transfers = source.sections.get("transfers", {})
    items = {}

    def add(item):
        if item.total:
            items[item.key] = item

    login = server.get("login") if isinstance(server.get("login"), str) else ""
    add(ImportItem("account", total=int(bool(login)), detail=login))

    buddies = parse_user_rows(server.get("userlist"))
    followed = {username for username, *_unused in buddies
                if (person := db.get_person(username)) is not None and person["following"]}
    add(ImportItem("following", total=len(buddies), new=len(buddies) - len(followed)))
    add(ImportItem("groups", total=sum(1 for key in (3, 4) if any(user[key] for user in buddies))))

    banned = set()

    for list_name in ("banlist", "ignorelist"):
        banned.update(name for name in server.get(list_name) or [] if isinstance(name, str) and name)

    for list_name in ("ipblocklist", "ipignorelist"):
        ip_list = server.get(list_name) or {}
        banned.update(name for name in (ip_list.values() if isinstance(ip_list, dict) else [])
                      if isinstance(name, str) and name)

    add(ImportItem("bans", total=len(banned), new=sum(1 for name in banned if db.get_ban(name) is None)))

    folders = [folder_path for list_name in ("shared", "buddyshared", "trustedshared")
               for folder_path in parse_shared_folders(transfers.get(list_name))]
    add(ImportItem("shares", total=len(folders), missing=[path for path in folders if not folder_exists(
        encode_path(path))]))

    download_folders = [transfers.get(key) for key in ("downloaddir", "incompletedir", "uploaddir")
                        if isinstance(transfers.get(key), str) and transfers.get(key)
                        and "${" not in transfers.get(key)]
    add(ImportItem("download_folders", total=len(download_folders),
                   detail=download_folders[0] if download_folders else ""))

    add(ImportItem("downloads", total=len(pending_download_rows(source.data_folder))))

    wishes = get_wishlist_terms(source)
    existing_wishes = {row["query"].lower() for row in db.get_wishes()}
    add(ImportItem("wishes", total=len(wishes),
                   new=sum(1 for term in wishes if term.lower() not in existing_wishes)))

    rooms = [room for room in server.get("autojoin") or [] if isinstance(room, str) and room]
    add(ImportItem("rooms", total=len(rooms)))

    userinfo = source.sections.get("userinfo", {})
    interests = source.sections.get("interests", {})
    has_profile = (bool(userinfo.get("descr")) and userinfo.get("descr") != "''") or bool(userinfo.get("pic")) \
        or bool(interests.get("likes")) or bool(interests.get("dislikes"))
    add(ImportItem("profile", total=int(has_profile)))

    add(ImportItem("options", total=len(nicotine_options(source.sections, defaults))))

    return items


def get_wishlist_terms(source: NicotineSource) -> list[str]:

    """Nicotine+ keeps its wishes in wishlist.json, and older versions in the config file."""

    terms = load_nicotine_wishlist(os.path.join(source.data_folder, "wishlist.json")) if source.data_folder else []

    for term in source.sections.get("server", {}).get("autosearch") or []:
        if isinstance(term, str) and term.strip() and term.strip() not in terms:
            terms.append(term.strip())

    return terms


def apply_nicotine_config(target: dict, source: NicotineSource, keys: set[str], defaults: dict,
                          folder_exists=os.path.isdir) -> dict:
    """Writes into Souldigger's config (target = config.sections) the chosen items that live
    there. Only adds what's missing; options and folders overwrite, because they were chosen.
    Shared folders that don't exist on this computer are left out: sharing them would stop
    every rescan with «Shares Not Available». The «Done!» page names them.
    Returns counts for the «Done!» page."""

    server = source.sections.get("server", {})
    transfers = source.sections.get("transfers", {})
    done = {}

    if "account" in keys and isinstance(server.get("login"), str) and server.get("login"):
        target["server"]["login"] = server["login"]
        target["server"]["passw"] = server.get("passw") if isinstance(server.get("passw"), str) else ""
        done["account"] = 1

    if "shares" in keys:
        existing = {os.path.normpath(path) for path in parse_shared_folders(target["transfers"]["shared"])}
        existing_names = {folder[0] for folder in target["transfers"]["shared"]}
        count = 0

        # Folders for buddies are added as normal shares; their lock and group come from
        # convert_friend_folders (D-225)
        for list_name in ("shared", "buddyshared", "trustedshared"):
            for folder in transfers.get(list_name) or []:
                if not isinstance(folder, (list, tuple)) or len(folder) < 2 or not isinstance(folder[1], str):
                    continue

                if os.path.normpath(folder[1]) in existing or not folder_exists(encode_path(folder[1])):
                    continue

                virtual_name = str(folder[0]) or os.path.basename(os.path.normpath(folder[1]))
                base_name, number = virtual_name, 2

                while virtual_name in existing_names:
                    virtual_name = f"{base_name} ({number})"
                    number += 1

                target["transfers"]["shared"].append((virtual_name, folder[1]))
                existing.add(os.path.normpath(folder[1]))
                existing_names.add(virtual_name)
                count += 1

        done["shares"] = count

    if "download_folders" in keys:
        count = 0

        for key in ("downloaddir", "incompletedir", "uploaddir"):
            value = transfers.get(key)

            if isinstance(value, str) and value and "${" not in value:
                target["transfers"][key] = value
                count += 1

        done["download_folders"] = count

    if "rooms" in keys:
        rooms = target["server"]["autojoin"]
        new_rooms = [room for room in server.get("autojoin") or [] if isinstance(room, str) and room
                     and room not in rooms]
        rooms.extend(new_rooms)
        done["rooms"] = len(new_rooms)

    if "profile" in keys:
        userinfo = source.sections.get("userinfo", {})
        interests = source.sections.get("interests", {})

        for key in ("descr", "pic"):
            if isinstance(userinfo.get(key), str) and userinfo[key] and userinfo[key] != "''":
                target["userinfo"][key] = userinfo[key]

        for key in ("likes", "dislikes"):
            for item in interests.get(key) or []:
                if isinstance(item, str) and item and item not in target["interests"][key]:
                    target["interests"][key].append(item)

        done["profile"] = 1

    if "options" in keys:
        options = nicotine_options(source.sections, defaults)

        for (section_name, key), value in options.items():
            target[section_name][key] = value

        done["options"] = len(options)

    return done


def add_pending_downloads(downloads, rows) -> int:
    """Puts back in the queue the downloads that hadn't finished. Their half-downloaded files
    continue where they were if the «Incomplete» folder is brought too."""

    from pynicotine.transfers import TransferStatus

    count = 0

    for row in rows:
        username, virtual_path, folder_path = row[0], row[1], row[2] if isinstance(row[2], str) else ""

        if username + virtual_path in downloads.transfers:
            continue

        size = row[4] if len(row) > 4 and isinstance(row[4], int) else 0
        paused = len(row) > 3 and row[3] in {TransferStatus.PAUSED, "Aborted"}
        downloads.enqueue_download(username, virtual_path, folder_path=folder_path or None, size=size,
                                   paused=paused)
        count += 1

    return count


def bring_nicotine(db: SouldiggerDatabase, target: dict, defaults: dict, source: NicotineSource, keys: set[str],
                   downloads=None, now: float | None = None, folder_exists=os.path.isdir) -> tuple[ImportResult, dict]:
    """Brings the chosen items: the database part in one transaction, then the config
    part, then the downloads. Returns what was brought, for the «Done!» page."""

    import time

    result = import_nicotine(db, source.sections, get_wishlist_terms(source), keys=keys, folder_exists=folder_exists)
    done = apply_nicotine_config(target, source, keys, defaults, folder_exists=folder_exists)

    if result.groups_no_limits and "following" in keys:
        target["souldigger"]["groups_no_limits"] = True

    if result.upload_allowed is not None and "options" in keys:
        target["transfers"]["uploadallowed"] = result.upload_allowed

    if "downloads" in keys and downloads is not None:
        done["downloads"] = add_pending_downloads(downloads, pending_download_rows(source.data_folder))

    target["souldigger"]["last_import"] = f"{int(now or time.time())}|Nicotine+"
    return result, done


# SoulseekQt (D-245) #

SOULSEEKQT_TABLES = {"in_user_list", "user_note", "user", "is_ignored", "unshared", "user_online_alert",
                     "wish_list_item"}


class SoulseekQtFileError(ValueError):
    """Not a file exported by SoulseekQt, or a damaged one."""


@dataclass(slots=True)
class SoulseekQtData:
    following: list[str] = field(default_factory=list)
    notes: dict[str, str] = field(default_factory=dict)
    notify: list[str] = field(default_factory=list)
    ignored: list[str] = field(default_factory=list)     # → ban, «I don't want to see their messages»
    unshared: list[str] = field(default_factory=list)    # → ban, «Can't download anything from me»
    wishes: list[str] = field(default_factory=list)


def parse_soulseekqt(data: bytes) -> SoulseekQtData:
    """Reads the file of Options › Extras › Export Client Configuration Data (.scd1).

    How it's laid out comes from Seeker (github.com/jackBonadies/SeekerAndroid,
    Common/Settings/ImportHelper.cs, GPL-3.0): little-endian int32 numbers, then tables
    of (key, length, bytes) items, then a list of (key A, key B) pairs that links items
    to users. Only the tables we know how to read are used; the rest are skipped."""

    import struct

    position = 0

    def read_int():
        nonlocal position

        if position + 4 > len(data):
            raise SoulseekQtFileError("The file ends too early")

        value = struct.unpack_from("<i", data, position)[0]
        position += 4
        return value

    def read_bytes():
        nonlocal position

        length = read_int()

        if length < 0 or length > len(data) - position:
            raise SoulseekQtFileError("An item is longer than the file")

        value = data[position:position + length]
        position += length
        return value

    num_tables = read_int()

    if num_tables <= 0 or num_tables > 10000:
        raise SoulseekQtFileError("This doesn't look like a SoulseekQt file")

    tables = {}

    for _index in range(num_tables):
        table_name = read_bytes().decode("utf-8", errors="replace")
        num_items = read_int()

        if num_items < 0:
            raise SoulseekQtFileError("A table has a negative size")

        items = []

        for _item_index in range(num_items):
            key = read_int()
            value = read_bytes()
            items.append((key, value))

        if table_name in SOULSEEKQT_TABLES:
            tables[table_name] = items

    num_links = read_int()

    if num_links < 0 or num_links * 8 != len(data) - position:
        raise SoulseekQtFileError("The end of the file isn't what we expected")

    links = {}
    reverse_links = {}

    for _index in range(num_links):
        key_a, key_b = read_int(), read_int()
        links.setdefault(key_a, []).append(key_b)
        reverse_links.setdefault(key_b, []).append(key_a)

    users = {key: value.decode("utf-8", errors="replace") for key, value in tables.get("user", [])}

    def first_user(key):
        for linked_key in links.get(key, []):
            if linked_key in users:
                return users[linked_key]
        return None

    def unique(names):
        return list(dict.fromkeys(name for name in names if name))

    result = SoulseekQtData()
    result.following = unique(first_user(key) for key, _value in tables.get("in_user_list", []))
    result.notify = unique(first_user(key) for key, _value in tables.get("user_online_alert", []))

    for key, value in tables.get("user_note", []):
        username = first_user(key)
        note = value.decode("utf-8", errors="replace").strip()

        if username and note:
            result.notes[username] = note

    # The «ignored» item links to every ignored user; the «unshared» one is linked from them
    for key, _value in tables.get("is_ignored", [])[:1]:
        result.ignored = unique(users.get(linked_key) for linked_key in links.get(key, []))

    for key, _value in tables.get("unshared", [])[:1]:
        result.unshared = unique(users.get(linked_key) for linked_key in reverse_links.get(key, []))

    result.wishes = unique(value.decode("utf-8", errors="replace").strip()
                           for _key, value in tables.get("wish_list_item", []))
    return result


def load_soulseekqt(file_path: str) -> SoulseekQtData:

    with open(encode_path(file_path), "rb") as handle:
        data = handle.read(64_000_000)

    return parse_soulseekqt(data)


def summarize_soulseekqt(db: SouldiggerDatabase, data: SoulseekQtData) -> dict[str, ImportItem]:

    items = {}
    followed = {name for name in data.following
                if (person := db.get_person(name)) is not None and person["following"]}
    existing_wishes = {row["query"].lower() for row in db.get_wishes()}

    for item in (
        ImportItem("following", total=len(data.following), new=len(data.following) - len(followed)),
        ImportItem("ignored", total=len(data.ignored),
                   new=sum(1 for name in data.ignored if db.get_ban(name) is None)),
        ImportItem("unshared", total=len(data.unshared),
                   new=sum(1 for name in data.unshared if db.get_ban(name) is None)),
        ImportItem("wishes", total=len(data.wishes),
                   new=sum(1 for term in data.wishes if term.lower() not in existing_wishes))
    ):
        if item.total:
            items[item.key] = item

    return items


def import_soulseekqt(db: SouldiggerDatabase, data: SoulseekQtData, keys: set[str] | None = None) -> ImportResult:
    """Same rules as Nicotine+: only adds what's missing, all in one transaction."""

    keys = {"following", "ignored", "unshared", "wishes"} if keys is None else keys
    result = ImportResult()

    with db.transaction():
        if "following" in keys:
            notify = set(data.notify)

            for username in data.following:
                person = db.get_person(username)

                if person is not None and person["following"]:
                    result.skipped += 1
                else:
                    db.follow(username, notify_status=username in notify)
                    result.following += 1

                note = data.notes.get(username)

                if note and (person is None or not person["private_note"]):
                    db.set_private_note(username, note)

        bans = {}

        for username in data.ignored if "ignored" in keys else ():
            bans.setdefault(username, {"hide_messages": False, "block_downloads": False})["hide_messages"] = True

        for username in data.unshared if "unshared" in keys else ():
            bans.setdefault(username, {"hide_messages": False, "block_downloads": False})["block_downloads"] = True

        for username, ban in bans.items():
            if db.get_ban(username) is not None:
                result.skipped += 1
                continue

            db.ban(username, hide_messages=ban["hide_messages"], block_downloads=ban["block_downloads"])
            result.bans += 1

        for term in data.wishes if "wishes" in keys else ():
            if db.add_wish(term, auto_download=False):
                result.wishes += 1
            else:
                result.skipped += 1

    return result
