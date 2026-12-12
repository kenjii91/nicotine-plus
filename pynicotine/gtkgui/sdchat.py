# SPDX-FileCopyrightText: 2026 Souldigger Contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Souldigger: Chat in three columns, as in the mockup W-Xat (D-295).

Left: one list with the rooms and the private conversations, a field to find or open
either, «All Rooms» and «New Private Room». Middle and right: the room or conversation
itself (the room's people on the right), from Nicotine+'s own pages with their tabs hidden.
The same list is moved between the «Private Messages» and «Rooms» pages, so both look like
one screen."""

import time

from gi.repository import Gdk
from gi.repository import Gio
from gi.repository import GLib
from gi.repository import Gtk

from pynicotine.config import config
from pynicotine.core import core
from pynicotine.events import events
from pynicotine.gtkgui.widgets.textview import AUTOMATIC_MESSAGE_PREFIX
from pynicotine.gtkgui.widgets.textview import ChatView
from pynicotine.gtkgui.widgets.theme import add_css_class
from pynicotine.gtkgui.widgets.theme import remove_css_class
from pynicotine.slskmessages import UserStatus
from pynicotine.utils import humanize


class ChatSidebar:

    PAGE_IDS = ("private", "chatrooms")

    def __init__(self, window):

        self.window = window
        self._rows = {}             # (kind, name): (row, count label)
        self._refresh_timer_id = None
        self.person_menu = None
        self.directory = None          # «All Rooms», on the right instead of a dialog (D-335)
        self.directory_mode = False
        self._filter_text = ""
        self._requests_expanded = False
        self._request_names = set()

        self.widget = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, visible=True)
        add_css_class(self.widget, "sd-chat-sidebar")

        # Leave a room or close a conversation from its row (right click or ✕), like Windows 11 tabs
        actions = Gio.SimpleActionGroup()
        for action_name, callback in (("leave-room", self.on_leave_room_action),
                                      ("close-chat", self.on_close_chat_action),
                                      ("toggle-mute", self.on_toggle_mute_action)):
            action = Gio.SimpleAction(name=action_name, parameter_type=GLib.VariantType("s"))
            action.connect("activate", callback)
            actions.add_action(action)
        window.widget.insert_action_group("sdchat", actions)
        _ACTIONS[:] = [actions]

        # D-317: «Messages | Rooms» at the top of the column, like «Downloads | Uploads»
        switcher = Gtk.Box(visible=True, halign=Gtk.Align.START)
        add_css_class(switcher, "sd-subtabs")
        add_css_class(switcher, "sd-chat-switcher")
        self.side_buttons = {}

        for page_id, label in (("private", _("Messages")), ("chatrooms", _("Rooms"))):
            content = Gtk.Box(spacing=6, visible=True)
            content.append(Gtk.Label(label=label, visible=True))

            if page_id == "private":
                marker = Gtk.Label(visible=False, valign=Gtk.Align.CENTER)
                add_css_class(marker, "sd-badge")
            else:
                marker = Gtk.Box(visible=False, valign=Gtk.Align.CENTER)
                add_css_class(marker, "sd-dot")
                add_css_class(marker, "sd-new")

            content.append(marker)
            button = Gtk.ToggleButton(child=content, visible=True)
            add_css_class(button, "sd-view-tab")
            button.connect("clicked", self.on_side_clicked, page_id)
            switcher.append(button)
            self.side_buttons[page_id] = (button, marker)

        self.widget.append(switcher)

        self.search_entry = Gtk.SearchEntry(visible=True)
        self.search_entry.add_css_class("sd-panel-search")
        add_css_class(self.search_entry, "sd-chat-search")
        self.search_entry.connect("activate", self.on_search_activate)
        self.search_entry.connect("search-changed", self.on_search_changed)
        self.widget.append(self.search_entry)

        self.side_stack = Gtk.Stack(vexpand=True, visible=True)
        self.widget.append(self.side_stack)

        # Rooms you're in (D-315)
        lists = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, visible=True)
        header = Gtk.Box(visible=True)
        add_css_class(header, "sd-chat-section")
        header.append(Gtk.Label(label=_("Rooms You're In"), xalign=0, hexpand=True, visible=True))
        all_rooms = Gtk.Button(visible=True, action_name="app.room-list", tooltip_text=_("All Rooms"))
        all_rooms_content = Gtk.Box(spacing=4, visible=True)
        all_rooms_content.append(Gtk.Image(icon_name="sd-globe-symbolic", visible=True))
        all_rooms_content.append(Gtk.Label(label=_("All Rooms"), visible=True))
        all_rooms.set_child(all_rooms_content)
        add_css_class(all_rooms, "flat")
        add_css_class(all_rooms, "sd-link-button")
        header.append(all_rooms)
        lists.append(header)

        self.rooms_list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, visible=True)
        add_css_class(self.rooms_list, "sd-chat-list")
        self.rooms_list.connect("row-activated", self.on_row_activated)
        lists.append(self.rooms_list)

        rooms_side = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, visible=True)
        rooms_side.append(Gtk.ScrolledWindow(child=lists, hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True,
                                             visible=True))

        new_room = Gtk.Button(visible=True)
        new_room_content = Gtk.Box(spacing=8, halign=Gtk.Align.CENTER, visible=True)
        new_room_content.append(Gtk.Image(icon_name="sd-add-symbolic", visible=True))
        new_room_content.append(Gtk.Label(label=_("New Private Room"), visible=True))
        new_room.set_child(new_room_content)
        add_css_class(new_room, "sd-chat-new-room")
        new_room.connect("clicked", self.on_new_private_room)
        rooms_side.append(new_room)
        self.side_stack.add_named(rooms_side, "chatrooms")

        # Private messages
        lists = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, visible=True)
        header = Gtk.Box(visible=True)
        add_css_class(header, "sd-chat-section")
        header.append(Gtk.Label(label=_("Conversations"), xalign=0, hexpand=True, visible=True))
        history = Gtk.Button(visible=True, action_name="app.chat-history", tooltip_text=_("Chat History"))
        history_content = Gtk.Box(spacing=4, visible=True)
        history_content.append(Gtk.Image(icon_name="sd-history-symbolic", visible=True))
        history_content.append(Gtk.Label(label=_("History"), visible=True))
        history.set_child(history_content)
        add_css_class(history, "flat")
        add_css_class(history, "sd-link-button")
        header.append(history)
        lists.append(header)

        self.private_list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, visible=True)
        add_css_class(self.private_list, "sd-chat-list")
        self.private_list.connect("row-activated", self.on_row_activated)
        lists.append(self.private_list)

        self.side_stack.add_named(
            Gtk.ScrolledWindow(child=lists, hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True, visible=True),
            "private")

        self.widget.set_hexpand(False)
        self._rows_boxes = {}

        for page_id in self.PAGE_IDS:
            tab = window.tabs[page_id]
            tab.sd_hide_tabs = True
            tab.widget.set_show_tabs(False)

            # The main notebook shows and hides the first child of each page, so the list goes in a
            # box that takes the place of that child
            content = next(iter(tab.page))
            row_box = Gtk.Box(visible=content.get_visible(), hexpand=True)
            tab.page.remove(content)
            row_box.append(content)
            content.set_visible(True)
            tab.page.prepend(row_box)
            row_box.connect("show", tab.on_show_parent_page)
            self._rows_boxes[page_id] = row_box

            for signal_name in ("page-added", "page-removed", "switch-page"):
                tab.widget.connect(signal_name, self.on_pages_changed)

        self.widget.connect("map", self.on_map)
        events.connect("show-room", lambda *_args: self.hide_directory() if self.directory_mode else None)
        self.widget.connect("unmap", self.on_unmap)

    # Placement #

    def set_active_page(self, page_id):
        """Moves the list into the page that is shown, and hides that page's own toolbar content."""

        if page_id not in self.PAGE_IDS:
            return

        page = self._rows_boxes[page_id]
        parent = self.widget.get_parent()

        if parent is not page:
            if parent is not None:
                parent.remove(self.widget)

            page.prepend(self.widget)

        # The whole toolbar goes: an empty one still took 12 px and pushed the right card below the
        # left one (Víctor, 12-12)
        self.window.tabs[page_id].toolbar.set_visible(False)

        if page_id == "chatrooms":
            self.update_directory()

        if self.side_stack.get_visible_child_name() != page_id:
            self.side_stack.set_visible_child_name(page_id)
            self.search_entry.set_text("")

        self.search_entry.set_placeholder_text(_("Search people") if page_id == "private" else _("Search rooms"))

        for side_page_id, (button, _marker) in self.side_buttons.items():
            button.set_active(side_page_id == page_id)

        # The Chat opens on the side you looked at last (D-317)
        config.sections["souldigger"]["chat_side"] = page_id
        self.refresh()

    def on_side_clicked(self, button, page_id):

        window = self.window
        button.set_active(window.current_page_id == page_id)

        if window.current_page_id != page_id:
            window.change_main_page(window.tabs[page_id].page)

    def on_pages_changed(self, *_args):
        GLib.idle_add(self._refresh_idle)
        GLib.idle_add(self.update_directory)

    # All Rooms, on the right (D-335) #

    def _ensure_directory(self):
        """The room list of Nicotine+'s «All Rooms» dialog moves into the Chat: big, on the right,
        where the room would be."""

        if self.directory is not None:
            return True

        room_list = getattr(self.window.application, "room_list", None)

        if room_list is None:
            return False

        container = room_list.container
        parent = container.get_parent()

        if parent is not None:
            parent.remove(container)

        container.set_vexpand(True)
        self._restyle_directory_placeholder(container)
        room_list.sd_embedded = True
        room_list.create_room_button.set_visible(False)       # «New Private Room» is on the left
        room_list.room_invitations_toggle.get_parent().set_visible(False)  # In Settings › Chat

        self.directory = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True, vexpand=True, visible=False,
                                 margin_start=12, margin_end=12, margin_bottom=12)
        add_css_class(self.directory, "sd-card")
        add_css_class(self.directory, "sd-room-directory")

        header = Gtk.Box(spacing=8, margin_start=16, margin_end=16, margin_top=12, visible=True)
        title = Gtk.Label(label=_("All Rooms"), xalign=0, visible=True)
        add_css_class(title, "sd-subtitle")
        header.append(title)
        hint = Gtk.Label(label=_("Double-click a room to enter it"), xalign=0, hexpand=True, visible=True)
        add_css_class(hint, "sd-t2")
        add_css_class(hint, "sd-small")
        header.append(hint)
        self.directory.append(header)
        self.directory.append(container)

        self._rows_boxes["chatrooms"].append(self.directory)
        return True

    @staticmethod
    def _restyle_directory_placeholder(widget):
        """The empty list had Nicotine+'s 128 px icon and big title; the same empty state as the
        other sections instead (D-299, D-332)."""

        child = widget.get_first_child()

        while child is not None:
            if isinstance(child, Gtk.Image) and child.get_pixel_size() == 128:
                child.set_from_icon_name("sd-chat-symbolic")
                child.set_pixel_size(-1)
                child.remove_css_class("dim-label")
                add_css_class(child, "sd-empty-icon")

                parent = child.get_parent()
                parent.set_spacing(8)
                labels = parent.get_last_child()
                labels.set_spacing(4)
                title = labels.get_first_child()
                title.remove_css_class("title-1")
                add_css_class(title, "sd-empty-title")
                add_css_class(labels.get_last_child(), "sd-empty-text")
                return True

            if ChatSidebar._restyle_directory_placeholder(child):
                return True

            child = child.get_next_sibling()

        return False

    def show_directory(self):

        self.directory_mode = True
        self.window.change_main_page(self.window.chatrooms_page)
        self.update_directory()

        if self.directory is not None:
            self.window.application.room_list.search_entry.grab_focus()

    def hide_directory(self):
        self.directory_mode = False
        self.update_directory()

    def update_directory(self):

        no_rooms = self.window.chatrooms.get_n_pages() <= 0
        show = self.directory_mode or no_rooms

        if not show and self.directory is None:
            return False

        if not self._ensure_directory():
            return False

        if show and not self.directory.get_visible():
            core.chatrooms.request_room_list()

        self.directory.set_visible(show)
        self.window.chatrooms_paned.set_visible(not show)

        return False

    def _refresh_idle(self):
        self.refresh()
        return False

    def on_map(self, *_args):

        if self._refresh_timer_id is None:
            # People counts and statuses change without a page change
            self._refresh_timer_id = GLib.timeout_add_seconds(2, self._refresh_timeout)

    def on_unmap(self, *_args):

        if self._refresh_timer_id is not None:
            GLib.source_remove(self._refresh_timer_id)
            self._refresh_timer_id = None

    def _refresh_timeout(self):
        self.refresh()
        return True

    def _current(self):

        window = self.window
        page_id = window.current_page_id

        if page_id not in self.PAGE_IDS:
            return None

        notebook = window.tabs[page_id]
        current_page = notebook.get_current_page()

        for name, page in notebook.pages.items():
            if page.container is current_page:
                return ("room" if page_id == "chatrooms" else "user", name)

        return None

    def refresh(self):

        window = self.window
        current = self._current()
        filter_text = self._filter_text
        muted_rooms = config.sections["souldigger"]["muted_rooms"]
        unread_rooms = window.chatrooms.unread_pages
        has_mention = False

        rooms = []
        for room_name, page in window.chatrooms.pages.items():
            # D-315: bold with new messages you haven't seen; the accent dot if someone wrote your name
            state = (room_name in muted_rooms, page.container in unread_rooms,
                     bool(unread_rooms.get(page.container)))
            has_mention = has_mention or state[2]

            if filter_text and filter_text not in room_name.lower():
                continue

            joined_room = core.chatrooms.joined_rooms.get(room_name)
            num_users = len(joined_room.users) if joined_room is not None else 0
            rooms.append(("room", room_name, (num_users, state), page))

        num_unread_users = 0
        users = []
        requests = []
        for username, page in window.privatechat.pages.items():
            if core.privatechat.is_chat_request(username):
                # D-319: in their own row, in grey, without counts
                if not filter_text or filter_text in username.lower():
                    requests.append(("user", username, False, page))
                continue

            unread = page.container in window.privatechat.unread_pages
            num_unread_users += unread

            if filter_text and filter_text not in username.lower():
                continue

            users.append(("user", username, unread, page))

        if requests:
            users.insert(0, ("requests", "", len(requests), None))

            if self._requests_expanded:
                users[1:1] = requests

        self._fill(self.rooms_list, ("room",), rooms, current)
        self._fill(self.private_list, ("user", "requests"), users, current)
        self._request_names = {name for _kind, name, _value, _page in requests}

        _button, badge = self.side_buttons["private"]
        badge.set_text(str(num_unread_users))
        badge.set_visible(bool(num_unread_users))
        self.side_buttons["chatrooms"][1].set_visible(has_mention)

    def _fill(self, list_box, list_kinds, items, current):

        wanted = [(kind, name) for kind, name, _value, _page in items]
        existing = [key for key in self._rows if key[0] in list_kinds]

        if existing != wanted:
            for key in existing:
                row, _labels = self._rows.pop(key)
                list_box.remove(row)

            for kind, name, _value, page in items:
                self._rows[(kind, name)] = self._create_row(list_box, kind, name, page)

        for kind, name, value, page in items:
            row, (count_label, dot) = self._rows[(kind, name)]

            if kind == "requests":
                count_label.set_text(humanize(value))
                count_label.sd_shown = True
                dot.set_from_icon_name("sd-chevron-down-symbolic" if self._requests_expanded
                                       else "sd-chevron-right-symbolic")

            elif kind == "room":
                num_users, (is_muted, is_unread, is_mentioned) = value
                text = humanize(num_users) if num_users else ""
                if count_label.get_text() != text:
                    count_label.set_text(text)
                count_label.sd_shown = not is_mentioned
                dot.set_visible(is_mentioned)
                row.sd_mute_icon.set_visible(is_muted)

                for css_class, enabled in (("sd-unread", is_unread and not is_muted), ("sd-muted", is_muted)):
                    if enabled:
                        add_css_class(row, css_class)
                    else:
                        remove_css_class(row, css_class)
            else:
                count_label.sd_shown = bool(value)
                self._update_preview(row, page)

                if name in self._request_names:
                    add_css_class(row, "sd-muted")
                    add_css_class(row, "sd-request")
                else:
                    remove_css_class(row, "sd-muted")
                    remove_css_class(row, "sd-request")

            count_label.set_visible(count_label.sd_shown and not count_label.sd_hovered)

            if kind == "user":
                status = core.users.statuses.get(name, UserStatus.OFFLINE)

                for css_class, css_status in (("sd-online", UserStatus.ONLINE), ("sd-absent", UserStatus.AWAY),
                                              ("sd-offline", UserStatus.OFFLINE)):
                    if status == css_status:
                        add_css_class(dot, css_class)
                    else:
                        remove_css_class(dot, css_class)

            if current == (kind, name):
                add_css_class(row, "sd-current")
            else:
                remove_css_class(row, "sd-current")

    def _create_row(self, list_box, kind, name, page):

        row = Gtk.ListBoxRow(visible=True)
        row.sd_key = (kind, name)
        box = Gtk.Box(spacing=8, visible=True)
        row.set_child(box)

        if kind == "requests":
            # «Message Requests · 3» (D-319): opens and closes the list of requests below it
            dot = Gtk.Image(icon_name="sd-chevron-right-symbolic", visible=True)
            box.append(dot)
            box.append(Gtk.Label(label=_("Message Requests"), xalign=0, hexpand=True, ellipsize=3, visible=True))
            count_label = Gtk.Label(visible=True)
            add_css_class(count_label, "sd-chat-count")
            box.append(count_label)
            add_css_class(row, "sd-muted")
            count_label.sd_shown = True
            count_label.sd_hovered = False
            list_box.append(row)
            return row, (count_label, dot)

        if kind == "room":
            is_private = getattr(page, "is_private", False)
            icon = Gtk.Image(icon_name="sd-myshares-symbolic" if is_private else "sd-chat-symbolic", visible=True)
            box.append(icon)
            if name == core.chatrooms.GLOBAL_ROOM_NAME:
                # D-315: the feed of all public rooms says what it is
                icon.set_from_icon_name("sd-globe-symbolic")
                label = _("All Public Rooms")
            else:
                label = name

            box.append(Gtk.Label(label=label, xalign=0, hexpand=True, ellipsize=3, visible=True))
            row.sd_mute_icon = Gtk.Image(icon_name="sd-alert-off-symbolic", visible=False,
                                         tooltip_text=_("Muted Room"))
            add_css_class(row.sd_mute_icon, "sd-mute-icon")
            box.append(row.sd_mute_icon)
            dot = Gtk.Box(valign=Gtk.Align.CENTER, visible=False, tooltip_text=_("Someone wrote your name"))
            add_css_class(dot, "sd-dot")
            add_css_class(dot, "sd-new")
            box.append(dot)
            count_label = Gtk.Label(visible=True)
            add_css_class(count_label, "sd-chat-count")
            box.append(count_label)
        else:
            # As the conversations of Windows 11 chats (D-354): the name and the hour of the last message,
            # and below it, the last message
            dot = Gtk.Box(valign=Gtk.Align.START, halign=Gtk.Align.CENTER, margin_top=6, visible=True)
            add_css_class(dot, "sd-dot")
            box.append(dot)
            texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True, visible=True)
            top = Gtk.Box(spacing=8, visible=True)
            top.append(Gtk.Label(label=name, xalign=0, hexpand=True, ellipsize=3, visible=True))
            row.sd_time_label = Gtk.Label(visible=True)
            add_css_class(row.sd_time_label, "sd-t2")
            add_css_class(row.sd_time_label, "sd-small")
            top.append(row.sd_time_label)
            texts.append(top)
            row.sd_preview_label = Gtk.Label(xalign=0, ellipsize=3, visible=False)
            add_css_class(row.sd_preview_label, "sd-t2")
            add_css_class(row.sd_preview_label, "sd-small")
            texts.append(row.sd_preview_label)
            box.append(texts)
            count_label = Gtk.Label(label="1", visible=False, valign=Gtk.Align.CENTER)
            add_css_class(count_label, "sd-badge")
            box.append(count_label)

        count_label.sd_shown = count_label.get_visible()
        count_label.sd_hovered = False

        close_button = Gtk.Button(icon_name="window-close-symbolic", visible=False, valign=Gtk.Align.CENTER)
        add_css_class(close_button, "flat")
        add_css_class(close_button, "sd-row-close")

        if kind == "room":
            close_button.set_tooltip_text(_("Leave Room"))
            close_button.set_action_name("sdchat.leave-room")
        else:
            close_button.set_tooltip_text(_("Close Conversation"))
            close_button.set_action_name("sdchat.close-chat")

        close_button.set_action_target_value(GLib.Variant("s", name))
        box.append(close_button)

        # The ✕ takes the place of the count while the pointer is over the row
        motion = Gtk.EventControllerMotion()
        motion.connect("enter", self.on_row_enter, count_label, close_button)
        motion.connect("leave", self.on_row_leave, count_label, close_button)
        row.add_controller(motion)

        right_click = Gtk.GestureClick(button=3)
        right_click.connect("pressed", self.on_row_right_click, row)
        row.add_controller(right_click)

        list_box.append(row)
        return row, (count_label, dot)

    @staticmethod
    def _update_preview(row, page):
        """«You: see you later» and «22:56», from the last message of the conversation."""

        chat_view = getattr(page, "chat_view", None)
        last_message = getattr(chat_view, "sd_last_message", None)

        if last_message is None or not hasattr(row, "sd_preview_label"):
            return

        moment, username, message, _message_type = last_message
        message = " ".join(message.replace(AUTOMATIC_MESSAGE_PREFIX, "").split())

        if message.startswith("> "):
            # A reply: the answer, not the quote
            message = message.partition(" ")[2] if "\n" not in message else message

        if username and username == core.users.login_username:
            message = _("You: %s") % message

        row.sd_preview_label.set_text(message)
        row.sd_preview_label.set_tooltip_text(message if len(message) > 40 else None)
        row.sd_preview_label.set_visible(bool(message))

        when = ""

        if moment is not None:
            if time.localtime(moment)[:3] == time.localtime()[:3]:
                when = time.strftime("%H:%M", time.localtime(moment))
            else:
                when = ChatView.sd_day_text(moment)

        row.sd_time_label.set_text(when)

    @staticmethod
    def on_row_enter(_controller, _x, _y, count_label, close_button):
        count_label.sd_hovered = True
        count_label.set_visible(False)
        close_button.set_visible(True)

    @staticmethod
    def on_row_leave(_controller, count_label, close_button):
        count_label.sd_hovered = False
        close_button.set_visible(False)
        count_label.set_visible(count_label.sd_shown)

    def on_row_right_click(self, gesture, _num_press, x, y, row):

        gesture.set_state(Gtk.EventSequenceState.CLAIMED)
        kind, name = row.sd_key
        if kind == "room":
            menu = create_room_menu(name)
        else:
            # The person's menu, the same everywhere (D-332), and «Close Conversation»
            if self.person_menu is None:
                from pynicotine.gtkgui.widgets.popupmenu import UserPopupMenu  # pylint: disable=import-outside-toplevel
                self.person_menu = UserPopupMenu(self.window.application, tab_name="privatechat")

            self.person_menu.update_model()
            self.person_menu.set_user(name)
            self.person_menu.toggle_user_items()

            menu = Gio.Menu()
            menu.append_section(None, self.person_menu.model)
            close_section = Gio.Menu()
            item = Gio.MenuItem.new(_("Close Conversation"), None)
            item.set_action_and_target_value("sdchat.close-chat", GLib.Variant("s", name))
            close_section.append_item(item)
            menu.append_section(None, close_section)

        popover = Gtk.PopoverMenu(menu_model=menu, has_arrow=False, halign=Gtk.Align.START)
        popover.set_parent(row)
        rectangle = Gdk.Rectangle()
        rectangle.x, rectangle.y, rectangle.width, rectangle.height = int(x), int(y), 1, 1
        popover.set_pointing_to(rectangle)
        popover.connect("closed", self.on_row_menu_closed)
        popover.popup()

    @staticmethod
    def on_row_menu_closed(popover):
        GLib.idle_add(popover.unparent)

    @staticmethod
    def on_leave_room_action(_action, parameter):
        core.chatrooms.remove_room(parameter.get_string())

    @staticmethod
    def on_close_chat_action(_action, parameter):
        core.privatechat.remove_user(parameter.get_string())

    def on_toggle_mute_action(self, _action, parameter):
        """D-316: you stay in a muted room, but it only tells you when someone writes your name."""

        room_name = parameter.get_string()
        muted_rooms = config.sections["souldigger"]["muted_rooms"]

        if room_name in muted_rooms:
            muted_rooms.remove(room_name)
        else:
            muted_rooms.append(room_name)
            page = self.window.chatrooms.pages.get(room_name)

            if page is not None and not self.window.chatrooms.unread_pages.get(page.container):
                self.window.chatrooms.remove_tab_changed(page.container)

        config.write_configuration()
        self.refresh()

    def on_row_activated(self, _list_box, row):

        kind, name = row.sd_key

        if kind == "requests":
            self._requests_expanded = not self._requests_expanded
            self.refresh()

        elif kind == "room":
            self.hide_directory()
            core.chatrooms.show_room(name)
        else:
            core.privatechat.show_user(name)

    # Search and new room #

    def on_search_changed(self, entry):
        self._filter_text = entry.get_text().strip().lower()
        self.refresh()

    def on_search_activate(self, entry):
        """Opens a conversation, or enters a room, with the name in the field."""

        text = entry.get_text().strip()

        if not text:
            return

        # D-317: Return opens a conversation on the Messages side, and enters the room on the Rooms side
        if self.side_stack.get_visible_child_name() == "chatrooms":
            core.chatrooms.show_room(text)
        else:
            core.privatechat.show_user(text)

        entry.set_text("")

    def on_new_private_room(self, *_args):

        from pynicotine.gtkgui.widgets.dialogs import EntryDialog

        EntryDialog(
            application=self.window.application,
            title=_("New Private Room"),
            message=_("Only the people you add can enter a private room. Give it a name:"),
            action_button_label=_("_Create"),
            callback=self.on_new_private_room_response
        ).present()

    def on_new_private_room_response(self, dialog, *_args):

        room_name = dialog.get_entry_value().strip()

        if room_name:
            core.chatrooms.show_room(room_name, is_private=True)


def create_chat_header(name, username=None):
    """«indie  7 people» at the top of a room or a conversation. In a conversation, the
    name is a link to the person's profile."""

    header = Gtk.Box(spacing=8, visible=True)
    add_css_class(header, "sd-chat-header")

    name_label = Gtk.Label(label=name, xalign=0, ellipsize=3, visible=True)
    add_css_class(name_label, "sd-chat-header-name")

    if username is None:
        header.append(name_label)
    else:
        name_button = Gtk.Button(child=name_label, has_frame=False, visible=True, tooltip_text=_("View Profile"))
        add_css_class(name_button, "sd-chat-header-link")
        name_button.connect("clicked", lambda *_args: core.userinfo.show_user(username))
        header.append(name_button)

    count_label = Gtk.Label(xalign=0, hexpand=True, visible=True)
    add_css_class(count_label, "sd-chat-header-info")
    header.append(count_label)

    return header, count_label


_ACTIONS = []


def _on_rejoin_changed(action, value, room_name):

    action.set_state(value)
    autojoin = config.sections["server"]["autojoin"]

    if value.get_boolean():
        if room_name not in autojoin:
            autojoin.append(room_name)

    elif room_name in autojoin:
        autojoin.remove(room_name)

    config.write_configuration()


def create_room_menu(room_name):
    """«Mute Room» and «Leave Room», for the right click on a room and the ··· of its header."""

    menu = Gio.Menu()
    target = GLib.Variant("s", room_name)

    if room_name != core.chatrooms.GLOBAL_ROOM_NAME:
        is_muted = room_name in config.sections["souldigger"]["muted_rooms"]
        item = Gio.MenuItem.new(_("Unmute Room") if is_muted else _("Mute Room"), None)
        item.set_action_and_target_value("sdchat.toggle-mute", target)
        menu.append_item(item)

        # D-321: a check box. The action is made again for the room of each menu
        if _ACTIONS:
            action = Gio.SimpleAction.new_stateful(
                "rejoin", None, GLib.Variant("b", room_name in config.sections["server"]["autojoin"]))
            action.connect("change-state", _on_rejoin_changed, room_name)
            _ACTIONS[0].add_action(action)
            menu.append(_("Join Again When Opening"), "sdchat.rejoin")

    item = Gio.MenuItem.new(_("Leave Room"), None)
    item.set_action_and_target_value("sdchat.leave-room", target)
    menu.append_item(item)
    return menu
