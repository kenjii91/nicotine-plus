# SPDX-FileCopyrightText: 2026 Souldigger Contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Browse with no list open (D-356): instead of Nicotine+'s big empty frame with a sentence in the
middle, three blocks you can use: the people you browsed lately, the people you follow (online first)
and your saved lists. One click opens their list."""

import os
import time

from gi.repository import Gdk
from gi.repository import Gtk
from gi.repository import Pango

from pynicotine.config import config
from pynicotine.core import core
from pynicotine.gtkgui.widgets.sdclamp import Clamp
from pynicotine.gtkgui.widgets.theme import add_css_class
from pynicotine.slskmessages import UserStatus
from pynicotine.utils import humanize

MAX_RECENT = 8
MAX_ROWS = 8


def _label(text="", css_classes=(), xalign=0, hexpand=False, wrap=False):

    label = Gtk.Label(label=text, xalign=xalign, hexpand=hexpand, wrap=wrap)

    if wrap:
        label.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
    else:
        label.set_ellipsize(Pango.EllipsizeMode.END)

    for css_class in css_classes:
        add_css_class(label, css_class)

    return label


def _clear(box):

    child = box.get_first_child()

    while child is not None:
        next_child = child.get_next_sibling()
        box.remove(child)
        child = next_child


def _get_database():

    if core.souldigger is None or core.souldigger.db is None or not core.souldigger.db.is_open:
        return None

    return core.souldigger.db


def get_recent():
    """[[username, timestamp], …], newest first."""

    recent = config.sections["userbrowse"].get("sd_recent")
    return [item for item in recent if isinstance(item, list) and len(item) == 2] if isinstance(recent, list) else []


def remember_browsed(username):
    """Called each time someone's list opens. Your own list doesn't count."""

    own_username = core.users.login_username or config.sections["server"]["login"]

    if not username or username == own_username:
        return

    recent = [item for item in get_recent() if item[0] != username]
    recent.insert(0, [username, int(time.time())])
    config.sections["userbrowse"]["sd_recent"] = recent[:MAX_RECENT]


def forget_browsed(username=None):

    if username is None:
        config.sections["userbrowse"]["sd_recent"] = []
        return

    config.sections["userbrowse"]["sd_recent"] = [item for item in get_recent() if item[0] != username]


class BrowseHome:

    def __init__(self, window):

        self.window = window
        self.watched = set()
        self.person_menu = None

        scrolled = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, hexpand=True, vexpand=True)
        self.widget = scrolled

        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        add_css_class(content, "sd-browse-home")
        scrolled.set_child(Clamp(content, 1000, start=True))

        # Title and one line, as the other empty pages (W-Buides), but at the top: the blocks are the content
        header = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        header.append(_label(_("Browse someone's folders"), css_classes=("sd-browse-home-title",)))
        header.append(_label(
            _("Write a username above, or choose someone below. You can also open their folders from a search "
              "result, the chat or their profile."), css_classes=("sd-t2",), wrap=True))
        content.append(header)

        columns = Gtk.Box(spacing=16, homogeneous=True)
        content.append(columns)

        self.recent_card, self.recent_list, recent_title_row = self._card(_("Browsed Lately"))
        clear_button = Gtk.Button(label=_("Clear"), valign=Gtk.Align.CENTER,
                                  tooltip_text=_("Forget the people you browsed lately"))
        add_css_class(clear_button, "flat")
        add_css_class(clear_button, "sd-link")
        clear_button.connect("clicked", self.on_clear_recent)
        recent_title_row.append(clear_button)
        self.clear_button = clear_button
        columns.append(self.recent_card)

        self.following_card, self.following_list, following_title_row = self._card(_("People You Follow"))
        self.all_following_button = Gtk.Button(valign=Gtk.Align.CENTER)
        add_css_class(self.all_following_button, "flat")
        add_css_class(self.all_following_button, "sd-link")
        self.all_following_button.connect("clicked", self.on_show_users)
        following_title_row.append(self.all_following_button)
        columns.append(self.following_card)

        self.saved_card, self.saved_list, saved_title_row = self._card(_("Saved Lists"))
        open_button = Gtk.Button(label=_("Open a Saved List…"), valign=Gtk.Align.CENTER)
        add_css_class(open_button, "flat")
        add_css_class(open_button, "sd-link")
        open_button.connect("clicked", self.on_open_saved_list)
        saved_title_row.append(open_button)
        content.append(self.saved_card)

        own_button = Gtk.Button(halign=Gtk.Align.START)
        own_content = Gtk.Box(spacing=8)
        own_content.append(Gtk.Image(icon_name="sd-eye-symbolic"))
        own_content.append(Gtk.Label(label=_("See your own folders as others see them")))
        own_button.set_child(own_content)
        add_css_class(own_button, "flat")
        add_css_class(own_button, "sd-link")
        own_button.connect("clicked", self.on_browse_own)
        content.append(own_button)

        self.widget.connect("map", self.refresh)

    @staticmethod
    def _card(title):

        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, valign=Gtk.Align.START)
        add_css_class(card, "sd-card")
        add_css_class(card, "sd-browse-home-card")

        title_row = Gtk.Box(spacing=8)
        title_row.append(_label(title, css_classes=("sd-profile-card-title",), hexpand=True))
        card.append(title_row)

        list_box = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, activate_on_single_click=True)
        add_css_class(list_box, "sd-browse-home-list")
        card.append(list_box)

        return card, list_box, title_row

    # Rows #

    def _person_row(self, username, detail="", on_remove=None):

        row = Gtk.ListBoxRow()
        row.sd_username = username
        content = Gtk.Box(spacing=8)

        status = core.users.statuses.get(username, UserStatus.OFFLINE)
        dot = Gtk.Box(valign=Gtk.Align.CENTER)
        add_css_class(dot, "sd-dot")
        add_css_class(dot, {UserStatus.ONLINE: "sd-online", UserStatus.AWAY: "sd-absent"}.get(status, "sd-offline"))
        dot.set_tooltip_text({UserStatus.ONLINE: _("Online"), UserStatus.AWAY: _("Away")}.get(status, _("Offline")))
        content.append(dot)

        content.append(_label(username))

        if core.souldigger is not None and core.souldigger.uses_souldigger(username):
            mark = Gtk.Image(icon_name="sd-logo-symbolic", tooltip_text=_("Uses Souldigger"))
            add_css_class(mark, "sd-users-mark")
            content.append(mark)

        content.append(_label(detail, css_classes=("sd-t2", "numeric"), xalign=1, hexpand=True))

        if on_remove is not None:
            remove_button = Gtk.Button(icon_name="window-close-symbolic", valign=Gtk.Align.CENTER,
                                       tooltip_text=_("Remove from the List"))
            add_css_class(remove_button, "flat")
            add_css_class(remove_button, "sd-row-remove")
            remove_button.connect("clicked", on_remove, username)
            content.append(remove_button)

        row.set_child(content)

        right_click = Gtk.GestureClick(button=Gdk.BUTTON_SECONDARY)
        right_click.connect("pressed", self.on_person_right_click, username)
        row.add_controller(right_click)
        return row

    @staticmethod
    def _empty_row(text):

        row = Gtk.ListBoxRow(activatable=False, selectable=False)
        row.set_child(_label(text, css_classes=("sd-t2",), wrap=True))
        add_css_class(row, "sd-browse-home-empty")
        return row

    @staticmethod
    def _num_files(username):

        browsed_user = core.userbrowse.users.get(username)

        if browsed_user is not None and browsed_user.num_files:
            return browsed_user.num_files

        watched_user = core.users.watched.get(username)

        if watched_user is not None and watched_user.stats.num_files:
            return watched_user.stats.num_files

        return None

    def _watch(self, username):

        if username in self.watched:
            return

        self.watched.add(username)
        core.users.watch_user(username, context="sdbrowsehome")

    # Blocks #

    def refresh(self, *_args):

        if core.userbrowse is None:
            return

        self._refresh_recent()
        self._refresh_following()
        self._refresh_saved()

    def _refresh_recent(self):

        from pynicotine.gtkgui.wishes import time_ago

        _clear(self.recent_list)
        recent = get_recent()

        for username, timestamp in recent:
            self._watch(username)
            self.recent_list.append(self._person_row(username, time_ago(timestamp), on_remove=self.on_forget))

        if not recent:
            self.recent_list.append(self._empty_row(_("The people whose folders you browse will show up here.")))

        self.clear_button.set_visible(bool(recent))

        try:
            self.recent_list.disconnect_by_func(self.on_row_activated)
        except TypeError:
            pass

        self.recent_list.connect("row-activated", self.on_row_activated)

    def _get_following(self):

        usernames = set(core.buddies.users)
        database = _get_database()

        if database is not None:
            usernames.update(database.get_following())

        order = {UserStatus.ONLINE: 0, UserStatus.AWAY: 1}
        return sorted(usernames, key=lambda username: (
            order.get(core.users.statuses.get(username, UserStatus.OFFLINE), 2), username.lower()))

    def _refresh_following(self):

        _clear(self.following_list)
        following = self._get_following()

        for username in following[:MAX_ROWS]:
            self._watch(username)
            num_files = self._num_files(username)
            detail = ngettext("%(num)s file", "%(num)s files", num_files) % {"num": humanize(num_files)} \
                if num_files else ""
            self.following_list.append(self._person_row(username, detail))

        if not following:
            self.following_list.append(self._empty_row(
                _("When you follow someone, from the chat, a search result or their profile, you'll have them "
                  "here, one click away.")))

        self.all_following_button.set_visible(len(following) > MAX_ROWS)
        self.all_following_button.set_label(_("See All (%s)") % humanize(len(following)))

        try:
            self.following_list.disconnect_by_func(self.on_row_activated)
        except TypeError:
            pass

        self.following_list.connect("row-activated", self.on_row_activated)

    def _get_saved_lists(self):

        folder_path = core.userbrowse.user_shares_folder
        saved = []

        try:
            with os.scandir(folder_path) as entries:
                for entry in entries:
                    if entry.is_file() and not entry.name.startswith("."):
                        saved.append((entry.stat().st_mtime, entry.name, entry.path))

        except OSError:
            return []

        saved.sort(reverse=True)
        return saved

    def _refresh_saved(self):

        from pynicotine.gtkgui.wishes import time_ago

        _clear(self.saved_list)
        saved = self._get_saved_lists()

        for mtime, name, path in saved[:MAX_ROWS]:
            row = Gtk.ListBoxRow()
            row.sd_path = path
            content = Gtk.Box(spacing=8)
            content.append(Gtk.Image(icon_name="sd-folder-symbolic"))
            content.append(_label(name))
            content.append(_label(_("saved %s") % time_ago(mtime), css_classes=("sd-t2",), xalign=1,
                                  hexpand=True))
            row.set_child(content)
            self.saved_list.append(row)

        if not saved:
            self.saved_list.append(self._empty_row(
                _("Save someone's list with the clock button above, and you can look at it here later, even "
                  "when they're not online.")))

        try:
            self.saved_list.disconnect_by_func(self.on_saved_activated)
        except TypeError:
            pass

        self.saved_list.connect("row-activated", self.on_saved_activated)

    # Actions #

    @staticmethod
    def on_row_activated(_list_box, row):

        username = getattr(row, "sd_username", None)

        if username:
            core.userbrowse.browse_user(username)

    @staticmethod
    def on_saved_activated(_list_box, row):

        path = getattr(row, "sd_path", None)

        if path:
            core.userbrowse.load_shares_list_from_disk(path)

    def on_forget(self, _button, username):
        forget_browsed(username)
        self._refresh_recent()

    def on_clear_recent(self, *_args):
        forget_browsed()
        self._refresh_recent()

    def on_open_saved_list(self, *_args):
        self.window.application.lookup_action("load-shares-from-disk").activate()

    def on_show_users(self, *_args):
        self.window.change_main_page(self.window.userlist_page)

    @staticmethod
    def on_browse_own(*_args):
        core.userbrowse.browse_local_shares(new_request=True)

    def on_person_right_click(self, gesture, _num_press, pos_x, pos_y, username):
        """The person's menu, the same everywhere (D-332)."""

        from gi.repository import GLib
        from pynicotine.gtkgui.widgets.popupmenu import UserPopupMenu

        gesture.set_state(Gtk.EventSequenceState.CLAIMED)

        if self.person_menu is None:
            self.person_menu = UserPopupMenu(self.window.application, tab_name="userbrowse")

        self.person_menu.update_model()
        self.person_menu.set_user(username)
        self.person_menu.toggle_user_items()

        row = gesture.get_widget()
        popover = Gtk.PopoverMenu(menu_model=self.person_menu.model, has_arrow=False, halign=Gtk.Align.START)
        popover.set_parent(row)
        rectangle = Gdk.Rectangle()
        rectangle.x, rectangle.y, rectangle.width, rectangle.height = int(pos_x), int(pos_y), 1, 1
        popover.set_pointing_to(rectangle)
        popover.connect("closed", lambda popover: GLib.idle_add(popover.unparent))
        popover.popup()

    def on_user_status(self, msg):

        if msg.username in self.watched and self.widget.get_mapped():
            self.refresh()
