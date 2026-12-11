# SPDX-FileCopyrightText: 2020-2026 Nicotine+ Contributors
# SPDX-FileCopyrightText: 2011 quinox <quinox@users.sf.net>
# SPDX-License-Identifier: GPL-3.0-or-later

from pynicotine.pluginsystem import BasePlugin
from pynicotine.slskmessages import TransferRejectReason


class Plugin(BasePlugin):

    PLACEHOLDERS = {
        "%files%": "num_files",
        "%folders%": "num_folders"
    }

    def __init__(self, *args, **kwargs):

        super().__init__(*args, **kwargs)

        self.settings = {
            "message": ("Hey, Soulseek works because we all share. Share at least %files% files "
                        "and my music is yours. Cheers!"),
            "open_private_chat": True,
            "deny_leechers": True,
            "num_files": 10,
            "num_folders": 1,
            "detected_leechers": []
        }
        self.metasettings = {
            "message": {
                "description": ("Private chat message to send to leechers. Each line is sent as a separate message, "
                                "too many message lines may get you temporarily banned for spam!"),
                "group": "Automatic Message",
                "type": "textview"
            },
            "open_private_chat": {
                "description": "Open chat tabs when sending private messages to leechers",
                "group": "Automatic Message",
                "type": "bool"
            },
            "deny_leechers": {
                "description": ("Deny uploads to leechers instead of only messaging them "
                                "(buddies are never denied)"),
                "group": "Limits",
                "type": "bool"
            },
            "num_files": {
                "description": ("Require users to have a minimum number of shared files "
                                "(0 = no minimum, like the original Soulseek):"),
                "group": "Limits",
                "type": "int", "minimum": 0
            },
            "num_folders": {
                "description": "Require users to have a minimum number of shared folders:",
                "group": "Limits",
                "type": "int", "minimum": 1
            },
            "detected_leechers": {
                "description": "Detected leechers",
                "group": "Detected Leechers",
                "type": "list string"
            }
        }

        self.probed_users = {}

    def loaded_notification(self):

        min_num_files = self.metasettings["num_files"]["minimum"]
        min_num_folders = self.metasettings["num_folders"]["minimum"]

        if self.settings["num_files"] < min_num_files:
            self.settings["num_files"] = min_num_files

        if self.settings["num_folders"] < min_num_folders:
            self.settings["num_folders"] = min_num_folders

        if self.is_disabled():
            self.log("No minimum number of shared files. Everyone can download, like the original Soulseek.")
            return

        self.log(
            "Require users have a minimum of %d files in %d shared public folders.",
            (self.settings["num_files"], self.settings["num_folders"])
        )

    def is_disabled(self):
        """A minimum of 0 files turns the leech check off, like the original Soulseek."""
        return self.settings["num_files"] <= 0

    def check_user(self, user, num_files, num_folders, source="server"):

        if user not in self.probed_users:
            # We are not watching this user
            return

        if self.probed_users[user] == "okay":
            # User was already accepted previously, nothing to do
            return

        if self.is_disabled():
            self.probed_users[user] = "okay"
            return

        if self.probed_users[user] == "requesting_shares" and source != "peer":
            # Waiting for stats from peer, but received stats from server. Ignore.
            return

        is_user_accepted = (num_files >= self.settings["num_files"] and num_folders >= self.settings["num_folders"])

        if is_user_accepted or user in self.core.buddies.users:
            if user in self.settings["detected_leechers"]:
                self.settings["detected_leechers"].remove(user)

            self.probed_users[user] = "okay"

            if is_user_accepted:
                self.log("User %s is okay, sharing %s files in %s folders.", (user, num_files, num_folders))
            else:
                self.log("Buddy %s is sharing %s files in %s folders. Not complaining.",
                         (user, num_files, num_folders))
            return

        if not self.probed_users[user].startswith("requesting"):
            # We already dealt with the user this session
            return

        if user in self.settings["detected_leechers"]:
            # We already messaged the user in a previous session
            self.probed_users[user] = "processed_leecher"

            if self.settings["deny_leechers"]:
                self.log("Leecher %s still only shares %s files in %s folders. Denying uploads.",
                         (user, num_files, num_folders))
                self.deny_uploads(user)
            return

        if (num_files <= 0 or num_folders <= 0) and self.probed_users[user] != "requesting_shares":
            # SoulseekQt only sends the number of shared files/folders to the server once on startup.
            # Verify user's actual number of files/folders.
            self.log("User %s has no shared files according to the server, requesting shares to verify…", user)

            self.probed_users[user] = "requesting_shares"
            self.core.userbrowse.request_user_shares(user)
            return

        if self.settings["deny_leechers"]:
            self.probed_users[user] = "processed_leecher"
            self.log("Leecher detected, %s is only sharing %s files in %s folders. Denying uploads.",
                     (user, num_files, num_folders))
            self.deny_uploads(user)
            self.message_leecher(user)
            return

        if self.settings["message"]:
            log_message = ("Leecher detected, %s is only sharing %s files in %s folders. Going to message "
                           "leecher after transfer…")
        else:
            log_message = ("Leecher detected, %s is only sharing %s files in %s folders. Going to log "
                           "leecher after transfer…")

        self.probed_users[user] = "pending_leecher"
        self.log(log_message, (user, num_files, num_folders))

    def deny_uploads(self, user):
        """Cancel every upload to the user and tell their client the file is not shared."""

        uploads = self.core.uploads
        removed_uploads = []

        for user_uploads in (
            uploads.active_users.get(user, {}),
            uploads.queued_users.get(user, {}),
            uploads.failed_users.get(user, {})
        ):
            removed_uploads.extend(user_uploads.values())

        if not removed_uploads:
            return

        uploads.clear_uploads(uploads=removed_uploads, denied_message=TransferRejectReason.FILE_NOT_SHARED)

    def message_leecher(self, user):

        if user not in self.settings["detected_leechers"]:
            self.settings["detected_leechers"].append(user)

        if not self.settings["message"]:
            self.log("Leecher %s doesn't share enough files. No message is specified in plugin settings.", user)
            return

        for line in self.settings["message"].splitlines():
            for placeholder, option_key in self.PLACEHOLDERS.items():
                # Replace message placeholders with actual values specified in the plugin settings
                line = line.replace(placeholder, str(self.settings[option_key]))

            self.send_private(user, line, show_ui=self.settings["open_private_chat"], switch_page=False)

        self.log("Leecher %s doesn't share enough files. Message sent.", user)

    def upload_queued_notification(self, user, virtual_path, real_path):

        if self.is_disabled():
            return

        if user in self.probed_users:
            if self.probed_users[user] == "processed_leecher" and self.settings["deny_leechers"]:
                # Already known leecher this session, deny new requests right away
                self.deny_uploads(user)
            return

        self.probed_users[user] = "requesting_stats"

        if user not in self.core.users.watched:
            # Transfer manager will request the stats from the server shortly
            return

        # We've received the user's stats in the past. They could be outdated by
        # now, so request them again.
        self.core.users.request_user_stats(user)

    def user_stats_notification(self, user, stats):
        self.check_user(user, num_files=stats["files"], num_folders=stats["dirs"], source=stats["source"])

    def upload_finished_notification(self, user, *_):

        if user not in self.probed_users:
            return

        if self.probed_users[user] != "pending_leecher":
            return

        self.probed_users[user] = "processed_leecher"
        self.message_leecher(user)
