# SPDX-FileCopyrightText: 2026 Souldigger Contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Souldigger: Chat in three columns, as in the mockup W-Xat (D-295).

Left: one list with the rooms and the private conversations, a field to find or open
either, «All Rooms» and «New Private Room». Middle and right: the room or conversation
itself (the room's people on the right), from Nicotine+'s own pages with their tabs hidden.
The same list is moved between the «Private Messages» and «Rooms» pages, so both look like
one screen."""

from gi.repository import Gdk
from gi.repository import Gio
from gi.repository import GLib
from gi.repository import Gtk

from pynicotine.core import core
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
        self._filter_text = ""

        self.widget = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, visible=True)
        add_css_class(self.widget, "sd-chat-sidebar")

        # Leave a room or close a conversation from its row (right click or ✕), like Windows 11 tabs
        actions = Gio.SimpleActionGroup()
        for action_name, callback in (("leave-room", self.on_leave_room_action),
                                      ("close-chat", self.on_close_chat_action)):
            action = Gio.SimpleAction(name=action_name, parameter_type=GLib.VariantType("s"))
            action.connect("activate", callback)
            actions.add_action(action)
        self.widget.insert_action_group("sdchat", actions)

        self.search_entry = Gtk.SearchEntry(placeholder_text=_("Search rooms and people"), visible=True)
        self.search_entry.add_css_class("sd-panel-search")
        add_css_class(self.search_entry, "sd-chat-search")
        self.search_entry.connect("activate", self.on_search_activate)
        self.search_entry.connect("search-changed", self.on_search_changed)
        self.widget.append(self.search_entry)

        scrolled = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True, visible=True)
        lists = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, visible=True)
        scrolled.set_child(lists)
        self.widget.append(scrolled)

        # Rooms
        header = Gtk.Box(visible=True)
        add_css_class(header, "sd-chat-section")
        header.append(Gtk.Label(label=_("Rooms"), xalign=0, hexpand=True, visible=True))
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

        # Private messages
        header = Gtk.Box(visible=True)
        add_css_class(header, "sd-chat-section")
        header.append(Gtk.Label(label=_("Private Messages"), xalign=0, hexpand=True, visible=True))
        history = Gtk.Button(icon_name="sd-history-symbolic", visible=True,
                             action_name="app.chat-history", tooltip_text=_("Chat History"))
        add_css_class(history, "flat")
        add_css_class(history, "sd-icon-button")
        header.append(history)
        lists.append(header)

        self.private_list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, visible=True)
        add_css_class(self.private_list, "sd-chat-list")
        self.private_list.connect("row-activated", self.on_row_activated)
        lists.append(self.private_list)

        # New private room
        new_room = Gtk.Button(visible=True)
        new_room_content = Gtk.Box(spacing=8, halign=Gtk.Align.CENTER, visible=True)
        new_room_content.append(Gtk.Image(icon_name="sd-add-symbolic", visible=True))
        new_room_content.append(Gtk.Label(label=_("New Private Room"), visible=True))
        new_room.set_child(new_room_content)
        add_css_class(new_room, "sd-chat-new-room")
        new_room.connect("clicked", self.on_new_private_room)
        self.widget.append(new_room)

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

        toolbar_content = next(iter(self.window.tabs[page_id].toolbar))
        toolbar_content.set_visible(False)
        self.refresh()

    # Lists #

    def on_pages_changed(self, *_args):
        GLib.idle_add(self._refresh_idle)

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

        rooms = []
        for room_name, page in window.chatrooms.pages.items():
            if filter_text and filter_text not in room_name.lower():
                continue

            joined_room = core.chatrooms.joined_rooms.get(room_name)
            num_users = len(joined_room.users) if joined_room is not None else 0
            rooms.append(("room", room_name, num_users, page))

        users = []
        for username, page in window.privatechat.pages.items():
            if filter_text and filter_text not in username.lower():
                continue

            unread = page.container in window.privatechat.unread_pages
            users.append(("user", username, unread, page))

        self._fill(self.rooms_list, "room", rooms, current)
        self._fill(self.private_list, "user", users, current)

    def _fill(self, list_box, list_kind, items, current):

        wanted = [(kind, name) for kind, name, _value, _page in items]
        existing = [key for key in self._rows if key[0] == list_kind]

        if existing != wanted:
            for key in existing:
                row, _labels = self._rows.pop(key)
                list_box.remove(row)

            for kind, name, _value, page in items:
                self._rows[(kind, name)] = self._create_row(list_box, kind, name, page)

        for kind, name, value, page in items:
            row, (count_label, dot) = self._rows[(kind, name)]

            if kind == "room":
                text = humanize(value) if value else ""
                if count_label.get_text() != text:
                    count_label.set_text(text)
                count_label.sd_shown = True
            else:
                count_label.sd_shown = bool(value)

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

        if kind == "room":
            is_private = getattr(page, "is_private", False)
            icon = Gtk.Image(icon_name="sd-myshares-symbolic" if is_private else "sd-chat-symbolic", visible=True)
            box.append(icon)
            box.append(Gtk.Label(label=name, xalign=0, hexpand=True, ellipsize=3, visible=True))
            count_label = Gtk.Label(visible=True)
            add_css_class(count_label, "sd-chat-count")
            box.append(count_label)
            dot = None
        else:
            dot = Gtk.Box(valign=Gtk.Align.CENTER, halign=Gtk.Align.CENTER, visible=True)
            add_css_class(dot, "sd-dot")
            box.append(dot)
            box.append(Gtk.Label(label=name, xalign=0, hexpand=True, ellipsize=3, visible=True))
            count_label = Gtk.Label(label="1", visible=False)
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
        menu = Gio.Menu()
        target = GLib.Variant("s", name)

        if kind == "room":
            item = Gio.MenuItem.new(_("Leave Room"), None)
            item.set_action_and_target_value("sdchat.leave-room", target)
        else:
            item = Gio.MenuItem.new(_("Close Conversation"), None)
            item.set_action_and_target_value("sdchat.close-chat", target)

        menu.append_item(item)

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

    def on_row_activated(self, _list_box, row):

        kind, name = row.sd_key

        if kind == "room":
            core.chatrooms.show_room(name)
        else:
            core.privatechat.show_user(name)

    # Search and new room #

    def on_search_changed(self, entry):
        self._filter_text = entry.get_text().strip().lower()
        self.refresh()

    def on_search_activate(self, entry):
        """A room you're in or one of the server's rooms opens it; anything else opens a conversation."""

        text = entry.get_text().strip()

        if not text:
            return

        known_rooms = set(core.chatrooms.joined_rooms) | set(getattr(core.chatrooms, "server_rooms", ()))

        if text in known_rooms:
            core.chatrooms.show_room(text)
        else:
            core.privatechat.show_user(text)

        entry.set_text("")

    def on_new_private_room(self, *_args):

        from pynicotine.gtkgui.widgets.dialogs import EntryDialog

        EntryDialog(
            parent=self.window,
            title=_("New Private Room"),
            message=_("Only the people you add can enter a private room. Give it a name:"),
            action_button_label=_("_Create"),
            callback=self.on_new_private_room_response
        ).present()

    def on_new_private_room_response(self, dialog, *_args):

        room_name = dialog.get_entry_value().strip()

        if room_name:
            core.chatrooms.show_room(room_name, is_private=True)


def create_chat_header(name):
    """«indie  7 people» at the top of a room or a conversation."""

    header = Gtk.Box(spacing=8, visible=True)
    add_css_class(header, "sd-chat-header")

    name_label = Gtk.Label(label=name, xalign=0, ellipsize=3, visible=True)
    add_css_class(name_label, "sd-chat-header-name")
    header.append(name_label)

    count_label = Gtk.Label(xalign=0, hexpand=True, visible=True)
    add_css_class(count_label, "sd-chat-header-info")
    header.append(count_label)

    return header, count_label
