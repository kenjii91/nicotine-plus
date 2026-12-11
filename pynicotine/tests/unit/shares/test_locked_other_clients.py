# SPDX-FileCopyrightText: 2026 Nicotine+ Contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Souldigger prototype: what does a user of another client (SoulseekQt,
Nicotine+) see and get when one big shared folder has some locked albums and
some locked single files inside it?"""

import os
import shutil
import tempfile

from unittest import TestCase
from unittest.mock import patch

from pynicotine.config import config
from pynicotine.core import core
from pynicotine.events import events
from pynicotine.sddb import SouldiggerDatabase
from pynicotine.shares import LOCKED_FOLDER_SUFFIX
from pynicotine.shares import PermissionLevel
from pynicotine.slskmessages import FileAttributes
from pynicotine.slskmessages import MessageParser
from pynicotine.slskmessages import SharedFileListResponse
from pynicotine.slskmessages import TransferRejectReason


def nicotine_plus_browse_view(msg):
    """Return {folder shown in the tree: (is private, file names shown)}, following the
    rules of the Nicotine+ browse window (pynicotine/gtkgui/userbrowse.py,
    create_folder_tree() and the file list): a folder path is only added to the tree
    once, and its file list comes from the public folders first, and only from the
    private folders if the public folder has no files."""

    public_folders = dict(msg.public_folders)
    private_folders = dict(msg.private_folders)
    view = {}

    for folders, is_private in ((public_folders, False), (private_folders, True)):
        for folder_path in folders:
            if folder_path in view:
                continue

            files = public_folders.get(folder_path) or private_folders.get(folder_path) or []
            view[folder_path] = (is_private, {shared_file.path for shared_file in files})

    return view


class LockedFilesOtherClientsTest(TestCase):

    # pylint: disable=protected-access

    def setUp(self):

        self.temp_path = tempfile.mkdtemp()
        data_folder_path = os.path.join(self.temp_path, "data")
        self.music_path = os.path.join(self.temp_path, "Music")
        self.open_album_path = os.path.join(self.music_path, "Artist", "Open Album")
        self.locked_album_path = os.path.join(self.music_path, "Artist", "Locked Album")
        self.mixed_album_path = os.path.join(self.music_path, "Artist", "Mixed Album")

        for folder_path in (data_folder_path, self.open_album_path, self.locked_album_path, self.mixed_album_path):
            os.makedirs(folder_path)

        for folder_path, basename in (
            (self.open_album_path, "01 Open.mp3"),
            (self.locked_album_path, "01 Gem.flac"),
            (self.locked_album_path, "02 Gem.flac"),
            (self.mixed_album_path, "01 Normal.mp3"),
            (self.mixed_album_path, "02 Rare.flac")
        ):
            with open(os.path.join(folder_path, basename), "wb") as file_handle:
                file_handle.write(b"\0" * 100)

        config.set_data_folder(data_folder_path)
        config.set_config_file(os.path.join(data_folder_path, "temp_config"))
        core.init_components(enabled_components={
            "users", "shares", "buddies", "network_filter", "search", "uploads", "privatechat",
            "accessrequests", "souldigger"
        })
        core.souldigger.db = SouldiggerDatabase(":memory:")
        core.souldigger.db.open()
        config.sections["souldigger"]["requests_accept_groups"] = True

        config.sections["words"]["buddies"] = False

        # One big shared folder for everyone...
        config.sections["transfers"]["shared"] = [("Music", self.music_path)]
        config.sections["transfers"]["buddyshared"] = []
        config.sections["transfers"]["trustedshared"] = []

        # ...with one whole album and one single file locked inside it. Locked files
        # are visible to everyone, but only people with access can download them.
        core.shares.set_locked_paths(
            [self.locked_album_path, os.path.join(self.mixed_album_path, "02 Rare.flac")], PermissionLevel.BUDDY,
            rescan=False)

        core.shares.rescan_shares(rebuild=True, use_thread=False)
        core.shares.load_shares(core.shares.share_dbs, core.shares.share_db_paths)

    def tearDown(self):
        core.souldigger.db.close()
        core.quit()
        shutil.rmtree(self.temp_path)

    def browse_as(self, permission_level):
        """Pack our share list like we send it to a user, and unpack it like the
        user's client receives it."""

        msg = SharedFileListResponse(
            public_shares=core.shares.share_dbs["public_streams"],
            buddy_shares=core.shares.share_dbs["buddy_streams"],
            trusted_shares=core.shares.share_dbs["trusted_streams"],
            permission_level=permission_level
        )
        return SharedFileListResponse.unpack(MessageParser(memoryview(msg.pack())))

    def try_download(self, username, virtual_path):
        return core.uploads._check_queue_upload_allowed(username, "1.2.3.4", virtual_path, msg=None)

    # Browsing #

    def test_stranger_sees_every_locked_file_in_nicotine_plus(self):

        view = nicotine_plus_browse_view(self.browse_as(PermissionLevel.PUBLIC))

        self.assertEqual(view["Music\\Artist\\Open Album"], (False, {"01 Open.mp3"}))

        # Whole locked album: shown as a [PRIVATE] folder with all its files
        self.assertEqual(view["Music\\Artist\\Locked Album"], (True, {"01 Gem.flac", "02 Gem.flac"}))

        # Album with only one locked file: the open file stays where it is, and the
        # locked one is shown in a "[locked]" sibling folder, so it is not hidden
        self.assertEqual(view["Music\\Artist\\Mixed Album"], (False, {"01 Normal.mp3"}))
        self.assertEqual(view["Music\\Artist\\Mixed Album" + LOCKED_FOLDER_SUFFIX], (True, {"02 Rare.flac"}))

    def test_without_sibling_folder_nicotine_plus_hides_locked_file(self):
        """Why the "[locked]" sibling folder is needed: if a folder path is sent both as
        public and as private, Nicotine+ only shows the public files."""

        msg = SharedFileListResponse(
            public_folders=[("Music\\Mixed Album", [_shared("01 Normal.mp3")])],
            private_folders=[("Music\\Mixed Album", [_shared("02 Rare.flac")])]
        )
        view = nicotine_plus_browse_view(msg)

        self.assertEqual(view, {"Music\\Mixed Album": (False, {"01 Normal.mp3"})})

    def test_person_with_access_sees_normal_folders(self):

        core.souldigger.db.grant(self.locked_album_path, username="friend")
        core.souldigger.db.grant(os.path.join(self.mixed_album_path, "02 Rare.flac"), username="friend")

        msg = core.shares.create_shares_message_for(core.shares.get_granted_paths("friend"))
        msg = SharedFileListResponse.unpack(MessageParser(memoryview(msg.pack())))
        view = nicotine_plus_browse_view(msg)

        self.assertFalse(msg.private_folders)
        self.assertEqual(view["Music\\Artist\\Mixed Album"], (False, {"01 Normal.mp3", "02 Rare.flac"}))
        self.assertEqual(view["Music\\Artist\\Locked Album"], (False, {"01 Gem.flac", "02 Gem.flac"}))

    def test_partial_access(self):
        """Access to only one file of the locked album: that file becomes normal,
        and the other one stays locked."""

        core.souldigger.db.grant(os.path.join(self.locked_album_path, "01 Gem.flac"), username="friend")

        msg = core.shares.create_shares_message_for(core.shares.get_granted_paths("friend"))
        view = nicotine_plus_browse_view(SharedFileListResponse.unpack(MessageParser(memoryview(msg.pack()))))

        self.assertEqual(view["Music\\Artist\\Locked Album"], (False, {"01 Gem.flac"}))
        self.assertEqual(view["Music\\Artist\\Locked Album" + LOCKED_FOLDER_SUFFIX], (True, {"02 Gem.flac"}))

    def test_invisible_files_are_not_sent(self):

        core.shares.set_locked_paths([self.locked_album_path], PermissionLevel.TRUSTED, rescan=False)
        core.shares.rescan_shares(rebuild=True, use_thread=False)

        msg = core.shares.compressed_shares[PermissionLevel.PUBLIC]
        received = SharedFileListResponse.unpack(MessageParser(memoryview(msg.pack())))
        view = nicotine_plus_browse_view(received)

        self.assertNotIn("Music\\Artist\\Locked Album", view)

    def test_group_access_and_rule_switch(self):

        db = core.souldigger.db
        group_id = db.create_group("amics del vinil")
        db.add_group_member(group_id, "laia_m")
        db.grant(self.locked_album_path, group_id=group_id)
        gem = os.path.join(self.locked_album_path, "01 Gem.flac")

        self.assertTrue(core.shares.file_is_shared("laia_m", gem, gem)[0])

        # With «Accepta automàticament la gent dels teus grups» off, it becomes a request (D-227)
        config.sections["souldigger"]["requests_accept_groups"] = False
        self.assertFalse(core.shares.file_is_shared("laia_m", gem, gem)[0])

    # Searching #

    def test_search_results(self):

        indices = set(range(len(core.shares.file_path_index)))

        num_results, public_results, private_results = core.search._create_file_info_list(
            set(indices), max_results=100, permission_level=PermissionLevel.PUBLIC)

        public_names = {fileinfo[0].rpartition("\\")[2] for fileinfo in public_results}
        private_names = {fileinfo[0].rpartition("\\")[2] for fileinfo in private_results}

        self.assertEqual(num_results, 5)
        self.assertEqual(public_names, {"01 Open.mp3", "01 Normal.mp3"})
        self.assertEqual(private_names, {"01 Gem.flac", "02 Gem.flac", "02 Rare.flac"})

        # Someone with access to the album gets it as normal results
        core.souldigger.db.grant(self.locked_album_path, username="friend")
        _num_results, public_results, private_results = core.search._create_file_info_list(
            set(indices), max_results=100, permission_level=PermissionLevel.PUBLIC,
            granted_paths=core.shares.get_granted_paths("friend"))

        self.assertEqual({fileinfo[0].rpartition("\\")[2] for fileinfo in private_results}, {"02 Rare.flac"})

    # Downloading #

    def test_stranger_download_is_denied_and_becomes_access_request(self):

        sent_messages = []
        added_requests = []
        events.connect("access-request-added", added_requests.append)

        with patch.object(type(core.privatechat), "send_automatic_message",
                          lambda _self, username, text: sent_messages.append((username, text))):
            for virtual_path in (
                "Music\\Artist\\Locked Album\\01 Gem.flac",
                "Music\\Artist\\Locked Album\\02 Gem.flac",
                "Music\\Artist\\Mixed Album" + LOCKED_FOLDER_SUFFIX + "\\02 Rare.flac"
            ):
                allowed, reason, _real_path, _size = self.try_download("qt_user", virtual_path)

                self.assertFalse(allowed)
                self.assertEqual(reason, TransferRejectReason.FILE_NOT_SHARED)

        # One request with two things: the locked album, and the locked file (D-024)
        requests = core.accessrequests.get_pending()
        self.assertEqual(len(requests), 1)
        items = core.souldigger.db.get_access_request_items(requests[0]["id"])
        self.assertEqual({item["name"] for item in items}, {"Locked Album", "02 Rare.flac"})

        # The second file of the album is a repeat of the same request (ignored for 24 h)
        self.assertEqual(len(added_requests), 2)

        # The user gets one private message, not one per file
        self.assertEqual(len(sent_messages), 1)
        self.assertEqual(sent_messages[0][0], "qt_user")

    def test_open_files_download_normally(self):

        allowed, reason, _real_path, _size = self.try_download("qt_user", "Music\\Artist\\Mixed Album\\01 Normal.mp3")

        self.assertTrue(allowed)
        self.assertIsNone(reason)
        self.assertEqual(core.accessrequests.get_pending(), [])

    def test_missing_file_is_not_an_access_request(self):

        allowed, _reason, _real_path, _size = self.try_download("qt_user", "Music\\Artist\\Nope.mp3")

        self.assertFalse(allowed)
        self.assertEqual(core.accessrequests.get_pending(), [])

    def test_grant_access(self):

        sent_messages = []

        with patch.object(type(core.privatechat), "send_automatic_message",
                          lambda _self, _username, text: sent_messages.append(text)):
            self.try_download("qt_user", "Music\\Artist\\Locked Album\\01 Gem.flac")
            self.try_download("qt_user", "Music\\Artist\\Mixed Album" + LOCKED_FOLDER_SUFFIX + "\\02 Rare.flac")

            request = core.accessrequests.get_pending()[0]
            items = core.souldigger.db.get_access_request_items(request["id"])
            core.accessrequests.answer(request["id"], [item["path"] for item in items], duration="forever",
                                       reply="T'ho dono si em passes el Haha Sound")

        self.assertEqual(core.accessrequests.get_pending(), [])
        self.assertEqual(sent_messages, [
            "Hey! The files you tried to download are locked. I've received your access request and I'll tell "
            "you here if I unlock them for you. Cheers!",
            "T'ho dono si em passes el Haha Sound",
            "Hey! I've unlocked «what you asked for» for you. Try downloading it again. Cheers!"
        ])
        self.assertEqual(config.sections["souldigger"]["last_grant_duration"], "forever")

        # Both the real path and the "[locked]" sibling path work after access is granted
        for virtual_path in (
            "Music\\Artist\\Locked Album\\01 Gem.flac",
            "Music\\Artist\\Mixed Album\\02 Rare.flac",
            "Music\\Artist\\Mixed Album" + LOCKED_FOLDER_SUFFIX + "\\02 Rare.flac"
        ):
            allowed, _reason, real_path, _size = self.try_download("qt_user", virtual_path)
            self.assertTrue(allowed, virtual_path)
            self.assertTrue(os.path.isfile(real_path))

    def test_single_use_access_and_history(self):

        gem = os.path.join(self.locked_album_path, "01 Gem.flac")
        core.souldigger.db.grant(self.locked_album_path, username="friend", single_use=True)

        allowed, *_unused = self.try_download("friend", "Music\\Artist\\Locked Album\\01 Gem.flac")
        self.assertTrue(allowed)

        core.souldigger._upload_finished(  # pylint: disable=protected-access
            "friend", "Music\\Artist\\Locked Album\\01 Gem.flac", gem, 100)

        # Spent: a new download is a new request
        allowed, *_unused = self.try_download("friend", "Music\\Artist\\Locked Album\\02 Gem.flac")
        self.assertFalse(allowed)

        history = core.souldigger.db.get_transfers(direction="up")
        self.assertEqual((history[0]["username"], history[0]["locked"]), ("friend", 1))
        self.assertIn("locked_download", {row["kind"] for row in core.souldigger.db.get_activity()})

    def test_single_item_message_and_deny_waits(self):

        sent_messages = []

        with patch.object(type(core.privatechat), "send_automatic_message",
                          lambda _self, _username, text: sent_messages.append(text)):
            self.try_download("qt_user", "Music\\Artist\\Locked Album\\01 Gem.flac")
            request = core.accessrequests.get_pending()[0]
            core.accessrequests.deny(request["id"])

            # Denied: asking again in the next 7 days does nothing (D-031)
            self.try_download("qt_user", "Music\\Artist\\Locked Album\\02 Gem.flac")
            self.assertEqual(core.accessrequests.get_pending(), [])

            self.try_download("other", "Music\\Artist\\Locked Album\\01 Gem.flac")
            request = core.accessrequests.get_pending()[0]
            core.accessrequests.answer(request["id"], [core.souldigger.db.get_access_request_items(
                request["id"])[0]["path"]], duration="once")

        self.assertEqual(sent_messages[-1],
                         "Hey! I've unlocked «Locked Album» for you. Try downloading it again. Cheers!")


def _shared(basename):
    from pynicotine.slskmessages import SharedFile
    return SharedFile(code=1, path=basename, size=100, extension=None, attributes=FileAttributes())


class SouldiggerMarkerTest(TestCase):
    """The obsolete "unknown" field carries a marker that other clients ignore."""

    def test_marker_round_trip(self):

        from pynicotine.slskmessages import SOULDIGGER_MARKER
        from pynicotine.slskmessages import is_souldigger_message

        sent = SharedFileListResponse(public_shares={}, permission_level=PermissionLevel.PUBLIC)
        received = SharedFileListResponse.unpack(MessageParser(memoryview(sent.pack())))

        self.assertEqual(received.unknown, SOULDIGGER_MARKER)
        self.assertTrue(is_souldigger_message(received))

    def test_other_clients_send_zero(self):

        from pynicotine.slskmessages import is_souldigger_message

        sent = SharedFileListResponse(public_shares={}, permission_level=PermissionLevel.PUBLIC, unknown=0)
        received = SharedFileListResponse.unpack(MessageParser(memoryview(sent.pack())))

        self.assertEqual(received.unknown, 0)
        self.assertFalse(is_souldigger_message(received))
