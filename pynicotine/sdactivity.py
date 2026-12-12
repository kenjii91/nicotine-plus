# SPDX-FileCopyrightText: 2026 Souldigger Contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Souldigger: the activity center, the bell (D-150, W-Avisos).

Everything worth knowing goes to the bell, and stays there 30 days. The
switches of Settings › Notifications only decide what also pops up in
Windows. With «Do Not Disturb», nothing pops up: it waits in the bell.
"""

import json
import os
import time

from pynicotine.config import config
from pynicotine.core import core
from pynicotine.events import events

# Kinds of things, and whether they pop up in Windows by default (W-Avisos)
KIND_DEFAULTS = {
    "request": True,      # Access requests
    "wish": True,         # Wishes found
    "pm": True,           # Private messages
    "done": True,         # Albums finished
    "big": False,         # Someone downloads a lot from you at once
    "send": True,         # Someone wants to send you a folder
    "watch": True,        # Someone you watch connects
    "version": True,      # New versions
    "network": False,     # Connection lost
    "leech": False        # Leechers blocked
}


def is_kind_enabled(kind):
    kinds = config.sections["notifications"].get("sd_kinds") or {}
    return bool(kinds.get(kind, KIND_DEFAULTS.get(kind, False)))


def is_do_not_disturb():
    return bool(config.sections["notifications"].get("sd_dnd"))


class Activity:
    __slots__ = ("_pm_items", "_leech_days")

    def __init__(self):

        self._pm_items = {}
        self._leech_days = set()

        for event_name, callback in (
            ("access-request-added", self._access_request_added),
            ("folder-download-finished", self._folder_download_finished),
            ("message-user", self._message_user),
            ("souldigger-file-checked", self._file_checked),
            ("souldigger-wish-downloaded", self._wish_downloaded),
            ("souldigger-wish-found", self._wish_found)
        ):
            events.connect(event_name, callback)

    @property
    def db(self):

        souldigger = core.souldigger

        if souldigger is None or souldigger.db is None or not souldigger.db.is_open:
            return None

        return souldigger.db

    def add(self, kind, **data):

        db = self.db

        if db is None:
            return None

        item_id = db.add_activity(kind, json.dumps(data))
        events.emit("souldigger-activity-added", item_id, kind, data)
        return item_id

    def update(self, item_id, kind, **data):
        """An item that grows (more messages from the same person) becomes new again."""

        db = self.db

        if db is None:
            return

        db.update_activity(item_id, json.dumps(data))
        events.emit("souldigger-activity-added", item_id, kind, data)

    def get_items(self):

        db = self.db
        items = []

        for row in db.get_activity() if db is not None else ():
            try:
                data = json.loads(row["data"])

            except ValueError:
                data = {}

            items.append({"id": row["id"], "time": row["time"], "kind": row["kind"], "seen": bool(row["seen"]),
                          "data": data})

        return items

    def count_unseen(self):
        db = self.db
        return db.count_unseen_activity() if db is not None else 0

    def mark_all_seen(self):

        db = self.db

        if db is not None:
            db.mark_activity_seen()
            self._pm_items.clear()
            events.emit("souldigger-activity-seen")

    # What goes to the bell #

    def _access_request_added(self, request_id):
        """The request is already in the bell (accessrequests.py); this is the pop-up."""

        db = self.db

        if db is None or not is_kind_enabled("request") or is_do_not_disturb():
            return

        request = db.get_access_request(request_id)

        if request is None:
            return

        names = [item["name"] or os.path.basename(item["path"]) for item in db.get_access_request_items(request_id)]
        core.notifications.show_notification(
            _("Wants «%s»") % ", ".join(names) if names else "",
            title=_("%s asks you for access") % request["username"])

    def _wish_found(self, query):

        sources = core.wishes.get_sources(query) if core.wishes is not None else []
        num_users = len({source.username for source in sources})
        self.add("wish", query=query, users=num_users)

        if is_kind_enabled("wish") and not is_do_not_disturb():
            core.notifications.show_notification(query, title=_("Wish Found"))

    def _wish_downloaded(self, query):

        self.add("wish_done", query=query)

        if is_kind_enabled("done") and not is_do_not_disturb():
            core.notifications.show_download_notification(query, title=_("Wish Downloaded"))

    def _folder_download_finished(self, folder_path):
        self.add("done", folder=os.path.basename(folder_path.rstrip("\\/")) or folder_path, path=folder_path)

    def _file_checked(self, username, virtual_path, result):

        if result in {"suspect", "broken"}:
            folder_path, _separator, basename = virtual_path.rpartition("\\")
            self.add("check", result=result, user=username, file=basename,
                     folder=folder_path.rpartition("\\")[2])

    def _message_user(self, msg, queued_message=False):  # pylint: disable=unused-argument
        """Private messages sent while you weren't connected (W-Avisos: «while you were away»)."""

        if msg.is_new_message or msg.username == core.users.login_username:
            return

        if core.privatechat is not None and core.privatechat.is_chat_request(msg.username):
            return

        item_id, count, first_time = self._pm_items.get(msg.username, (None, 0, None))
        count += 1
        sent_at = msg.timestamp or int(time.time())
        first_time = min(first_time or sent_at, sent_at)

        if item_id is None:
            item_id = self.add("pm", user=msg.username, count=count, first=first_time, last=sent_at)
        else:
            self.update(item_id, "pm", user=msg.username, count=count, first=first_time, last=sent_at)

        self._pm_items[msg.username] = (item_id, count, first_time)

    def leecher_blocked(self, username, num_files, minimum):
        """Once a day per person."""

        key = (username, time.strftime("%Y-%m-%d"))

        if key in self._leech_days:
            return

        self._leech_days.add(key)
        self.add("leech", user=username, files=num_files, minimum=minimum)

        if is_kind_enabled("leech") and not is_do_not_disturb():
            core.notifications.show_upload_notification(
                _("%(user)s only shares %(num)s files: uploads denied") % {"user": username, "num": num_files},
                title=_("Leecher Blocked"))
