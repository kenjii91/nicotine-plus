# SPDX-FileCopyrightText: 2026 Souldigger Contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Souldigger: «Wishes», a fixed tab inside Search (D-068, mockup W-Desitjos)."""

import os
import time

from gi.repository import GLib
from gi.repository import Gtk

from pynicotine.core import core
from pynicotine.events import events
from pynicotine.gtkgui.widgets.accelerator import Accelerator
from pynicotine.gtkgui.widgets.dialogs import OptionDialog
from pynicotine.gtkgui.widgets.filechooser import FileChooser
from pynicotine.gtkgui.widgets.filechooser import FileChooserSave
from pynicotine.gtkgui.widgets.popupmenu import PopupMenu
from pynicotine.gtkgui.widgets.theme import add_css_class
from pynicotine.gtkgui.widgets.theme import remove_css_class
from pynicotine.logfacility import log
from pynicotine.sdwishes import ACTIVE_STATES
from pynicotine.sdwishes import DISCARDED
from pynicotine.sdwishes import DOWNLOADED
from pynicotine.sdwishes import FOUND
from pynicotine.sdwishes import PENDING
from pynicotine.sdwishes import QUALITIES
from pynicotine.sdwishes import QUALITY_ANY
from pynicotine.sdwishes import parse_wishes_text
from pynicotine.utils import human_duration_approx
from pynicotine.utils import humanize


def get_quality_labels():
    return {
        "any": _("Any"),
        "mp3_320": _("320 or More"),
        "flac": _("FLAC")
    }


def get_state_labels():
    return {
        PENDING: _("Pending"),
        FOUND: _("Found"),
        DOWNLOADED: _("Downloaded"),
        DISCARDED: _("Discarded")
    }


def time_ago(timestamp):

    if not timestamp:
        return ""

    seconds = max(time.time() - timestamp, 0)

    if seconds < 60:
        return _("just now")

    return _("%s ago") % human_duration_approx(seconds)


class WishesPage:
    """The list of wishes on the left, the chosen wish on the right."""

    FILTERS = ("active", PENDING, FOUND, DOWNLOADED, DISCARDED)

    def __init__(self, searches):

        self.searches = searches
        self.window = searches.window
        self.application = self.window.application
        self.rows = []
        self.selected_query = None
        self.show_filter = "active"
        self.update_timer_id = None
        self.filter_chips = {}
        self.empty_title = self.empty_text = self.empty_button = None

        # IconNotebook shows and hides the first child of a page
        self.container = Gtk.Box()
        self.content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True, vexpand=True)
        self.container.append(self.content)
        add_css_class(self.content, "sd-wishes")

        self._create_toolbar()
        self._create_body()

        Accelerator("<Primary>f", self.container, self.on_search_accelerator)

        events.connect("souldigger-wishes-changed", self.on_wishes_changed)

        # Downloading: the percentage moves
        GLib.timeout_add_seconds(2, self.on_progress_timer)

    # Building #

    def _create_toolbar(self):

        # As in the mockup: the new wish on its own row, and the chips and search field below it
        # (in one row, they made the window 1182 px wide)
        rows = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin_start=12, margin_end=12,
                       margin_top=8, margin_bottom=8)
        add_row = self.add_row = Gtk.Box(spacing=8)
        toolbar = Gtk.Box(spacing=8)
        add_css_class(toolbar, "sd-show-bar")
        rows.append(add_row)
        rows.append(toolbar)

        # The star says it's not the search field (D-322)
        self.add_entry = Gtk.Entry(
            placeholder_text=_("New wish: artist, album or song"), hexpand=True, valign=Gtk.Align.CENTER,
            primary_icon_name="sd-star-symbolic")
        self.add_entry.connect("activate", self.on_add)
        add_row.append(self.add_entry)

        add_content = Gtk.Box(spacing=8)
        add_content.append(Gtk.Image(icon_name="sd-add-symbolic"))
        add_content.append(Gtk.Label(label=_("Add")))
        add_button = Gtk.Button(child=add_content, valign=Gtk.Align.CENTER)
        add_css_class(add_button, "suggested-action")
        add_button.connect("clicked", self.on_add)
        add_row.append(add_button)

        # «···» with Import and Export
        menu_button = Gtk.MenuButton(icon_name="sd-more-symbolic", valign=Gtk.Align.CENTER,
                                     tooltip_text=_("More"))
        menu = PopupMenu(self.application)
        menu.add_items(
            ("#" + _("Import Wishes…"), self.on_import),
            ("#" + _("Export Wishes…"), self.on_export)
        )
        menu.update_model()
        menu.set_menu_button(menu_button)
        add_row.append(menu_button)

        group = None

        for filter_id in self.FILTERS:
            chip = Gtk.ToggleButton(valign=Gtk.Align.CENTER, active=(filter_id == self.show_filter))
            add_css_class(chip, "sd-chip")

            if group is None:
                group = chip
            else:
                chip.set_group(group)

            chip.connect("toggled", self.on_filter_toggled, filter_id)
            toolbar.append(chip)
            self.filter_chips[filter_id] = chip

        self.search_entry = Gtk.SearchEntry(
            placeholder_text=_("Search your wishes"), hexpand=True, halign=Gtk.Align.END, width_chars=22,
            valign=Gtk.Align.CENTER)
        self.search_entry.connect("search-changed", lambda *_args: self.update_list())
        toolbar.append(self.search_entry)

        self.content.append(rows)

    def _create_body(self):

        paned = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL, vexpand=True, shrink_end_child=False,
                          resize_end_child=False)
        self.content.append(paned)

        # The list
        list_side = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True, margin_start=12, margin_end=6,
                            margin_bottom=12)
        add_css_class(list_side, "sd-wish-card")

        header = self._create_row_box()
        for index, text in enumerate((_("Wish"), _("Minimum Quality"), _("Download Automatically"), _("Status"))):
            label = Gtk.Label(label=text, xalign=0)
            add_css_class(label, "sd-t2")
            self._put(header, index, label)

        add_css_class(header, "sd-wishes-header")
        list_side.append(header)

        self.list_box = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE, vexpand=True)
        add_css_class(self.list_box, "sd-wishes-list")
        self.list_box.connect("row-selected", self.on_row_selected)

        self.empty_box = self._create_empty_state()
        self.list_box.set_placeholder(self.empty_box)

        scrolled = Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
        scrolled.set_child(self.list_box)
        list_side.append(scrolled)

        # The note at the bottom of the card, in two columns as in the mockup
        note_box = Gtk.Box(spacing=24, margin_start=12, margin_end=12, margin_top=8, margin_bottom=8)
        add_css_class(note_box, "sd-wish-note")

        for text in (_("We search your wishes again every few minutes, even when you're away from the "
                       "computer. The ones we haven't found in 3 months, once a day."),
                     _("If the switch is off, we ask you before downloading.")):
            note = Gtk.Label(label=text, wrap=True, xalign=0, hexpand=True, valign=Gtk.Align.START,
                             max_width_chars=30)
            add_css_class(note, "sd-t2")
            note_box.append(note)

        list_side.append(note_box)

        paned.set_start_child(list_side)

        # The chosen wish
        self.detail = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, width_request=300,
                              margin_start=12, margin_end=12, margin_top=12, margin_bottom=12)

        self.detail_title = Gtk.Label(xalign=0, wrap=True, selectable=True, max_width_chars=28)
        add_css_class(self.detail_title, "sd-wish-detail-title")
        self.detail_quality = Gtk.Label(xalign=0)
        add_css_class(self.detail_quality, "sd-t2")
        self.detail_info = Gtk.Label(xalign=0, wrap=True, max_width_chars=40, margin_top=4, margin_bottom=8)

        for widget in (self.detail_title, self.detail_quality, self.detail_info):
            self.detail.append(widget)

        # «User  Format  Queue» above the people who have it
        self.sources_header = Gtk.Box(spacing=12, margin_top=4, margin_bottom=4)
        add_css_class(self.sources_header, "sd-wish-sources-header")

        for text, width in ((_("User"), 10), (_("Format"), 5), (_("Queue"), 9)):
            label = Gtk.Label(label=text, xalign=0, width_chars=width, hexpand=(width == 10))
            add_css_class(label, "sd-t2")
            self.sources_header.append(label)

        self.sources_header.append(Gtk.Box(width_request=112))
        self.detail.append(self.sources_header)

        self.sources_box = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        add_css_class(self.sources_box, "sd-wish-sources")
        self.sources_scrolled = Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
        self.sources_scrolled.set_child(self.sources_box)
        self.detail.append(self.sources_scrolled)

        # The buttons stay at the bottom
        self.detail.append(Gtk.Box(vexpand=True))

        # As in the mockup: «Search Now» on the left, «Remove Wish» on the right
        buttons = Gtk.Box(spacing=8)
        self.search_now_button = self._create_icon_button("sd-search-symbolic", _("Search Now"))
        self.search_now_button.connect("clicked", self.on_search_now)
        self.discard_button = Gtk.Button(label=_("Discard"))
        self.discard_button.connect("clicked", self.on_discard)
        self.remove_button = self._create_icon_button("sd-remove-symbolic", _("Remove Wish"))
        self.remove_button.connect("clicked", self.on_remove)

        buttons.append(self.search_now_button)
        buttons.append(Gtk.Box(hexpand=True))
        buttons.append(self.discard_button)
        buttons.append(self.remove_button)

        self.detail.append(buttons)

        detail_scrolled = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, margin_start=6,
                                             margin_end=12, margin_bottom=12)
        add_css_class(detail_scrolled, "sd-wish-card")
        detail_scrolled.set_child(self.detail)
        paned.set_end_child(detail_scrolled)
        self.detail_scrolled = detail_scrolled

    def _create_empty_state(self):

        # As the other empty pages (W-Buides, maqueta 13): thin 36 px icon, 16 px title, text and button
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, valign=Gtk.Align.CENTER,
                      halign=Gtk.Align.CENTER, margin_top=48, margin_bottom=48, margin_start=24, margin_end=24)

        icon = Gtk.Image(icon_name="sd-star-symbolic")
        add_css_class(icon, "sd-empty-icon")
        self.empty_title = Gtk.Label(wrap=True, justify=Gtk.Justification.CENTER)
        add_css_class(self.empty_title, "sd-empty-title")
        self.empty_text = Gtk.Label(wrap=True, justify=Gtk.Justification.CENTER, max_width_chars=60)
        add_css_class(self.empty_text, "sd-empty-text")
        self.empty_button = Gtk.Button(label=_("Add Your First Wish"), halign=Gtk.Align.CENTER, margin_top=4)
        add_css_class(self.empty_button, "suggested-action")
        add_css_class(self.empty_button, "sd-empty-button")
        self.empty_button.connect("clicked", lambda *_args: self.add_entry.grab_focus())

        for widget in (icon, self.empty_title, self.empty_text, self.empty_button):
            box.append(widget)

        return box

    @staticmethod
    def _create_icon_button(icon_name, text):

        content = Gtk.Box(spacing=8)
        content.append(Gtk.Image(icon_name=icon_name))
        content.append(Gtk.Label(label=text))
        button = Gtk.Button(child=content)
        button.label = content.get_last_child()
        return button

    @staticmethod
    def _create_row_box():
        return Gtk.Box(spacing=12, margin_start=12, margin_end=12, margin_top=4, margin_bottom=4)

    @staticmethod
    def _put(row_box, index, widget):

        if index == 0:
            widget.set_hexpand(True)
            row_box.append(widget)
            return

        # Every column the same width in all rows
        sizes = (-1, 104, 160, 224)
        column = Gtk.Box(width_request=sizes[index], hexpand=False)
        widget.set_hexpand(True)
        column.append(widget)
        row_box.append(column)

    # Data #

    @staticmethod
    def get_database():

        souldigger = core.souldigger

        if souldigger is not None and souldigger.db is not None and souldigger.db.is_open:
            return souldigger.db

        return None

    def get_wishes(self):

        database = self.get_database()
        return database.get_wishes() if database is not None else []

    def get_status_text(self, row):

        state = row["state"]

        if state == PENDING:
            if core.wishes.is_slow(row):
                return _("Slow · once a day")

            if row["last_search_at"]:
                return _("Searching · %s") % time_ago(row["last_search_at"])

            return _("Waiting to search")

        if state == FOUND:
            if row["source_user"]:
                progress = core.wishes.get_progress(row)

                if progress is not None and progress < 1:
                    return _("Downloading · %s %%") % int(progress * 100)

                return _("Downloading")

            sources = core.wishes.get_sources(row["query"])

            if not sources:
                # Not «Found» again next to the «Found» pill (D-322)
                return _("Search again to see who has it")

            if all(source.locked for source in sources):
                return _("Has a lock")

            num_users = len({source.username for source in sources})
            return ngettext("%s user has it", "%s users have it", num_users) % humanize(num_users)

        if state == DOWNLOADED:
            return _("Downloaded %s") % time_ago(row["done_at"])

        return _("Discarded by you %s") % time_ago(row["done_at"])

    def get_info_text(self, row):

        state = row["state"]
        sources = core.wishes.get_sources(row["query"])

        if state == PENDING:
            if core.wishes.is_slow(row):
                return _("We haven't found it in 3 months, and now we search for it once a day. If you want "
                         "to search for it right now, press «Search Now».")

            if row["auto_download"]:
                return _("Nobody who is connected has it now. We'll keep trying and, when it shows up, "
                         "we'll download it automatically.")

            return _("Nobody who is connected has it now. We'll keep trying and let you know when it shows up.")

        if state == FOUND:
            if row["source_user"]:
                return _("%s has it. It's downloading, and you'll find it in Transfers.") % row["source_user"]

            if not sources:
                return _("We found it earlier. Press «Search Now» to see who has it now.")

            if all(source.locked for source in sources):
                return _("Only people with a lock have it. You can ask them for access with a message.")

            num_users = len({source.username for source in sources})
            text = ngettext("%s user has it.", "%s users have it.", num_users) % humanize(num_users)

            if not row["auto_download"]:
                text += " " + _("As «Download Automatically» is off, we wait for you to choose where to "
                                "download it from.")

            return text

        if state == DOWNLOADED:
            return _("It's already downloaded. If you remove it from the list, we won't look for it again.")

        return _("You discarded it: we don't look for it anymore. If you turn it on again, we'll look for it "
                 "again.")

    # Updating #

    def on_wishes_changed(self, *_args):

        if self.update_timer_id is None:
            self.update_timer_id = GLib.timeout_add(200, self.update_list)

    def on_progress_timer(self):

        if self.content.get_mapped() and any(row["source_user"] and row["state"] == FOUND for row in self.rows):
            self.update_list()

        return True

    def update_list(self):

        self.update_timer_id = None
        wishes = self.get_wishes()
        counts = {filter_id: 0 for filter_id in self.FILTERS}

        for row in wishes:
            counts[row["state"]] += 1

            if row["state"] in ACTIVE_STATES:
                counts["active"] += 1

        labels = {
            "active": _("Active"), PENDING: _("Pending Wishes"), FOUND: _("Found Wishes"),
            DOWNLOADED: _("Archive: Downloaded"), DISCARDED: _("Discarded")
        }

        for filter_id, chip in self.filter_chips.items():
            text = f"{labels[filter_id]}  {humanize(counts[filter_id])}"

            if chip.get_label() != text:
                chip.set_label(text)

        self.update_tab_label(counts[FOUND])

        search_text = self.search_entry.get_text().strip().lower()

        if self.show_filter == "active":
            shown = [row for row in wishes if row["state"] in ACTIVE_STATES]
        else:
            shown = [row for row in wishes if row["state"] == self.show_filter]

        if search_text:
            shown = [row for row in shown if search_text in row["query"].lower()]

        # Found ones first: they're waiting for you
        shown.sort(key=lambda row: (row["state"] != FOUND, -(row["created_at"] or 0)))

        self.update_empty_state(wishes, search_text)
        self.rows = shown

        while (child := self.list_box.get_row_at_index(0)) is not None:
            self.list_box.remove(child)

        selected_row = None

        for row in shown:
            list_row = self._create_list_row(row)
            self.list_box.append(list_row)

            if row["query"] == self.selected_query:
                selected_row = list_row

        if selected_row is None and shown:
            selected_row = self.list_box.get_row_at_index(0)

        if selected_row is not None:
            self.list_box.select_row(selected_row)
        else:
            self.selected_query = None

        self.update_detail()
        return False

    def update_empty_state(self, wishes, search_text):

        if not wishes:
            self.empty_title.set_label(_("Your wishlist is empty"))
            self.empty_text.set_label(_("Write down the records you can't find. We'll look for them every few "
                                        "minutes, even when you're away from the computer, and let you know "
                                        "when they show up."))
            self.empty_button.set_visible(True)

        elif search_text:
            self.empty_title.set_label(_("No wish matches «%s»") % search_text)
            self.empty_text.set_label("")
            self.empty_button.set_visible(False)

        else:
            self.empty_title.set_label(_("Nothing here"))
            self.empty_text.set_label(_("When a wish is downloaded, it moves to the archive automatically."))
            self.empty_button.set_visible(False)

        self.detail_scrolled.set_visible(bool(wishes))

    def update_tab_label(self, num_found):

        self.searches.sd_update_mode_switchers(num_found)
        tab_label = self.searches.tab_labels.get(self.container)

        if tab_label is None:
            return

        text = _("Wishes")

        if num_found:
            text = f"{text}  {humanize(num_found)}"

        if tab_label.get_text() != text:
            tab_label.set_text(text)

    def _create_list_row(self, row):

        query = row["query"]
        row_box = self._create_row_box()

        # A short natural width: the other columns keep theirs, and the title takes the rest
        title = Gtk.Label(label=query, xalign=0, ellipsize=3, max_width_chars=8,  # Pango.EllipsizeMode.END
                          tooltip_text=query)
        add_css_class(title, "sd-wish-title")
        self._put(row_box, 0, title)

        quality_labels = get_quality_labels()
        quality = Gtk.DropDown.new_from_strings([quality_labels[key] for key in QUALITIES])
        quality.set_valign(Gtk.Align.CENTER)
        quality.set_halign(Gtk.Align.START)
        quality.set_tooltip_text(_("Minimum Quality"))

        # Plain text as in the mockup; it shows it's a drop-down when the pointer is over it
        add_css_class(quality, "sd-flat-dropdown")
        quality.set_selected(QUALITIES.index(row["min_quality"] if row["min_quality"] in QUALITIES else QUALITY_ANY))
        quality.connect("notify::selected", self.on_quality_changed, query)
        quality.set_sensitive(row["state"] in ACTIVE_STATES)
        self._put(row_box, 1, quality)

        auto_box = Gtk.Box(spacing=8)
        auto = bool(row["auto_download"])
        switch = Gtk.Switch(active=auto, valign=Gtk.Align.CENTER)
        switch.set_sensitive(row["state"] in ACTIVE_STATES)
        auto_label = Gtk.Label(label=_("Yes") if auto else _("No, Ask Me"), xalign=0)

        if not auto:
            add_css_class(auto_label, "sd-t2")

        switch.connect("notify::active", self.on_auto_toggled, query, auto_label)
        auto_box.append(switch)
        auto_box.append(auto_label)
        self._put(row_box, 2, auto_box)

        status_box = Gtk.Box(spacing=8)
        pill = Gtk.Label(label=get_state_labels()[row["state"]], valign=Gtk.Align.CENTER)
        add_css_class(pill, "sd-wish-state")
        add_css_class(pill, f"sd-wish-{row['state']}")
        status = Gtk.Label(label=self.get_status_text(row), xalign=0, ellipsize=3, max_width_chars=8, hexpand=True)
        add_css_class(status, "sd-t2")
        status_box.append(pill)
        status_box.append(status)
        self._put(row_box, 3, status_box)

        list_row = Gtk.ListBoxRow(child=row_box)
        list_row.query = query
        return list_row

    def get_selected_row(self):

        for row in self.rows:
            if row["query"] == self.selected_query:
                return row

        return None

    def update_detail(self):

        row = self.get_selected_row()
        self.detail.set_visible(row is not None)

        while (child := self.sources_box.get_row_at_index(0)) is not None:
            self.sources_box.remove(child)

        if row is None:
            return

        self.detail_title.set_label(row["query"])
        quality = get_quality_labels()[row["min_quality"] if row["min_quality"] in QUALITIES else QUALITY_ANY]
        self.detail_quality.set_label(_("Minimum quality: %s") % quality)
        self.detail_info.set_label(self.get_info_text(row))

        is_active = row["state"] in ACTIVE_STATES
        sources = core.wishes.get_sources(row["query"]) if is_active and not row["source_user"] else []

        for source in sources[:20]:
            self.sources_box.append(self._create_source_row(row["query"], source))

        self.sources_scrolled.set_visible(bool(sources))
        self.sources_header.set_visible(bool(sources))
        self.search_now_button.set_visible(is_active)
        self.discard_button.set_label(_("Discard") if is_active else _("Look for It Again"))

    def _create_source_row(self, query, source):

        box = Gtk.Box(spacing=12, margin_top=4, margin_bottom=4)
        user = Gtk.Label(label=source.username, xalign=0, hexpand=True, ellipsize=3, width_chars=10)
        file_format = Gtk.Label(label=source.file_format, xalign=0, width_chars=5)
        add_css_class(file_format, "sd-t2")

        if source.locked:
            queue_text = _("lock")
        elif source.slot_available:
            queue_text = _("free")
        else:
            queue_text = _("%s in queue") % humanize(source.num_queued_uploads)

        queue = Gtk.Label(label=queue_text, xalign=0, width_chars=9)
        add_css_class(queue, "sd-t2")

        button = Gtk.Button(label=_("Request Access") if source.locked else _("Download"), valign=Gtk.Align.CENTER)
        add_css_class(button, "sd-row-request" if source.locked else "sd-row-button")
        button.connect("clicked", self.on_download_source, query, source)

        button_box = Gtk.Box(width_request=128, halign=Gtk.Align.END)
        button.set_hexpand(True)
        button.set_halign(Gtk.Align.END)
        button_box.append(button)

        for widget in (user, file_format, queue, button_box):
            box.append(widget)

        return Gtk.ListBoxRow(child=box, activatable=False)

    # Actions #

    def on_add(self, *_args):

        text = self.add_entry.get_text().strip()

        if not text:
            self.add_entry.grab_focus()
            return

        self.add_entry.set_text("")
        self.selected_query = text
        core.wishes.add(text)

        if self.show_filter not in {"active", PENDING}:
            self.filter_chips["active"].set_active(True)

    def on_filter_toggled(self, chip, filter_id):

        if not chip.get_active():
            return

        self.show_filter = filter_id
        self.update_list()

    def on_search_accelerator(self, *_args):
        self.search_entry.grab_focus()
        return True

    def on_row_selected(self, _list_box, list_row):

        if list_row is None:
            return

        if self.selected_query != list_row.query:
            self.selected_query = list_row.query
            self.update_detail()

    def on_quality_changed(self, dropdown, _param, query):
        core.wishes.set_min_quality(query, QUALITIES[dropdown.get_selected()])

    def on_auto_toggled(self, switch, _param, query, label):

        active = switch.get_active()
        label.set_label(_("Yes") if active else _("No, Ask Me"))

        if active:
            remove_css_class(label, "sd-t2")
        else:
            add_css_class(label, "sd-t2")

        core.wishes.set_auto_download(query, active)

    def on_download_source(self, _button, query, source):

        if source.locked:
            # Downloading a file with a lock is what asks for access (D-031)
            destination = core.downloads.get_folder_destination(source.username, source.folder_path)

            for virtual_path, size, attributes in source.files:
                core.downloads.enqueue_download(
                    source.username, virtual_path, folder_path=destination, size=size, file_attributes=attributes)
            return

        core.wishes.download(query, source)

    def on_search_now(self, *_args):

        if self.selected_query:
            core.wishes.search_now(self.selected_query)
            self.on_wishes_changed()

    def on_discard(self, *_args):

        row = self.get_selected_row()

        if row is None:
            return

        if row["state"] in ACTIVE_STATES:
            core.wishes.discard(row["query"])
        else:
            core.wishes.restore(row["query"])

    def on_remove(self, *_args):

        if self.selected_query:
            core.wishes.remove(self.selected_query)
            self.selected_query = None

    # Import and export #

    def on_import(self, *_args):

        FileChooser(
            application=self.application,
            title=_("Import Wishes"),
            callback=self.on_import_file_selected
        ).present()

    def on_import_file_selected(self, selected_file_paths, _data):

        file_path = next(iter(selected_file_paths), None)

        if not file_path:
            return

        try:
            with open(file_path, encoding="utf-8-sig", errors="replace") as file_handle:
                wishes = parse_wishes_text(file_handle.read())

        except OSError as error:
            log.add(_("Cannot read %(path)s: %(error)s"), {"path": file_path, "error": error})
            return

        database = self.get_database()
        new_wishes = [wish for wish in wishes if database is not None and database.get_wish(wish) is None]

        if not new_wishes:
            OptionDialog(
                application=self.application,
                title=_("Import Wishes"),
                message=_("%s has no new wishes.") % os.path.basename(file_path),
                buttons=[("ok", _("_OK"))]
            ).present()
            return

        num_existing = len(wishes) - len(new_wishes)
        message = ngettext("%(file)s · %(num)s wish", "%(file)s · %(num)s wishes", len(wishes)) % {
            "file": os.path.basename(file_path), "num": humanize(len(wishes))}

        if num_existing:
            message += "\n" + ngettext("%s is already on your list.", "%s are already on your list.",
                                       num_existing) % humanize(num_existing)

        OptionDialog(
            application=self.application,
            title=_("Import Wishes"),
            message=message,
            long_message=(_("We don't connect to Discogs: we only read the CSV file you exported from it.")
                          if file_path.lower().endswith(".csv") else None),
            option_label=_("«Download Automatically» for all the imported ones"),
            buttons=[
                ("cancel", _("_Cancel")),
                ("ok", ngettext("Add %s Wish", "Add %s Wishes", len(new_wishes)) % humanize(len(new_wishes)))
            ],
            callback=self.on_import_response,
            callback_data=new_wishes
        ).present()

    def on_import_response(self, dialog, response_id, wishes):

        if response_id != "ok":
            return

        core.wishes.import_wishes(wishes, auto_download=bool(dialog.get_option_value()))

    def on_export(self, *_args):

        FileChooserSave(
            application=self.application,
            title=_("Export Wishes"),
            callback=self.on_export_file_selected,
            initial_file="souldigger-wishes.csv"
        ).present()

    @staticmethod
    def on_export_file_selected(selected_file_paths, _data):

        file_path = next(iter(selected_file_paths), None)

        if not file_path:
            return

        try:
            with open(file_path, "w", encoding="utf-8") as file_handle:
                file_handle.write(core.wishes.export_wishes())

        except OSError as error:
            log.add(_("Cannot write %(path)s: %(error)s"), {"path": file_path, "error": error})
