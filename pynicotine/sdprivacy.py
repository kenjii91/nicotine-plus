# SPDX-FileCopyrightText: 2026 Souldigger Contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Souldigger: privacy and data (D-269, D-271 to D-273, D-280).

* The log for errors: what the program does (never chats, messages or
  searches), one file per day, kept 7 days, only on this computer.
* «Report an Error»: the report with the log made anonymous before anyone
  sees it. Nothing is sent by itself.
* «Delete My Data»: what can be deleted, where it is and how much it takes.
  Your music is never touched.
* New versions: asks Souldigger's GitHub releases, not Nicotine+'s PyPI.
"""

import atexit
import glob
import os
import platform
import re
import shutil
import sys
import time

from threading import Thread

import pynicotine

from pynicotine.config import config
from pynicotine.core import core
from pynicotine.events import events

SOULDIGGER_VERSION = pynicotine.__version__
REPOSITORY = "kenjii91/nicotine-plus"
ISSUES_URL = f"https://github.com/{REPOSITORY}/issues/new"
DISCUSSIONS_URL = f"https://github.com/{REPOSITORY}/discussions"
RELEASES_API_URL = f"https://api.github.com/repos/{REPOSITORY}/releases?per_page=20"
RELEASES_URL = f"https://github.com/{REPOSITORY}/releases"
DONATION_URL = ""  # GitHub Sponsors: empty until Víctor opens it (D-264)

ERROR_LOG_DAYS = 7
REPORT_LOG_LINES = 200
LOGGED_LEVELS = {"default", "download", "upload", "connection", "transfer", "miscellaneous"}
UPDATE_CHECK_INTERVAL = 24 * 60 * 60

IP_PATTERN = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b|\b(?:[0-9a-fA-F]{1,4}:){3,7}[0-9a-fA-F]{1,4}\b")
WINDOWS_PATH_PATTERN = re.compile(r"(?<![\w])(?:[A-Za-z]:\\|\\\\)[^\n\"'<>|*?]*")
UNIX_PATH_PATTERN = re.compile(r"(?<![\w.:/\]])/[^\s/\"'<>|*?]+(?:/[^\n/\"'<>|*?]*)*")
FILE_END_PATTERN = re.compile(r"^(.*?)(\.[A-Za-z0-9]{1,5})(?=[\s,;)]|$)(.*)$", re.S)


# Making the log anonymous (D-273) #

def _anonymize_path(path):
    """D:\\Music\\Album\\01 Song.flac → D:\\[folder]\\[folder]\\[file].flac. A path can have
    spaces, so it goes to the end of the line, except what follows a file extension."""

    separator = "/" if path.startswith("/") else "\\"

    if separator == "\\" and path[1:3] == ":\\":
        prefix, rest = path[:3], path[3:]
    else:
        prefix, rest = separator if separator == "/" else "\\\\", path.lstrip(separator)

    parts = rest.split(separator)
    folders, last = parts[:-1], parts[-1]
    result = prefix + "".join(_("[folder]") + separator for folder in folders if folder)
    match = FILE_END_PATTERN.match(last)

    if match is not None:
        return result + _("[file]") + match[2] + match[3]

    if last.strip():
        result += _("[file]")

    return result


def anonymize(text, own_username=None, usernames=(), windows_username=None):
    """Your username becomes [you], the others [user-1], [user-2]…; IP addresses,
    folder and file names and your Windows name go away."""

    names = {}

    if own_username:
        names[own_username] = _("[you]")

    number = 0

    for username in sorted(usernames):
        if username and username not in names:
            number += 1
            names[username] = _("[user-%s]") % number

    if windows_username and windows_username not in names:
        names[windows_username] = _("[name]")

    text = IP_PATTERN.sub(_("[IP]"), text)
    text = WINDOWS_PATH_PATTERN.sub(lambda match: _anonymize_path(match[0]), text)
    text = UNIX_PATH_PATTERN.sub(lambda match: _anonymize_path(match[0]), text)

    # Longest names first, so that «ana» doesn't eat part of «anabel»
    for name in sorted(names, key=len, reverse=True):
        text = re.sub(r"(?<![\w])" + re.escape(name) + r"(?![\w])", names[name], text)

    return text


def get_known_usernames():
    """Usernames the program knows about, to replace them in the report."""

    usernames = set()

    for component_name in ("downloads", "uploads"):
        component = getattr(core, component_name, None)

        if component is not None:
            usernames.update(transfer.username for transfer in component.transfers.values())

    if core.users is not None:
        usernames.update(core.users.watched)

    usernames.update(row[0] for row in config.sections["server"]["userlist"] if row)
    usernames.discard(None)
    return usernames


def get_system_line():

    gtk = sys.modules.get("gi.repository.Gtk")
    gtk_version = f"GTK {gtk.get_major_version()}.{gtk.get_minor_version()}" if gtk is not None else "GTK ?"

    system = f"{platform.system()} {platform.release()}"
    return f"Souldigger {SOULDIGGER_VERSION} · {system} · Python {sys.version.split()[0]} · {gtk_version}"


def build_report(description, log_lines=None, own_username=None, usernames=(), extra=None):
    """The text that is copied: what happened, the system and, if wanted, the log."""

    windows_username = os.environ.get("USERNAME") or os.environ.get("USER")
    parts = [_("What happened?"), description.strip() or "—", "", get_system_line()]

    if extra:
        parts += ["", anonymize(extra, own_username, usernames, windows_username)]

    if log_lines:
        parts += ["", anonymize("\n".join(log_lines), own_username, usernames, windows_username)]

    return "\n".join(parts)


# The log for errors (D-273) #

class ErrorLog:

    def __init__(self):

        self.lines = []
        events.connect("log-message", self._log_message)
        events.connect("quit", self._quit)

    @staticmethod
    def get_folder_path():
        return os.path.join(config.data_folder_path or "", "errorlogs")

    @staticmethod
    def is_enabled():
        return bool(config.data_folder_path) and config.sections.get("logging", {}).get("sd_error_log", True)

    def _log_message(self, _timestamp_format, msg, _title, level):

        if str(level) not in LOGGED_LEVELS:
            return

        line = time.strftime("[%Y-%m-%d %H:%M:%S] ") + msg
        self.lines.append(line)
        del self.lines[:-REPORT_LOG_LINES]

        if self.is_enabled():
            self.write(line)

    def write(self, line):

        folder_path = self.get_folder_path()

        try:
            os.makedirs(folder_path, exist_ok=True)
            file_path = os.path.join(folder_path, time.strftime("errors-%Y-%m-%d.log"))

            with open(file_path, "a", encoding="utf-8") as log_file:
                log_file.write(line + "\n")

        except OSError:
            pass

    def add_crash(self, text):
        for line in text.splitlines():
            self.write(time.strftime("[%Y-%m-%d %H:%M:%S] ") + line)

    def remove_old(self, now=None):

        cutoff = (now or time.time()) - ERROR_LOG_DAYS * 24 * 60 * 60

        for file_path in glob.glob(os.path.join(glob.escape(self.get_folder_path()), "errors-*.log")):
            try:
                if os.path.getmtime(file_path) < cutoff:
                    os.remove(file_path)

            except OSError:
                pass

    def get_last_lines(self, num_lines=REPORT_LOG_LINES):
        """The last lines, also from before the program was last closed (a crash, for example)."""

        lines = []

        for file_path in sorted(glob.glob(os.path.join(glob.escape(self.get_folder_path()), "errors-*.log")),
                                reverse=True):
            try:
                with open(file_path, encoding="utf-8", errors="replace") as log_file:
                    lines = log_file.read().splitlines() + lines

            except OSError:
                continue

            if len(lines) >= num_lines:
                break

        if not lines:
            lines = self.lines

        return lines[-num_lines:]

    def _quit(self):
        events.disconnect("log-message", self._log_message)


# Delete my data (D-268, D-271) #

def _folder_size(path):

    total = 0

    if os.path.isfile(path):
        return os.path.getsize(path)

    for root, _folders, files in os.walk(path):
        for file_name in files:
            try:
                total += os.path.getsize(os.path.join(root, file_name))

            except OSError:
                pass

    return total


def _expand(path):
    return os.path.normpath(os.path.expandvars(path.replace("${NICOTINE_DATA_HOME}", config.data_folder_path)))


def get_protected_paths():
    """Never deleted: finished downloads and shared folders."""

    transfers = config.sections["transfers"]
    paths = [_expand(transfers["downloaddir"])]

    for key in ("shared", "buddyshared", "trustedshared"):
        paths += [_expand(row[1]) for row in transfers.get(key, [])]

    return paths


def _is_protected(path, protected_paths):
    """The path is a music folder, or inside one."""

    path = os.path.normpath(os.path.abspath(path))

    if path in (os.path.abspath(os.sep), os.path.expanduser("~")):
        return True

    for protected in protected_paths:
        protected = os.path.normpath(os.path.abspath(protected))

        if path == protected or path.startswith(protected.rstrip(os.sep) + os.sep):
            return True

    return False


def _is_safe_to_delete(path, protected_paths):

    path = os.path.normpath(os.path.abspath(path))

    if path in (os.path.abspath(os.sep), os.path.expanduser("~")):
        return False

    for protected in protected_paths:
        protected = os.path.normpath(os.path.abspath(protected))

        # The folder can't be a music folder, or contain one
        if path == protected or protected.startswith(path.rstrip(os.sep) + os.sep):
            return False

    return True


def get_data_items():
    """(item id, paths, size in bytes, checked by default)."""

    config_paths = [config.data_folder_path, os.path.dirname(config.config_file_path)]
    backup_folder = core.souldigger.get_backup_folder() if core.souldigger is not None else ""
    logging = config.sections["logging"]
    log_paths = [_expand(logging[key]) for key in ("privatelogsdir", "roomlogsdir", "transferslogsdir",
                                                   "debuglogsdir")]
    incomplete_path = _expand(config.sections["transfers"]["incompletedir"] or
                              os.path.join(config.data_folder_path, "incomplete"))
    items = []

    for item_id, paths, checked in (
        ("config", config_paths, True),
        ("backups", [backup_folder] if backup_folder else [], True),
        ("logs", log_paths, True),
        ("incomplete", [incomplete_path], False)
    ):
        paths = sorted({path for path in paths if path and os.path.exists(path)})
        items.append((item_id, paths, sum(_folder_size(path) for path in paths), checked))

    return items


def delete_data(paths, delete_function=shutil.rmtree, register=atexit.register):
    """Deletes the folders when the program has closed, so that it doesn't write them again.
    A folder that holds music is emptied of everything else. Returns the folders that will be
    deleted, whole or in part."""

    protected_paths = get_protected_paths()
    safe_paths = [path for path in paths if not _is_protected(path, protected_paths)]

    def delete_path(path):

        if not _is_safe_to_delete(path, protected_paths):
            if os.path.isdir(path) and not _is_protected(path, protected_paths):
                # A data folder with music inside (a download folder chosen there): delete
                # everything else in it
                for name in os.listdir(path):
                    delete_path(os.path.join(path, name))
            return

        try:
            if os.path.isfile(path) or os.path.islink(path):
                os.remove(path)
            else:
                delete_function(path)

        except OSError:
            pass

    def delete():
        for path in paths:
            delete_path(path)

    register(delete)
    return safe_paths


# New versions (D-150, D-269, D-280) #

def parse_version(version):
    """«v0.2.0», «0.2.0b1» → comparable tuple. A test version goes before the normal one."""

    match = re.match(r"v?(\d+)\.(\d+)(?:\.(\d+))?(?:[-.]?(a|b|beta|rc)\.?(\d*))?", version.strip())

    if match is None:
        return None

    major, minor, patch, stage, number = match.groups()
    stage_order = {"a": 0, "b": 1, "beta": 1, "rc": 2}.get(stage, 3)
    return int(major), int(minor), int(patch or 0), stage_order, int(number or 0)


def is_test_version(version):
    parsed = parse_version(version)
    return parsed is not None and parsed[3] < 3


def pick_new_version(releases, current_version=SOULDIGGER_VERSION, include_tests=None):
    """The newest release newer than ours, or None. Test versions (pre-releases) are only
    offered to who already has one, or asked for them (D-280)."""

    current = parse_version(current_version)

    if include_tests is None:
        include_tests = is_test_version(current_version) or config.sections["souldigger"]["beta_updates"]

    best = None

    for release in releases:
        if release.get("draft"):
            continue

        if release.get("prerelease") and not include_tests:
            continue

        version = parse_version(release.get("tag_name", ""))

        if version is None or current is None or version <= current:
            continue

        if best is None or version > best[0]:
            best = (version, release.get("tag_name"), release.get("html_url") or RELEASES_URL)

    return None if best is None else (best[1], best[2])


class UpdateChecker:
    """Once a day, on GitHub. It only tells you: it never downloads or installs anything."""

    def __init__(self):
        self._thread = None
        self.last_check = 0

    def check(self, force=False):

        if not force:
            if not config.sections["souldigger"]["check_updates"]:
                return

            if time.time() - self.last_check < UPDATE_CHECK_INTERVAL:
                return

        if self._thread is not None and self._thread.is_alive():
            return

        self.last_check = time.time()
        self._thread = Thread(target=self._check, args=(force,), name="SouldiggerUpdateChecker", daemon=True)
        self._thread.start()

    def _check(self, force):

        import json
        from urllib.request import Request
        from urllib.request import urlopen

        try:
            request = Request(RELEASES_API_URL, headers={"Accept": "application/vnd.github+json",
                                                         "User-Agent": "Souldigger"})

            with urlopen(request, timeout=10) as response:
                releases = json.loads(response.read().decode("utf-8", "replace"))

            new_version = pick_new_version(releases)
            error = None

        except Exception as exception:  # pylint: disable=broad-except
            new_version = None
            error = str(exception)

        events.emit_main_thread("souldigger-new-version", new_version, error, force)


class Privacy:
    """The component: the log for errors and the check for new versions."""

    def __init__(self):

        self.error_log = ErrorLog()
        self.updates = UpdateChecker()
        self._timer_id = None

        for event_name, callback in (
            ("start", self._start),
            ("quit", self._quit),
            ("souldigger-new-version", self._new_version)
        ):
            events.connect(event_name, callback)

    def _start(self):

        self.error_log.remove_old()
        self.updates.check()
        self._timer_id = events.schedule(delay=3600, callback=self.updates.check, repeat=True)

    def _quit(self):

        if self._timer_id is not None:
            events.cancel_scheduled(self._timer_id)
            self._timer_id = None

    @staticmethod
    def _new_version(new_version, _error, _force):

        if not new_version:
            return

        tag_name, url = new_version
        souldigger_config = config.sections["souldigger"]

        if souldigger_config.get("notified_version") == tag_name:
            return

        souldigger_config["notified_version"] = tag_name

        if core.activity is None:
            return

        core.activity.add("version", version=tag_name, url=url)

        from pynicotine.sdactivity import is_do_not_disturb
        from pynicotine.sdactivity import is_kind_enabled

        if is_kind_enabled("version") and not is_do_not_disturb() and core.notifications is not None:
            core.notifications.show_notification(
                _("Souldigger %s is out. It doesn't install by itself.") % tag_name, title=_("New Version"))
