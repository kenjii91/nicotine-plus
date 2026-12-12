# SPDX-FileCopyrightText: 2026 Nicotine+ Contributors
# SPDX-FileCopyrightText: 2011 quinox <quinox@users.sf.net>
# SPDX-License-Identifier: GPL-3.0-or-later

"""Souldigger: the rules for people who don't share (fase 3 del pla-v1).

- Minimum of shared files to download from you, 10 by default; 0 = like the
  original Soulseek (D-041). It's lifted by itself when they reach it.
- One message, always in English (D-042).
- «Frena qui baixa molt sense compartir res»: if someone has downloaded more than X
  files from you and shares nothing, slow them down or deny them (D-041).
- The same minimum applies to you, after a grace period of 30 days (D-176, D-177).

People in your groups are never stopped (they replace Nicotine+'s buddies, D-014).
Based on the Leech Detector plugin of Nicotine+, which is now a core part.
"""

import time

from pynicotine.config import config
from pynicotine.core import core
from pynicotine.events import events
from pynicotine.logfacility import log
from pynicotine.slskmessages import SetSlowedUsers
from pynicotine.slskmessages import TransferRejectReason

DAY = 24 * 60 * 60


class LeechRules:

    __slots__ = ("_probed_users", "_last_num_files", "_slowed_users", "_denied_heavy_users")

    def __init__(self):

        self._probed_users = {}       # username: state of the check this session
        self._last_num_files = {}     # username: last number of shared files we know
        self._slowed_users = set()
        self._denied_heavy_users = set()

        for event_name, callback in (
            ("quit", self._quit),
            ("server-disconnect", self._server_disconnect),
            ("shares-ready", self._shares_ready),
            ("start", self._start)
        ):
            events.connect(event_name, callback)

    def _start(self):

        if self.get_minimum() > 0:
            log.add_debug("Leech rules: a minimum of %s shared files to download", self.get_minimum())

    def _quit(self):
        self._probed_users.clear()
        self._last_num_files.clear()
        self._slowed_users.clear()
        self._denied_heavy_users.clear()

    def _server_disconnect(self, _msg):
        self._probed_users.clear()

    # Options #

    @staticmethod
    def get_minimum():
        return max(int(config.sections["souldigger"]["min_shared_files"] or 0), 0)

    def is_disabled(self):
        """A minimum of 0 files turns the check off, like the original Soulseek."""
        return self.get_minimum() <= 0

    @staticmethod
    def _is_in_my_groups(username):

        database = core.souldigger.db if core.souldigger is not None else None

        if database is None or not database.is_open:
            return False

        return bool(database.get_user_groups(username))

    # Other people #

    def upload_queued(self, username):
        """Someone asks to download from us: check their stats again (they may have
        shared more since last time: the block lifts by itself)."""

        state = self._probed_users.get(username)

        if state is not None:
            if state == "leecher" or username in self._denied_heavy_users:
                self.deny_uploads(username)
            return

        if self.is_disabled() and not config.sections["souldigger"]["heavy_downloaders"]:
            return

        self._probed_users[username] = "requesting_stats"

        if core.users is not None and username in core.users.watched:
            # Stats from earlier could be outdated by now
            core.users.request_user_stats(username)

    def user_stats(self, username, num_files, source="server"):

        state = self._probed_users.get(username)

        if state is None:
            # We are not checking this user
            return

        if state == "requesting_shares" and source != "peer":
            # Waiting for the real list, the server's number doesn't count
            return

        if num_files <= 0 and source != "peer" and state == "requesting_stats":
            # SoulseekQt only sends the number of shared files to the server once on
            # startup. Look at the real list before deciding.
            self._probed_users[username] = "requesting_shares"
            core.userbrowse.request_user_shares(username)
            return

        self._last_num_files[username] = num_files
        self._check_heavy_downloader(username, num_files)

        minimum = self.get_minimum()

        if minimum <= 0 or num_files >= minimum or self._is_in_my_groups(username):
            self._probed_users[username] = "okay"

            if username in config.sections["souldigger"]["messaged_leechers"]:
                config.sections["souldigger"]["messaged_leechers"].remove(username)
                log.add(_("%(user)s now shares %(num)s files: they can download from you again"),
                        {"user": username, "num": num_files})
            return

        self._probed_users[username] = "leecher"
        log.add(_("%(user)s only shares %(num)s files (minimum %(minimum)s): uploads denied"),
                {"user": username, "num": num_files, "minimum": minimum})
        self.deny_uploads(username)
        self.message_leecher(username)

        if core.activity is not None:
            core.activity.leecher_blocked(username, num_files, minimum)

    def upload_finished(self, username):

        num_files = self._last_num_files.get(username)

        if num_files is not None:
            self._check_heavy_downloader(username, num_files)

    def _check_heavy_downloader(self, username, num_files):
        """«Frena qui baixa molt sense compartir res» (D-041): it only looks at what
        they downloaded from you, since you can't know what they upload to others."""

        options = config.sections["souldigger"]
        is_heavy = False

        if options["heavy_downloaders"] and num_files <= 0 and not self._is_in_my_groups(username):
            database = core.souldigger.db if core.souldigger is not None else None

            if database is not None and database.is_open:
                num_downloaded = database.count_finished_transfers(username, "up")
                is_heavy = (num_downloaded > options["heavy_downloaders_files"])

        if not is_heavy:
            self._denied_heavy_users.discard(username)

            if username in self._slowed_users:
                self._slowed_users.discard(username)
                self._send_slowed_users()
            return

        if options["heavy_downloaders_action"] == "deny":
            if username not in self._denied_heavy_users:
                self._denied_heavy_users.add(username)
                log.add(_("%s has downloaded a lot from you and shares nothing: uploads denied"), username)

            self.deny_uploads(username)
            return

        if username not in self._slowed_users:
            self._slowed_users.add(username)
            log.add(_("%s has downloaded a lot from you and shares nothing: uploads slowed down"), username)
            self._send_slowed_users()

    def is_slowed(self, username):
        return username in self._slowed_users

    def _send_slowed_users(self):
        core.send_message_to_network_thread(SetSlowedUsers(
            usernames=frozenset(self._slowed_users),
            speed_limit=config.sections["souldigger"]["slow_upload_speed"]
        ))

    def deny_uploads(self, username):
        """Cancel every upload to them and tell their client the file is not shared."""

        uploads = core.uploads

        if uploads is None:
            return

        removed_uploads = []

        for user_uploads in (
            uploads.active_users.get(username, {}),
            uploads.queued_users.get(username, {}),
            uploads.failed_users.get(username, {})
        ):
            removed_uploads.extend(user_uploads.values())

        if removed_uploads:
            for upload in removed_uploads:
                # In the history of uploads, as «Denied · doesn't share» (D-336)
                events.emit("souldigger-upload-refused", username, upload.virtual_path, None,
                            getattr(upload, "size", None), "denied", "no_share")

            uploads.clear_uploads(uploads=removed_uploads, denied_message=TransferRejectReason.FILE_NOT_SHARED)

    def message_leecher(self, username):
        """Only once, and always in English (D-042), since they may use any program."""

        messaged_leechers = config.sections["souldigger"]["messaged_leechers"]

        if username in messaged_leechers:
            return

        messaged_leechers.append(username)
        message = config.sections["souldigger"]["leecher_message"]

        if not message or core.privatechat is None:
            return

        for line in message.splitlines():
            line = line.replace("%files%", str(self.get_minimum()))

            if line.strip():
                core.privatechat.send_message(username, line)

    # You (D-176, D-177) #

    def get_own_minimum_start(self):
        """When your own minimum starts to apply: 30 days after the first start."""

        database = core.souldigger.db if core.souldigger is not None else None
        first_start = None

        if database is not None and database.is_open:
            first_start = database.get_meta("first_start_at")

            if first_start is None:
                first_start = str(int(time.time()))
                database.set_meta("first_start_at", first_start)

        if first_start is None:
            return None

        return int(first_start) + int(config.sections["souldigger"]["own_minimum_grace_days"]) * DAY

    def get_own_grace_days_left(self, now=None):

        start = self.get_own_minimum_start()

        if start is None or self.is_disabled():
            return 0

        if now is None:
            now = time.time()

        return max(int((start - now + DAY - 1) // DAY), 0)

    @staticmethod
    def get_own_num_files():

        if core.shares is None:
            return None

        return core.shares.get_num_shared_files()

    def own_downloads_blocked(self, now=None):
        """You can't download until you share the minimum yourself, once the grace
        period is over."""

        if self.is_disabled():
            return False

        num_files = self.get_own_num_files()

        if num_files is None or num_files >= self.get_minimum():
            return False

        return self.get_own_grace_days_left(now) <= 0

    def _shares_ready(self, _successful):
        """Paused downloads start by themselves when you reach the minimum."""

        if core.downloads is None or self.own_downloads_blocked():
            return

        from pynicotine.transfers import TransferStatus

        paused = {
            download: None for download in core.downloads.transfers.values()
            if download.status == TransferStatus.NOT_ENOUGH_SHARED_FILES
        }

        if paused:
            core.downloads.retry_downloads(paused)
