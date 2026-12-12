# SPDX-FileCopyrightText: 2026 Souldigger Contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Access requests: the library of the person who asks, on the right (W-Peticions).

It shows their folders with the number of files, the ones with a lock, and the
things they have that are on your wishlist. It's a chance to propose a swap.
"""

from gi.repository import Gtk

from pynicotine.core import core
from pynicotine.events import events
from pynicotine.gtkgui.widgets.theme import add_css_class
from pynicotine.slskmessages import UserStatus
from pynicotine.utils import humanize

MAX_FOLDERS = 40
MAX_WISH_MATCHES = 3


def summarize_library(public_folders, private_folders):
    """Top folders below the shared roots: {name: [num_files, locked]}.

    Soulseek paths start with the shared folder («Music\\Broadcast\\Album»), so
    we skip the parts every folder has in common and keep the next one.
    """

    paths = [(path, len(files), False) for path, files in public_folders.items()]
    paths += [(path, len(files), True) for path, files in private_folders.items()]

    if not paths:
        return {}

    split_paths = [(path.replace("/", "\\").split("\\"), num_files, locked) for path, num_files, locked in paths]
    common = split_paths[0][0][:-1]

    for parts, _num_files, _locked in split_paths[1:]:
        index = 0

        while index < len(common) and index < len(parts) - 1 and common[index] == parts[index]:
            index += 1

        common = common[:index]

    summary = {}

    for parts, num_files, locked in split_paths:
        name = parts[len(common)] if len(parts) > len(common) else parts[-1]
        entry = summary.setdefault(name, [0, 0])
        entry[0] += num_files

        if locked:
            entry[1] += 1

    return summary


def find_wish_matches(public_folders, private_folders, wishes):
    """Wishes whose words are all in one of their folder paths."""

    matches = []

    for wish in wishes:
        words = wish["query"].lower().split()

        if not words:
            continue

        for folders, locked in ((public_folders, False), (private_folders, True)):
            found = next((path for path in folders if all(word in path.lower() for word in words)), None)

            if found is not None:
                matches.append((wish["query"], locked))
                break
        else:
            continue

        if len(matches) >= MAX_WISH_MATCHES:
            break

    return matches


class RequestLibrary:
    """The card on the right of the access requests."""

    def __init__(self, window):

        self.window = window
        self.username = None
        self.requested = set()
        self.show_locked_only = False

        self.widget = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, width_request=260, hexpand=False)
        add_css_class(self.widget, "sd-card")
        add_css_class(self.widget, "sd-request-library")

        header = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, margin_start=12, margin_end=12,
                         margin_top=12)
        self.title = Gtk.Label(xalign=0, wrap=True)
        add_css_class(self.title, "sd-request-library-title")
        header.append(self.title)

        tabs = Gtk.Box(spacing=16)
        self.all_button = Gtk.ToggleButton(label=_("All"), active=True)
        self.locked_button = Gtk.ToggleButton(group=self.all_button)

        for button in (self.all_button, self.locked_button):
            add_css_class(button, "sd-view-tab")
            tabs.append(button)

        self.all_button.connect("toggled", self.on_tab_toggled)
        header.append(tabs)
        self.widget.append(header)

        self.folder_list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        add_css_class(self.folder_list, "sd-request-folders")
        self.status_label = Gtk.Label(wrap=True, xalign=0, margin_start=12, margin_end=12, margin_top=12)
        add_css_class(self.status_label, "sd-t2")
        self.folder_list.set_placeholder(self.status_label)
        self.widget.append(Gtk.ScrolledWindow(child=self.folder_list, vexpand=True,
                                              hscrollbar_policy=Gtk.PolicyType.NEVER))

        # «Has 2 things you have on your wishlist»
        self.wish_box = Gtk.Box(spacing=8, margin_start=12, margin_end=12, margin_bottom=12)
        add_css_class(self.wish_box, "sd-request-wishes")
        star = Gtk.Image(icon_name="sd-star-symbolic", valign=Gtk.Align.START)
        add_css_class(star, "sd-accent-icon")
        self.wish_box.append(star)
        self.wish_text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, hexpand=True)
        self.wish_box.append(self.wish_text)
        self.widget.append(self.wish_box)

        footer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin_start=12, margin_end=12,
                         margin_top=8, margin_bottom=12)
        add_css_class(footer, "sd-request-library-footer")
        self.locked_note = Gtk.Label(wrap=True, xalign=0)
        add_css_class(self.locked_note, "sd-t2")
        footer.append(self.locked_note)

        open_content = Gtk.Box(spacing=8, halign=Gtk.Align.CENTER)
        open_content.append(Gtk.Image(icon_name="sd-folder-open-symbolic"))
        open_content.append(Gtk.Label(label=_("Open It All")))
        open_button = Gtk.Button(child=open_content)
        open_button.connect("clicked", self.on_open_all)
        footer.append(open_button)
        self.widget.append(footer)

        events.connect("shared-file-list-response", self.on_shared_file_list_response)
        events.connect("shared-file-list-failed", self.on_shared_file_list_failed)

    # Showing #

    def show_user(self, username):

        self.username = username
        self.title.set_label(_("%s's Library") % username)
        browsed_user = core.userbrowse.users.get(username)

        if browsed_user is None or browsed_user.num_files is None:
            # Their list comes on its own: we ask for it once per session
            if username not in self.requested and core.users.login_status != UserStatus.OFFLINE:
                self.requested.add(username)
                core.userbrowse.browse_user(username, switch_page=False)

            self.update(None)
            return

        self.update(browsed_user)

    def update(self, browsed_user):

        while (child := self.folder_list.get_row_at_index(0)) is not None:
            self.folder_list.remove(child)

        if browsed_user is None:
            self.status_label.set_label(
                _("We're asking for their list…") if core.users.login_status != UserStatus.OFFLINE
                else _("You'll see their list when you're connected."))
            self.locked_button.set_label(_("With a Lock"))
            self.wish_box.set_visible(False)
            self.locked_note.set_visible(False)
            return

        summary = summarize_library(browsed_user.public_folders, browsed_user.private_folders)
        num_locked = sum(1 for _num_files, locked in summary.values() if locked)
        self.locked_button.set_label(_("With a Lock (%s)") % humanize(num_locked))
        self.status_label.set_label(_("They don't share anything") if not summary else _("Nothing with a lock"))
        shown = 0

        for name, (num_files, locked) in sorted(summary.items(), key=lambda item: item[0].lower()):
            if self.show_locked_only and not locked:
                continue

            row = Gtk.Box(spacing=8, margin_start=12, margin_end=12, margin_top=4, margin_bottom=4)
            row.append(Gtk.Image(icon_name="sd-folder-symbolic"))
            row.append(Gtk.Label(label=name, xalign=0, hexpand=True, ellipsize=3))  # Pango.EllipsizeMode.END

            if locked:
                lock = Gtk.Image(icon_name="sd-lock-symbolic", tooltip_text=_("With a lock"))
                add_css_class(lock, "sd-accent-icon")
                row.append(lock)

            count = Gtk.Label(label=humanize(num_files))
            add_css_class(count, "sd-t2")
            row.append(count)
            self.folder_list.append(Gtk.ListBoxRow(child=row, activatable=False))

            shown += 1

            if shown >= MAX_FOLDERS:
                break

        self.update_wishes(browsed_user)
        self.locked_note.set_label(
            ngettext("They have %(num)s folder with a lock: maybe you can propose a swap.",
                     "They have %(num)s folders with a lock: maybe you can propose a swap.",
                     num_locked) % {"num": humanize(num_locked)})
        self.locked_note.set_visible(bool(num_locked))

    def update_wishes(self, browsed_user):

        while (child := self.wish_text.get_first_child()) is not None:
            self.wish_text.remove(child)

        souldigger = core.souldigger
        database = souldigger.db if souldigger is not None and souldigger.db is not None else None
        wishes = database.get_wishes() if database is not None and database.is_open else []
        matches = find_wish_matches(browsed_user.public_folders, browsed_user.private_folders, wishes)
        self.wish_box.set_visible(bool(matches))

        if not matches:
            return

        title = Gtk.Label(xalign=0, wrap=True, label=ngettext(
            "Has %(num)s thing you have on your wishlist", "Has %(num)s things you have on your wishlist",
            len(matches)) % {"num": len(matches)})
        add_css_class(title, "sd-request-library-title")
        self.wish_text.append(title)

        for query, locked in matches:
            text = query if not locked else _("%s · with a lock") % query
            self.wish_text.append(Gtk.Label(label=text, xalign=0, wrap=True))

        hint = Gtk.Label(label=_("A good chance to propose a swap in your reply"), xalign=0, wrap=True)
        add_css_class(hint, "sd-t2")
        self.wish_text.append(hint)

    # Events #

    def on_tab_toggled(self, *_args):

        self.show_locked_only = not self.all_button.get_active()

        if self.username is not None:
            self.update(core.userbrowse.users.get(self.username))

    def on_shared_file_list_response(self, msg):

        if msg.username == self.username:
            self.update(core.userbrowse.users.get(self.username))

    def on_shared_file_list_failed(self, username, **_kwargs):

        if username == self.username:
            self.status_label.set_label(_("We couldn't get their list. Maybe they're not connected."))

    def on_open_all(self, *_args):

        if self.username is not None:
            core.userbrowse.browse_user(self.username)
