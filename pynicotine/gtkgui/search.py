# SPDX-FileCopyrightText: 2020-2026 Nicotine+ Contributors
# SPDX-FileCopyrightText: 2016-2018 Mutnick <mutnick@techie.com>
# SPDX-FileCopyrightText: 2016-2017 Michael Labouebe <gfarmerfr@free.fr>
# SPDX-FileCopyrightText: 2008-2011 quinox <quinox@users.sf.net>
# SPDX-FileCopyrightText: 2006-2009 daelstorm <daelstorm@gmail.com>
# SPDX-FileCopyrightText: 2003-2004 Hyriand <hyriand@thegraveyard.org>
# SPDX-License-Identifier: GPL-3.0-or-later

import operator
import os
import re

from html import escape as escape_markup

from collections import deque
from dataclasses import dataclass
from itertools import islice

from gi.repository import Gdk
from gi.repository import GLib
from gi.repository import GObject
from gi.repository import Gtk

from pynicotine.config import config
from pynicotine.core import core
from pynicotine.events import events
from pynicotine.gtkgui.application import GTK_API_VERSION
from pynicotine.gtkgui.dialogs.download import Download
from pynicotine.gtkgui.dialogs.fileproperties import FileProperties
from pynicotine.gtkgui.widgets import clipboard
from pynicotine.gtkgui.widgets import ui
from pynicotine.gtkgui.widgets.accelerator import Accelerator
from pynicotine.gtkgui.widgets.combobox import ComboBox
from pynicotine.gtkgui.widgets.filechooser import FolderChooser
from pynicotine.gtkgui.widgets.iconnotebook import IconNotebook
from pynicotine.gtkgui.widgets.infobar import InfoBar
from pynicotine.gtkgui.widgets.popupmenu import PopupMenu
from pynicotine.gtkgui.widgets.popupmenu import FilePopupMenu
from pynicotine.gtkgui.widgets.popupmenu import UserPopupMenu
from pynicotine.gtkgui.widgets.theme import SOULDIGGER_THEME_ENABLED
from pynicotine.gtkgui.widgets.theme import add_css_class
from pynicotine.gtkgui.widgets.theme import get_file_type_icon_name
from pynicotine.gtkgui.widgets.theme import get_flag_icon_name
from pynicotine.gtkgui.widgets.theme import remove_css_class
from pynicotine.gtkgui.widgets.columnview import ColumnTreeView
from pynicotine.gtkgui.widgets.columnview import format_quality
from pynicotine.sdowned import BETTER
from pynicotine.sdowned import OWNED
from pynicotine.gtkgui.widgets.columnview import get_list_view_class
from pynicotine.gtkgui.widgets.treeview import create_grouping_menu
from pynicotine.logfacility import log
from pynicotine.search import SearchMode
from pynicotine.shares import FileTypes
from pynicotine.slskmessages import FileAttributes
from pynicotine.utils import factorize
from pynicotine.utils import humanize
from pynicotine.utils import human_size
from pynicotine.utils import human_speed


@dataclass(slots=True, eq=False)
class SearchResultFile:
    path: str
    attributes: FileAttributes | None = None
    is_downloading: bool = False


class Searches(IconNotebook):

    def __init__(self, window):

        super().__init__(
            window,
            parent=window.search_content,
            parent_page=window.search_page,
            switch_page_callback=self.on_switch_search_page
        )

        self.page = window.search_page
        self.page.id = "search"
        self.toolbar = window.search_toolbar
        self.toolbar_start_content = window.search_title
        self.toolbar_end_content = window.search_end
        self.toolbar_default_widget = window.search_entry

        # Search scope, as in the mockup (D-064)
        self.modes = {
            SearchMode.GLOBAL: _("_Everyone"),
            SearchMode.BUDDIES: _("_People I Follow"),
            SearchMode.ROOMS: _("In a _Room"),
            SearchMode.USER: _("A _User")
        }

        mode_menu = PopupMenu(window.application)
        mode_menu.add_items(
            ("O" + self.modes[SearchMode.GLOBAL], "win.search-mode", SearchMode.GLOBAL),
            ("O" + self.modes[SearchMode.BUDDIES], "win.search-mode", SearchMode.BUDDIES),
            ("O" + self.modes[SearchMode.ROOMS], "win.search-mode", SearchMode.ROOMS),
            ("O" + self.modes[SearchMode.USER], "win.search-mode", SearchMode.USER)
        )
        mode_menu.update_model()
        mode_menu.set_menu_button(window.search_mode_button)
        window.search_mode_label.set_label(self.modes[SearchMode.GLOBAL])

        if GTK_API_VERSION >= 4:
            inner_button = next(iter(window.search_mode_button))
            add_css_class(inner_button, "arrow-button")

        self.room_search_combobox = ComboBox(
            container=self.window.search_title, has_entry=True,
            entry=self.window.room_search_entry, visible=False
        )

        self.user_search_combobox = ComboBox(
            container=self.window.search_title, has_entry=True,
            entry=self.window.user_search_entry, visible=False
        )

        self.search_combobox = ComboBox(
            container=self.window.search_title, has_entry=True,
            entry=self.window.search_entry
        )

        self.download_dialog = None
        self.file_properties = None

        if get_list_view_class() is ColumnTreeView:
            # Souldigger: searches as chips, as in the mockup
            add_css_class(self.widget, "sd-search-tabs")

            # "Search" button next to the search field
            search_button = Gtk.Button(label=_("Search"), valign=Gtk.Align.CENTER)
            add_css_class(search_button, "suggested-action")
            add_css_class(search_button, "sd-search-button")
            search_button.connect("clicked", lambda *_args: self.on_search())

            # W-Cerca: «Filters 2» between the field and «Search». Each search has its own filters,
            # so this button speaks for the search that is open
            filters_content = Gtk.Box(spacing=8)
            filters_content.append(Gtk.Image(icon_name="sd-filter-symbolic"))
            self.sd_filters_label = Gtk.Label(label=_("Filters"))
            filters_content.append(self.sd_filters_label)
            self.sd_filters_count = Gtk.Label(visible=False, valign=Gtk.Align.CENTER)
            add_css_class(self.sd_filters_count, "sd-badge")
            filters_content.append(self.sd_filters_count)
            self.sd_filters_button = Gtk.ToggleButton(child=filters_content, valign=Gtk.Align.CENTER,
                                                      visible=False)
            add_css_class(self.sd_filters_button, "sd-filters-proxy")
            self.sd_filters_button.connect("toggled", self._sd_on_filters_proxy_toggled)
            self.sd_filters_tab = None
            self.window.search_title.append(self.sd_filters_button)
            self.window.search_title.append(search_button)

            # Víctor, 12-12: the scope, the field, «Filters» and «Search» the same height and 8 px apart
            self.window.search_title.set_spacing(8)
            self._sd_arrange_search_field()

        self.wishes_page = None
        self.discover_page = None
        self.sd_num_found_wishes = 0

        if get_list_view_class() is ColumnTreeView:
            # Souldigger: «Wishes», a fixed tab before the searches (D-068)
            from pynicotine.gtkgui.wishes import WishesPage

            self.wishes_page = WishesPage(self)
            self.insert_page(self.wishes_page.container, _("Wishes"), position=0)
            self.set_tab_reorderable(self.wishes_page.container, False)
            self.tab_labels[self.wishes_page.container].set_close_button_visibility(False)
            self.wishes_page.content.set_visible(True)

            # Souldigger: «Discover», a third fixed page (W-Descobreix, D-344, D-349)
            from pynicotine.gtkgui.sddiscover import DiscoverPage

            self.discover_page = DiscoverPage(self)
            self.insert_page(self.discover_page.container, _("Discover"), position=1)
            self.set_tab_reorderable(self.discover_page.container, False)
            self.tab_labels[self.discover_page.container].set_close_button_visibility(False)
            self.discover_page.content.set_visible(True)

            # The old «Wishlist» button: «Searches | Wishes» replaces it
            self.window.search_end.get_first_child().set_visible(False)
            self.tab_labels[self.wishes_page.container].set_start_icon_name("sd-star-symbolic")
            self._sd_set_up_tab_row()
            self._sd_set_up_mode_switchers()

        for event_name, callback in (
            ("add-search", self.add_search),
            ("add-wish", self.add_wish),
            ("clear-wish-filters", self.update_wish_filters),
            ("file-search-response", self.file_search_response),
            ("quit", self.quit),
            ("remove-search", self.remove_search),
            ("remove-wish", self.remove_wish),
            ("rename-wish", self.rename_wish),
            ("search-failed", self.search_failed),
            ("show-search", self.show_search),
            ("update-wish-filters", self.update_wish_filters)
        ):
            events.connect(event_name, callback)

        self.populate_search_history()

    def quit(self):
        self.freeze()

    def destroy(self):

        self.room_search_combobox.destroy()
        self.user_search_combobox.destroy()
        self.search_combobox.destroy()

        if self.download_dialog is not None:
            self.download_dialog.destroy()

        if self.file_properties is not None:
            self.file_properties.destroy()

        super().destroy()

    def on_focus(self, *_args):

        if self.window.current_page_id == self.window.search_page.id:
            self.window.search_entry.grab_focus()

        return True

    def on_restore_removed_page(self, page_args):
        search_term, mode, room_name, users = page_args
        core.search.do_search(search_term, mode, room=room_name, users=users)

    def on_remove_all_pages(self, *_args):
        core.search.remove_all_searches()

    def show_wishes(self):

        if self.wishes_page is None:
            return False

        self.set_current_page(self.wishes_page.container)
        self.window.change_main_page(self.window.search_page)
        return True

    def show_discover(self):

        if self.discover_page is None:
            return False

        self.set_current_page(self.discover_page.container)
        self.window.change_main_page(self.window.search_page)
        return True

    def _sd_fixed_pages(self):
        """«Wishes» and «Discover»: pages without the search field or the row of searches."""
        return {page.container for page in (self.wishes_page, self.discover_page) if page is not None}

    def _sd_set_up_tab_row(self):
        """The tabs go above the search field, as in the mockup (D-295): the search field moves into the
        current search tab, and the «Wishes» tab has its own field instead. «+» opens a new, empty search."""

        self.sd_toolbar_home = self.window.search_toolbar.get_parent()
        self.sd_new_search_page = None

        add_button = Gtk.Button(icon_name="sd-add-symbolic", valign=Gtk.Align.CENTER, visible=True,
                                tooltip_text=_("New Search"))
        add_css_class(add_button, "flat")
        add_css_class(add_button, "sd-search-add")
        add_button.connect("clicked", self.on_new_search_tab)
        self.pages_button_container.set_visible(True)
        self.pages_button_container.prepend(add_button)
        self.pages_button.set_visible(False)

        self.widget.connect("page-removed", self._sd_on_page_removed)
        self.on_new_search_tab()

        # Ctrl+T opens a new search, as in a web browser (PC review E1)
        Accelerator("<Primary>t", self.window.search_page, self.on_new_search_tab)

    def _sd_update_modes_idle(self):
        self.sd_update_mode_switchers()
        return False

    def _sd_set_up_mode_switchers(self):
        """D-322: «Searches | Wishes N» at the left of the search bar and of the wishes bar, like
        «Downloads | Uploads». The row of tabs only has searches; on Wishes it hides."""

        self.sd_mode_buttons = []
        self.sd_last_search_page = None

        # The «Wishes» and «Discover» tabs themselves are not shown
        for container in self._sd_fixed_pages():
            tab_widget = self.tab_labels[container].container.get_parent()

            if tab_widget is not None:
                tab_widget.set_visible(False)

        search_bar = self.window.search_toolbar.get_first_child()
        search_bar.prepend(self._sd_create_mode_switcher())
        self.wishes_page.add_row.prepend(self._sd_create_mode_switcher())
        self.discover_page.add_row.prepend(self._sd_create_mode_switcher())
        self.sd_update_mode_switchers()

    def _sd_create_mode_switcher(self):

        switcher = Gtk.Box(valign=Gtk.Align.CENTER, visible=True)
        add_css_class(switcher, "sd-subtabs")
        add_css_class(switcher, "sd-search-modes")
        buttons = {}

        for mode, label in (("searches", _("Searches")), ("wishes", _("Wishes")), ("discover", _("Discover"))):
            content = Gtk.Box(spacing=4, visible=True)
            content.append(Gtk.Label(label=label, visible=True))
            count_label = Gtk.Label(visible=False)
            add_css_class(count_label, "sd-subtab-count")
            content.append(count_label)

            button = Gtk.ToggleButton(child=content, visible=True)
            add_css_class(button, "sd-view-tab")
            button.connect("clicked", self.on_sd_mode_clicked, mode)
            switcher.append(button)
            buttons[mode] = (button, count_label)

        self.sd_mode_buttons.append(buttons)
        return switcher

    def sd_update_mode_switchers(self, num_found=None):

        if not getattr(self, "sd_mode_buttons", None):
            return

        current_page = self.get_current_page()

        if current_page is self.wishes_page.container:
            current_mode = "wishes"
        elif self.discover_page is not None and current_page is self.discover_page.container:
            current_mode = "discover"
        else:
            current_mode = "searches"

        on_fixed_page = current_mode != "searches"

        if num_found is not None:
            self.sd_num_found_wishes = num_found

        num_found = self.sd_num_found_wishes

        for buttons in self.sd_mode_buttons:
            for mode, (button, count_label) in buttons.items():
                button.set_active(mode == current_mode)

                if mode == "wishes":
                    count_label.set_text(humanize(num_found))
                    count_label.set_visible(bool(num_found))

        if self.widget.get_show_tabs() == on_fixed_page:
            self.widget.set_show_tabs(not on_fixed_page)

    def on_sd_mode_clicked(self, _button, mode):

        if mode == "wishes":
            self.show_wishes()

        elif mode == "discover":
            self.show_discover()

        else:
            page = self.sd_last_search_page

            if page is None or self.widget.page_num(page) < 0:
                self.on_new_search_tab()
            else:
                self.set_current_page(page)

        self.sd_update_mode_switchers()

    def on_new_search_tab(self, *_args):

        if self.sd_new_search_page is None:
            page = Gtk.Box(visible=True)
            content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, vexpand=True, hexpand=True, visible=True)
            page.append(content)
            # As the other empty pages (W-Buides): icon, title and text inside a card
            add_css_class(content, "sd-empty-card")
            empty = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, valign=Gtk.Align.CENTER,
                            vexpand=True, visible=True)
            icon = Gtk.Image(icon_name="sd-search-symbolic", visible=True)
            add_css_class(icon, "sd-empty-icon")
            empty.append(icon)
            title = Gtk.Label(label=_("Search for an artist, a record or a song"), visible=True)
            add_css_class(title, "sd-empty-title")
            empty.append(title)
            status = Gtk.Label(
                label=_("Enter a search term to search for files shared by other online users"),
                wrap=True, justify=Gtk.Justification.CENTER, max_width_chars=66, visible=True)
            add_css_class(status, "sd-empty-text")
            empty.append(status)
            content.append(empty)
            self.append_page(page, _("New Search"), close_callback=self.on_close_new_search_tab)
            self.sd_new_search_page = page

        self.set_current_page(self.sd_new_search_page)
        self.window.search_entry.set_text("")
        self.window.search_entry.grab_focus()
        return True

    def on_close_new_search_tab(self, *_args):

        if self.sd_new_search_page is not None:
            self.remove_page(self.sd_new_search_page)

    def _sd_on_page_removed(self, _notebook, page, _page_num):

        if page is self.sd_new_search_page:
            self.sd_new_search_page = None

        if self.window.search_toolbar.get_parent() is self._sd_bar_target(page):
            self._sd_move_bar(None)

    def _sd_arrange_search_field(self):
        """W-Cerca (D-300): globe on the scope button, ⓘ with the search tips inside the field,
        and no ▾ history button next to it (the history still opens with the Down key)."""

        window = self.window
        scope_box = window.search_mode_label.get_parent()
        globe = Gtk.Image(icon_name="sd-globe-symbolic")
        add_css_class(globe, "sd-scope-icon")
        add_css_class(globe, "sd-scope-narrow")
        scope_box.prepend(globe)
        self.sd_scope_icon = globe

        entry = window.search_entry
        entry.set_tooltip_text(None)
        entry.set_placeholder_text(_("Search term…"))  # the one in mainwindow.ui showed up in English
        entry.props.secondary_icon_name = "sd-info-symbolic"
        entry.props.secondary_icon_tooltip_text = _(
            "How to search: \"exact phrase\" for words together, -word to leave a word out, *ord for part of a "
            "word. More in Help (F1)")
        entry.props.secondary_icon_activatable = False

        # «Everyone» and the field 12 px from the edge, like the tabs and the list (PC test M5)
        search_bar = window.search_toolbar.get_first_child()
        search_bar.set_margin_start(12)
        search_bar.set_margin_end(12)
        search_bar.set_margin_top(11)  # 12 px from the card's top edge, counting its 1 px border (D-342)

        # The field takes all the room up to «Filters» and «Search», as in the mockup
        widget = entry

        while widget is not None and widget is not window.search_title:
            widget.set_hexpand(True)
            widget = widget.get_parent()

        history_button = next(iter(self.search_combobox.dropdown), None)

        if history_button is not None:
            history_button.set_visible(False)
            self.search_combobox.dropdown.set_size_request(width=1, height=-1)
            self.search_combobox.widget.remove_css_class("linked")

    def _sd_bar_target(self, page):

        if page is self.sd_new_search_page:
            return page.get_first_child()

        for tab in self.pages.values():
            if tab.container is page:
                return tab.container.get_first_child()

        return None

    def _sd_move_bar(self, page):

        toolbar = self.window.search_toolbar
        target = self._sd_bar_target(page) if page is not None else None
        on_fixed_page = page in self._sd_fixed_pages()

        if target is None:
            target = self.sd_toolbar_home

        if toolbar.get_parent() is not target:
            toolbar.get_parent().remove(toolbar)
            target.prepend(toolbar)

        # The toolbar itself is shown by the main window; on «Wishes» only its content hides
        toolbar.get_first_child().set_visible(not on_fixed_page)
        self.sd_filters_tab = next((tab for tab in self.pages.values() if tab.container is page), None)
        self.sd_update_filters_proxy()

        for tab in self.pages.values():
            if tab.container is page:
                # The search field shows the search of the tab, as in the mockup
                self.window.search_entry.set_text(tab.text)
                break

    def sd_update_filters_proxy(self):
        """«Filters 2» next to the field shows the filters of the open search."""

        button = getattr(self, "sd_filters_button", None)

        if button is None:
            return

        tab = self.sd_filters_tab
        button.set_visible(tab is not None)

        if tab is None:
            return

        num_filters = tab.num_enabled_filters
        self.sd_filters_count.set_label(str(num_filters))
        self.sd_filters_count.set_visible(num_filters > 0)

        if button.get_active() != tab.filters_button.get_active():
            button.set_active(tab.filters_button.get_active())

    def _sd_on_filters_proxy_toggled(self, button):

        tab = self.sd_filters_tab

        if tab is not None and tab.filters_button.get_active() != button.get_active():
            tab.filters_button.set_active(button.get_active())

    def update_search_tab_count(self, page):
        """«stereolab dots and loops  214», as in the mockup."""

        tab_label = self.tab_labels.get(page.container)

        if tab_label is None or not page.show_page:
            return

        text = page.text if page.mode_label is None else f"({page.mode_label}) {page.text}"

        if page.num_results_visible:
            text = f"{text}  {humanize(page.num_results_visible)}"

        if tab_label.get_text() != text:
            tab_label.set_text(text)

    def on_switch_search_page(self, _notebook, page, _page_num):

        if self.wishes_page is not None:
            self._sd_move_bar(page)

            if page not in self._sd_fixed_pages():
                self.sd_last_search_page = page

            GLib.idle_add(self._sd_update_modes_idle)

        if self.window.current_page_id != self.window.search_page.id:
            return

        for tab in self.pages.values():
            if tab.container != page:
                continue

            self.window.update_title()
            break

    def on_search_mode(self, action, state):

        action.set_state(state)
        search_mode = state.get_string()

        self.window.search_mode_label.set_label(self.modes[search_mode])

        scope_icon = getattr(self, "sd_scope_icon", None)

        if scope_icon is not None:
            # The small icon says where you search (Víctor, 12-12)
            scope_icon.set_from_icon_name({
                SearchMode.BUDDIES: "sd-users-symbolic",
                SearchMode.ROOMS: "sd-chat-symbolic",
                SearchMode.USER: "sd-person-symbolic"
            }.get(search_mode, "sd-globe-symbolic"))

            # Always in the accent colour, «Everyone» too (Víctor, 12-12)
            add_css_class(scope_icon, "sd-scope-narrow")

        self.user_search_combobox.set_visible(search_mode == SearchMode.USER)
        self.room_search_combobox.set_visible(search_mode == SearchMode.ROOMS)

        # Hide popover after click
        self.window.search_mode_button.get_popover().set_visible(False)

    def on_search(self):

        text = self.window.search_entry.get_text().strip()

        if not text:
            return

        mode = self.window.lookup_action("search-mode").get_state().get_string()
        room_name = self.room_search_combobox.get_text()
        username = self.user_search_combobox.get_text()
        users = [username] if username else []

        if mode == SearchMode.ROOMS and not room_name:
            return

        self.window.search_entry.set_text("")
        core.search.do_search(text, mode, room=room_name, users=users)

    def populate_search_history(self):

        self.search_combobox.freeze()

        if not config.sections["searches"]["enable_history"]:
            self.search_combobox.clear()
        else:
            for term in islice(config.sections["searches"]["history"], core.search.SEARCH_HISTORY_LIMIT):
                self.search_combobox.append(str(term))

        self.search_combobox.unfreeze()

    def add_search_history_item(self, term):

        if not config.sections["searches"]["enable_history"]:
            return

        self.search_combobox.remove_id(term)
        self.search_combobox.prepend(term)

        while self.search_combobox.get_num_items() > core.search.SEARCH_HISTORY_LIMIT:
            self.search_combobox.remove_pos(-1)

    def create_page(self, token, text, mode=None, mode_label=None, room_name=None, users=None,
                    show_page=True):

        page = self.pages.get(token)

        if page is None:
            self.pages[token] = page = Search(
                self, text=text, token=token, mode=mode, mode_label=mode_label,
                room_name=room_name, users=users, show_page=show_page)
        else:
            mode_label = page.mode_label

        if not show_page:
            return page

        if mode_label is not None:
            text = f"({mode_label}) {text}"

        self.append_page(
            page.container, text,
            focus_callback=page.on_focus, read_callback=page.on_read, close_callback=page.on_close
        )
        page.set_label(self.get_tab_label_inner(page.container))

        return page

    def add_search(self, token, search, switch_page=True):

        mode = search.mode
        mode_label = None
        room_name = search.room
        users = search.users

        if mode == SearchMode.ROOMS:
            mode_label = room_name.strip() if room_name else ""

        elif mode == SearchMode.USER:
            mode_label = ",".join(users)

        elif mode == SearchMode.BUDDIES:
            mode_label = _("Buddies")

        self.create_page(token, search.term_sanitized, mode, mode_label, room_name=room_name, users=users)

        if switch_page:
            self.show_search(token)

        if getattr(self, "sd_new_search_page", None) is not None:
            # The empty search becomes this search
            self.remove_page(self.sd_new_search_page)

        self.add_search_history_item(search.term_sanitized)

    def show_search(self, token):

        page = self.pages.get(token)

        if page is None:
            return

        self.set_current_page(page.container)
        self.window.change_main_page(self.window.search_page)

    def remove_search(self, token):

        page = self.pages.get(token)

        if page is None:
            return

        page.clear()

        if self.wishes_page is not None and self.window.search_toolbar.get_parent() is self._sd_bar_target(
                page.container):
            self._sd_move_bar(None)

        if page.show_page:
            self.remove_page(page.container, page_args=(page.text, page.mode, page.room_name, page.searched_users))

        del self.pages[token]
        page.destroy()

    def search_failed(self, token, is_offline=False):

        page = self.pages.get(token)

        if page is not None:
            page.search_failed(is_offline)

    def clear_search_history(self):

        self.search_combobox.freeze()
        self.window.search_entry.set_text("")

        config.sections["searches"]["history"] = []
        config.write_configuration()

        self.search_combobox.clear()
        self.search_combobox.unfreeze()

    def add_filter_history_item(self, filter_id, value):
        for page in self.pages.values():
            page.add_filter_history_item(filter_id, value)

    def clear_filter_history(self):

        # Clear filter history in config
        for filter_id in ("filterin", "filterout", "filtertype", "filtersize", "filterbr", "filterlength", "filtercc"):
            config.sections["searches"][filter_id] = []

        config.write_configuration()

        # Update filters in search tabs
        for page in self.pages.values():
            page.filters_undo = page.FILTERS_EMPTY
            page.populate_filter_history()

    def file_search_response(self, msg):

        page = self.pages.get(msg.token)

        if page is None:
            search_item = core.search.searches.get(msg.token)

            if search_item is None:
                return

            if self.wishes_page is not None:
                # Souldigger: wish results go to «Wishes», not to a tab of their own (D-068)
                return

            search_term = search_item.term
            mode = SearchMode.WISHLIST
            mode_label = _("Wish")
            page = self.create_page(msg.token, search_term, mode, mode_label, show_page=False)

        # No more things to add because we've reached the result limit
        if page.num_results_found >= config.sections["searches"]["max_displayed_results"]:
            core.search.remove_allowed_token(msg.token)
            page.update_result_counter()
            return

        page.file_search_response(msg)

    def add_wish(self, wish, _search):
        self.update_wish_button(wish)

    def rename_wish(self, current_wish, new_wish, _search):
        self.update_wish_button(current_wish)
        self.update_wish_button(new_wish)

    def remove_wish(self, wish):
        self.update_wish_button(wish)

    def update_wish_filters(self, wish, _search):

        for page in self.pages.values():
            if page.mode == SearchMode.WISHLIST and page.text == wish:
                page.update_wish_filters()

    def update_wish_button(self, wish):

        for page in self.pages.values():
            if page.text == wish:
                page.update_wish_button()


class Search:

    FILTER_GENERIC_FILE_TYPES = (
        ("audio", FileTypes.AUDIO),
        ("executable", FileTypes.EXECUTABLE),
        ("image", FileTypes.IMAGE),
        ("video", FileTypes.VIDEO),
        ("document", FileTypes.DOCUMENT),
        ("text", FileTypes.TEXT),
        ("archive", FileTypes.ARCHIVE)
    )
    FILTER_PRESETS = {
        "filterbr": ("!0", "128 <=192", ">192 <320", "=320", ">320"),
        "filtersize": (">50MiB", ">20MiB <=50MiB", ">10MiB <=20MiB", ">5MiB <=10MiB", "<=5MiB"),
        "filtertype": ("audio", "image", "video", "document", "text", "archive", "!executable", "audio image text"),
        "filterlength": (">15:00", ">8:00 <=15:00", ">5:00 <=8:00", ">2:00 <=5:00", "<=2:00")
    }
    FILTER_SPLIT_DIGIT_PATTERN = re.compile(r"(?:[|&\s])+(?<![<>!=]\s)")  # [pipe, ampersand, space]
    FILTER_SPLIT_TEXT_PATTERN = re.compile(r"(?:[|&,;\s])+(?<!!\s)")      # [pipe, ampersand, comma, semicolon, space]
    FILTERS_EMPTY = {
        "filterin": (None, ""),
        "filterout": (None, ""),
        "filtersize": (None, ""),
        "filterbr": (None, ""),
        "filterslot": (False, False),
        "filtercc": (None, ""),
        "filtertype": (None, ""),
        "filterlength": (None, ""),
        "filterpublic": (False, False),
        "sd_hires": (False, False),
        "sd_hide_owned": (False, False),
    }
    SOULDIGGER_FILTERS = ("sd_hires", "sd_hide_owned")

    def __init__(self, searches, text, token, mode, mode_label, room_name, users, show_page):

        (
            self.add_wish_button,
            self.add_wish_icon,
            self.add_wish_label,
            self.clear_undo_filters_button,
            self.clear_undo_filters_icon,
            self.container,
            self.expand_button,
            self.expand_icon,
            self.filter_bitrate_container,
            self.filter_bitrate_entry,
            self.filter_country_container,
            self.filter_country_entry,
            self.filter_exclude_container,
            self.filter_exclude_entry,
            self.filter_file_size_container,
            self.filter_file_size_entry,
            self.filter_file_type_container,
            self.filter_file_type_entry,
            self.filter_include_container,
            self.filter_include_entry,
            self.filter_length_container,
            self.filter_length_entry,
            self.filter_public_files_button,
            self.filter_slot_available_button,
            self.filters_button,
            self.filters_container,
            self.filters_label,
            self.grouping_button,
            self.info_bar_container,
            self.results_button,
            self.results_label,
            self.retry_button,
            self.store_filters_button,
            self.tree_container
        ) = ui.load(scope=self, path="search.ui")

        self.searches = searches
        self.window = searches.window

        self.text = text
        self.token = token
        self.mode = mode
        self.mode_label = mode_label
        self.room_name = room_name
        self.searched_users = users
        self.show_page = show_page
        self.initialized = False
        self.users = {}
        self.folders = {}
        self.all_data = []
        self.grouping_mode = None
        self.row_id = 0
        self.filters = {}
        self.filters_undo = self.FILTERS_EMPTY
        self.populating_filters = False
        self.refiltering = False
        self.num_enabled_filters = 0
        self.num_results_found = 0
        self.num_results_visible = 0

        # Use dict instead of list for faster membership checks
        self.selected_users = {}
        self.selected_results = {}

        self.info_bar = InfoBar(parent=self.info_bar_container, button=self.retry_button)

        # Combo boxes
        self.filter_include_combobox = ComboBox(
            container=self.filter_include_container, has_entry=True, has_entry_completion=False,
            entry=self.filter_include_entry, item_selected_callback=self.on_refilter)

        self.filter_exclude_combobox = ComboBox(
            container=self.filter_exclude_container, has_entry=True, has_entry_completion=False,
            entry=self.filter_exclude_entry, item_selected_callback=self.on_refilter)

        self.filter_file_type_combobox = ComboBox(
            container=self.filter_file_type_container, has_entry=True, has_entry_completion=False,
            entry=self.filter_file_type_entry, item_selected_callback=self.on_refilter)

        self.filter_file_size_combobox = ComboBox(
            container=self.filter_file_size_container, has_entry=True, has_entry_completion=False,
            entry=self.filter_file_size_entry, item_selected_callback=self.on_refilter)

        self.filter_bitrate_combobox = ComboBox(
            container=self.filter_bitrate_container, has_entry=True, has_entry_completion=False,
            entry=self.filter_bitrate_entry, item_selected_callback=self.on_refilter)

        self.filter_length_combobox = ComboBox(
            container=self.filter_length_container, has_entry=True, has_entry_completion=False,
            entry=self.filter_length_entry, item_selected_callback=self.on_refilter)

        self.filter_country_combobox = ComboBox(
            container=self.filter_country_container, has_entry=True, has_entry_completion=False,
            entry=self.filter_country_entry, item_selected_callback=self.on_refilter)

        list_view_class = get_list_view_class()

        # Souldigger: one row per user and folder, as in the mockup
        self.sd_albums = list_view_class is ColumnTreeView

        self.tree_view = list_view_class(
            self.window, parent=self.tree_container, name="file_search",
            persistent_sort=True, multi_select=True, activate_row_callback=self.on_row_activated,
            focus_in_callback=self.on_refilter,
            **({"column_overrides": self.get_album_column_overrides()} if self.sd_albums else {}),
            columns={
                # Visible columns
                "user": {
                    "column_type": "text",
                    "title": _("User"),
                    "width": 200,
                    "sensitive_column": "public_data"
                },
                "country": {
                    "column_type": "icon",
                    "title": _("Country"),
                    "width": 30,
                    "hide_header": True
                },
                "speed": {
                    "column_type": "number",
                    "title": _("Speed"),
                    "width": 125,
                    "sort_column": "speed_data",
                    "sensitive_column": "public_data"
                },
                "in_queue": {
                    "column_type": "number",
                    "title": _("In Queue"),
                    "width": 110,
                    "sort_column": "in_queue_data",
                    "sensitive_column": "public_data"
                },
                "private": {
                    "column_type": "icon",
                    "title": _("Private"),
                    "width": 35,
                    "sort_column": "public_data",
                    "hide_header": True,
                    "sensitive_column": "public_data"
                },
                "folder": {
                    "column_type": "text",
                    "title": _("Folder"),
                    "width": 200,
                    "expand_column": True,
                    "sensitive_column": "public_data",
                    "tooltip_callback": self.on_folder_path_tooltip
                },
                "file_type": {
                    "column_type": "icon",
                    "title": _("File Type"),
                    "width": 40,
                    "hide_header": True,
                    "sensitive_column": "public_data"
                },
                "filename": {
                    "column_type": "text",
                    "title": _("Filename"),
                    "width": 200,
                    "expand_column": True,
                    "sensitive_column": "public_data",
                    "tooltip_callback": self.on_file_path_tooltip
                },
                "downloading": {
                    "column_type": "icon",
                    "title": _("Downloading"),
                    "width": 25,
                    "hide_header": True,
                    "sensitive_column": "public_data"
                },
                "size": {
                    "column_type": "number",
                    "title": _("Size"),
                    "width": 170,
                    "sort_column": "size_data",
                    "sensitive_column": "public_data"
                },
                "quality": {
                    "column_type": "number",
                    "title": _("Quality"),
                    "width": 160,
                    "sort_column": "bitrate_data",
                    "sensitive_column": "public_data",
                    "tooltip_callback": self.on_quality_tooltip
                },
                "length": {
                    "column_type": "number",
                    "title": _("Duration"),
                    "width": 100,
                    "sort_column": "length_data",
                    "sensitive_column": "public_data"
                },

                # Hidden data columns
                "speed_data": {"data_type": GObject.TYPE_UINT},
                "in_queue_data": {"data_type": GObject.TYPE_UINT},
                "size_data": {"data_type": GObject.TYPE_UINT64},
                "bitrate_data": {"data_type": GObject.TYPE_UINT},
                "length_data": {"data_type": GObject.TYPE_UINT},
                "public_data": {"data_type": GObject.TYPE_BOOLEAN},
                "file_data": {"data_type": GObject.TYPE_PYOBJECT},
                "id_data": {
                    "data_type": GObject.TYPE_INT,
                    "default_sort_type": "ascending",
                    "iterator_key": True
                }
            }
        )

        self.sd_summary_label = None
        self.sd_chips = {}
        self.sd_chips_box = None
        self.sd_quick_chips = []
        self.sd_updating_chips = False
        self.sd_extra_filters = {"sd_hires": False, "sd_hide_owned": False}
        self.sd_held_rows = []
        self.sd_holding = False
        self.sd_hold_timer_id = None
        self.sd_new_results_revealer = None
        self.sd_new_results_button = None

        self.sd_people = {}

        if self.sd_albums:
            self.tree_view.group_row_class = "sd-group-row"
            self.tree_view.default_sort_callback = self.compare_result_groups

            # "214 results · 38 users" on the right, instead of the counter on the left
            self.results_button.get_parent().set_visible(False)
            self.expand_button.set_visible(False)
            self.sd_summary_label = Gtk.Label(hexpand=True, xalign=1)
            add_css_class(self.sd_summary_label, "sd-toolbar-summary")
            self.add_wish_button.get_parent().insert_child_after(
                self.sd_summary_label, self.results_button.get_parent())

            # «Filters» lives next to the search field (W-Cerca)
            self.filters_button.set_visible(False)

            # A thin line between «214 results · 38 users» and «Save as Wish», as in W-Cerca
            summary_separator = Gtk.Separator(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER)
            add_css_class(summary_separator, "sd-summary-sep")
            self.add_wish_button.get_parent().insert_child_after(summary_separator, self.sd_summary_label)
            self._create_filter_chips()
            self._create_new_results_pill()

        # Popup menus
        self.popup_menu_users = UserPopupMenu(self.window.application, tab_name="search")

        self.popup_menu_copy = PopupMenu(self.window.application)
        self.popup_menu_copy.add_items(
            ("#" + _("Copy File Path"), self.on_copy_file_path),
            ("#" + _("Copy File URL"), self.on_copy_file_url),
            ("#" + _("Copy Folder URL"), self.on_copy_folder_url)
        )

        self.popup_menu = FilePopupMenu(
            self.window.application, parent=self.tree_view.widget, callback=self.on_popup_menu
        )
        if SOULDIGGER_THEME_ENABLED:
            # The menu of the W-Cerca mockup (D-297)
            self.popup_menu.add_items(
                ("#" + "download_files", self.on_download_files),
                ("#" + "download_folders", self.on_download_folders),
                ("#" + "download_files_to", self.on_download_files_to),
                ("", None),
                ("#" + _("Browse Their Folders"), self.on_browse_folder),
                ("#" + _("Copy Link"), self.on_copy_file_url),
                # The person's menu, the same everywhere (D-332), in «name ›» (see populate_popup_menu_users)
                ("@", self.popup_menu_users)
            )
            self.popup_menu.update_model()
            self.popup_menu.set_accel_label("download_files", "Return")
        else:
            self.popup_menu.add_items(
                ("#" + "download_files", self.on_download_files),
                ("#" + "download_files_to", self.on_download_files_to),
                ("#" + "download_folders", self.on_download_folders),
                ("", None),
                ("#" + _("F_ile Properties"), self.on_file_properties),
                ("", None),
                ("#" + _("View User _Profile"), self.on_user_profile),
                ("#" + _("_Browse Folder"), self.on_browse_folder),
                ("", None),
                (">" + _("_Copy"), self.popup_menu_copy),
                (">" + _("User Actions"), self.popup_menu_users)
            )

        self.tab_menu = PopupMenu(self.window.application)
        self.tab_menu.add_items(
            ("#" + _("Edit…"), self.on_edit_search),
            ("#" + _("Search _Again"), self.on_search_again),
            ("#" + _("Copy Search Term"), self.on_copy_search_term),
            ("", None),
            ("#" + _("Close All Tabs…"), self.on_close_all_tabs),
            ("#" + _("_Close Tab"), self.on_close)
        )

        self.popup_menus = (
            self.popup_menu, self.popup_menu_users, self.popup_menu_copy, self.tab_menu
        )

        # Key bindings
        for widget in (self.container, self.tree_view.widget):
            Accelerator("<Primary>f", widget, self.on_show_filter_bar_accelerator)

        Accelerator("Escape", self.filters_container, self.on_close_filter_bar_accelerator)
        Accelerator("<Alt>Return", self.tree_view.widget, self.on_file_properties_accelerator)

        # Grouping
        self.expanding = False
        self.expand_mode = config.sections["searches"]["expand_results"]
        self.expand_button.set_active(self.expand_mode != "none")
        self.expand_button.connect("toggled", self.on_toggle_expand_all)
        self.update_expand_state()

        menu = create_grouping_menu(self.window, config.sections["searches"]["group_searches"], self.on_toggle_grouping)
        self.grouping_button.set_menu_model(menu)

        if GTK_API_VERSION >= 4:
            inner_button = next(iter(self.grouping_button))
            add_css_class(widget=inner_button, css_class="image-button")

        # Workaround for GTK bug where clicks stop working after clicking inside popover once
        if GTK_API_VERSION >= 4 and os.environ.get("GDK_BACKEND") == "broadway":
            popover = list(self.grouping_button)[-1]
            popover.set_has_arrow(False)

        # Filter button widgets
        self.filter_buttons = {
            "filterslot": self.filter_slot_available_button,
            "filterpublic": self.filter_public_files_button
        }

        # Filter combobox widgets
        self.filter_comboboxes = {
            "filterin": self.filter_include_combobox,
            "filterout": self.filter_exclude_combobox,
            "filtersize": self.filter_file_size_combobox,
            "filterbr": self.filter_bitrate_combobox,
            "filtercc": self.filter_country_combobox,
            "filtertype": self.filter_file_type_combobox,
            "filterlength": self.filter_length_combobox
        }

        # Filter text entry widgets
        for filter_id, combobox in self.filter_comboboxes.items():
            combobox.entry.filter_id = filter_id

            buffer = combobox.entry.get_buffer()
            buffer.connect_after("deleted-text", self.on_filter_entry_deleted_text)

            if GTK_API_VERSION == 3:
                add_css_class(combobox.dropdown, "dropdown-scrollbar")

        self.filter_public_files_button.set_visible(config.sections["searches"]["private_search_results"])
        self.filters_button.set_active(config.sections["searches"]["filters_visible"])
        self.store_filters_button.set_visible(core.search.is_wish(self.text))
        self.populate_filter_history()
        self.populate_default_filters()

        # Wishlist
        self.update_wish_button()

    def clear(self):
        self.clear_model(stored_results=True)

    def _create_filter_chips(self):
        """One-click filters of the mockup (D-060). Most fill in the result filters
        of Nicotine+; «FLAC 24 bits» and «Hide What I Have» are Souldigger's own."""

        self.sd_chips_box = chips_box = Gtk.Box(spacing=8, valign=Gtk.Align.CENTER)
        add_css_class(chips_box, "sd-filter-chips")

        for chip_id, label in (
            ("flac", _("FLAC")),
            ("mp3_320", _("MP3 320")),
            ("free_slot", _("Free Slot")),
            ("hide_owned", _("Hide What I Have")),
            ("flac_24", _("FLAC 24 bits"))
        ):
            chip = Gtk.ToggleButton(label=label)
            add_css_class(chip, "sd-chip")
            chip.connect("toggled", self.on_filter_chip_toggled, chip_id)
            chips_box.append(chip)
            self.sd_chips[chip_id] = chip

        chips_row = self.add_wish_button.get_parent()
        chips_row.prepend(chips_box)

        # Same 12 px from the edge as the list below (PC test M5)
        chips_row.set_margin_start(12)
        chips_row.set_margin_end(12)
        self.update_quick_filter_chips()

        # In the filters panel: keep these filters as a chip
        save_button = Gtk.Button(
            label=_("Save as Quick Filter"), valign=Gtk.Align.START, tooltip_text=_("Add a chip with these filters"))
        add_css_class(save_button, "flat")
        save_button.connect("clicked", self.on_save_quick_filter)
        self.clear_undo_filters_button.get_parent().append(save_button)

    def on_filter_chip_toggled(self, chip, chip_id):

        if self.sd_updating_chips:
            return

        self.sd_updating_chips = True
        active = chip.get_active()

        if chip_id == "free_slot":
            self.filter_slot_available_button.set_active(active)

        elif chip_id == "hide_owned":
            self.sd_extra_filters["sd_hide_owned"] = active

        else:
            # FLAC, MP3 320 and FLAC 24 bits go one at a time
            for other_id in ("flac", "mp3_320", "flac_24"):
                if other_id != chip_id and active:
                    self.sd_chips[other_id].set_active(False)

            file_type = bitrate = ""

            if active and chip_id in {"flac", "flac_24"}:
                file_type = "flac"

            elif active:
                file_type = "mp3"
                bitrate = ">=320"

            self.sd_extra_filters["sd_hires"] = active and chip_id == "flac_24"
            self.filter_file_type_combobox.set_text(file_type)
            self.filter_bitrate_combobox.set_text(bitrate)

        self.sd_updating_chips = False
        self.on_refilter()

    def sync_filter_chips(self):
        """The chips show what the filters do, also when they're changed by hand."""

        if not self.sd_chips:
            return

        file_type = self.filters.get("filtertype", (None, ""))[1]
        bitrate = self.filters.get("filterbr", (None, ""))[1]
        hires = self.sd_extra_filters["sd_hires"]
        states = {
            "flac": file_type == "flac" and not bitrate and not hires,
            "flac_24": file_type == "flac" and hires,
            "mp3_320": file_type == "mp3" and bitrate == ">=320",
            "free_slot": bool(self.filters.get("filterslot", (False, False))[1]),
            "hide_owned": self.sd_extra_filters["sd_hide_owned"]
        }
        self.sd_updating_chips = True

        for chip_id, active in states.items():
            self.sd_chips[chip_id].set_active(active)

        current = self._get_quick_filter_values()

        for chip, values in self.sd_quick_chips:
            chip.set_active(values == current)

        self.sd_updating_chips = False

    # «Save as Quick Filter» (D-060) #

    def _get_quick_filter_values(self):
        """The filters as they are now, in a form that can be saved."""

        values = {filter_id: h_value for filter_id, (_value, h_value) in self.filters.items() if h_value}
        return values

    @staticmethod
    def _get_quick_filter_name(values):
        """A short name for the chip: "MP3 320 · Free Slot", "FLAC 24 bits · -live"."""

        parts = []
        file_type = str(values.get("filtertype", ""))
        bitrate = str(values.get("filterbr", ""))

        if file_type.lower() == "mp3" and bitrate == ">=320":
            parts.append(_("MP3 320"))
            bitrate = ""

        elif file_type:
            parts.append(file_type.upper())

        if values.get("sd_hires"):
            parts.append(_("24 bits"))

        if bitrate:
            parts.append(_("%s kbps") % bitrate)

        for filter_id in ("filtersize", "filterlength", "filtercc"):
            if values.get(filter_id):
                parts.append(str(values[filter_id]))

        if values.get("filterin"):
            parts.append("+" + str(values["filterin"]))

        if values.get("filterout"):
            parts.append("-" + str(values["filterout"]))

        for filter_id, label in (
            ("filterslot", _("Free Slot")),
            ("filterpublic", _("Public")),
            ("sd_hide_owned", _("Not Mine"))
        ):
            if values.get(filter_id):
                parts.append(label)

        return " · ".join(parts)

    def update_quick_filter_chips(self):

        if self.sd_chips_box is None:
            return

        for chip, _values in self.sd_quick_chips:
            self.sd_chips_box.remove(chip)

        self.sd_quick_chips.clear()

        for values in config.sections["searches"]["sd_quick_filters"]:
            chip = Gtk.ToggleButton(label=self._get_quick_filter_name(values), tooltip_text=_("Right-click to remove"))
            add_css_class(chip, "sd-chip")
            chip.connect("toggled", self.on_quick_filter_toggled, values)

            remove_gesture = Gtk.GestureClick(button=Gdk.BUTTON_SECONDARY)
            remove_gesture.connect("pressed", self.on_remove_quick_filter, values)
            chip.add_controller(remove_gesture)

            self.sd_chips_box.append(chip)
            self.sd_quick_chips.append((chip, values))

    def on_quick_filter_toggled(self, chip, values):

        if self.sd_updating_chips:
            return

        filters = dict(self.FILTERS_EMPTY)

        if chip.get_active():
            for filter_id, h_value in values.items():
                filters[filter_id] = (None, h_value)

        self.set_filters(filters)

    def on_remove_quick_filter(self, _gesture, _num_pressed, _pos_x, _pos_y, values):

        quick_filters = config.sections["searches"]["sd_quick_filters"]

        if values in quick_filters:
            quick_filters.remove(values)
            config.write_configuration()

        for page in self.searches.pages.values():
            page.update_quick_filter_chips()

    def on_save_quick_filter(self, *_args):

        values = self._get_quick_filter_values()
        quick_filters = config.sections["searches"]["sd_quick_filters"]

        if not values or values in quick_filters:
            return

        quick_filters.append(values)
        config.write_configuration()

        for page in self.searches.pages.values():
            page.update_quick_filter_chips()

        self.sync_filter_chips()

    def get_album_column_overrides(self):
        """Columns of the mockup, in order: File, Size, Quality, Queue · speed."""

        hidden = {"default_visible": False}
        return {
            # Locked files are not greyed out: they have their "Request Access" button
            "filename": {"title": _("File"), "expander_column": True, "use_markup": True, "position": 0,
                         "text_callback": self.get_album_title_text, "sensitive_column": None,
                         "tag_callback": self._get_owned_tag, "tag_classes": ("sd-cell-tag-accent",)},
            "size": {"position": 1, "width": 90, "sensitive_column": None},
            "quality": {"column_type": "text", "position": 2, "width": 170, "use_markup": True,
                        "text_callback": self.get_quality_text, "sensitive_column": None,
                        "header_info": _("What the other person's program says about the file. A FLAC can be an "
                                         "MP3 in disguise: when the download finishes, Souldigger can check it and "
                                         "mark it «FLAC checked» or «FLAC suspect».")},
            "speed": {"column_type": "text", "title": _("Queue · Speed"), "position": 3, "width": 170,
                      "text_callback": self.get_queue_speed_text, "sensitive_column": None},
            "row_action": {"virtual": True, "column_type": "button", "title": "", "hide_header": True,
                           "position": 4, "width": 130, "label_callback": self.get_row_action,
                           "click_callback": self.on_row_action,
                           "css_classes": ("sd-row-download", "sd-row-request")},
            "user": hidden,
            "country": hidden,
            "in_queue": hidden,
            "private": hidden,
            "folder": hidden,
            "file_type": hidden,
            "downloading": hidden,
            "length": hidden
        }

    def get_album_title_text(self, tree_view, row):
        """File rows: the file name. Folder rows: user, country and folder, as in the mockup.
        People you banned: at the end, dimmed, with «you banned them» (D-067)."""

        filename = tree_view.get_row_value(row, "filename")
        username = tree_view.get_row_value(row, "user")
        is_banned = bool(username) and self.get_person_order(username)[0]

        if filename:
            text = escape_markup(filename, quote=False)
            return f"<span alpha='45%'>{text}</span>" if is_banned else text

        file_data = tree_view.get_row_value(row, "file_data")
        folder_path = file_data.path if file_data is not None else ""

        if folder_path.startswith("@@"):
            # Nicotine+ and Souldigger send «@@shareid\folder»: the id means nothing to people (PC test)
            folder_path = folder_path.partition("\\")[2]

        country_code = (tree_view.get_row_value(row, "country") or "").rpartition("-")[2].upper()
        details = "   ".join(part for part in (country_code if country_code != "XX" else "", folder_path) if part)
        text = (f"<span weight='600'>{escape_markup(username, quote=False)}</span>"
                f"    <span alpha='60%'>{escape_markup(details, quote=False)}</span>")

        if is_banned:
            # Outside the f-string: inside one, the text didn't reach the translations and stayed in English
            banned_text = escape_markup(_("you banned them"), quote=False)
            text = (f"<span alpha='45%'><span weight='600'>{escape_markup(username, quote=False)}</span>"
                    f"   <span size='small'>{banned_text}</span>"
                    f"    {escape_markup(details, quote=False)}</span>")

        return text

    @staticmethod
    def get_row_action(tree_view, row):
        """Button inside a file row, as in the mockup: Download (on hover), or Request
        Access for locked files (downloading one is what sends the request)."""

        if not tree_view.get_row_value(row, "filename"):
            return "", None

        if not tree_view.get_row_value(row, "public_data"):
            return _("Request Access"), "sd-row-request"

        # A button with ↓ and a border, as in the mockup (PC review of 2f251d1, R9: it read as plain text)
        return _("Download"), "sd-row-download", "sd-arrow-download-symbolic"

    def on_row_action(self, _tree_view, row):

        self.selected_results.clear()
        self.selected_users.clear()
        self.select_result(row)
        self.on_download_files()

    @staticmethod
    def get_quality_text(tree_view, row):

        filename = tree_view.get_row_value(row, "filename")
        file_data = tree_view.get_row_value(row, "file_data")

        if not filename or file_data is None:
            return ""

        return format_quality(filename, file_data.attributes, markup=True)

    @staticmethod
    def get_queue_speed_text(tree_view, row):
        """"Free · 1.4 MiB/s" or "2 queued · 600 KiB/s", only on file rows."""

        if not tree_view.get_row_value(row, "filename"):
            # Folder rows: «shares 12,480 files», when we know it (W-Cerca)
            watched_user = core.users.watched.get(tree_view.get_row_value(row, "user"))
            num_files = watched_user.stats.num_files if watched_user is not None else 0

            if not num_files:
                return ""

            return ngettext("shares %(num)s file", "shares %(num)s files", num_files) % {
                "num": humanize(num_files)}

        num_queued = tree_view.get_row_value(row, "in_queue_data")
        speed = tree_view.get_row_value(row, "speed")
        queue_text = _("Free") if not num_queued else _("%s queued") % humanize(num_queued)

        return " · ".join(part for part in (queue_text, speed) if part)

    def destroy(self):

        if self.sd_hold_timer_id is not None:
            GLib.source_remove(self.sd_hold_timer_id)
            self.sd_hold_timer_id = None

        for menu in self.popup_menus:
            menu.destroy()

        for combobox in self.filter_comboboxes.values():
            combobox.destroy()

        self.info_bar.destroy()
        self.tree_view.destroy()
        self.window.update_title()
        self.__dict__.clear()

    def set_label(self, label):
        self.tab_menu.set_parent(label)

    def update_filter_widgets(self):

        self.update_result_filters_label()
        self.store_filters_button.set_sensitive(True)

        if self.filters_undo == self.FILTERS_EMPTY:
            tooltip_text = _("Clear Filters")
            icon_name = "edit-clear-symbolic"
        else:
            tooltip_text = _("Restore Filters")
            icon_name = "edit-undo-symbolic"

        if self.clear_undo_filters_icon.get_icon_name() == icon_name:
            return

        icon_args = (Gtk.IconSize.BUTTON,) if GTK_API_VERSION == 3 else ()  # pylint: disable=no-member
        self.clear_undo_filters_button.set_tooltip_text(tooltip_text)
        self.clear_undo_filters_icon.set_from_icon_name(icon_name, *icon_args)

    def populate_filter_history(self):

        for filter_id, widget in self.filter_comboboxes.items():
            widget.freeze()
            widget.clear()

            presets = self.FILTER_PRESETS.get(filter_id)
            filter_history = config.sections["searches"][filter_id]

            if presets:
                for index, value in enumerate(presets):
                    widget.append(value, item_id=f"preset_{index}")

                if filter_history:
                    widget.append("")  # Separator

            for value in islice(filter_history, core.search.RESULT_FILTER_HISTORY_LIMIT):
                widget.append(value)

            widget.unfreeze()

    def populate_default_filters(self):

        sfilter = []

        if config.sections["searches"]["enablefilters"]:
            sfilter = config.sections["searches"]["defilter"]

        if self.mode == SearchMode.WISHLIST:
            search = core.search.wishlist.get(self.text)

            if search is not None and search.active_filters is not None:
                sfilter = search.active_filters.serialize()

        if not sfilter:
            return

        num_filters = len(sfilter)
        stored_filters = self.FILTERS_EMPTY.copy()

        # Convert from list to dict
        for i, filter_id in enumerate(stored_filters):
            if i >= num_filters:
                break

            if filter_id in self.filter_buttons:
                stored_filters[filter_id] = (False, bool(sfilter[i]))

            elif filter_id in self.filter_comboboxes:
                stored_filters[filter_id] = (None, str(sfilter[i]))

        self.set_filters(stored_filters)

    def set_filters(self, stored_filters):
        """Recall result filter values from a dict."""

        self.populating_filters = True

        for filter_id, button in self.filter_buttons.items():
            _value, h_value = stored_filters.get(filter_id, (False, False))
            button.set_active(h_value)

        for filter_id, combobox in self.filter_comboboxes.items():
            _value, h_value = stored_filters.get(filter_id, (None, ""))
            combobox.set_text(h_value)

        for filter_id in self.SOULDIGGER_FILTERS:
            self.sd_extra_filters[filter_id] = bool(stored_filters.get(filter_id, (False, False))[1])

        self.populating_filters = False

        self.on_refilter()

    def update_wish_filters(self):
        self.populate_default_filters()
        self.store_filters_button.set_sensitive(False)

    def search_failed(self, is_offline=False):
        if is_offline:
            self.info_bar.show_error_message(_("Cannot search for files shared by other users, since you are offline"))

    def add_result_list(self, result_list, username, country_code, num_queued_uploads, upload_speed, h_upload_speed,
                        h_num_queued_uploads, is_private=False):
        """Adds a list of search results to the treeview.

        Lists can either contain publicly or privately shared files.
        """

        update_ui = False
        search = core.search.searches[self.token]
        dummy_row_id = 0

        # For performance reasons, we prepend rows to our treeview. Since we reverse the result
        # lists before inserting the rows, we need to decrement the new row ids to preserve the
        # correct sort order. We don't know how many folder parent rows will be added yet (if
        # any), so set the end row id to the maximum possible number of new rows.
        end_row_id = self.row_id = self.row_id + (len(result_list) * 2) + 1

        for file_data in reversed(result_list):
            if self.num_results_found >= config.sections["searches"]["max_displayed_results"]:
                break

            file_path = file_data.path
            file_path_lower = file_path.lower()

            if any(word in file_path_lower for word in search.excluded_words):
                # Filter out results with filtered words (e.g. nicotine -music)
                log.add_debug(("Filtered out excluded search result %s from user %s for "
                               'search term "%s"'), (file_path, username, self.text))
                continue

            if not all(word in file_path_lower for word in search.included_words):
                # Certain users may send us wrong results, filter out such ones
                continue

            self.num_results_found += 1
            file_path_split = file_path.split("\\")

            if config.sections["ui"]["reverse_file_paths"]:
                # Reverse file path, file name is the first item. next() retrieves the name and removes
                # it from the iterator.
                file_path_split = reversed(file_path_split)
                name = next(file_path_split)

            else:
                # Regular file path, file name is the last item. Retrieve it and remove it from the list.
                name = file_path_split.pop()

            # Join the resulting items into a folder path
            folder_path = "\\".join(file_path_split)

            file_attributes = file_data.attributes
            size = file_data.size
            h_size = human_size(size, config.sections["ui"]["file_size_unit"])
            h_quality, bitrate, h_length, length = file_attributes.parse_quality_length(size)
            private_icon_name = "changes-prevent-symbolic" if is_private else ""
            downloading_icon_name = ""

            is_result_visible = self.append(
                [
                    username,
                    get_flag_icon_name(country_code),
                    h_upload_speed,
                    h_num_queued_uploads,
                    private_icon_name,
                    folder_path,
                    get_file_type_icon_name(name),
                    name,
                    downloading_icon_name,
                    h_size,
                    h_quality,
                    h_length,
                    upload_speed,
                    num_queued_uploads,
                    size,
                    bitrate,
                    length,
                    not is_private,
                    SearchResultFile(file_path, file_attributes),
                    dummy_row_id
                ]
            )

            if is_result_visible:
                update_ui = True

        self.row_id = end_row_id + 1
        return update_ui

    def file_search_response(self, msg):

        username = msg.username

        if username in self.users:
            return

        self.initialized = True

        country_code = (
            core.network_filter.get_country_code(msg.addr.ip)
            or core.users.countries.get(username)
        )

        if msg.slot_available:
            num_queued_uploads = 0
            h_num_queued_uploads = ""
        else:
            num_queued_uploads = msg.num_queued_uploads or 1  # Ensure value is always >= 1
            h_num_queued_uploads = humanize(num_queued_uploads)

        h_upload_speed = ""
        upload_speed = msg.upload_speed or 0

        if upload_speed > 0:
            h_upload_speed = human_speed(upload_speed)

        update_ui_private = False

        if msg.private_files and config.sections["searches"]["private_search_results"]:
            update_ui_private = self.add_result_list(
                msg.private_files, username, country_code, num_queued_uploads, upload_speed, h_upload_speed,
                h_num_queued_uploads, is_private=True
            )

        update_ui = self.add_result_list(
            msg.public_files, username, country_code, num_queued_uploads, upload_speed, h_upload_speed,
            h_num_queued_uploads) or update_ui_private

        if update_ui:
            # If this search wasn't initiated by us (e.g. wishlist), and the results aren't spoofed, show tab
            is_wish = (self.mode == SearchMode.WISHLIST)

            if not self.show_page:
                self.searches.create_page(self.token, self.text)
                self.show_page = True

            tab_changed = self.searches.request_tab_changed(self.container, is_important=is_wish)

            if tab_changed and is_wish:
                self.window.update_title()

                if config.sections["notifications"]["notification_popup_wish"]:
                    core.notifications.show_search_notification(
                        str(self.token), self.text,
                        title=_("Wishlist Results Found")
                    )

        # Update number of results, even if they are all filtered
        self.update_result_counter()

    def append(self, row):

        self.all_data.append(row)

        if not self.check_filter(row):
            return False

        if self.sd_holding:
            # Late results wait, so that the list doesn't move under you (D-063)
            self.sd_held_rows.append(row)
            self._update_new_results_pill()
            return True

        self.add_row_to_model(row)
        self._start_holding_soon()
        return True

    # Default order (D-065, D-067) #

    def get_person_order(self, username):
        """(banned, -stars) for a user, looked up once per search."""

        order = self.sd_people.get(username)

        if order is not None:
            return order

        is_banned = core.network_filter is not None and core.network_filter.is_user_banned(username)
        stars = 0
        souldigger = getattr(core, "souldigger", None)

        if souldigger is not None and souldigger.db is not None and souldigger.db.is_open:
            if souldigger.db.get_ban(username) is not None:
                is_banned = True

            person = souldigger.db.get_person(username)

            if person is not None and person["stars"]:
                stars = person["stars"]

        self.sd_people[username] = order = (int(is_banned), -stars)
        return order

    def compare_result_groups(self, row_a, row_b):
        """Folders of results: who will download sooner first (free slot, shorter
        queue, faster), private stars break ties, banned people last (D-065, D-067).
        Files inside a folder keep their order."""

        if row_a.parent is not None or row_b.parent is not None:
            return 0

        view = self.tree_view
        keys = []

        for row in (row_a, row_b):
            username = view.get_row_value(row, "user")
            banned, stars = self.get_person_order(username)
            keys.append((banned, view.get_row_value(row, "in_queue_data"), -view.get_row_value(row, "speed_data"),
                         stars))

        return (keys[0] > keys[1]) - (keys[0] < keys[1])

    # Late results: «Show N new results» (D-063) #

    HOLD_AFTER_SECONDS = 3

    def _create_new_results_pill(self):

        self.sd_new_results_button = Gtk.Button(halign=Gtk.Align.CENTER)
        add_css_class(self.sd_new_results_button, "sd-new-results")
        self.sd_new_results_button.connect("clicked", self.on_show_new_results)

        self.sd_new_results_revealer = Gtk.Revealer(
            child=self.sd_new_results_button, reveal_child=False,
            transition_type=Gtk.RevealerTransitionType.SLIDE_DOWN)
        list_box = self.tree_container.get_parent()
        list_box.get_parent().insert_child_after(self.sd_new_results_revealer, list_box.get_prev_sibling())

        # Once you scroll the results, new ones wait
        self.tree_container.get_vadjustment().connect("value-changed", self.on_results_scrolled)

    def _start_holding_soon(self):
        """The first results go in straight away; a few seconds later, new ones wait."""

        if self.sd_new_results_revealer is None or self.sd_hold_timer_id is not None or self.sd_holding:
            return

        self.sd_hold_timer_id = GLib.timeout_add_seconds(self.HOLD_AFTER_SECONDS, self._on_start_holding)

    def _on_start_holding(self):

        self.sd_hold_timer_id = None
        self.sd_holding = True
        return False

    def on_results_scrolled(self, adjustment):

        if adjustment.get_value() > 0 and self.num_results_visible:
            self.sd_holding = True

    def _update_new_results_pill(self):

        if self.sd_new_results_revealer is None:
            return

        num_held = len(self.sd_held_rows)

        if num_held:
            self.sd_new_results_button.set_label(
                "↑  " + (_("Show 1 new result") if num_held == 1
                         else _("Show %(num)s new results") % {"num": humanize(num_held)}))

        self.sd_new_results_revealer.set_reveal_child(bool(num_held))

    def on_show_new_results(self, *_args):

        held_rows = self.sd_held_rows
        self.sd_held_rows = []
        self.tree_view.freeze()

        for row in held_rows:
            if self.check_filter(row):
                self.add_row_to_model(row)

        self.tree_view.unfreeze()
        self.update_result_counter()
        self._update_new_results_pill()
        self.tree_container.get_vadjustment().set_value(0)

    def add_row_to_model(self, row):

        (username, flag, h_upload_speed, h_num_queued_uploads, private_icon_name, h_folder_path, _unused, _unused,
            _unused, _unused, _unused, _unused, upload_speed, num_queued_uploads, _unused, _unused, _unused,
            is_public, file_data, _unused) = row

        expand_allowed = self.initialized
        expand_user = False
        expand_folder = False
        parent_iterator = None
        user_child_iterators = None
        user_folder_child_iterators = None

        if self.grouping_mode != "ungrouped":
            # Group by folder or user

            empty_int = 0
            empty_str = ""

            if username not in self.users and self.sd_albums:
                # Folder rows carry the user, there is no user row
                self.users[username] = (None, deque())

            elif username not in self.users:
                iterator = self.tree_view.add_row(
                    [
                        username,
                        flag,
                        h_upload_speed,
                        h_num_queued_uploads,
                        empty_str,
                        empty_str,
                        empty_str,
                        empty_str,
                        empty_str,
                        empty_str,
                        empty_str,
                        empty_str,
                        upload_speed,
                        num_queued_uploads,
                        empty_int,
                        empty_int,
                        empty_int,
                        is_public,
                        None,
                        self.row_id
                    ], select_row=False
                )

                if expand_allowed:
                    expand_user = self.grouping_mode == "folder_grouping" or self.expand_mode != "none"

                self.row_id -= 1
                self.users[username] = (iterator, deque())

            user_iterator, user_child_iterators = self.users[username]

            if self.grouping_mode == "folder_grouping":
                # Group by folder

                folder_path = file_data.path.rpartition("\\")[0]
                user_folder_path = username + folder_path

                if user_folder_path not in self.folders:
                    iterator = self.tree_view.add_row(
                        [
                            username,
                            flag,
                            h_upload_speed,
                            h_num_queued_uploads,
                            private_icon_name,
                            h_folder_path,
                            empty_str,
                            empty_str,
                            empty_str,
                            empty_str,
                            empty_str,
                            empty_str,
                            upload_speed,
                            num_queued_uploads,
                            empty_int,
                            empty_int,
                            empty_int,
                            is_public,
                            SearchResultFile(folder_path),
                            self.row_id
                        ], select_row=False, parent_iterator=user_iterator
                    )
                    user_child_iterators.append(iterator)

                    if self.sd_albums:
                        expand_folder = expand_allowed and self.expand_mode != "none"
                    else:
                        expand_folder = expand_allowed and self.expand_mode == "all"
                    self.row_id -= 1
                    self.folders[user_folder_path] = (iterator, deque())

                row = row[:]
                row[4] = row[5] = ""  # Folder not visible for file row if "group by folder" is enabled

                user_folder_iterator, user_folder_child_iterators = self.folders[user_folder_path]
                parent_iterator = user_folder_iterator

            else:
                parent_iterator = user_iterator

        else:
            if username not in self.users:
                self.users[username] = (None, deque())

            user_iterator, user_child_iterators = self.users[username]

        row[19] = self.row_id
        iterator = self.tree_view.add_row(row, select_row=False, parent_iterator=parent_iterator)
        self.row_id -= 1

        if user_folder_child_iterators is not None:
            user_folder_child_iterators.appendleft(iterator)
        else:
            user_child_iterators.appendleft(iterator)

        if expand_user and user_iterator is not None:
            self.tree_view.expand_row(user_iterator)

        if expand_folder:
            self.tree_view.expand_row(user_folder_iterator)

        self.num_results_visible += 1
        return iterator

    # Result Filters #

    def add_filter_history_item(self, filter_id, value):

        combobox = self.filter_comboboxes[filter_id]
        position = len(self.FILTER_PRESETS.get(filter_id, ()))

        combobox.freeze()

        if position:
            # Separator item
            if position == combobox.get_num_items():
                combobox.append("")

            position += 1

        num_items_limit = core.search.RESULT_FILTER_HISTORY_LIMIT + position

        combobox.remove_id(value)
        combobox.insert(position=position, item=value)

        while combobox.get_num_items() > num_items_limit:
            combobox.remove_pos(-1)

        combobox.unfreeze()

    def push_history(self, filter_id, value):

        if not value:
            return

        history = config.sections["searches"].get(filter_id)

        if history is None:
            # Button filters do not store history
            return

        if history and history[0] == value:
            # Most recent item selected, nothing to do
            return

        if value in history:
            history.remove(value)

        elif len(history) >= core.search.RESULT_FILTER_HISTORY_LIMIT:
            del history[-1]

        history.insert(0, value)
        config.write_configuration()

        self.searches.add_filter_history_item(filter_id, value)

    @staticmethod
    def _split_operator(condition):
        """Returns (operation, digit)"""

        operators = {
            "<": operator.lt,
            "<=": operator.le,
            "==": operator.eq,
            "!=": operator.ne,
            ">=": operator.ge,
            ">": operator.gt
        }

        if condition.startswith((">=", "<=", "==", "!=")):
            return operators.get(condition[:2]), condition[2:]

        if condition.startswith((">", "<")):
            return operators.get(condition[:1]), condition[1:]

        if condition.startswith(("=", "!")):
            return operators.get(condition[:1] + "="), condition[1:]

        return operator.ge, condition

    def check_digit(self, result_filter, value, file_size=False):
        """Check if any conditions in result_filter match value."""

        allowed = blocked = False

        for condition in result_filter:
            operation, digit = self._split_operator(condition)

            if file_size:
                digit, factor = factorize(digit)

                if digit is None:
                    # Invalid Size unit
                    continue

                # Exact match unlikely, approximate to within +/- 0.1 MiB (or 1 MiB if over 100 MiB)
                adjust = factor / 8 if factor > 1024 and digit < 104857600 else factor  # TODO: GiB

            else:
                adjust = 0

                try:
                    # Bitrate in Kb/s or Duration in seconds
                    digit = int(digit)
                except ValueError:
                    if ":" not in digit:
                        # Invalid syntax
                        continue

                    try:
                        # Duration: Convert string from HH:MM:SS or MM:SS into Seconds as integer
                        digit = sum(x * int(t) for x, t in zip([1, 60, 3600], reversed(digit.split(":"))))
                    except ValueError:
                        # Invalid Duration unit
                        continue

            if (digit - adjust) <= value <= (digit + adjust):
                if operation is operator.eq:
                    return True

                if operation is operator.ne:
                    return False

            if value and operation(value, digit) and not blocked:
                allowed = True
                continue

            blocked = True

        return False if blocked else allowed

    @staticmethod
    def check_country(result_filter, value):

        allowed = False

        for country_code in result_filter:
            if country_code == value:
                allowed = True

            elif country_code.startswith("!") and country_code[1:] != value:
                allowed = True

            elif country_code.startswith("!") and country_code[1:] == value:
                return False

        return allowed

    @staticmethod
    def check_file_type(result_filter, value):

        allowed = False
        found_inclusive = False

        for ext in result_filter:
            exclude_ext = None

            if ext.startswith("!"):
                exclude_ext = ext[1:]

                if not exclude_ext.startswith("."):
                    exclude_ext = "." + exclude_ext

            elif not ext.startswith("."):
                ext = "." + ext

            if ext.startswith("!") and value.endswith(exclude_ext):
                return False

            if not ext.startswith("!"):
                found_inclusive = True

                if value.endswith(ext):
                    allowed = True

        if not found_inclusive:
            allowed = True

        return allowed

    def check_filter(self, row):

        if self.num_enabled_filters <= 0:
            return True

        for filter_id, (filter_value, _h_filter_value) in self.filters.items():
            if not filter_value:
                continue

            if filter_id == "filtertype" and not self.check_file_type(filter_value, row[18].path.lower()):
                return False

            if filter_id == "filtercc" and not self.check_country(filter_value, row[1][-2:].upper()):
                return False

            if filter_id == "filterin" and not filter_value.search(row[18].path) and not filter_value.fullmatch(row[0]):
                return False

            if filter_id == "filterout" and (filter_value.search(row[18].path) or filter_value.fullmatch(row[0])):
                return False

            if filter_id == "filterslot" and row[13] > 0:
                return False

            if filter_id == "filtersize" and not self.check_digit(filter_value, row[14], file_size=True):
                return False

            if filter_id == "filterbr" and not self.check_digit(filter_value, row[15]):
                return False

            if filter_id == "filterlength" and not self.check_digit(filter_value, row[16]):
                return False

            if filter_id == "filterpublic" and not row[17]:
                return False

            if filter_id in self.SOULDIGGER_FILTERS and not self.check_souldigger_filter(filter_id, row[18], row[14]):
                return False

        return True

    def check_souldigger_filter(self, filter_id, file_data, size):

        if filter_id == "sd_hires":
            return file_data.attributes is not None and (file_data.attributes.bit_depth or 0) >= 24

        return self.get_owned_state(file_data, size) != OWNED

    @staticmethod
    def _get_owned_tag(tree_view, row):
        """«you have it» / «↑ better quality» next to a file's name, as a pill (D-061)."""

        if not tree_view.get_row_value(row, "filename"):
            return "", None

        owned_state = Search.get_owned_state(
            tree_view.get_row_value(row, "file_data"), tree_view.get_row_value(row, "size_data"))

        if owned_state == OWNED:
            return _("you have it"), None

        if owned_state == BETTER:
            return _("↑ better quality"), "sd-cell-tag-accent"

        return "", None

    @staticmethod
    def get_owned_state(file_data, size):
        """«You already have it» or «better quality» (D-061)."""

        if core.ownedfiles is None or file_data is None:
            return None

        return core.ownedfiles.check(file_data.path.rpartition("\\")[2], size, file_data.attributes)

    def update_result_filters_label(self):

        if self.sd_albums or SOULDIGGER_THEME_ENABLED:
            # As in the mockup: "Filters 2"
            label = _("_Filters")

            if self.num_enabled_filters > 0:
                label += f"  {self.num_enabled_filters}"

        elif self.num_enabled_filters > 0:
            label = _("_Result Filters [%d]") % self.num_enabled_filters
        else:
            label = _("_Result Filters")

        self.filters_label.set_label(label)

        if SOULDIGGER_THEME_ENABLED:
            filters_icon = self.filters_label.get_prev_sibling()

            if isinstance(filters_icon, Gtk.Image) and filters_icon.get_icon_name() != "sd-filter-symbolic":
                filters_icon.set_from_icon_name("sd-filter-symbolic")
                add_css_class(self.filters_button, "sd-wish-button")
        self.filters_button.set_tooltip_text(
            ngettext("%(num)s Filter Enabled", "%(num)s Filters Enabled", self.num_enabled_filters) % {
                "num": self.num_enabled_filters
            }
        )

        if SOULDIGGER_THEME_ENABLED:
            # The button next to the field does the job; this one only keeps the state
            self.filters_button.set_visible(False)
            self.searches.sd_update_filters_proxy()

    def clear_model(self, stored_results=False):

        self.initialized = False

        if stored_results:
            self.all_data.clear()
            self.num_results_found = 0

        self.users.clear()
        self.folders.clear()
        self.tree_view.clear()
        self.row_id = 0
        self.num_results_visible = 0

    def update_model(self):

        # For performance reasons, we prepend rows to our treeview. Since we reverse the result
        # lists before inserting the rows, we need to decrement the new row ids to preserve the
        # correct sort order. We don't know how many user/folder parent rows will be added yet (if
        # any), so set the end row id to the maximum possible number of new rows.
        end_row_id = self.row_id = self.row_id + len(self.all_data) * 3

        # Everything is shown again, the late results too
        self.sd_held_rows = []
        self._update_new_results_pill()
        self.tree_view.freeze()

        for row in self.all_data:
            if self.check_filter(row):
                row[8] = "folder-download-symbolic" if row[18].is_downloading else ""
                self.add_row_to_model(row)

        self.row_id = end_row_id + 1

        # Update number of results
        self.update_result_counter()

        self.tree_view.unfreeze()
        self.update_expand_state()

        self.initialized = True

    def update_wish_button(self):

        if self.mode not in {SearchMode.GLOBAL, SearchMode.WISHLIST}:
            self.add_wish_button.set_visible(False)
            return

        is_wish = core.search.is_wish(self.text)

        if not is_wish:
            icon_name = "list-add-symbolic"
            label = _("Add Wi_sh")

            add_css_class(self.filters_button, "flat")
            add_css_class(self.store_filters_button, "flat")
        else:
            icon_name = "list-remove-symbolic"
            label = _("Remove Wi_sh")

            remove_css_class(self.filters_button, "flat")
            remove_css_class(self.store_filters_button, "flat")

        if SOULDIGGER_THEME_ENABLED:
            # W-Cerca: a bordered button with a star, «Save as Wish» / «In Wishes» (accent)
            icon_name = "sd-star-symbolic"
            label = _("In Wishes") if is_wish else _("Save as Wish")
            remove_css_class(self.add_wish_button, "flat")
            add_css_class(self.add_wish_button, "sd-wish-button")

            if is_wish:
                add_css_class(self.add_wish_button, "sd-on")
            else:
                remove_css_class(self.add_wish_button, "sd-on")

        icon_args = (Gtk.IconSize.BUTTON,) if GTK_API_VERSION == 3 else ()  # pylint: disable=no-member
        self.add_wish_icon.set_from_icon_name(icon_name, *icon_args)
        self.add_wish_label.set_label(label)

        self.store_filters_button.set_visible(is_wish)

    def on_add_wish(self, *_args):

        if core.search.is_wish(self.text):
            core.search.remove_wish(self.text)
        else:
            core.search.add_wish(self.text)

    def on_store_filters(self, *_args):

        if not core.search.is_wish(self.text):
            return

        self.on_refilter()

        filters = []

        for _filter_value, h_filter_value in self.filters.values():
            filters.append(h_filter_value)

        core.search.set_custom_filters(self.text, *filters)

        self.store_filters_button.set_sensitive(False)

    def add_popup_menu_user(self, popup, username):

        popup.add_items(
            ("", None),
            ("#" + (_("Select All Their Results")
             if SOULDIGGER_THEME_ENABLED else _("Select User's Results")), self.on_select_user_results, username)
        )
        popup.update_model()
        popup.toggle_user_items()

    def populate_popup_menu_users(self):

        self.popup_menu_users.clear()

        if not self.selected_users:
            return

        # Multiple users, create submenus for some of them. In Souldigger, one person too: the file's
        # actions above, and the person's in «name ›» (Víctor, 12-12, on D-332)
        if len(self.selected_users) > 1 or SOULDIGGER_THEME_ENABLED:
            for username in islice(self.selected_users, 20):
                popup = UserPopupMenu(self.window.application, username=username, tab_name="search")
                self.add_popup_menu_user(popup, username)
                self.popup_menu_users.add_items((">" + username, popup))
                self.popup_menu_users.update_model()
            return

        # Single user, add items directly to "User Actions" submenu
        username = next(iter(self.selected_users), None)
        self.popup_menu_users.setup_user_menu(username)
        self.add_popup_menu_user(self.popup_menu_users, username)

    def on_close_filter_bar_accelerator(self, *_args):
        """Escape - hide filter bar."""

        self.filters_button.set_active(False)
        return True

    def on_show_filter_bar_accelerator(self, *_args):
        """Ctrl+F - show filter bar."""

        self.filters_button.set_active(True)
        self.filter_include_combobox.grab_focus()
        return True

    def on_file_properties_accelerator(self, *_args):
        """Alt+Return - show file properties dialog."""

        self.select_results()
        self.on_file_properties()
        return True

    def on_select_user_results(self, _action, _parameter, selected_username):

        if not self.selected_users:
            return

        _user_iterator, user_child_iterators = self.users[selected_username]

        self.tree_view.unselect_all_rows()

        for iterator in user_child_iterators:
            if self.tree_view.get_row_value(iterator, "filename"):
                self.tree_view.select_row(iterator, should_scroll=False)
                continue

            user_folder_path = selected_username + self.tree_view.get_row_value(iterator, "file_data").path
            user_folder_data = self.folders.get(user_folder_path)

            if not user_folder_data:
                continue

            _user_folder_iter, user_folder_child_iterators = user_folder_data

            for i_iterator in user_folder_child_iterators:
                self.tree_view.select_row(i_iterator, should_scroll=False)

    def select_result(self, iterator):

        username = self.tree_view.get_row_value(iterator, "user")

        if username not in self.selected_users:
            self.selected_users[username] = None

        if self.tree_view.get_row_value(iterator, "filename"):
            row_id = self.tree_view.get_row_value(iterator, "id_data")

            if row_id not in self.selected_results:
                self.selected_results[row_id] = iterator

            return

        self.select_child_results(iterator, username)

    def select_child_results(self, iterator, username):

        folder_path = self.tree_view.get_row_value(iterator, "folder")

        if folder_path:
            folder_path = self.tree_view.get_row_value(iterator, "file_data").path
            user_folder_path = username + folder_path
            row_data = self.folders[user_folder_path]
        else:
            row_data = self.users[username]

        _row_iter, child_transfers = row_data

        for i_iterator in child_transfers:
            self.select_result(i_iterator)

    def select_results(self):

        self.selected_results.clear()
        self.selected_users.clear()

        for iterator in self.tree_view.get_selected_rows():
            self.select_result(iterator)

    def update_result_counter(self):

        max_limit = config.sections["searches"]["max_displayed_results"]
        max_limited = (self.num_results_found >= max_limit)

        if max_limited or self.num_results_found > self.num_results_visible:
            # Append plus symbol "+" if Results are Filtered and/or reached 'Maximum per search'
            str_plus = "+"

            # Display total results on the tooltip, but only if we know the exact number of results
            if max_limited:
                total = f"> {max_limit}+"
            else:
                total = self.num_results_found

            self.results_button.set_tooltip_text(_("Total: %s") % total)
        else:
            str_plus = ""
            tooltip_text = _("Results")

            if self.results_button.get_tooltip_text() != tooltip_text:
                self.results_button.set_tooltip_text(tooltip_text)

        self.results_label.set_text(humanize(self.num_results_visible) + str_plus)

        if self.sd_albums:
            self.searches.update_search_tab_count(self)

        if self.sd_summary_label is not None:
            num_users = len(self.users)
            self.sd_summary_label.set_text(
                (ngettext("%(num)s result", "%(num)s results", self.num_results_visible)
                 % {"num": humanize(self.num_results_visible) + str_plus})
                + " · "
                + ngettext("%(num)s user", "%(num)s users", num_users) % {"num": humanize(num_users)}
            )

    def on_folder_path_tooltip(self, treeview, iterator):

        file_data = treeview.get_row_value(iterator, "file_data")

        if not file_data:
            return None

        folder_path = file_data.path

        if treeview.get_row_value(iterator, "filename"):
            folder_path, _separator, _basename = file_data.path.rpartition("\\")

        return folder_path

    def on_file_path_tooltip(self, treeview, iterator):

        file_data = treeview.get_row_value(iterator, "file_data")

        if not file_data or not treeview.get_row_value(iterator, "filename"):
            return None

        return file_data.path

    def on_quality_tooltip(self, treeview, iterator):

        file_data = treeview.get_row_value(iterator, "file_data")

        if not file_data or not file_data.attributes:
            return None

        # Always include bitrate in tooltip
        size = treeview.get_row_value(iterator, "size_data")
        h_quality, _bitrate, _h_length, _length = file_data.attributes.parse_quality_length(
            size, always_show_bitrate=True)

        return h_quality

    def on_row_activated(self, treeview, iterator, _column):

        self.select_results()

        folder_path = treeview.get_row_value(iterator, "folder")
        basename = treeview.get_row_value(iterator, "filename")

        if not folder_path and not basename:
            # Don't activate user rows
            return

        if not basename:
            self.on_download_folders()
        else:
            self.on_download_files()

    def on_popup_menu(self, menu, _widget):

        self.select_results()

        num_results = len(self.selected_results)
        menu.set_num_selected_files(num_results)

        self.popup_menu.update_item_label(
            "download_files",
            _("Download _File") if num_results == 1 else _("Download _Files")
        )
        self.popup_menu.update_item_label(
            "download_files_to",
            _("Download File _To…") if num_results == 1 else _("Download Files _To…")
        )

        user_folder_paths = set()

        for iterator in self.selected_results.values():
            username = self.tree_view.get_row_value(iterator, "user")
            file_data = self.tree_view.get_row_value(iterator, "file_data")
            user_folder_paths.add((username, file_data.path.rpartition("\\")[0]))

        self.popup_menu.update_item_label(
            "download_folders",
            _("_Download Folder…") if len(user_folder_paths) == 1 else _("_Download Folders…")
        )

        self.populate_popup_menu_users()

    def on_browse_folder(self, *_args):

        iterator = next(iter(self.selected_results.values()), None)

        if iterator is None:
            return

        username = self.tree_view.get_row_value(iterator, "user")
        path = self.tree_view.get_row_value(iterator, "file_data").path

        core.userbrowse.browse_user(username, path=path)

    def on_user_profile(self, *_args):

        iterator = next(iter(self.selected_results.values()), None)

        if iterator is None:
            return

        username = self.tree_view.get_row_value(iterator, "user")
        core.userinfo.show_user(username)

    def on_file_properties(self, *_args):

        data = []
        selected_size = 0
        selected_length = 0

        for iterator in self.selected_results.values():
            file_data = self.tree_view.get_row_value(iterator, "file_data")
            file_path = file_data.path
            file_size = self.tree_view.get_row_value(iterator, "size_data")
            selected_size += file_size
            selected_length += self.tree_view.get_row_value(iterator, "length_data")
            country_code = self.tree_view.get_row_value(iterator, "country")
            folder_path, _separator, basename = file_path.rpartition("\\")

            if country_code:
                country_code = country_code[-2:].upper()

            data.append({
                "user": self.tree_view.get_row_value(iterator, "user"),
                "file_path": file_path,
                "basename": basename,
                "virtual_folder_path": folder_path,
                "size": file_size,
                "speed": self.tree_view.get_row_value(iterator, "speed_data"),
                "queue_position": self.tree_view.get_row_value(iterator, "in_queue_data"),
                "file_attributes": file_data.attributes,
                "country_code": country_code
            })

        if data:
            if self.searches.file_properties is None:
                self.searches.file_properties = FileProperties(self.window.application)

            self.searches.file_properties.update_properties(data, selected_size, selected_length)
            self.searches.file_properties.present()

    def on_download_files(self, *_args, download_folder_path=None):

        for iterator in self.selected_results.values():
            username = self.tree_view.get_row_value(iterator, "user")
            file_data = self.tree_view.get_row_value(iterator, "file_data")
            file_path = file_data.path
            size = self.tree_view.get_row_value(iterator, "size_data")

            core.downloads.enqueue_download(
                username, file_path, folder_path=download_folder_path, size=size,
                file_attributes=file_data.attributes)

            file_data.is_downloading = True
            self.tree_view.set_row_value(iterator, "downloading", "folder-download-symbolic")

    def on_download_files_to_selected(self, selected_folder_paths, _data):

        if not self.__dict__:
            # Tab was closed
            return

        self.window.application.previous_file_download_folder = next(iter(selected_folder_paths), None)
        self.on_download_files(download_folder_path=self.window.application.previous_file_download_folder)

    def on_download_files_to(self, *_args):

        FolderChooser(
            application=self.window.application,
            title=_("Select Destination Folder for Files"),
            callback=self.on_download_files_to_selected,
            initial_folder=(
                self.window.application.previous_file_download_folder
                or core.downloads.get_default_download_folder()
            )
        ).present()

    def on_download_folders_result(self, files):

        if not self.__dict__:
            # Tab was closed
            return

        user_file_paths = set()

        for username, file_path, *_unused in files:
            user_file_paths.add(username + file_path)

        for iterator in self.tree_view.iterators.values():
            username = self.tree_view.get_row_value(iterator, "user")
            file_data = self.tree_view.get_row_value(iterator, "file_data")

            if file_data is None:
                continue

            user_file_path = username + file_data.path

            if user_file_path not in user_file_paths:
                continue

            file_data.is_downloading = True
            self.tree_view.set_row_value(iterator, "downloading", "folder-download-symbolic")

    def on_download_folders(self, *_args):

        data = []
        user_folder_paths = set()

        for iterator in self.selected_results.values():
            username = self.tree_view.get_row_value(iterator, "user")
            file_data = self.tree_view.get_row_value(iterator, "file_data")
            folder_path = file_data.path.rpartition("\\")[0]
            user_folder_path = username + folder_path

            if user_folder_path in user_folder_paths:
                continue

            user_folder_paths.add(user_folder_path)

            if user_folder_path in self.folders:
                _user_folder_iter, child_iterators = self.folders[user_folder_path]
            else:
                _user_iter, child_iterators = self.users[username]

            for i_iterator in child_iterators:
                i_file_data = self.tree_view.get_row_value(i_iterator, "file_data")
                i_file_path = i_file_data.path
                i_folder_path = i_file_path.rpartition("\\")[0]

                if i_folder_path != folder_path:
                    continue

                i_size = self.tree_view.get_row_value(i_iterator, "size_data")
                i_selected = self.tree_view.get_row_value(i_iterator, "id_data") in self.selected_results

                data.append((username, i_file_path, i_size, i_file_data.attributes, i_selected, None))

        if self.searches.download_dialog is None:
            self.searches.download_dialog = Download(self.window.application)

        self.searches.download_dialog.update_files(data, download_callback=self.on_download_folders_result)
        self.searches.download_dialog.present()

    def on_copy_file_path(self, *_args):

        iterator = next(iter(self.selected_results.values()), None)

        if iterator is None:
            return

        file_path = self.tree_view.get_row_value(iterator, "file_data").path
        clipboard.copy_text(file_path)

    def on_copy_file_url(self, *_args):

        iterator = next(iter(self.selected_results.values()), None)

        if iterator is None:
            return

        username = self.tree_view.get_row_value(iterator, "user")
        file_path = self.tree_view.get_row_value(iterator, "file_data").path
        url = core.userbrowse.get_soulseek_url(username, file_path)
        clipboard.copy_text(url)

    def on_copy_folder_url(self, *_args):

        iterator = next(iter(self.selected_results.values()), None)

        if iterator is None:
            return

        username = self.tree_view.get_row_value(iterator, "user")
        file_path = self.tree_view.get_row_value(iterator, "file_data").path
        folder_path, separator, _basename = file_path.rpartition("\\")
        url = core.userbrowse.get_soulseek_url(username, folder_path + separator)

        clipboard.copy_text(url)

    def on_counter_button(self, *_args):

        if self.num_results_found > self.num_results_visible:
            self.on_clear_undo_filters()
        else:
            self.window.application.lookup_action("preferences").activate()

    def on_toggle_grouping(self, action, state):

        mode = state.get_string()

        if self.sd_albums:
            # Souldigger always groups by user and folder; the grouping menu is hidden
            mode = "folder_grouping"
            self.grouping_button.set_visible(False)

        active = mode != "ungrouped"
        popover = self.grouping_button.get_popover()

        if popover is not None:
            popover.set_visible(False)

        if GTK_API_VERSION >= 4:
            self.grouping_button.set_has_frame(active)
        else:
            self.grouping_button.set_relief(
                Gtk.ReliefStyle.NORMAL if active else Gtk.ReliefStyle.NONE
            )

        if not self.sd_albums:
            config.sections["searches"]["group_searches"] = mode

        self.tree_view.set_show_expanders(active)
        self.expand_button.set_visible(active and not self.sd_albums)

        self.grouping_mode = mode

        self.clear_model()
        self.tree_view.has_tree = active
        self.tree_view.create_model()
        self.update_model()

        action.set_state(state)

    def update_expand_state(self):

        if not self.expand_button.get_visible() and not self.sd_albums:
            return

        self.expanding = True

        if self.expand_mode == "all":
            icon_name = "view-restore-symbolic"
            tooltip_text = _("Collapse All")

            self.expand_button.set_active(True)
            self.tree_view.expand_all_rows()

        elif self.expand_mode == "partial" and self.grouping_mode == "folder_grouping":
            icon_name = "view-fullscreen-symbolic"
            tooltip_text = _("Expand All")

            self.expand_button.set_active(True)
            self.tree_view.collapse_all_rows()
            self.tree_view.expand_root_rows()

        else:
            icon_name = "view-fullscreen-symbolic"
            tooltip_text = _("Expand All")

            self.expand_button.set_active(False)
            self.tree_view.collapse_all_rows()

        icon_args = (Gtk.IconSize.BUTTON,) if GTK_API_VERSION == 3 else ()  # pylint: disable=no-member
        self.expand_icon.set_from_icon_name(icon_name, *icon_args)
        self.expand_button.set_tooltip_text(tooltip_text)

        self.expanding = False

    def on_toggle_expand_all(self, *_args):

        if self.expanding or not self.expand_button.get_visible():
            return

        if self.expand_mode == "none":
            self.expand_mode = "all" if self.grouping_mode == "user_grouping" else "partial"

        elif self.expand_mode == "partial":
            self.expand_mode = "all"

        elif self.expand_mode == "all":
            self.expand_mode = "none"

        self.update_expand_state()

        config.sections["searches"]["expand_results_depth"] = self.expand_mode
        config.write_configuration()

    def on_toggle_filters(self, *_args):

        visible = self.filters_button.get_active()

        if getattr(self.searches, "sd_filters_tab", None) is self:
            self.searches.sd_update_filters_proxy()

        self.filters_container.set_reveal_child(visible)
        config.sections["searches"]["filters_visible"] = visible

        if visible:
            self.filter_include_combobox.grab_focus()
            return

        self.tree_view.grab_focus()

    def on_copy_search_term(self, *_args):
        clipboard.copy_text(self.text)

    def on_edit_search(self, *_args):

        if self.mode == SearchMode.WISHLIST:
            self.window.application.lookup_action("wishlist").activate()
            return

        self.window.lookup_action("search-mode").change_state(GLib.Variant.new_string(self.mode))

        if self.mode == "room":
            self.window.room_search_entry.set_text(self.room_name)

        elif self.mode == SearchMode.USER:
            self.window.user_search_entry.set_text(self.searched_users[0])

        self.window.search_entry.set_text(self.text)
        self.window.search_entry.set_position(-1)
        self.window.search_entry.grab_focus_without_selecting()

    def on_search_again(self, *_args):
        self.info_bar.set_visible(False)
        core.search.send_search_request(self.token)

    def on_refilter(self, *_args):

        if self.populating_filters:
            return

        self.refiltering = True

        filter_in = filter_out = filter_size = filter_bitrate = filter_country = filter_file_type = filter_length = None
        filter_in_str = self.filter_include_combobox.get_text().strip()
        filter_out_str = self.filter_exclude_combobox.get_text().strip()
        filter_size_str = self.filter_file_size_combobox.get_text().strip()
        filter_bitrate_str = self.filter_bitrate_combobox.get_text().strip()
        filter_country_str = self.filter_country_combobox.get_text().strip()
        filter_file_type_str = self.filter_file_type_combobox.get_text().strip()
        filter_length_str = self.filter_length_combobox.get_text().strip()
        filter_slot_available = self.filter_slot_available_button.get_active()
        filter_public = self.filter_public_files_button.get_active()

        # Include/exclude text
        error_entries = set()

        if filter_in_str:
            try:
                filter_in = re.compile(filter_in_str, flags=re.IGNORECASE)
            except re.error:
                error_entries.add(self.filter_include_entry)

        if filter_out_str:
            try:
                filter_out = re.compile(filter_out_str, flags=re.IGNORECASE)
            except re.error:
                error_entries.add(self.filter_exclude_entry)

        for entry in (self.filter_include_entry, self.filter_exclude_entry):
            # Set red background if invalid regex pattern is detected
            css_class_function = add_css_class if entry in error_entries else remove_css_class
            css_class_function(entry, "error")

        # Split at | pipes ampersands & space(s) but don't split <>=! math operators spaced before digit condition
        seperator_pattern = self.FILTER_SPLIT_DIGIT_PATTERN

        if filter_size_str:
            filter_size = seperator_pattern.split(filter_size_str)

        if filter_bitrate_str:
            filter_bitrate = seperator_pattern.split(filter_bitrate_str)

        if filter_length_str:
            filter_length = seperator_pattern.split(filter_length_str)

        # Split at commas, in addition to | pipes ampersands & space(s) but don't split ! not operator before condition
        seperator_pattern = self.FILTER_SPLIT_TEXT_PATTERN

        if filter_country_str:
            filter_country = seperator_pattern.split(filter_country_str.upper())

        if filter_file_type_str:
            filter_file_type = seperator_pattern.split(filter_file_type_str.lower())

            # Replace generic file type filters with real file extensions
            for filter_name, file_extensions in self.FILTER_GENERIC_FILE_TYPES:
                excluded_filter_name = f"!{filter_name}"

                if filter_name in filter_file_type:
                    filter_file_type.remove(filter_name)
                    filter_file_type += list(file_extensions)

                elif excluded_filter_name in filter_file_type:
                    filter_file_type.remove(excluded_filter_name)
                    filter_file_type += ["!" + x for x in file_extensions]

        filters = {
            "filterin": (filter_in, filter_in_str),
            "filterout": (filter_out, filter_out_str),
            "filtersize": (filter_size, filter_size_str),
            "filterbr": (filter_bitrate, filter_bitrate_str),
            "filterslot": (filter_slot_available, filter_slot_available),
            "filtercc": (filter_country, filter_country_str),
            "filtertype": (filter_file_type, filter_file_type_str),
            "filterlength": (filter_length, filter_length_str),
            "filterpublic": (filter_public, filter_public),
            "sd_hires": (self.sd_extra_filters["sd_hires"], self.sd_extra_filters["sd_hires"]),
            "sd_hide_owned": (self.sd_extra_filters["sd_hide_owned"], self.sd_extra_filters["sd_hide_owned"]),
        }

        if self.filters == filters:
            # Filters have not changed, no need to refilter
            self.refiltering = False
            return

        if self.filters and filters == self.FILTERS_EMPTY:
            # Filters cleared, enable Restore Filters
            self.filters_undo = self.filters
        else:
            # Filters active, enable Clear Filters
            self.filters_undo = self.FILTERS_EMPTY

        self.num_enabled_filters = 0

        # Add filters to history
        for filter_id, (_value, h_value) in filters.items():
            if not h_value:
                continue

            if filter_id == "filterpublic" and not config.sections["searches"]["private_search_results"]:
                continue

            if filter_id not in self.SOULDIGGER_FILTERS:
                self.push_history(filter_id, h_value)

            self.num_enabled_filters += 1

        # Apply the new filters
        self.filters = filters
        self.update_filter_widgets()
        self.sync_filter_chips()
        self.clear_model()
        self.update_model()

        self.refiltering = False

    def on_filter_entry_deleted_text(self, buffer, *_args):
        if not self.refiltering and buffer.get_length() <= 0:
            self.on_refilter()

    def on_filter_entry_icon_press(self, entry, *_args):

        entry_text = entry.get_text()
        filter_id = entry.filter_id
        _filter_value, h_filter_value = self.filters.get(filter_id)

        if not entry_text:
            # Recall last filter
            history = config.sections["searches"].get(filter_id)
            recall_text = history[0] if history else ""

            entry.set_text(recall_text)
            entry.set_position(-1)
            entry.grab_focus_without_selecting()

        elif entry_text == h_filter_value:
            # Clear Filter
            entry.set_text("")
            return

        # Activate new, edited or recalled filter
        self.on_refilter()

    def on_clear_undo_filters(self, *_args):

        self.set_filters(self.filters_undo)

        if not self.filters_button.get_active():
            self.tree_view.grab_focus()

    def on_focus(self, *_args):

        if not self.window.search_entry.get_text():
            # Only focus treeview if we're not entering a new search term
            self.tree_view.grab_focus()

        return True

    def on_read(self, *_args):

        search = core.search.wishlist.get(self.text)

        if search is None or search.token != self.token:
            return

        for row in self.all_data:
            if self.check_filter(row):
                username = row[0]
                search.ignored_users.add(username)

    def on_close(self, *_args):
        core.search.remove_search(self.token)

    def on_close_all_tabs(self, *_args):
        self.searches.remove_all_pages()
