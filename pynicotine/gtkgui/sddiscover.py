# SPDX-FileCopyrightText: 2026 Souldigger Contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Souldigger: «Discover» inside Search (W-Descobreix, D-069, D-344, D-349).

People with similar tastes come from two places:
- Soulseek's «Likes» list: the server's similar users, for everyone.
- Their library: when you pick someone, we ask for their list (without opening a Browse tab) and compare
  it with yours: what only they have, and what you have in common.

Nothing is sent anywhere else, and nothing is kept on disk.
"""

import os

from gi.repository import GLib
from gi.repository import Gtk
from gi.repository import Pango

from pynicotine.config import config
from pynicotine.core import core
from pynicotine.events import events
from pynicotine.gtkgui.widgets.theme import add_css_class
from pynicotine.slskmessages import UserStatus
from pynicotine.utils import human_size
from pynicotine.utils import humanize

AUDIO_EXTENSIONS = {"mp3", "flac", "ogg", "oga", "opus", "m4a", "aac", "wav", "aif", "aiff", "wma", "ape", "wv", "mpc"}
MAX_FOLDERS = 200
SEEDED_LIKES = 10


def _normalize(name):
    return " ".join(name.casefold().replace("_", " ").split())


def _split(folder_path):
    return [part for part in folder_path.replace("/", "\\").split("\\") if part and not part.endswith(":")]


def _artist_and_album(folder_path):

    from pynicotine.gtkgui.sdprofile import is_artist_name  # pylint: disable=import-outside-toplevel

    parts = _split(folder_path)

    if not parts:
        return None, ""

    album = parts[-1]

    if " - " in album:
        artist = album.partition(" - ")[0].strip()

        if is_artist_name(artist):
            return artist, album

    if len(parts) >= 2 and is_artist_name(parts[-2]) and not parts[-2].startswith("@@"):
        return parts[-2], album

    return None, album


def _get_own_library():
    """(artists, albums) you share, normalized, from the names of your folders."""

    artists = set()
    albums = set()
    file_paths = getattr(core.shares, "file_path_index", None) if core.shares is not None else None

    for folder_path in {os.path.dirname(file_path) for file_path in file_paths or ()}:
        artist, album = _artist_and_album(folder_path)

        if artist:
            artists.add(_normalize(artist))

        if album:
            albums.add(_normalize(album))
            albums.add(_normalize(album.partition(" - ")[2] or album))

    from pynicotine.gtkgui.sdprofile import get_own_top_artists  # pylint: disable=import-outside-toplevel

    for artist, _count in get_own_top_artists(None):
        artists.add(_normalize(artist))

    return artists, albums


def _create_wrap_box():
    """Chips one after the other, wrapping to the next line (a FlowBox spreads them out)."""

    try:
        import gi  # pylint: disable=import-outside-toplevel
        gi.require_version("Adw", "1")
        from gi.repository import Adw  # pylint: disable=import-outside-toplevel,no-name-in-module

        return Adw.WrapBox(child_spacing=8, line_spacing=8, hexpand=True)

    except (AttributeError, ImportError, ValueError):
        return Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, hexpand=True, column_spacing=8, row_spacing=8,
                           max_children_per_line=30)


class DiscoverPage:
    """Your tastes on top, similar people on the left, what they have on the right."""

    def __init__(self, searches):

        self.searches = searches
        self.window = searches.window
        self.similar_users = []          # [(username, rating)]
        self.libraries = {}              # username: {"public": [(folder, files)], "private": [...]}
        self.requested = set()
        self.comparisons = {}            # username: comparison
        self.selected_username = None
        self.view = "only"
        self.own_library = None
        self._filling_people = False

        # IconNotebook shows and hides the first child of a page
        self.container = Gtk.Box()
        self.content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True, vexpand=True)
        self.container.append(self.content)
        add_css_class(self.content, "sd-discover")

        self._create_toolbar()
        self._create_body()

        for event_name, callback in (
            ("similar-users", self.on_similar_users),
            ("shared-file-list-response", self.on_shared_file_list),
            ("shared-file-list-failed", self.on_shared_file_list_failed),
            ("add-interest", self.on_likes_changed),
            ("remove-interest", self.on_likes_changed),
            ("server-login", self.on_server_login)
        ):
            events.connect(event_name, callback)

        self.container.connect("map", self.on_map)

    # Building #

    def _create_toolbar(self):

        # As «Wishes»: the field to add on its own row (with «Searches | Wishes | Discover» on its left),
        # your tastes below it
        rows = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin_start=12, margin_end=12,
                       margin_top=8, margin_bottom=8)
        self.add_row = Gtk.Box(spacing=8)
        rows.append(self.add_row)

        self.add_entry = Gtk.Entry(placeholder_text=_("Add an artist or a genre you like"), hexpand=True,
                                   primary_icon_name="sd-heart-symbolic", valign=Gtk.Align.CENTER)
        self.add_entry.connect("activate", self.on_add_like)
        self.add_row.append(self.add_entry)

        add_content = Gtk.Box(spacing=8)
        add_content.append(Gtk.Image(icon_name="sd-add-symbolic"))
        add_content.append(Gtk.Label(label=_("Add")))
        add_button = Gtk.Button(child=add_content, valign=Gtk.Align.CENTER)
        add_button.connect("clicked", self.on_add_like)
        self.add_row.append(add_button)

        refresh_content = Gtk.Box(spacing=8)
        refresh_content.append(Gtk.Image(icon_name="sd-retry-symbolic"))
        refresh_content.append(Gtk.Label(label=_("Look Again")))
        self.refresh_button = Gtk.Button(child=refresh_content, valign=Gtk.Align.CENTER,
                                         tooltip_text=_("Ask Soulseek again for people with your tastes"))
        self.refresh_button.connect("clicked", self.on_refresh)
        self.add_row.append(self.refresh_button)

        tastes_row = Gtk.Box(spacing=8)
        tastes_label = Gtk.Label(label=_("Your tastes:"), valign=Gtk.Align.START, margin_top=6,
                                 tooltip_text=_("Your «Likes» on Soulseek. At first they are the artists you share "
                                                "most; add or remove what you want."))
        add_css_class(tastes_label, "sd-t2")
        tastes_row.append(tastes_label)

        self.likes_box = _create_wrap_box()
        tastes_row.append(self.likes_box)
        rows.append(tastes_row)

        self.content.append(rows)
        self._update_likes()

    def _create_body(self):

        body = Gtk.Box(spacing=12, vexpand=True, margin_start=12, margin_end=12, margin_bottom=12)
        self.content.append(body)

        # Left: similar people
        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, width_request=340, hexpand=False)
        add_css_class(left, "sd-card")
        title = Gtk.Label(label=_("People With Similar Tastes"), xalign=0, margin_start=12, margin_end=12,
                          margin_top=12, margin_bottom=8)
        add_css_class(title, "sd-profile-card-title")
        left.append(title)

        self.people_list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
        add_css_class(self.people_list, "sd-discover-people")
        self.people_list.connect("row-selected", self.on_person_selected)
        self.people_empty = self._create_empty_state("sd-users-symbolic", "", "")
        self.people_list.set_placeholder(self.people_empty)
        scrolled = Gtk.ScrolledWindow(child=self.people_list, vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
        left.append(scrolled)

        note = Gtk.Label(
            label=_("You don't need to follow anyone: click anyone to see what they have. When you pick someone, "
                    "we ask for their list and compare it with yours, as when you browse them."),
            wrap=True, max_width_chars=40, xalign=0, margin_start=12, margin_end=12, margin_top=8,
            margin_bottom=12)
        add_css_class(note, "sd-t2")
        left.append(Gtk.Separator())
        left.append(note)
        body.append(left)

        # Right: the chosen person
        right = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True)
        add_css_class(right, "sd-card")
        body.append(right)

        header = Gtk.Box(spacing=8, margin_start=12, margin_end=12, margin_top=12)
        texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True)
        self.person_name = Gtk.Label(xalign=0)
        add_css_class(self.person_name, "sd-profile-card-title")
        self.person_reason = Gtk.Label(xalign=0, wrap=True)
        add_css_class(self.person_reason, "sd-t2")
        texts.append(self.person_name)
        texts.append(self.person_reason)
        header.append(texts)

        self.person_buttons = Gtk.Box(spacing=8, valign=Gtk.Align.START)

        for icon_name, label, callback in (
            ("sd-person-symbolic", _("Profile"), self.on_profile),
            ("sd-folder-symbolic", _("Browse"), self.on_browse),
            ("sd-person-add-symbolic", _("Follow"), self.on_follow),
            ("sd-chat-symbolic", _("Message"), self.on_message)
        ):
            content = Gtk.Box(spacing=8)
            content.append(Gtk.Image(icon_name=icon_name))
            content.append(Gtk.Label(label=label))
            button = Gtk.Button(child=content)
            button.connect("clicked", callback)
            self.person_buttons.append(button)

        header.append(self.person_buttons)
        right.append(header)

        tabs = self.view_tabs = Gtk.Box(spacing=4, margin_start=8, margin_end=12, margin_top=8)
        add_css_class(tabs, "sd-subtabs")
        self.view_buttons = {}
        group = None

        for view in ("only", "common"):
            content = Gtk.Box(spacing=4)
            label = Gtk.Label()
            count = Gtk.Label()
            add_css_class(count, "sd-subtab-count")
            content.append(label)
            content.append(count)
            button = Gtk.ToggleButton(child=content, group=group)
            add_css_class(button, "sd-view-tab")
            button.connect("toggled", self.on_view_toggled, view)
            tabs.append(button)
            self.view_buttons[view] = (button, label, count)
            group = group or button

        right.append(tabs)

        self.folder_list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        add_css_class(self.folder_list, "sd-discover-folders")
        self.folders_empty = self._create_empty_state("sd-search-symbolic", "", "")
        self.folder_list.set_placeholder(self.folders_empty)
        scrolled = Gtk.ScrolledWindow(child=self.folder_list, vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER,
                                      margin_top=8)
        right.append(scrolled)

        self.view_buttons["only"][0].set_active(True)
        self._show_person(None)

    @staticmethod
    def _create_empty_state(icon_name, title_text, text):

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, valign=Gtk.Align.CENTER,
                      halign=Gtk.Align.CENTER, vexpand=True, margin_top=32, margin_bottom=32, margin_start=24,
                      margin_end=24)
        icon = Gtk.Image(icon_name=icon_name)
        add_css_class(icon, "sd-empty-icon")
        title = Gtk.Label(label=title_text, wrap=True, justify=Gtk.Justification.CENTER)
        add_css_class(title, "sd-empty-title")
        text_label = Gtk.Label(label=text, wrap=True, justify=Gtk.Justification.CENTER, max_width_chars=50)
        add_css_class(text_label, "sd-empty-text")

        for widget in (icon, title, text_label):
            box.append(widget)

        box.sd_title = title
        box.sd_text = text_label
        return box

    @staticmethod
    def _set_empty(box, title, text):
        box.sd_title.set_text(title)
        box.sd_text.set_text(text)

    # Your tastes #

    def _update_likes(self):

        while (child := self.likes_box.get_first_child()) is not None:
            self.likes_box.remove(child)

        for item in config.sections["interests"]["likes"]:
            chip = Gtk.Box(spacing=4, valign=Gtk.Align.CENTER, halign=Gtk.Align.START)
            add_css_class(chip, "sd-chip")
            chip.append(Gtk.Label(label=item))
            remove_button = Gtk.Button(icon_name="sd-caption-close-symbolic", tooltip_text=_("Remove"))
            add_css_class(remove_button, "flat")
            add_css_class(remove_button, "sd-chip-remove")
            remove_button.connect("clicked", self.on_remove_like, item)
            chip.append(remove_button)
            self.likes_box.append(chip)

    def on_add_like(self, *_args):

        item = self.add_entry.get_text().strip()

        if not item:
            return

        self.add_entry.set_text("")
        core.interests.add_thing_i_like(item)
        self.on_refresh()

    @staticmethod
    def on_remove_like(_button, item):
        core.interests.remove_thing_i_like(item)

    def seed_likes(self, *_args):
        """D-350: the artists you share most become your «Likes». What you remove doesn't come back by itself."""

        from pynicotine.gtkgui.sdprofile import get_own_top_artists  # pylint: disable=import-outside-toplevel
        from pynicotine.gtkgui.sdprofile import own_artists_pending  # pylint: disable=import-outside-toplevel

        top_artists = get_own_top_artists(SEEDED_LIKES, self.seed_likes)

        if own_artists_pending():
            # Called again when the tags have been read
            return

        seeded = config.sections["souldigger"]["likes_seeded"]
        likes = {_normalize(item) for item in config.sections["interests"]["likes"]}
        added = False

        for artist, _count in top_artists:
            key = _normalize(artist)

            if key in seeded:
                continue

            seeded.append(key)

            if key not in likes:
                core.interests.add_thing_i_like(artist)
                added = True

        if added:
            config.write_configuration()
            self.on_refresh()

        self.own_library = None

    def on_likes_changed(self, *_args):
        self._update_likes()

    # Similar people #

    def on_map(self, *_args):

        self.seed_likes()

        if not self.similar_users:
            self.on_refresh()

        self._update_people_empty()

    def on_server_login(self, msg):

        if msg.success and self.container.get_mapped():
            self.on_refresh()

    def on_refresh(self, *_args):

        if core.users.login_status == UserStatus.OFFLINE:
            self._update_people_empty()
            return

        core.interests.request_similar_users()

        if not config.sections["interests"]["likes"]:
            self._update_people_empty()

    def _update_people_empty(self):

        if core.users.login_status == UserStatus.OFFLINE:
            self._set_empty(self.people_empty, _("You're not connected"),
                            _("When you're connected, here you'll see people with tastes like yours."))

        elif not config.sections["interests"]["likes"]:
            self._set_empty(self.people_empty, _("Tell us what you like"),
                            _("Add a few artists or genres above. Soulseek finds people who like the same."))
        else:
            self._set_empty(self.people_empty, _("Looking for people…"),
                            _("Soulseek answers in a few seconds. If nobody shows up, add more things you like."))

    def on_similar_users(self, msg):

        self.similar_users = [(user.username, user.rating) for user in msg.users
                              if user.username != core.users.login_username][:50]
        self._fill_people()

    def _fill_people(self):

        selected = self.selected_username
        self._filling_people = True

        while (row := self.people_list.get_row_at_index(0)) is not None:
            self.people_list.remove(row)

        people = sorted(self.similar_users, key=lambda user: (
            -len(self.comparisons.get(user[0], {}).get("common_artists", ())), -user[1]))

        for username, _rating in people:
            row = Gtk.ListBoxRow()
            row.sd_username = username
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, margin_start=12, margin_end=12,
                          margin_top=8, margin_bottom=8)
            top = Gtk.Box(spacing=6)
            name = Gtk.Label(label=username, xalign=0, ellipsize=Pango.EllipsizeMode.END)
            add_css_class(name, "sd-person-name")
            top.append(name)

            if username in core.users.souldigger_users:
                top.append(Gtk.Image(icon_name="sd-logo-symbolic", tooltip_text=_("Uses Souldigger")))

            top.append(Gtk.Box(hexpand=True))
            comparison = self.comparisons.get(username)
            badge = Gtk.Label()
            add_css_class(badge, "accent")

            if comparison is not None and comparison["common_artists"]:
                badge.set_text(_("%s in common") % humanize(len(comparison["common_artists"])))
                reason = _("You both have %s") % ", ".join(comparison["common_artists"][:4])
            else:
                badge.set_text(_("By «Likes»"))
                reason = _("Likes some of the same things as you")

            top.append(badge)
            box.append(top)
            reason_label = Gtk.Label(label=reason, xalign=0, ellipsize=Pango.EllipsizeMode.END)
            add_css_class(reason_label, "sd-t2")
            box.append(reason_label)
            row.set_child(box)
            self.people_list.append(row)

            if username == selected:
                self.people_list.select_row(row)

        self._filling_people = False
        self._update_people_empty()

    def on_person_selected(self, _list_box, row):

        if row is None or self._filling_people:
            return

        self._show_person(row.sd_username)

    # Their library #

    def _show_person(self, username):

        self.selected_username = username
        has_person = username is not None
        self.person_buttons.set_visible(has_person)

        # «Only X Has It | In Common» only once there is something to compare
        self.view_tabs.set_visible(False)

        if not has_person:
            self.person_name.set_text(_("Pick someone on the left"))
            self.person_reason.set_text(_("You'll see what they have that you don't, and what you have in common."))
            self._fill_folders()
            return

        self.person_name.set_text(username)

        if username not in self.libraries and username not in self.requested:
            self.requested.add(username)
            core.userbrowse.request_user_shares(username)

        self._fill_folders()

    def on_shared_file_list(self, msg):

        username = msg.username

        if username not in self.requested:
            return

        self.libraries[username] = {
            "public": list(msg.public_folders),
            "private": list(getattr(msg, "private_folders", []) or [])
        }
        self.comparisons[username] = self._compare(username)
        self._fill_people()

        if username == self.selected_username:
            self._fill_folders()

    def on_shared_file_list_failed(self, username, *_args, **_kwargs):

        if username not in self.requested:
            return

        self.requested.discard(username)
        self.libraries[username] = None

        if username == self.selected_username:
            self._fill_folders()

    def _compare(self, username):

        if self.own_library is None:
            self.own_library = _get_own_library()

        own_artists, own_albums = self.own_library
        likes = {_normalize(item) for item in config.sections["interests"]["likes"]}
        library = self.libraries.get(username) or {}
        only = []
        common = []
        common_artists = {}

        for is_locked, folders in ((False, library.get("public", ())), (True, library.get("private", ()))):
            for folder_path, files in folders:
                audio_files = [file_data for file_data in files
                               if file_data.path.rpartition(".")[2].lower() in AUDIO_EXTENSIONS]

                if not audio_files:
                    continue

                artist, album = _artist_and_album(folder_path)
                artist_key = _normalize(artist) if artist else None
                album_key = _normalize(album)
                album_name_key = _normalize(album.partition(" - ")[2] or album)
                item = {"folder": folder_path, "files": files, "audio_files": audio_files, "artist": artist,
                        "album": album, "locked": is_locked}

                if album_key in own_albums or album_name_key in own_albums:
                    common.append(item)

                    if artist:
                        common_artists.setdefault(artist_key, artist)
                    continue

                if artist_key and artist_key in likes:
                    item["reason"] = _("You like %s") % artist
                    item["order"] = 0
                elif artist_key and artist_key in own_artists:
                    item["reason"] = _("By %s, whom you also share") % artist
                    item["order"] = 1
                    common_artists.setdefault(artist_key, artist)
                else:
                    item["reason"] = None
                    item["order"] = 2

                only.append(item)

        only.sort(key=lambda item: (item["order"], item["album"].casefold()))
        common.sort(key=lambda item: item["album"].casefold())

        return {"only": only, "common": common, "common_artists": list(common_artists.values())}

    def _fill_folders(self):

        while (row := self.folder_list.get_row_at_index(0)) is not None:
            self.folder_list.remove(row)

        username = self.selected_username

        if username is None:
            self._set_empty(self.folders_empty, "", "")
            return

        if username not in self.libraries:
            self.person_reason.set_text(_("Asking for their list…"))
            self._set_empty(self.folders_empty, _("Asking for their list…"),
                            _("It takes a few seconds, or longer if their list is big."))
            return

        comparison = self.comparisons.get(username)

        if comparison is None:
            self.person_reason.set_text(_("We couldn't get their list. They may be offline or not accept "
                                          "connections."))
            self._set_empty(self.folders_empty, _("We couldn't get their list"),
                            _("They may be offline. Try again later."))
            return

        self.view_tabs.set_visible(True)
        common_artists = comparison["common_artists"]

        if common_artists:
            self.person_reason.set_text(_("You both have %s.") % ", ".join(common_artists[:5]))
        else:
            self.person_reason.set_text(_("You don't share the same artists yet: a good place to discover."))

        for view, (_button, label, count) in self.view_buttons.items():
            label.set_text(_("Only %s Has It") % username if view == "only" else _("In Common"))
            count.set_text(humanize(len(comparison[view])))

        items = comparison[self.view]

        if not items:
            if self.view == "only":
                self._set_empty(self.folders_empty, _("Nothing new"), _("You already have all their records."))
            else:
                self._set_empty(self.folders_empty, _("Nothing in common"),
                                _("You don't have any of the same records."))

        for item in items[:MAX_FOLDERS]:
            self.folder_list.append(self._create_folder_row(username, item))

    def _create_folder_row(self, username, item):

        from pynicotine.gtkgui.widgets.columnview import format_quality  # pylint: disable=import-outside-toplevel

        row = Gtk.Box(spacing=12, margin_start=12, margin_end=12, margin_top=6, margin_bottom=6)
        icon = Gtk.Image(icon_name="sd-lock-symbolic" if item["locked"] else "sd-folder-symbolic",
                         valign=Gtk.Align.START, margin_top=2)
        row.append(icon)

        texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True)
        title = Gtk.Label(label=item["album"], xalign=0, ellipsize=Pango.EllipsizeMode.END,
                          tooltip_text=item["folder"])
        add_css_class(title, "sd-folder-name")
        texts.append(title)

        if item.get("reason"):
            reason = Gtk.Label(label=_("Why: %s") % item["reason"], xalign=0, ellipsize=Pango.EllipsizeMode.END)
            add_css_class(reason, "sd-t2")
            texts.append(reason)

        row.append(texts)

        first_audio = item["audio_files"][0]
        quality = Gtk.Label(label=format_quality(first_audio.path, first_audio.attributes), xalign=0,
                            width_chars=22, max_width_chars=22, ellipsize=Pango.EllipsizeMode.END)
        row.append(quality)

        size = Gtk.Label(label=human_size(sum(file_data.size for file_data in item["files"])), xalign=1,
                         width_chars=9)
        add_css_class(size, "sd-t2")
        row.append(size)

        if self.view == "common":
            # You already have it: nothing to download
            return row

        if item["locked"]:
            button = Gtk.Button(label=_("Request Access"), valign=Gtk.Align.CENTER)
            add_css_class(button, "sd-row-request")
        else:
            content = Gtk.Box(spacing=6)
            content.append(Gtk.Image(icon_name="sd-arrow-download-symbolic"))
            content.append(Gtk.Label(label=_("Download")))
            button = Gtk.Button(child=content, valign=Gtk.Align.CENTER)
            add_css_class(button, "sd-row-download")

        add_css_class(button, "sd-row-button")
        button.connect("clicked", self.on_download_folder, username, item)
        row.append(button)
        return row

    @staticmethod
    def on_download_folder(button, username, item):
        """Downloading something with a lock is what sends the request (D-031)."""

        destination = core.downloads.get_folder_destination(username, item["folder"])

        for file_data in item["files"]:
            core.downloads.enqueue_download(
                username, virtual_path="\\".join([item["folder"], file_data.path]), folder_path=destination,
                size=file_data.size, file_attributes=file_data.attributes)

        button.set_sensitive(False)

    def on_view_toggled(self, button, view):

        if not button.get_active():
            return

        self.view = view
        self._fill_folders()

    # The chosen person's buttons #

    def on_profile(self, *_args):
        if self.selected_username:
            core.userinfo.show_user(self.selected_username)

    def on_browse(self, *_args):
        if self.selected_username:
            core.userbrowse.browse_user(self.selected_username)

    def on_follow(self, *_args):

        if not self.selected_username:
            return

        from pynicotine.gtkgui.sdusers import follow  # pylint: disable=import-outside-toplevel
        follow(self.selected_username)

    def on_message(self, *_args):
        if self.selected_username:
            core.privatechat.show_user(self.selected_username)

    def refresh_own_library(self):
        """Your shares changed: compare again next time."""

        self.own_library = None
        self.comparisons = {username: self._compare(username) for username, library in self.libraries.items()
                            if library is not None}
        GLib.idle_add(self._fill_people)
