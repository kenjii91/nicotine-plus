# SPDX-FileCopyrightText: 2026 Souldigger Contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Souldigger: Users as in the mockup W-Usuaris (D-303).

Left: «Following / Suggestions / Banned» (groups are in Shared Folders › Who Has Access,
D-331), a search field and the list (status dot, name, Souldigger mark, bell, number of files)
and «Follow Someone». Right: the card of the selected person (Profile / Browse / Following /
Message / ··· / bell, four numbers, the
artists they share most, what their profile says, your private rating and note, and «Your
Relationship»: access to locked files and banning).

It takes the place of Nicotine+'s buddy list and profile pages: opening someone's profile
from anywhere selects them here. Following is the Souldigger database's list (D-258),
kept in step with Nicotine+'s buddy list, which still sends the connection alerts."""

from collections import Counter

from gi.repository import Gdk
from gi.repository import GLib
from gi.repository import Gtk
from gi.repository import Pango

from pynicotine.config import config
from pynicotine.core import core
from pynicotine.events import events
from pynicotine.gtkgui.widgets import clipboard
from pynicotine.gtkgui.widgets.accelerator import Accelerator
from pynicotine.gtkgui.widgets.popupmenu import PopupMenu
from pynicotine.gtkgui.widgets.popupmenu import UserPopupMenu
from pynicotine.gtkgui.widgets.theme import add_css_class
from pynicotine.gtkgui.widgets.theme import remove_css_class
from pynicotine.search import SearchMode
from pynicotine.slskmessages import UserStatus
from pynicotine.utils import human_speed
from pynicotine.utils import humanize


def _get_database():

    if core.souldigger is not None and core.souldigger.db is not None and core.souldigger.db.is_open:
        return core.souldigger.db

    return None


def is_following(username):

    database = _get_database()
    person = database.get_person(username) if database is not None else None

    return bool(person is not None and person["following"]) or username in core.buddies.users


def follow(username):
    """Follow someone: the database's list, and Nicotine+'s buddy list for the connection alerts."""

    database = _get_database()

    if database is not None:
        person = database.get_person(username)
        database.follow(username, notify_status=bool(person is not None and person["notify_status"]))

    if username not in core.buddies.users:
        core.buddies.add_buddy(username)


def unfollow(username):

    database = _get_database()

    if database is not None:
        database.unfollow(username)

    if username in core.buddies.users:
        core.buddies.remove_buddy(username)


def _label(text="", css_classes=(), xalign=0, ellipsize=True, wrap=False, hexpand=False):

    label = Gtk.Label(label=text, xalign=xalign, wrap=wrap, hexpand=hexpand)

    if wrap:
        label.set_wrap_mode(Pango.WrapMode.WORD_CHAR)

    elif ellipsize:
        label.set_ellipsize(Pango.EllipsizeMode.END)

    for css_class in css_classes:
        add_css_class(label, css_class)

    return label


def _icon_button(icon_name, text=None, tooltip_text=None, css_classes=()):

    if text is None:
        button = Gtk.Button(icon_name=icon_name, tooltip_text=tooltip_text, valign=Gtk.Align.CENTER)
    else:
        content = Gtk.Box(spacing=8)
        content.append(Gtk.Image(icon_name=icon_name))
        content.append(Gtk.Label(label=text))
        button = Gtk.Button(child=content, tooltip_text=tooltip_text, valign=Gtk.Align.CENTER)

    for css_class in css_classes:
        add_css_class(button, css_class)

    return button


def _clear(box):

    child = box.get_first_child()

    while child is not None:
        next_child = child.get_next_sibling()
        box.remove(child)
        child = next_child


class UsersView:

    VIEWS = ("following", "suggestions", "banned")

    def __init__(self, window):

        self.window = window
        self.view_id = "following"
        self.selected_username = None
        self.descriptions = {}      # username: description from their profile
        self.pictures = {}          # username: picture bytes
        self.profile_requested = set()
        self.rows = {}              # username: list row
        self.person_menu = None
        self._refresh_timer_id = None
        self._menu_user_popup = None

        # No top margin: the page already starts 12 px under the tabs, as in the mockup (PC review M1)
        self.people_widget = Gtk.Box(spacing=12, margin_start=12, margin_end=12, margin_bottom=12, margin_top=0,
                                     hexpand=True, vexpand=True)
        add_css_class(self.people_widget, "sd-users-view")

        self.people_widget.append(self._build_list_card())

        self.card_scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, hexpand=True, vexpand=True)
        add_css_class(self.card_scroll, "sd-card")
        add_css_class(self.card_scroll, "sd-user-card")
        self.card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16, margin_start=20, margin_end=20,
                            margin_top=20, margin_bottom=20)
        self.card_scroll.set_child(self.card)
        self.people_widget.append(self.card_scroll)

        # Your own profile, history and statistics, the whole page wide (D-336)
        from pynicotine.gtkgui.sdprofile import OwnProfileView
        self.own_profile = OwnProfileView(self)
        self.widget = Gtk.Stack(hexpand=True, vexpand=True, transition_type=Gtk.StackTransitionType.CROSSFADE)
        self.widget.add_named(self.people_widget, "people")
        self.widget.add_named(self.own_profile.widget, "me")
        Accelerator("Escape", self.own_profile.widget, self.on_own_profile_escape)

        self.more_menu = PopupMenu(window.application)
        self.more_menu.add_items(
            ("#" + _("Send Them a Folder…"), self.on_send_folder),
            ("#" + _("Copy Username"), self.on_copy_username),
            ("#" + _("Gift Privileges…"), self.on_gift_privileges)
        )
        self.more_menu.update_model()

        for event_name, callback in (
            ("add-buddy", self.queue_refresh),
            ("ban-user", self.queue_refresh),
            ("remove-buddy", self.queue_refresh),
            ("server-disconnect", self.queue_refresh),
            ("server-login", self.on_server_login),
            ("unban-user", self.queue_refresh),
            ("ignore-user", self.queue_refresh),
            ("unignore-user", self.queue_refresh),
            ("user-info-response", self.on_user_info_response),
            ("user-stats", self.on_user_stats),
            ("user-status", self.on_user_status)
        ):
            events.connect(event_name, callback)

        self.refresh_list()
        self.show_person(None)

    # Page #

    def install(self, page):
        """Takes the place of the buddy list in the «Users» page. The main notebook shows and hides
        the first child of each page, so the view goes in a box that becomes that child."""

        old_content = page.get_first_child()
        holder = Gtk.Box(visible=old_content.get_visible(), hexpand=True, vexpand=True)
        page.remove(old_content)
        holder.append(self.widget)
        page.prepend(holder)
        holder.connect("map", self.on_map)

    def on_map(self, *_args):
        self.refresh_list()

        # Also with nobody selected: the empty card was built before the people had loaded,
        # and said «You don't follow anyone yet» next to a full list
        self.show_person(self.selected_username)

    def show_user(self, username, switch_page=True):
        """Someone's profile, opened from anywhere: select them here. Yours is a page of its own."""

        own_username = core.users.login_username or config.sections["server"]["login"]

        if not username:
            username = own_username

        if not username:
            return

        if switch_page:
            self.window.change_main_page(self.window.userlist_page)

        if username == own_username:
            self.show_own_profile()
            return

        self.hide_own_profile()
        self.show_person(username)
        self._select_row(username)

    def show_own_profile(self, page_id=None):

        self.widget.set_visible_child_name("me")
        self.own_profile.show(page_id)

    def hide_own_profile(self):
        self.widget.set_visible_child_name("people")

    def on_own_profile_escape(self, *_args):
        self.hide_own_profile()
        return True

    # Left card: the list #

    def _build_list_card(self):

        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, width_request=300, hexpand=False)
        add_css_class(card, "sd-card")
        add_css_class(card, "sd-users-list-card")

        # You, first: your profile, history and statistics (D-336)
        me_button = Gtk.Button(margin_start=8, margin_end=8, margin_top=8, tooltip_text=_("My Profile"))
        add_css_class(me_button, "flat")
        add_css_class(me_button, "sd-users-me")
        me_content = Gtk.Box(spacing=10)
        self.me_avatar = _label("", css_classes=("sd-avatar",), xalign=0.5, ellipsize=False)
        self.me_avatar.set_valign(Gtk.Align.CENTER)
        me_content.append(self.me_avatar)
        me_texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True, valign=Gtk.Align.CENTER)
        self.me_name = _label("", css_classes=("sd-users-me-name",))
        me_texts.append(self.me_name)
        me_texts.append(_label(_("Profile, history and statistics"), css_classes=("sd-t2", "sd-small")))
        me_content.append(me_texts)
        me_content.append(Gtk.Image(icon_name="sd-chevron-right-symbolic", valign=Gtk.Align.CENTER))
        me_button.set_child(me_content)
        me_button.connect("clicked", lambda *_args: self.show_own_profile())
        card.append(me_button)
        card.append(Gtk.Separator(margin_top=8))
        self._update_me_button()

        tabs = Gtk.Box(spacing=4, margin_start=12, margin_end=12, margin_top=8)
        add_css_class(tabs, "sd-users-tabs")
        self.view_buttons = {}
        group_button = None

        for view_id, title in (
            ("following", _("I Follow")),
            ("suggestions", _("Suggestions")),
            ("banned", _("Banned People"))
        ):
            button = Gtk.ToggleButton(label=title, group=group_button, active=(view_id == self.view_id))
            add_css_class(button, "sd-view-tab")
            button.connect("toggled", self.on_view_toggled, view_id)
            tabs.append(button)
            self.view_buttons[view_id] = button
            group_button = group_button or button

        card.append(tabs)
        card.append(Gtk.Separator())

        self.search_entry = Gtk.SearchEntry(placeholder_text=_("Search the people you follow"), hexpand=True)
        add_css_class(self.search_entry, "sd-panel-search")
        self.search_entry.connect("search-changed", self.on_search_changed)
        search_box = Gtk.Overlay(child=self.search_entry, margin_start=12, margin_end=12, margin_top=12,
                                 margin_bottom=4)
        search_hint = Gtk.Label(label=_("Ctrl+F"), halign=Gtk.Align.END, valign=Gtk.Align.CENTER, margin_end=12,
                                can_target=False)
        add_css_class(search_hint, "sd-shortcut-hint")
        search_box.add_overlay(search_hint)
        self.search_entry.connect("changed", lambda entry: search_hint.set_visible(not entry.get_text()))
        card.append(search_box)
        Accelerator("<Primary>f", self.people_widget, self.on_search_accelerator)

        self.list_box = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        add_css_class(self.list_box, "sd-chat-list")
        add_css_class(self.list_box, "sd-users-list")
        self.list_box.connect("row-activated", self.on_row_activated)

        self.empty_label = _label(css_classes=("dim-label",), wrap=True)
        self.empty_label.set_margin_start(16)
        self.empty_label.set_margin_end(16)
        self.empty_label.set_margin_top(8)

        list_content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        list_content.append(self.list_box)
        list_content.append(self.empty_label)

        scroll = Gtk.ScrolledWindow(child=list_content, hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)
        card.append(scroll)

        follow_button = _icon_button("sd-person-add-symbolic", _("Follow Someone"), css_classes=("sd-users-follow",))
        follow_button.get_child().set_halign(Gtk.Align.CENTER)
        follow_button.set_margin_start(12)
        follow_button.set_margin_end(12)
        follow_button.set_margin_bottom(12)
        follow_button.set_margin_top(8)
        follow_button.connect("clicked", self.on_follow_someone)
        card.append(follow_button)

        return card

    def _update_me_button(self):

        username = core.users.login_username or config.sections["server"]["login"] or "—"
        self.me_avatar.set_label(username[:1].upper())
        self.me_name.set_label(username)

    def on_view_toggled(self, button, view_id):

        if not button.get_active():
            return

        self.view_id = view_id
        self.search_entry.set_placeholder_text({
            "following": _("Search the people you follow"),
            "suggestions": _("Search suggestions"),
            "banned": _("Search the people you banned")
        }[view_id])
        self.refresh_list()

    def on_search_changed(self, *_args):
        self.refresh_list()

    def on_search_accelerator(self, *_args):
        self.search_entry.grab_focus()
        return True

    def queue_refresh(self, *_args):

        if self._refresh_timer_id is None:
            self._refresh_timer_id = GLib.timeout_add(150, self._refresh_now)

    def _refresh_now(self):

        self._refresh_timer_id = None
        self.refresh_list()

        # With nobody selected, the empty card also changes: «You don't follow anyone yet» was left
        # after the list had loaded (PC test F2)
        self.show_person(self.selected_username)
        return False

    def get_following(self):

        database = _get_database()
        usernames = set(core.buddies.users)

        if database is not None:
            usernames.update(database.get_following())

        return sorted(usernames, key=str.lower)

    def _get_suggestions(self):
        """People who download a lot from you and you don't follow yet (W-Usuaris)."""

        database = _get_database()

        if database is None:
            return []

        own_username = core.users.login_username or config.sections["server"]["login"]
        following = set(self.get_following())
        counts = Counter(
            row["username"] for row in database.get_transfers(direction="up", limit=5000)
            if row["result"] == "done" and row["username"] not in following and row["username"] != own_username)

        return [username for username, _count in counts.most_common(20)]

    def _get_banned(self):

        database = _get_database()

        if database is None:
            return []

        return [row["username"] for row in database.get_bans()]

    def refresh_list(self):

        _clear(self.list_box)
        self.rows.clear()
        query = self.search_entry.get_text().strip().lower()
        matches = (lambda username: query in username.lower()) if query else (lambda _username: True)

        usernames = {
            "following": self.get_following,
            "suggestions": self._get_suggestions,
            "banned": self._get_banned
        }[self.view_id]()

        for username in usernames:
            if matches(username):
                self._add_person_row(username)

        empty_text = ""

        if not self.rows:
            empty_text = {
                "following": _("The people you follow will show up here, and whether they're online."),
                "suggestions": _("Here you'll see the people who download the most from you."),
                "banned": _("You haven't banned anyone.")
            }[self.view_id]

            if query:
                empty_text = _("Nobody matches «%s».") % self.search_entry.get_text().strip()

        self.empty_label.set_text(empty_text)
        self.empty_label.set_visible(bool(empty_text))
        self._mark_selected_row()

    def _get_status(self, username):
        return core.users.statuses.get(username, UserStatus.OFFLINE)

    def _get_num_files(self, username):

        browsed_user = core.userbrowse.users.get(username)

        if browsed_user is not None and browsed_user.num_files:
            return browsed_user.num_files

        watched_user = core.users.watched.get(username)

        if watched_user is not None and watched_user.stats.num_files:
            return watched_user.stats.num_files

        return None

    def _add_person_row(self, username):

        if username in self.rows:
            return

        database = _get_database()
        person = database.get_person(username) if database is not None else None

        # Their status and number of files come from the server
        core.users.watch_user(username, context="sdusers")

        row = Gtk.ListBoxRow()
        row.sd_username = username
        content = Gtk.Box(spacing=8)

        status = self._get_status(username)
        dot = Gtk.Box(valign=Gtk.Align.CENTER)
        add_css_class(dot, "sd-dot")
        add_css_class(dot, {UserStatus.ONLINE: "sd-online", UserStatus.AWAY: "sd-absent"}.get(status, "sd-offline"))
        content.append(dot)

        content.append(_label(username))

        if core.souldigger is not None and core.souldigger.uses_souldigger(username):
            mark = Gtk.Image(icon_name="sd-logo-symbolic", tooltip_text=_("Uses Souldigger"))
            add_css_class(mark, "sd-users-mark")
            content.append(mark)

        if person is not None and person["notify_status"] or (
                username in core.buddies.users and core.buddies.users[username].notify_status):
            bell = Gtk.Image(icon_name="sd-activity-symbolic", tooltip_text=_("Alerts when they connect"))
            add_css_class(bell, "sd-users-bell")
            content.append(bell)

        if status == UserStatus.AWAY:
            content.append(_label(_("away"), css_classes=("dim-label",)))

        elif status == UserStatus.OFFLINE:
            content.append(_label(_("offline"), css_classes=("dim-label",)))

        num_files = self._get_num_files(username)
        files_label = _label(humanize(num_files) if num_files else "", css_classes=("dim-label", "numeric"),
                             xalign=1, hexpand=True)
        content.append(files_label)

        row.set_child(content)

        # Right click: the usual things to do with the person (PC review M-b)
        right_click = Gtk.GestureClick(button=Gdk.BUTTON_SECONDARY)
        right_click.connect("pressed", self.on_person_right_click, row)
        row.add_controller(right_click)

        self.list_box.append(row)
        self.rows[username] = row

    def on_person_right_click(self, gesture, _num_press, pos_x, pos_y, row):
        """The person's menu, the same everywhere (D-332)."""

        gesture.set_state(Gtk.EventSequenceState.CLAIMED)

        if self.person_menu is None:
            self.person_menu = UserPopupMenu(self.window.application, tab_name="userlist")

        self.person_menu.update_model()
        self.person_menu.set_user(row.sd_username)
        self.person_menu.toggle_user_items()

        popover = Gtk.PopoverMenu(menu_model=self.person_menu.model, has_arrow=False, halign=Gtk.Align.START)
        popover.set_parent(row)
        rectangle = Gdk.Rectangle()
        rectangle.x, rectangle.y, rectangle.width, rectangle.height = int(pos_x), int(pos_y), 1, 1
        popover.set_pointing_to(rectangle)
        popover.connect("closed", lambda popover: GLib.idle_add(popover.unparent))
        popover.popup()

    def _select_row(self, username):
        self._mark_selected_row()

        row = self.rows.get(username)

        if row is not None:
            row.grab_focus()

    def _mark_selected_row(self):

        for username, row in self.rows.items():
            if username == self.selected_username:
                add_css_class(row, "sd-current")
            else:
                remove_css_class(row, "sd-current")

    def on_row_activated(self, _list_box, row):

        username = getattr(row, "sd_username", None)

        if username is not None:
            self.show_person(username)
            self._mark_selected_row()

    def on_follow_someone(self, *_args):

        from pynicotine.gtkgui.widgets.dialogs import EntryDialog

        EntryDialog(
            application=self.window.application,
            title=_("Follow Someone"),
            message=_("Write the username of the person you want to follow."),
            action_button_label=_("_Follow"),
            callback=self.on_follow_someone_response
        ).present()

    def on_follow_someone_response(self, dialog, *_args):

        username = dialog.get_entry_value().strip()

        if not username:
            return

        follow(username)
        self.view_buttons["following"].set_active(True)
        self.refresh_list()
        self.show_person(username)
        self._mark_selected_row()

    # Server events #

    def on_server_login(self, *_args):

        self._update_me_button()

        for username in self.get_following():
            core.users.watch_user(username, context="sdusers")

        self.queue_refresh()

    def on_user_status(self, msg):

        if msg.username in self.rows or msg.username == self.selected_username:
            self.queue_refresh()

    def on_user_stats(self, msg):

        if msg.username in self.rows or msg.username == self.selected_username:
            self.queue_refresh()

    def on_user_info_response(self, msg):

        username = msg.username

        if username is None:
            return

        self.descriptions[username] = (msg.description or "").strip()

        if msg.picture:
            self.pictures[username] = msg.picture

        if username == self.selected_username:
            self.queue_refresh()

    # Right card: the person #

    def show_person(self, username):

        self.selected_username = username
        _clear(self.card)

        if username is None:
            empty = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, valign=Gtk.Align.CENTER, vexpand=True)
            icon = Gtk.Image(icon_name="sd-users-symbolic")
            add_css_class(icon, "sd-empty-icon")
            empty.append(icon)

            if not self.get_following():
                # W-Buides: nobody followed yet
                empty.append(_label(_("You don't follow anyone yet"), css_classes=("sd-empty-title",), xalign=0.5))
                text = _label(_("You can follow someone from the chat, from search results or from their profile. "
                                "When someone downloads a lot from you, we'll suggest them in Suggestions."),
                              css_classes=("sd-empty-text",), xalign=0.5, wrap=True)
                text.set_justify(Gtk.Justification.CENTER)
                text.set_max_width_chars(66)
                empty.append(text)
                button = _icon_button("sd-person-add-symbolic", _("Follow Someone"),
                                      css_classes=("suggested-action", "sd-empty-button"))
                button.set_halign(Gtk.Align.CENTER)
                button.set_margin_top(8)
                button.connect("clicked", self.on_follow_someone)
                empty.append(button)
            else:
                empty.append(_label(_("Choose someone from the list"), css_classes=("sd-empty-title",), xalign=0.5))
                empty.append(_label(_("You'll see what they share, what you've downloaded from each other, and "
                                      "your private note."), css_classes=("sd-empty-text",), xalign=0.5, wrap=True))

            self.card.append(empty)
            return

        if username not in self.profile_requested and core.users.login_status != UserStatus.OFFLINE:
            # Their description and picture (the «Profile» button), without opening another page
            self.profile_requested.add(username)
            core.userinfo.show_user(username, refresh=True, switch_page=False)

        database = _get_database()
        person = database.get_person(username) if database is not None else None
        own_username = core.users.login_username or config.sections["server"]["login"]
        is_own = (username == own_username)

        self.card.append(self._build_header(username, person, is_own))
        self.card.append(self._build_numbers(username, database, is_own))

        artists = self._get_top_artists(username)

        if artists:
            self.card.append(_label(_("Artists They Share Most"), css_classes=("sd-section-title",)))
            chips = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, column_spacing=8, row_spacing=8,
                                max_children_per_line=12, homogeneous=False)

            for artist in artists:
                chip = Gtk.Button(label=artist)
                add_css_class(chip, "sd-artist-chip")
                chip.connect("clicked", self.on_artist_clicked, artist)
                chips.append(chip)

            self.card.append(chips)

        description = self.descriptions.get(username)

        if description:
            # A Souldigger user's rules travel in their text (D-341): shown apart, as in W-Usuaris
            from pynicotine.sdprofiletext import split_rules
            description, rules = split_rules(description)

            if rules:
                self.card.append(_label(_("Their Rules"), css_classes=("sd-section-title",)))

                rules_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)

                for rule in rules:
                    rules_box.append(_label(rule, css_classes=("sd-profile-rule",), wrap=True))

                self.card.append(rules_box)

        if description:
            self.card.append(_label(_("What Their Profile Says"), css_classes=("sd-section-title",)))
            self.card.append(_label(description, wrap=True))

        if not is_own:
            self.card.append(self._build_private_row(username, person, database))
            self.card.append(self._build_relationship(username, database))

    def _build_header(self, username, person, is_own):

        header = Gtk.Box(spacing=12)

        avatar = Gtk.Label(label=username[:1].upper(), valign=Gtk.Align.CENTER)
        add_css_class(avatar, "sd-avatar")
        add_css_class(avatar, "sd-avatar-card")
        header.append(avatar)

        name_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER, hexpand=True)
        name_row = Gtk.Box(spacing=8)
        name_row.append(_label(username, css_classes=("sd-user-card-name",), ellipsize=False))

        if core.souldigger is not None and core.souldigger.uses_souldigger(username):
            mark = Gtk.Image(icon_name="sd-logo-symbolic", tooltip_text=_("Uses Souldigger"),
                             valign=Gtk.Align.CENTER)
            add_css_class(mark, "sd-users-mark")
            name_row.append(mark)

        name_box.append(name_row)
        status = self._get_status(username)
        status_text = {
            UserStatus.ONLINE: _("Online now"),
            UserStatus.AWAY: _("Away")
        }.get(status, _("Offline"))
        name_box.append(_label(status_text, css_classes=("dim-label",)))
        header.append(name_box)

        buttons = Gtk.Box(spacing=6, valign=Gtk.Align.CENTER)
        add_css_class(buttons, "sd-user-card-buttons")

        profile_button = Gtk.MenuButton(child=self._icon_and_label("sd-person-symbolic", _("Profile")),
                                        valign=Gtk.Align.CENTER)
        profile_button.set_popover(self._build_profile_popover(username))
        buttons.append(profile_button)

        browse_button = _icon_button("sd-browse-symbolic", _("Browse"))
        browse_button.connect("clicked", self.on_browse, username)
        buttons.append(browse_button)

        if not is_own:
            following = is_following(username)

            if following:
                follow_button = _icon_button("sd-person-symbolic", _("Following"),
                                             tooltip_text=_("Click to stop following them"))
                follow_button.connect("clicked", self.on_unfollow, username)
            else:
                follow_button = _icon_button("sd-person-add-symbolic", _("Follow"))
                follow_button.connect("clicked", self.on_follow, username)

            buttons.append(follow_button)

            message_button = _icon_button("sd-chat-symbolic", _("Message"))
            message_button.connect("clicked", self.on_message, username)
            buttons.append(message_button)

            more_button = Gtk.MenuButton(icon_name="sd-more-symbolic", tooltip_text=_("More"),
                                         valign=Gtk.Align.CENTER)
            self.more_menu.set_menu_button(more_button)
            buttons.append(more_button)

            notify = bool(person is not None and person["notify_status"])
            bell_button = Gtk.ToggleButton(icon_name="sd-activity-symbolic", active=notify, valign=Gtk.Align.CENTER,
                                           tooltip_text=_("Alert me when they connect"))
            bell_button.connect("toggled", self.on_bell_toggled, username)
            add_css_class(bell_button, "sd-user-bell")
            buttons.append(bell_button)

        header.append(buttons)
        return header

    @staticmethod
    def _icon_and_label(icon_name, text):

        content = Gtk.Box(spacing=8)
        content.append(Gtk.Image(icon_name=icon_name))
        content.append(Gtk.Label(label=text))
        return content

    def _build_profile_popover(self, username):
        """Their picture and description, as they wrote them in their own program."""

        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin_start=8, margin_end=8,
                          margin_top=8, margin_bottom=8)
        picture_bytes = self.pictures.get(username)

        if picture_bytes:
            try:
                texture = Gdk.Texture.new_from_bytes(GLib.Bytes.new(picture_bytes))
                picture = Gtk.Picture(paintable=texture, can_shrink=True, width_request=240, height_request=240)
                content.append(picture)

            except GLib.Error:
                pass

        description = self.descriptions.get(username)

        if description:
            text = _label(description, wrap=True)
            text.set_max_width_chars(48)
            text.set_selectable(True)
            content.append(text)

        if not picture_bytes and not description:
            if username in self.descriptions:
                text = _("Their profile is empty.")
            elif core.users.login_status == UserStatus.OFFLINE:
                text = _("Connect to see their profile.")
            else:
                text = _("Asking for their profile…")

            content.append(_label(text, css_classes=("dim-label",)))

        return Gtk.Popover(child=content)

    def _build_numbers(self, username, database, is_own):

        grid = Gtk.Box(spacing=12, homogeneous=True)
        num_files = self._get_num_files(username)
        watched_user = core.users.watched.get(username)
        speed = watched_user.stats.upload_speed if watched_user is not None else 0

        tiles = [(_("They Share"), humanize(num_files) if num_files else "—")]

        if not is_own and database is not None:
            num_albums = len({
                row["virtual_path"].rpartition("\\")[0]
                for row in database.get_transfers(direction="down", username=username, limit=5000)
                if row["result"] == "done" and row["virtual_path"]})
            num_up = database.count_finished_transfers(username, "up")
            tiles.append((_("You Downloaded"),
                          ngettext("%(num)s album", "%(num)s albums", num_albums) % {"num": humanize(num_albums)}))
            tiles.append((_("They Downloaded"),
                          ngettext("%(num)s file", "%(num)s files", num_up) % {"num": humanize(num_up)}))

        tiles.append((_("Average Speed"), human_speed(speed) if speed else "—"))

        for title, value in tiles:
            tile = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            add_css_class(tile, "sd-stat-tile")
            tile.append(_label(title, css_classes=("dim-label",)))
            tile.append(_label(value, css_classes=("sd-stat-value",)))
            grid.append(tile)

        return grid

    @staticmethod
    def _get_top_artists(username):
        """From their list of shared files, if you've browsed it: the folders above albums with most files."""

        browsed_user = core.userbrowse.users.get(username)

        if browsed_user is None or not browsed_user.num_files:
            return []

        counts = Counter()

        for folders in (browsed_user.public_folders, browsed_user.private_folders):
            for folder_path, files in folders.items():
                parts = [part for part in folder_path.split("\\") if part and not part.endswith(":")]

                if len(parts) >= 2:
                    counts[parts[-2]] += len(files)

        return [artist for artist, _count in counts.most_common(6)]

    def _build_private_row(self, username, person, database):

        row = Gtk.Box(spacing=12, homogeneous=True)

        # Your rating (private)
        rating = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        add_css_class(rating, "sd-stat-tile")
        rating.append(_label(_("Your Rating (Private)"), css_classes=("dim-label",)))
        stars_box = Gtk.Box(spacing=2)
        stars = (person["stars"] if person is not None else None) or 0

        star_buttons = []

        for number in range(1, 6):
            star = Gtk.Button(icon_name="sd-star-symbolic", tooltip_text=ngettext(
                "%(num)s star", "%(num)s stars", number) % {"num": number})
            add_css_class(star, "flat")
            add_css_class(star, "sd-rating-star")
            star.set_sensitive(database is not None)
            star.connect("clicked", self.on_star_clicked, username, number)

            # Filled with the accent up to the one under the pointer, as in Microsoft Store (Víctor, 12-12)
            motion = Gtk.EventControllerMotion()
            motion.connect("enter", lambda _controller, _x, _y, number=number: self._paint_stars(star_buttons, number))
            star.add_controller(motion)
            stars_box.append(star)
            star_buttons.append(star)

        leave_motion = Gtk.EventControllerMotion()
        leave_motion.connect("leave", lambda *_args: self._paint_stars(star_buttons, stars))
        stars_box.add_controller(leave_motion)
        self._paint_stars(star_buttons, stars)
        rating.append(stars_box)
        row.append(rating)

        # Your note (private)
        note = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        add_css_class(note, "sd-stat-tile")
        note.append(_label(_("Your Note (Private)"), css_classes=("dim-label",)))
        note_entry = Gtk.Entry(text=(person["private_note"] if person is not None else None) or "",
                               placeholder_text=_("Only you see it"), sensitive=database is not None)
        add_css_class(note_entry, "sd-note-entry")
        note_entry.connect("activate", self.on_note_changed, username)
        focus_controller = Gtk.EventControllerFocus()
        focus_controller.connect("leave", lambda *_args: self.on_note_changed(note_entry, username))
        note_entry.add_controller(focus_controller)
        note.append(note_entry)
        row.append(note)

        return row

    def _build_relationship(self, username, database):

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        add_css_class(box, "sd-stat-tile")
        add_css_class(box, "sd-relationship")
        box.append(_label(_("Your Relationship"), css_classes=("dim-label", "sd-relationship-title")))

        # Access to locked files
        access_text = _("They have no access to your locked files.")

        if database is not None:
            group_names = {}

            for group_id in database.get_user_groups(username):
                for row in database.get_groups():
                    if row["id"] == group_id:
                        group_names[group_id] = row["name"]

            reasons = set()
            expiry = None
            has_expiry = False

            for grant in database.get_grants():
                if grant["username"] == username:
                    reasons.add(None)
                elif grant["group_id"] in group_names:
                    reasons.add(group_names[grant["group_id"]])
                else:
                    continue

                if grant["expires_at"]:
                    has_expiry = True
                    expiry = min(expiry or grant["expires_at"], grant["expires_at"])

            if reasons:
                groups = sorted(reason for reason in reasons if reason)

                if groups:
                    access_text = _("They have access because they're in the group «%s».") % "», «".join(groups)
                else:
                    access_text = _("You gave them access yourself.")

                if has_expiry:
                    access_text += " " + _("Until %s.") % GLib.DateTime.new_from_unix_local(expiry).format("%x")
                else:
                    access_text += " " + _("No expiry.")

            elif group_names:
                access_text = _("They're in the group «%s», which doesn't open anything yet.") % "», «".join(
                    sorted(group_names.values()))

        change_button = Gtk.Button(label=_("Change…"), valign=Gtk.Align.CENTER)
        change_button.connect("clicked", self.on_change_access)
        box.append(self._relationship_row("sd-key-symbolic", _("Access to Locked Files"), access_text,
                                          change_button))

        # Ban
        ban = database.get_ban(username) if database is not None else None

        if ban is not None:
            parts = []

            if ban["block_downloads"]:
                parts.append(_("can't download from you"))

            if ban["hide_messages"]:
                parts.append(_("you don't see their messages"))

            ban_text = _("Banned: %s.") % ", ".join(parts)

            if ban["expires_at"]:
                ban_text += " " + _("Until %s.") % GLib.DateTime.new_from_unix_local(ban["expires_at"]).format("%x")

            ban_button = Gtk.Button(label=_("Remove Ban"), valign=Gtk.Align.CENTER)
            ban_button.connect("clicked", self.on_remove_ban, username)
            title = _("Banned")
        else:
            ban_text = _("If you ban them, you choose whether they can't download from you, whether you don't "
                         "want to see their messages, or both. It can be temporary.")
            ban_button = Gtk.Button(label=_("Ban…"), valign=Gtk.Align.CENTER)
            add_css_class(ban_button, "sd-ban-button")
            ban_button.connect("clicked", self.on_ban, username)
            title = _("Ban")

        box.append(self._relationship_row("action-unavailable-symbolic", title, ban_text, ban_button))
        return box

    @staticmethod
    def _relationship_row(icon_name, title, text, button):

        row = Gtk.Box(spacing=16)
        add_css_class(row, "sd-relationship-row")
        icon = Gtk.Image(icon_name=icon_name, valign=Gtk.Align.CENTER)
        add_css_class(icon, "dim-label")
        row.append(icon)

        texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True, valign=Gtk.Align.CENTER)
        texts.append(_label(title, css_classes=("heading",)))
        texts.append(_label(text, wrap=True))
        row.append(texts)
        row.append(button)
        return row

    # Actions #

    def on_browse(self, _button, username):
        core.userbrowse.browse_user(username)

    def on_follow(self, _button, username):
        follow(username)
        self.queue_refresh()

    def on_unfollow(self, _button, username):
        unfollow(username)
        self.queue_refresh()

    def on_message(self, _button, username):
        core.privatechat.show_user(username)

    def on_bell_toggled(self, button, username):

        notify = button.get_active()
        database = _get_database()

        if notify and not is_following(username):
            follow(username)

        if database is not None:
            database.follow(username, notify_status=notify)

        if username in core.buddies.users:
            core.buddies.set_buddy_notify(username, notify)

        self.queue_refresh()

    @staticmethod
    def _paint_stars(star_buttons, number):

        for index, star in enumerate(star_buttons, start=1):
            is_on = index <= number
            star.set_icon_name("sd-star-filled-symbolic" if is_on else "sd-star-symbolic")

            if is_on:
                add_css_class(star, "sd-on")
            else:
                remove_css_class(star, "sd-on")

    def on_star_clicked(self, _button, username, number):

        database = _get_database()

        if database is None:
            return

        person = database.get_person(username)
        current = (person["stars"] if person is not None else None) or 0

        # Clicking the current number of stars again clears the rating
        database.set_stars(username, None if number == current else number)
        self.queue_refresh()

    @staticmethod
    def on_note_changed(entry, username):

        database = _get_database()

        if database is None:
            return

        person = database.get_person(username)
        old_note = (person["private_note"] if person is not None else None) or ""
        new_note = entry.get_text().strip()

        if new_note != old_note:
            database.set_private_note(username, new_note or None)

    def on_change_access(self, *_args):
        """Access and groups are managed in Shared Folders › Who Has Access (D-331)."""

        self.window.change_main_page(self.window.myshares_ui.page)
        self.window.myshares.show_groups()

    def on_ban(self, _button, username):

        from pynicotine.gtkgui.dialogs.ban import show_ban_dialog
        show_ban_dialog(self.window.application, username)

    def on_remove_ban(self, _button, username):
        core.network_filter.remove_ban(username)
        self.queue_refresh()

    def on_artist_clicked(self, _button, artist):
        core.search.do_search(artist, SearchMode.USER, users=[self.selected_username])

    def _get_user_popup(self):

        username = self.selected_username

        if self._menu_user_popup is None:
            self._menu_user_popup = UserPopupMenu(self.window.application, username=username)

        self._menu_user_popup.set_user(username)
        return self._menu_user_popup

    def on_send_folder(self, *_args):
        self._get_user_popup().on_send_folder()

    def on_copy_username(self, *_args):
        clipboard.copy_text(self.selected_username)

    def on_gift_privileges(self, *_args):
        self._get_user_popup().on_gift_privileges()
