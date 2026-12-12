# SPDX-FileCopyrightText: 2026 Nicotine+ Contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Souldigger: access requests for locked files (D-011, D-017, D-023 to D-025, D-031).

Any Soulseek client (SoulseekQt, Nicotine+, slskd...) can see locked files
when browsing, and tries to download them like any other file. We deny the
download, and treat the attempt itself as an access request, so it also works
for people who don't use Souldigger. The person is told once a day by private
message, and again when access is given (D-222).

Requests are kept in Souldigger's database (pynicotine/sddb.py).
"""

import time

from pynicotine.config import config
from pynicotine.core import core
from pynicotine.events import events
from pynicotine.logfacility import log
from pynicotine.sddb import DAY
from pynicotine.sddb import PathMode

# D-222. In English, since people of any client receive them.
REQUEST_RECEIVED_MESSAGE = ("Hey! The files you tried to download are locked. I've received your access "
                            "request and I'll tell you here if I unlock them for you. Cheers!")
ACCESS_GRANTED_MESSAGE = "Hey! I've unlocked «%item%» for you. Try downloading it again. Cheers!"
ACCESS_GRANTED_SEVERAL_ITEMS = "what you asked for"

# Don't send the "request received" message to the same person more than once a day
MESSAGE_INTERVAL = DAY

# «Ignora peticions repetides del mateix usuari durant 24 h»
REPEAT_INTERVAL = DAY


class GrantDuration:
    """How long access lasts (W-Peticions). The last one used is remembered."""

    ONCE = "once"
    WEEK = "week"
    MONTH = "month"
    FOREVER = "forever"

    SECONDS = {
        ONCE: None,
        WEEK: 7 * DAY,
        MONTH: 30 * DAY,
        FOREVER: None
    }


class AccessRequests:
    __slots__ = ("_last_message_times",)

    def __init__(self):

        self._last_message_times: dict[str, float] = {}
        events.connect("locked-file-requested", self._locked_file_requested)

    @staticmethod
    def _get_database():

        if core.souldigger is not None and core.souldigger.db is not None and core.souldigger.db.is_open:
            return core.souldigger.db

        return None

    def _locked_file_requested(self, username: str, _virtual_path: str, real_path: str) -> None:

        database = self._get_database()

        if database is None:
            return

        options = config.sections["souldigger"]
        now = int(time.time())
        rule_path, mode, _note = database.get_effective_rule(real_path)

        if rule_path is None or mode != PathMode.LOCKED:
            return

        if database.must_wait_until(username, real_path, now=now) is not None:
            # Denied less than 7 days ago (D-031)
            log.add_debug("Access request of %s for %s ignored: denied less than 7 days ago", (username, real_path))
            return

        if (options["requests_ignore_repeats"]
                and database.was_requested_since(username, rule_path, now - REPEAT_INTERVAL)):
            return

        # What's asked for is what the lock is on: the locked folder, or the file
        # itself (W-Peticions). Keep its real name for the screens and messages.
        name = self._get_real_name(real_path, rule_path, database)
        request_id = database.add_access_request(username, [rule_path], names=[name])

        log.add(_("Access request: %(user)s wants %(item)s"), {"user": username, "item": name})

        if self._should_accept_automatically(username, database):
            self.answer(request_id, [rule_path], duration=options["last_grant_duration"])
            return

        item_id = database.add_activity("request", f'{{"request_id": {request_id:d}}}')
        events.emit("access-request-added", request_id)
        events.emit("souldigger-activity-added", item_id, "request", {"request_id": request_id})
        self._send_request_received_message(username)

    @staticmethod
    def _get_real_name(real_path: str, rule_path: str, database) -> str:
        """The name of the locked file or folder, with its real case. rule_path is
        normalized, and the same length as the start of real_path."""

        normalized_real_path = database.normalize_path(real_path)

        if len(normalized_real_path) == len(real_path) and normalized_real_path.startswith(rule_path):
            real_rule_path = real_path[:len(rule_path)]
        else:
            real_rule_path = rule_path

        return real_rule_path.replace("\\", "/").rstrip("/").rpartition("/")[2]

    @staticmethod
    def _should_accept_automatically(username: str, database) -> bool:
        """Automatic rules of W-Peticions (D-017)."""

        options = config.sections["souldigger"]

        if options["requests_accept_downloaded"] and database.has_downloaded_from_me(username):
            return True

        # «Accepta qui comparteixi més de…» needs their real share list, which
        # will come with the user statistics: not done yet.
        return False

    def _send_request_received_message(self, username: str) -> None:

        current_time = time.monotonic()
        last_message_time = self._last_message_times.get(username)

        if last_message_time is not None and current_time - last_message_time < MESSAGE_INTERVAL:
            return

        self._last_message_times[username] = current_time

        if core.privatechat is not None:
            message = config.sections["souldigger"].get("lock_message") or REQUEST_RECEIVED_MESSAGE
            core.privatechat.send_automatic_message(username, message)

    def answer(self, request_id: int, granted_paths: list[str], duration: str = GrantDuration.WEEK,
               reply: str | None = None) -> None:
        """Give access to what's in granted_paths; everything else in the request
        is denied (D-024). The reply, if any, arrives as a private message whether
        access is given or not (D-023)."""

        database = self._get_database()

        if database is None:
            return

        request = database.get_access_request(request_id)

        if request is None:
            return

        seconds = GrantDuration.SECONDS.get(duration)
        expires_at = int(time.time()) + seconds if seconds else None

        database.answer_access_request(
            request_id, granted_paths, reply=reply, expires_at=expires_at,
            single_use=(duration == GrantDuration.ONCE))

        if granted_paths:
            config.sections["souldigger"]["last_grant_duration"] = duration

        username = request["username"]
        items = database.get_access_request_items(request_id)
        granted_names = [item["name"] or item["path"] for item in items if item["result"] == "granted"]

        if core.privatechat is not None:
            if reply:
                core.privatechat.send_automatic_message(username, reply)

            if granted_names:
                item = granted_names[0] if len(granted_names) == 1 else ACCESS_GRANTED_SEVERAL_ITEMS
                message = config.sections["souldigger"].get("unlock_message") or ACCESS_GRANTED_MESSAGE
                core.privatechat.send_automatic_message(username, message.replace("%item%", item))

        events.emit("access-request-removed", request_id)

    def deny(self, request_id: int, reply: str | None = None) -> None:
        """Deny everything in the request. The person has to wait 7 days to ask
        for the same again (D-031)."""
        self.answer(request_id, [], reply=reply)

    def get_pending(self):

        database = self._get_database()
        return database.get_access_requests("pending") if database is not None else []
