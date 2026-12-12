# SPDX-FileCopyrightText: 2026 Souldigger Contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Souldigger: the bell, the activity center (D-150, mockup B-Win11)."""

import time

from html import escape

from gi.repository import GLib
from gi.repository import Gtk

from pynicotine.core import core
from pynicotine.events import events
from pynicotine.gtkgui.widgets.theme import add_css_class
from pynicotine.utils import human_duration_approx
from pynicotine.utils import humanize


def time_ago(timestamp):

    seconds = max(time.time() - timestamp, 0)

    if seconds < 60:
        return _("now")

    return _("%s ago") % human_duration_approx(seconds)


def get_day_label(timestamp):

    day = time.localtime(timestamp)
    today = time.localtime()

    if day[:3] == today[:3]:
        return _("Today")

    if day[:3] == time.localtime(time.time() - 86400)[:3]:
        return _("Yesterday")

    return time.strftime("%x", day)


class ActivityBell:
    """A bell with a dot when there's something new, and the list of the last 30 days."""

    ICONS = {
        "request": "changes-prevent-symbolic",
        "locked_download": "changes-prevent-symbolic",
        "wish": "starred-symbolic",
        "wish_done": "starred-symbolic",
        "done": "folder-download-symbolic",
        "check": "dialog-warning-symbolic",
        "pm": "mail-unread-symbolic",
        "leech": "action-unavailable-symbolic"
    }

    def __init__(self, window):

        self.window = window
        self.update_timer_id = None

        self.dot = Gtk.Box(halign=Gtk.Align.END, valign=Gtk.Align.START, visible=False)
        add_css_class(self.dot, "sd-bell-dot")

        overlay = Gtk.Overlay(child=Gtk.Image(icon_name="sd-activity-symbolic"))
        overlay.add_overlay(self.dot)

        # Its right edge lines up with the bell, so it doesn't touch the edge of the window (Víctor, 12-12)
        self.popover = Gtk.Popover(has_arrow=False, halign=Gtk.Align.END)
        self.popover.set_offset(0, 4)
        add_css_class(self.popover, "sd-activity-popover")
        self.popover.connect("notify::visible", self.on_popover_visible)

        self.button = Gtk.MenuButton(child=overlay, tooltip_text=_("Activity"), popover=self.popover)
        add_css_class(self.button, "sd-icon-button")

        # Narrower and taller, like the Windows 11 notification panel; 16 px inside on every side
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, width_request=340)
        header = Gtk.Box(spacing=8, margin_start=16, margin_end=12, margin_top=12, margin_bottom=8)
        title = Gtk.Label(label=_("Activity"), xalign=0, hexpand=True)
        add_css_class(title, "sd-subtitle")
        self.read_button = Gtk.Button(label=_("Mark All as Read"), valign=Gtk.Align.CENTER)
        add_css_class(self.read_button, "flat")
        add_css_class(self.read_button, "sd-link")
        self.read_button.connect("clicked", self.on_mark_all_read)
        header.append(title)
        header.append(self.read_button)
        box.append(header)

        self.list_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, margin_start=4, margin_end=4)
        scrolled = Gtk.ScrolledWindow(child=self.list_box, hscrollbar_policy=Gtk.PolicyType.NEVER,
                                      propagate_natural_height=True, min_content_height=280,
                                      max_content_height=520)
        box.append(scrolled)
        self.popover.set_child(box)

        for event_name, callback in (
            ("access-request-added", self.on_activity_changed),
            ("souldigger-activity-added", self.on_activity_changed),
            ("souldigger-activity-seen", self.on_activity_changed),
            ("start", self.on_activity_changed)
        ):
            events.connect(event_name, callback)

    def on_activity_changed(self, *_args):

        if self.update_timer_id is None:
            self.update_timer_id = GLib.timeout_add(200, self.update)

    def update(self):

        self.update_timer_id = None
        num_unseen = core.activity.count_unseen() if core.activity is not None else 0

        self.dot.set_visible(num_unseen > 0)
        self.button.set_tooltip_text(
            ngettext("Activity: %s new", "Activity: %s new", num_unseen) % humanize(num_unseen)
            if num_unseen else _("Activity"))

        if self.popover.get_visible():
            self.populate()

        return False

    def on_popover_visible(self, *_args):

        if self.popover.get_visible():
            self.populate()

    def on_mark_all_read(self, *_args):
        core.activity.mark_all_seen()

    def populate(self):

        while (child := self.list_box.get_first_child()) is not None:
            self.list_box.remove(child)

        items = core.activity.get_items() if core.activity is not None else []
        self.read_button.set_sensitive(any(not item["seen"] for item in items))

        if not items:
            empty = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, vexpand=True, valign=Gtk.Align.CENTER,
                            margin_start=24, margin_end=24, margin_top=24, margin_bottom=24)
            icon = Gtk.Image(icon_name="sd-activity-symbolic", pixel_size=32)
            add_css_class(icon, "sd-t3")
            empty.append(icon)
            empty_title = Gtk.Label(label=_("Nothing New"), justify=Gtk.Justification.CENTER)
            add_css_class(empty_title, "sd-strong")
            empty.append(empty_title)
            empty_text = Gtk.Label(label=_("Here you'll see requests, wishes found, finished albums and "
                                           "messages from while you were away, for 30 days."),
                                   wrap=True, max_width_chars=34, justify=Gtk.Justification.CENTER)
            add_css_class(empty_text, "sd-t2")
            empty.append(empty_text)
            self.list_box.append(empty)
            return

        current_day = None

        for item in items:
            text = self.get_item_text(item)

            if text is None:
                continue

            day = get_day_label(item["time"])

            if day != current_day:
                current_day = day
                day_label = Gtk.Label(label=day, xalign=0, margin_start=12, margin_top=8, margin_bottom=2)
                add_css_class(day_label, "sd-t3")
                add_css_class(day_label, "sd-small")
                self.list_box.append(day_label)

            self.list_box.append(self._create_item(item, *text))

    def _create_item(self, item, markup, detail, action):

        row = Gtk.Box(spacing=12, margin_start=4, margin_end=4)

        unseen = Gtk.Box(valign=Gtk.Align.CENTER)
        add_css_class(unseen, "sd-unseen-dot" if not item["seen"] else "sd-seen-dot")
        row.append(unseen)

        icon = Gtk.Image(icon_name=self.ICONS.get(item["kind"], "dialog-information-symbolic"), valign=Gtk.Align.START,
                         margin_top=4)
        add_css_class(icon, "sd-t2")
        row.append(icon)

        texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True)
        label = Gtk.Label(xalign=0, wrap=True, max_width_chars=40, use_markup=True)
        label.set_markup(markup)
        texts.append(label)

        detail_label = Gtk.Label(label=detail, xalign=0, wrap=True, max_width_chars=40)
        add_css_class(detail_label, "sd-t3")
        add_css_class(detail_label, "sd-small")
        texts.append(detail_label)
        row.append(texts)

        button = Gtk.Button(child=row)
        add_css_class(button, "flat")
        add_css_class(button, "sd-activity-item")
        button.connect("clicked", self.on_item_clicked, action)
        return button

    def on_item_clicked(self, _button, action):

        self.popover.popdown()

        if action is not None:
            action()

    # What each thing says, and where it takes you #

    def get_item_text(self, item):  # pylint: disable=too-many-return-statements
        """(markup, detail, action), or None for things we don't show."""

        kind = item["kind"]
        data = item["data"]
        when = time_ago(item["time"])
        window = self.window

        def bold(text):
            return f"<b>{escape(str(text))}</b>"

        def quoted(text):
            return f"«{escape(str(text))}»"

        if kind == "request":
            database = core.souldigger.db if core.souldigger is not None else None
            request = database.get_access_request(data.get("request_id", -1)) if database is not None else None

            if request is None:
                return None

            names = [row["name"] or row["path"] for row in database.get_access_request_items(request["id"])]
            return (
                _("%(user)s asks you for access to %(item)s") % {
                    "user": bold(request["username"]), "item": quoted(", ".join(names))},
                _("%s · open Access Requests") % when,
                self.show_access_requests
            )

        if kind == "locked_download":
            return (
                _("%(user)s took %(folder)s · with a lock") % {
                    "user": bold(data.get("user", "")), "folder": quoted(data.get("folder", ""))},
                _("%s · open Uploads") % when,
                lambda: window.change_main_page(window.uploads_page)
            )

        if kind == "wish":
            num_users = data.get("users", 0)
            text = _("Wish found: %s") % bold(data.get("query", ""))

            if num_users:
                text += ", " + escape(ngettext("%s user has it", "%s users have it", num_users) % humanize(num_users))

            return (text, _("%s · open Wishes") % when, window.search.show_wishes)

        if kind == "wish_done":
            return (
                _("Wish downloaded: %s") % bold(data.get("query", "")),
                _("%s · open Downloads") % when,
                lambda: window.change_main_page(window.downloads_page)
            )

        if kind == "done":
            return (
                _("Album finished: %s") % bold(data.get("folder", "")),
                _("%s · open Downloads") % when,
                lambda: window.change_main_page(window.downloads_page)
            )

        if kind == "check":
            text = _("Suspect FLAC: %(file)s in %(folder)s") if data.get("result") == "suspect" \
                else _("Broken file: %(file)s in %(folder)s")
            return (
                text % {"file": escape(data.get("file", "")), "folder": bold(data.get("folder", ""))},
                _("%s · open Downloads") % when,
                lambda: window.change_main_page(window.downloads_page)
            )

        if kind == "pm":
            count = data.get("count", 1)
            username = data.get("user", "")
            return (
                ngettext("%(user)s · %(num)s private message while you were away",
                         "%(user)s · %(num)s private messages while you were away", count) % {
                    "user": bold(username), "num": humanize(count)},
                _("%s · open the conversation") % when,
                lambda: core.privatechat.show_user(username)
            )

        if kind == "version":
            from pynicotine.utils import open_uri
            url = data.get("url", "")
            return (
                _("New version: %s") % bold("Souldigger " + data.get("version", "")),
                _("%s · open the download page") % when,
                lambda: open_uri(url) if url.startswith("https://github.com/") else None
            )

        if kind == "leech":
            return (
                _("%(user)s shares %(num)s files: uploads denied") % {
                    "user": bold(data.get("user", "")), "num": humanize(data.get("files", 0))},
                # A denied upload isn't in Uploads: their card, where you can let them through or ban them
                _("%s · open their card") % when,
                lambda: self.show_person(data.get("user", ""))
            )

        return None

    def show_person(self, username):

        if username and self.window.sd_users is not None:
            self.window.sd_users.show_user(username)

    def show_access_requests(self):
        self.window.change_main_page(self.window.myshares.page)
        self.window.myshares.show_requests()
