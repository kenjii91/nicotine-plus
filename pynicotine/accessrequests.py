# SPDX-FileCopyrightText: 2026 Nicotine+ Contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Souldigger prototype: access requests for locked files.

Any Soulseek client (SoulseekQt, Nicotine+, slskd...) can see locked files
when browsing, and tries to download them like any other file. We deny the
download, and treat the attempt itself as an access request, so it also works
for people who don't use Souldigger. The user is told once by private message,
and again when access is granted.
"""

import time

from dataclasses import dataclass, field

from pynicotine.core import core
from pynicotine.events import events
from pynicotine.logfacility import log
from pynicotine.shares import PermissionLevel

# Provisional texts, to be decided by Víctor
REQUEST_RECEIVED_MESSAGE = ("Hey! The files you tried to download are locked. I've received your access "
                            "request and I'll tell you here if I unlock them for you. Cheers!")
ACCESS_GRANTED_MESSAGE = "Hey! I've unlocked my locked files for you. Try downloading them again. Cheers!"

# Don't send the "request received" message to the same user more than once a day
MESSAGE_INTERVAL = 24 * 60 * 60


@dataclass(slots=True)
class AccessRequest:
    username: str
    virtual_paths: list[str] = field(default_factory=list)
    first_request_time: float = 0.0
    last_request_time: float = 0.0


class AccessRequests:
    __slots__ = ("requests", "_last_message_times")

    def __init__(self):

        self.requests: dict[str, AccessRequest] = {}
        self._last_message_times: dict[str, float] = {}

        events.connect("locked-file-requested", self._locked_file_requested)

    def _locked_file_requested(self, username: str, virtual_path: str) -> None:

        current_time = time.monotonic()
        request = self.requests.get(username)

        if request is None:
            request = self.requests[username] = AccessRequest(username=username, first_request_time=current_time)

        if virtual_path not in request.virtual_paths:
            request.virtual_paths.append(virtual_path)

        request.last_request_time = current_time
        events.emit("access-request-added", request)

        # Until there is a window for access requests, show them in the log
        log.add("Access request: %(user)s tried to download locked file %(file)s", {
            "user": username,
            "file": virtual_path
        })

        last_message_time = self._last_message_times.get(username)

        if last_message_time is None or current_time - last_message_time >= MESSAGE_INTERVAL:
            self._last_message_times[username] = current_time
            core.privatechat.send_automatic_message(username, REQUEST_RECEIVED_MESSAGE)

    def grant(self, username: str, permission_level: PermissionLevel = PermissionLevel.BUDDY) -> None:
        """Give a user access to locked files. For now, this uses the existing buddy
        (and trusted buddy) permission levels of Nicotine+."""

        core.buddies.add_buddy(username)

        if permission_level == PermissionLevel.TRUSTED:
            core.buddies.set_buddy_trusted(username, True)

        self._remove(username)
        core.privatechat.send_automatic_message(username, ACCESS_GRANTED_MESSAGE)

    def deny(self, username: str) -> None:
        """Ignore an access request without telling the user."""
        self._remove(username)

    def _remove(self, username: str) -> None:

        request = self.requests.pop(username, None)

        if request is not None:
            events.emit("access-request-removed", request)
