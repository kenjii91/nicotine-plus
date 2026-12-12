# SPDX-FileCopyrightText: 2026 Nicotine+ Contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Souldigger: «Les meves comparticions» (W-Comparticions, W-Peticions).

Three views:
- Files and locks: your shared folders, and who can download each thing (D-010,
  D-015, D-020, D-028, D-032).
- Who has access (D-018).
- Access requests: pending, answered, and automatic rules (D-011, D-017, D-023
  to D-025, D-031, D-227).

The look follows the Souldigger theme; the lists will move to the new list
widgets of phase 4.
"""

import os
import time

from gi.repository import Gdk
from gi.repository import Gio
from gi.repository import GLib
from gi.repository import Gtk
from gi.repository import Pango

from pynicotine.accessrequests import GrantDuration
from pynicotine.config import config
from pynicotine.core import core
from pynicotine.events import events
from pynicotine.gtkgui.application import GTK_API_VERSION
from pynicotine.gtkgui.widgets.accelerator import Accelerator
from pynicotine.gtkgui.widgets.columnview import add_unselect_on_empty_click
from pynicotine.gtkgui.widgets.dialogs import OptionDialog
from pynicotine.gtkgui.widgets.filechooser import FolderChooser
from pynicotine.gtkgui.sdrequestlib import RequestLibrary
from pynicotine.gtkgui.widgets.theme import add_css_class
from pynicotine.gtkgui.widgets.theme import get_ui_scale
from pynicotine.sddb import Access
from pynicotine.sddb import PathMode
from pynicotine.sddb import path_is_inside
from pynicotine.shares import PermissionLevel
from pynicotine.utils import encode_path
from pynicotine.utils import human_size
from pynicotine.utils import humanize
from pynicotine.utils import natural_sort_key
from pynicotine.utils import open_folder_path

DURATION_LABELS = {
    GrantDuration.ONCE: _("Once"),
    GrantDuration.WEEK: _("7 days"),
    GrantDuration.MONTH: _("30 days"),
    GrantDuration.FOREVER: _("Forever")
}


def _get_database():

    if core.souldigger is not None and core.souldigger.db is not None and core.souldigger.db.is_open:
        return core.souldigger.db

    return None


def _label(text="", css_classes=(), xalign=0, ellipsize=True, wrap=False):

    label = Gtk.Label(label=text, xalign=xalign, wrap=wrap)

    if ellipsize and not wrap:
        label.set_ellipsize(Pango.EllipsizeMode.END)

    for css_class in css_classes:
        label.add_css_class(css_class)

    return label


def _clear(box):

    if isinstance(box, Gtk.ListBox):
        # Only the rows: removing every child (or remove_all()) also takes away the placeholder,
        # and empty lists were blank (R3)
        while (row := box.get_row_at_index(0)) is not None:
            box.remove(row)

        return

    child = box.get_first_child()

    while child is not None:
        next_child = child.get_next_sibling()
        box.remove(child)
        child = next_child


def _format_when(timestamp):

    if not timestamp:
        return ""

    seconds = time.time() - timestamp

    if seconds < 60:
        return _("Just now")

    if seconds < 60 * 60:
        return _("%(minutes)s min ago") % {"minutes": max(int(seconds // 60), 1)}

    if seconds < 24 * 60 * 60:
        return time.strftime("%H:%M", time.localtime(timestamp))

    return time.strftime("%d/%m/%Y", time.localtime(timestamp))


def _format_day(timestamp):
    """«avui», or «3 nov.», as in the mockup's Origen column."""

    when = time.localtime(timestamp)

    if time.strftime("%Y-%m-%d", when) == time.strftime("%Y-%m-%d"):
        return _("today")

    months = (_("Jan"), _("Feb"), _("Mar"), _("Apr"), _("May"), _("Jun"), _("Jul"), _("Aug"), _("Sep"),
              _("Oct"), _("Nov"), _("Dec"))
    return f"{when.tm_mday} {months[when.tm_mon - 1]}"


def _format_expiry(grant):

    if grant["group_id"] is not None:
        return _("While in the group")

    if grant["single_use"]:
        return _("One download · not done yet")

    if grant["expires_at"] is None:
        return _("Forever")

    days = max(int((grant["expires_at"] - time.time()) // (24 * 60 * 60)), 0)

    if days < 1:
        return _("Expires today")

    return _("Expires in %(days)s days") % {"days": days}


def _real_name(path):
    """Paths are stored without case on Windows. Show the real name if the file
    or folder is still there."""

    database = _get_database()

    if database is None or not database.case_insensitive_paths:
        return os.path.basename(path.rstrip("\\/")) or path

    parent_path, _separator, name = path.rstrip("\\").rpartition("\\")

    try:
        with os.scandir(encode_path(parent_path + "\\", prefix=False)) as entries:
            for entry in entries:
                real_name = entry.name.decode("utf-8", "replace")

                if real_name.casefold() == name:
                    return real_name

    except OSError:
        pass

    return name


class MyShares:

    def __init__(self, window):

        self.window = window
        self.page = window.myshares_ui.page
        self.page.id = "myshares"
        self.toolbar = window.myshares_ui.toolbar
        self.toolbar_start_content = window.myshares_ui.title
        self.toolbar_end_content = window.myshares_ui.end
        self.toolbar_default_widget = None

        self.current_folder = None
        # Víctor, 12-12: the tree starts folded, or as you left it (Settings › Shared Folders)
        if config.sections["souldigger"]["myshares_tree"] == "remember":
            self.expanded_paths = set(config.sections["souldigger"]["myshares_expanded"])
        else:
            self.expanded_paths = set()
        self.folder_expanders = {}
        self.root_paths = []
        self.preview_as = None        # None: your own view; "": anyone; or a username
        self.preview_people = []
        self.current_request_id = None
        self.request_item_switches = {}
        self.reply_view = None
        self.give_button = None
        self.duration_popover = None
        self.grant_duration = GrantDuration.WEEK

        if GTK_API_VERSION < 4:
            window.myshares_ui.container.add(Gtk.Label(label=_("This page needs GTK 4")))  # pylint: disable=no-member
            return

        self.container = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, hexpand=True, vexpand=True,
                                 margin_start=12, margin_end=12, margin_top=12, margin_bottom=12)
        self.container.add_css_class("sd-myshares")
        window.myshares_ui.container.append(self.container)

        # Views
        self.stack = Gtk.Stack(hexpand=True, vexpand=True,
                               transition_type=Gtk.StackTransitionType.CROSSFADE)

        # One switcher on the left, like «Downloads | Uploads» and «Searches | Wishes 3» (D-330).
        # Tab text 24 px from the window edge, like the other pages
        self.top_bar = top_bar = Gtk.Box(spacing=12, margin_start=4)
        top_bar.add_css_class("sd-compact-bar")  # 26 px buttons, as in the mockup (PC test M3)
        self.view_buttons = {}
        group_button = None

        for page_id, title in (
            ("files", _("Files and Locks")),
            ("access", _("Who Has Access")),
            ("requests", _("Requests"))
        ):
            tab_box = Gtk.Box(spacing=4)
            tab_box.append(Gtk.Label(label=title))

            if page_id == "requests":
                self.requests_badge = Gtk.Label(visible=False)
                self.requests_badge.add_css_class("sd-subtab-count")
                tab_box.append(self.requests_badge)

            button = Gtk.ToggleButton(child=tab_box, group=group_button)
            button.add_css_class("sd-view-tab")
            button.connect("toggled", self.on_view_toggled, page_id)
            top_bar.append(button)
            self.view_buttons[page_id] = button
            group_button = group_button or button

        # The folder tools only do something in «Files and Locks»
        self.files_tools = files_tools = Gtk.Box(spacing=12, hexpand=True)
        top_bar.append(files_tools)
        files_tools.append(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL, margin_top=6, margin_bottom=6))

        # W-Comparticions (D-301): the shared folder you're in, and «Add Folder». The folder button opens
        # a menu to open it or stop sharing it (Víctor, 12-12: «how do I remove a folder?», D-313)
        actions = Gio.SimpleActionGroup()

        for action_name, callback in (("open-folder", self.on_open_folder_action),
                                      ("stop-sharing", self.on_stop_sharing_action)):
            action = Gio.SimpleAction(name=action_name, parameter_type=GLib.VariantType.new("s"))
            action.connect("activate", callback)
            actions.add_action(action)

        # The right-click menu of the list: on the selected rows, as the bar below
        for action_name, callback in (("lock", self.on_lock_with_permission),
                                      ("unlock", self.on_unlock),
                                      ("revoke-all", self.on_revoke_all_access),
                                      ("invisible", self.on_make_invisible_action),
                                      ("visible", self.on_make_visible_action),
                                      ("note", self.on_note_clicked)):
            action = Gio.SimpleAction(name=action_name)
            action.connect("activate", callback)
            actions.add_action(action)

        self.container.insert_action_group("myshares", actions)

        root_content = self._icon_and_label("sd-folder-symbolic", "")
        self.root_label = root_content.get_last_child()
        root_content.append(Gtk.Image(icon_name="sd-chevron-down-symbolic"))
        self.root_button = Gtk.MenuButton(child=root_content, tooltip_text=_("Shared folder"))
        self.root_button.set_create_popup_func(self._update_root_menu)
        files_tools.append(self.root_button)

        add_folder_button = Gtk.Button(child=self._icon_and_label("sd-folder-add-symbolic", _("Add Folder")))
        add_folder_button.connect("clicked", self.on_add_folder)
        files_tools.append(add_folder_button)

        preview_button = Gtk.Button(child=self._icon_and_label("sd-eye-symbolic", _("See It As…")))
        preview_button.connect("clicked", self.on_preview_clicked)
        files_tools.append(preview_button)

        watch_box = Gtk.Box(spacing=8, hexpand=True, halign=Gtk.Align.END)
        watch_dot = Gtk.Box(valign=Gtk.Align.CENTER)
        watch_dot.add_css_class("sd-status-dot")
        watch_box.append(watch_dot)
        self.watch_label = _label(_("Automatic rescan"), css_classes=("dim-label",))
        watch_box.append(self.watch_label)
        files_tools.append(watch_box)

        for container in (top_bar, files_tools):
            child = container.get_first_child()

            while child is not None:
                if not isinstance(child, Gtk.Separator):
                    child.set_valign(Gtk.Align.CENTER)

                child = child.get_next_sibling()

        self.container.append(top_bar)
        self.container.append(self.stack)

        # No shared folders yet: an empty page with «Add Folder» instead of two empty cards (D-332)
        self.files_stack = Gtk.Stack(vexpand=True)
        self.files_stack.add_named(self._build_files_view(), "files")
        add_button = Gtk.Button(child=self._icon_and_label("sd-folder-add-symbolic", _("Add Folder")))
        add_button.add_css_class("suggested-action")
        add_button.connect("clicked", self.on_add_folder)
        no_folders = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        add_css_class(no_folders, "sd-card")
        no_folders.append(self._create_empty_state(
            "sd-shared-folder-symbolic", _("You don't share any folder yet"),
            _("Share the folders with your music. You choose what is open to everyone and what goes with a "
              "lock."), button=add_button))
        self.files_stack.add_named(no_folders, "empty")
        self.stack.add_named(self.files_stack, "files")
        self.stack.add_named(self._build_access_view(), "access")
        self.stack.add_named(self._build_requests_view(), "requests")
        self.view_buttons["files"].set_active(True)

        for event_name, callback in (
            ("access-request-added", self._requests_changed),
            ("access-request-removed", self._requests_changed),
            ("shares-ready", self._shares_ready)
        ):
            events.connect(event_name, callback)

    def destroy(self):
        """The window calls it when the program closes. Without it, closing stopped halfway."""

    def on_view_toggled(self, button, page_id):

        if not button.get_active():
            return

        self.stack.set_visible_child_name(page_id)
        self.files_tools.set_visible(page_id == "files")

    def show_requests(self, request_page=None):

        self.view_buttons["requests"].set_active(True)

        if request_page is not None and hasattr(self, "request_tab_buttons"):
            self.request_tab_buttons[request_page].set_active(True)

    def on_focus(self, *_args):

        self.refresh()
        return True

    def refresh(self):

        if GTK_API_VERSION < 4:
            return

        self.refresh_folders()
        self.refresh_files()
        self.refresh_access()
        self.refresh_requests()

    def _shares_ready(self, _successful):

        if self.window.current_page_id == self.page.id:
            self.refresh()

    def _requests_changed(self, *_args):
        self.refresh_requests()
        self.refresh_access()

    # Files and locks #

    def _build_files_view(self):

        paned = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL, position=int(256 * get_ui_scale()),
                          wide_handle=True)
        paned.add_css_class("sd-myshares-paned")

        # Folder tree (shared folders and their subfolders)
        self.folder_store = Gtk.StringList()
        self.folder_selection = Gtk.SingleSelection(model=self.folder_store, autoselect=False)
        self.folder_selection.connect("notify::selected", self.on_folder_selected)

        factory = Gtk.SignalListItemFactory()
        factory.connect("setup", self._setup_folder_row)
        factory.connect("bind", self._bind_folder_row)

        folder_list = Gtk.ListView(model=self.folder_selection, factory=factory)
        folder_list.add_css_class("navigation-sidebar")
        folder_list.add_css_class("sd-folder-tree")
        folder_scroll = Gtk.ScrolledWindow(child=folder_list, hscrollbar_policy=Gtk.PolicyType.NEVER,
                                           vexpand=True)

        # «Cerca a les teves comparticions  Ctrl+F»
        self.folder_search_entry = Gtk.SearchEntry(placeholder_text=_("Search your shared folders"), hexpand=True)
        self.folder_search_entry.add_css_class("sd-panel-search")
        self.folder_search_entry.connect("search-changed", self.on_folder_search_changed)
        folder_search = Gtk.Overlay(child=self.folder_search_entry, margin_start=12, margin_end=12, margin_top=12)
        search_hint = Gtk.Label(label=_("Ctrl+F"), halign=Gtk.Align.END, valign=Gtk.Align.CENTER, margin_end=12,
                                can_target=False)
        search_hint.add_css_class("sd-shortcut-hint")
        folder_search.add_overlay(search_hint)
        self.folder_search_entry.connect("changed", lambda entry: search_hint.set_visible(not entry.get_text()))
        Accelerator("<Primary>f", self.container, self.on_folder_search_accelerator)

        # «Com funcionen els candaus? Mostra-ho»
        help_text = _label(_("Locked: everyone sees it, and asks you for access. Invisible: only people with "
                             "access see it."), wrap=True)
        help_text.set_max_width_chars(36)
        help_popover = Gtk.Popover(child=help_text)
        help_button = Gtk.MenuButton(label=_("Show Me"), popover=help_popover, valign=Gtk.Align.CENTER)
        help_button.add_css_class("flat")
        help_button.add_css_class("sd-link-button")

        help_box = Gtk.Box(spacing=8, margin_start=12, margin_end=8, margin_bottom=8)
        help_box.add_css_class("sd-help-line")
        help_box.append(Gtk.Image(icon_name="sd-info-symbolic"))
        help_question = _label(_("How do locks work?"), ellipsize=False)
        help_box.append(help_question)
        help_box.append(help_button)

        left_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        add_css_class(left_box, "sd-card")
        left_box.append(folder_search)
        left_box.append(folder_scroll)
        left_box.append(Gtk.Separator(margin_start=12, margin_end=12))
        left_box.append(help_box)
        paned.set_start_child(left_box)
        paned.set_shrink_start_child(False)

        # Contents of the selected folder
        self.path_label = _label(css_classes=("heading",))
        self.file_store = Gtk.StringList()
        self.file_selection = Gtk.MultiSelection(model=self.file_store)
        self.file_selection.connect("selection-changed", self.on_file_selection_changed)

        self.file_view = Gtk.ColumnView(model=self.file_selection, show_column_separators=False,
                                        show_row_separators=True, reorderable=False,
                                        enable_rubberband=True)

        # Checkboxes, as in the mockup: they follow the row selection
        self.bound_checks = {}
        check_factory = Gtk.SignalListItemFactory()
        check_factory.connect("setup", self._setup_check_cell)
        check_factory.connect("bind", self._bind_check_cell)
        check_factory.connect("unbind", self._unbind_check_cell)
        self.check_column = Gtk.ColumnViewColumn(factory=check_factory)
        self.file_view.append_column(self.check_column)

        for title, key, expand in (
            (_("Name"), "name", True),
            (_("Size"), "size", False),
            (_("Origin"), "origin", False),
            (_("Who Can Download It"), "who", True)
        ):
            column_factory = Gtk.SignalListItemFactory()
            column_factory.connect("setup", self._setup_cell)
            column_factory.connect("bind", self._bind_file_cell, key)
            column = Gtk.ColumnViewColumn(title=title, factory=column_factory, expand=expand)
            self.file_view.append_column(column)

        self.file_view.connect("activate", self.on_file_activated)
        file_scroll = Gtk.ScrolledWindow(child=self.file_view, vexpand=True)
        add_unselect_on_empty_click(file_scroll, self.file_selection)

        # Bottom bar: «Posa candau»
        self.selection_label = _label(css_classes=("heading",), ellipsize=False)
        lock_label = _label(_("Lock:"), css_classes=("dim-label",), ellipsize=False)

        self.permission_button = Gtk.Button(child=self._icon_and_label("sd-lock-symbolic",
                                                                       _("With Permission")))
        self.permission_button.add_css_class("suggested-action")
        self.permission_button.connect("clicked", self.on_lock_with_permission)

        self.group_button = Gtk.MenuButton(child=self._icon_and_label("sd-users-symbolic", _("A Group…")))
        self.group_popover = Gtk.Popover()
        self.group_popover.connect("show", self.on_group_popover_show)
        self.group_button.set_popover(self.group_popover)

        # D-257: no «Nobody» lock (it did the same as «With Permission» without access);
        # to close something again after giving access, remove all its access
        # Not in the mockup: small icon buttons, so that the bar fits at 1100 px
        self.revoke_all_button = Gtk.Button(child=Gtk.Image(icon_name="sd-remove-symbolic"),
                                            tooltip_text=_("Remove All Access"), css_classes=["flat"])
        self.revoke_all_button.connect("clicked", self.on_revoke_all_access)

        invisible_label = _label(_("Invisible"), ellipsize=False)
        self.invisible_switch = Gtk.Switch(valign=Gtk.Align.CENTER)
        self.invisible_handler = self.invisible_switch.connect("notify::active", self.on_invisible_toggled)

        self.note_button = Gtk.Button(
            child=Gtk.Image(icon_name="sd-edit-symbolic"), css_classes=["flat"],
            tooltip_text=_("Public Note…") + "\n" + _("Only people who use Souldigger see it"))
        self.note_button.connect("clicked", self.on_note_clicked)
        self.note_popover = Gtk.Popover(position=Gtk.PositionType.TOP)
        self.note_popover.set_parent(self.note_button)

        self.unlock_button = Gtk.Button(icon_name="sd-lock-open-symbolic", tooltip_text=_("Remove Lock"))
        self.unlock_button.connect("clicked", self.on_unlock)

        # As in the mockup: «N selected · Lock: [With Permission] [A Group…] | Invisible ◯ | 🔓». The
        # note and «Remove All Access» are flat, after them.
        self.action_bar = Gtk.Box(spacing=6)
        self.action_bar.add_css_class("toolbar")
        self.action_bar.add_css_class("sd-lock-bar")
        spacer = Gtk.Box(hexpand=True)

        for widget in (self.selection_label, spacer, lock_label, self.permission_button, self.group_button,
                       self.note_button, self.revoke_all_button,
                       Gtk.Separator(orientation=Gtk.Orientation.VERTICAL, margin_top=6, margin_bottom=6),
                       invisible_label, self.invisible_switch,
                       Gtk.Separator(orientation=Gtk.Orientation.VERTICAL, margin_top=6, margin_bottom=6),
                       self.unlock_button):
            self.action_bar.append(widget)

        # «Mira-ho com…» (D-028): how someone else sees this folder. Only for looking.
        self.preview_bar = Gtk.Box(spacing=12, visible=False)
        self.preview_bar.add_css_class("sd-preview-bar")
        self.preview_bar.append(Gtk.Image(icon_name="sd-eye-symbolic"))
        self.preview_bar.append(_label(_("You see it as"), ellipsize=False))
        self.preview_dropdown = Gtk.DropDown(model=Gtk.StringList())
        self.preview_dropdown.connect("notify::selected", self.on_preview_person_changed)
        self.preview_bar.append(self.preview_dropdown)
        self.preview_hint = _label(css_classes=("dim-label",))
        self.preview_hint.set_hexpand(True)
        self.preview_bar.append(self.preview_hint)
        back_button = Gtk.Button(label=_("Back to Your View"))
        back_button.connect("clicked", self.on_preview_back)
        self.preview_bar.append(back_button)

        path_box = Gtk.Box(spacing=12)
        self.path_label.set_hexpand(True)
        path_box.append(self.path_label)
        self.path_hint = _label(_("Tick the boxes to choose more than one"), css_classes=("dim-label",))
        self.path_hint.set_xalign(1)
        path_box.append(self.path_hint)

        self.path_hint.set_visible(False)  # not in the mockup; the checkboxes say it
        path_box.add_css_class("sd-breadcrumb-bar")

        right_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        add_css_class(right_box, "sd-card")
        right_box.append(path_box)
        right_box.append(self.preview_bar)
        right_box.append(file_scroll)
        right_box.append(self.action_bar)
        paned.set_end_child(right_box)

        self.folder_paths = []
        self.file_rows = []
        self._update_action_bar()
        return paned

    def _setup_folder_row(self, _factory, list_item):

        box = Gtk.Box(spacing=6)
        expander = Gtk.Image(icon_name="sd-chevron-right-symbolic")
        expander.add_css_class("sd-tree-expander")
        expander_click = Gtk.GestureClick()
        expander.add_controller(expander_click)
        expander.sd_gesture = expander_click
        icon = Gtk.Image(icon_name="sd-folder-symbolic")
        label = _label()
        label.set_hexpand(True)
        lock_icon = Gtk.Image(icon_name="sd-lock-symbolic")
        lock_icon.add_css_class("sd-tree-lock")
        box.append(expander)
        box.append(icon)
        box.append(label)
        box.append(lock_icon)

        right_click = Gtk.GestureClick(button=Gdk.BUTTON_SECONDARY)
        right_click.connect("pressed", self.on_folder_row_pressed, list_item)
        box.add_controller(right_click)
        list_item.set_child(box)

    def _bind_folder_row(self, _factory, list_item):

        depth, folder_path, mode = self.folder_paths[list_item.get_position()]
        box = list_item.get_child()
        expander, _icon, label, lock_icon = list(box)
        has_children, expanded = self.folder_expanders.get(folder_path, (False, False))
        expander.set_opacity(1 if has_children else 0)
        expander.set_from_icon_name("sd-chevron-down-symbolic" if expanded else "sd-chevron-right-symbolic")
        expander.sd_folder_path = folder_path

        if not getattr(expander, "sd_connected", False):
            expander.sd_gesture.connect("pressed", self.on_expander_clicked)
            expander.sd_connected = True

        box.set_margin_start(depth * 16)
        label.set_text(folder_path if depth == 0 else os.path.basename(folder_path))
        lock_icon.set_visible(mode != PathMode.PUBLIC)
        lock_icon.set_from_icon_name(
            "sd-eye-off-symbolic" if mode == PathMode.INVISIBLE else "sd-lock-symbolic")
        lock_icon.set_tooltip_text(_("Invisible") if mode == PathMode.INVISIBLE else _("Locked"))

    def _setup_check_cell(self, _factory, list_item):

        check = Gtk.CheckButton(valign=Gtk.Align.CENTER)
        check.handler = check.connect("toggled", self.on_check_toggled, list_item)
        list_item.set_child(check)

    def _bind_check_cell(self, _factory, list_item):

        position = list_item.get_position()
        check = list_item.get_child()
        check.handler_block(check.handler)
        check.set_active(self.file_selection.is_selected(position))
        check.handler_unblock(check.handler)
        self.bound_checks[position] = check

    def _unbind_check_cell(self, _factory, list_item):

        position = list_item.get_position()

        if self.bound_checks.get(position) is list_item.get_child():
            del self.bound_checks[position]

    def on_check_toggled(self, check, list_item):

        position = list_item.get_position()

        if check.get_active():
            self.file_selection.select_item(position, False)
        else:
            self.file_selection.unselect_item(position)

    def _sync_checks(self):

        for position, check in self.bound_checks.items():
            check.handler_block(check.handler)
            check.set_active(self.file_selection.is_selected(position))
            check.handler_unblock(check.handler)

    def _setup_cell(self, _factory, list_item):

        box = Gtk.Box(spacing=6)

        # Right click: the same as the bar below, for that row (PC review of 2f251d1, R5)
        right_click = Gtk.GestureClick(button=Gdk.BUTTON_SECONDARY)
        right_click.connect("pressed", self.on_file_row_pressed, list_item)
        box.add_controller(right_click)
        box.append(Gtk.Image())
        box.append(_label())

        note_icon = Gtk.Image(icon_name="sd-edit-symbolic", visible=False)
        note_icon.add_css_class("accent")
        box.append(note_icon)

        chip = Gtk.Box(spacing=4, visible=False, valign=Gtk.Align.CENTER)
        chip.add_css_class("sd-chip")
        chip.append(Gtk.Image(icon_name="sd-eye-off-symbolic"))
        chip.append(Gtk.Label(label=_("invisible")))
        box.append(chip)
        list_item.set_child(box)

    def _bind_file_cell(self, _factory, list_item, key):

        row = self.file_rows[list_item.get_position()]
        icon, label, note_icon, chip = list(list_item.get_child())
        icon.set_visible(False)
        chip.set_visible(False)
        note_icon.set_visible(False)
        label.remove_css_class("accent")

        if key == "name":
            icon.set_from_icon_name("sd-folder-symbolic" if row["is_folder"] else "sd-document-symbolic")
            icon.set_visible(True)
            label.set_text(row["name"])

            if row["is_folder"]:
                label.add_css_class("sd-folder-name")
            else:
                label.remove_css_class("sd-folder-name")
            note_icon.set_visible(bool(row["note"]))
            note_icon.set_tooltip_text(row["note"])

        elif key == "size":
            label.set_text("—" if row["size"] is None else human_size(row["size"]))

        elif key == "origin":
            label.set_text(row["origin"])

        elif key == "who":
            label.set_text(row["who"])

            if row["locked_look"]:
                icon.set_from_icon_name("sd-lock-symbolic")
                icon.set_visible(True)
                label.add_css_class("accent")
                chip.set_visible(row["mode"] == PathMode.INVISIBLE and self.preview_as is None)

    def refresh_folders(self):

        selected_path = self.current_folder
        database = _get_database()
        self.folder_paths = []
        self.root_paths = []
        self.folder_expanders = {}
        query = self.folder_search_entry.get_text().strip().casefold()

        for shares in core.shares.get_shared_folders():
            for _virtual_name, root_path, *_unused in shares:
                self.root_paths.append(root_path)
                self._add_folder_rows(root_path, 0, database, query)

        self.folder_store.splice(0, self.folder_store.get_n_items(), [path for _depth, path, _l in self.folder_paths])
        self.files_stack.set_visible_child_name("files" if self.root_paths else "empty")

        for position, (_depth, folder_path, _is_locked) in enumerate(self.folder_paths):
            if folder_path == selected_path:
                self.folder_selection.set_selected(position)
                break
        else:
            if self.folder_paths and not query:
                self.folder_selection.set_selected(0)
                self.current_folder = self.folder_paths[0][1]

    def _is_expanded(self, folder_path):
        """Only what you opened yourself. Opening or closing a folder doesn't depend on which one is selected."""
        return folder_path in self.expanded_paths

    def _add_folder_rows(self, folder_path, depth, database, query=""):

        mode = PathMode.PUBLIC

        if database is not None:
            mode = database.get_effective_rule(folder_path)[1]

        try:
            with os.scandir(encode_path(folder_path, prefix=False)) as entries:
                subfolders = sorted(
                    (entry.name.decode("utf-8", "replace") for entry in entries
                     if entry.is_dir() and not entry.name.startswith(b".")), key=natural_sort_key
                )

        except OSError:
            subfolders = []

        if depth >= 6:
            subfolders = []

        expanded = bool(query) or self._is_expanded(folder_path)

        if not query or query in os.path.basename(folder_path.rstrip(os.sep)).casefold():
            self.folder_paths.append((depth, folder_path, mode))
            self.folder_expanders[folder_path] = (bool(subfolders), expanded)

        if not expanded:
            return

        for name in subfolders:
            self._add_folder_rows(os.path.join(folder_path, name), depth + 1, database, query)

    def on_folder_search_changed(self, *_args):
        self.refresh_folders()

    def on_folder_search_accelerator(self, *_args):

        if self.stack.get_visible_child_name() != "files":
            return False

        self.folder_search_entry.grab_focus()
        return True

    def on_expander_clicked(self, gesture, _num_p, _pos_x, _pos_y):

        folder_path = gesture.get_widget().sd_folder_path
        _has_children, expanded = self.folder_expanders.get(folder_path, (False, False))

        if expanded:
            self.expanded_paths.discard(folder_path)
        else:
            self.expanded_paths.add(folder_path)

        if config.sections["souldigger"]["myshares_tree"] == "remember":
            config.sections["souldigger"]["myshares_expanded"] = sorted(self.expanded_paths)
            config.write_configuration()

        gesture.set_state(Gtk.EventSequenceState.CLAIMED)
        self.refresh_folders()

    @staticmethod
    def _create_folder_menu(folder_path):

        menu = Gio.Menu()

        for label, action_name in ((_("Open in File Manager"), "myshares.open-folder"),
                                   (_("Stop Sharing This Folder…"), "myshares.stop-sharing")):
            item = Gio.MenuItem.new(label, None)
            item.set_action_and_target_value(action_name, GLib.Variant("s", folder_path))
            menu.append_item(item)

        return menu

    def _update_root_menu(self, menu_button):

        root_path = self._get_root_path(self.current_folder)
        menu_button.set_menu_model(self._create_folder_menu(root_path) if root_path else None)

    def on_folder_row_pressed(self, gesture, _num_press, pos_x, pos_y, list_item):
        """Right click on a shared folder of the tree: the same menu as the folder button."""

        position = list_item.get_position()

        if position == Gtk.INVALID_LIST_POSITION or position >= len(self.folder_paths):
            return

        folder_path = self.folder_paths[position][1]

        if folder_path in self.root_paths:
            menu = self._create_folder_menu(folder_path)
        else:
            # A folder inside: open it; its lock is set in the list, as for files
            menu = Gio.Menu()
            item = Gio.MenuItem.new(_("Open in File Manager"), None)
            item.set_action_and_target_value("myshares.open-folder", GLib.Variant("s", folder_path))
            menu.append_item(item)

        widget = gesture.get_widget()
        popover = Gtk.PopoverMenu(menu_model=menu, has_arrow=False,
                                  halign=Gtk.Align.START)
        popover.set_parent(widget)
        rectangle = Gdk.Rectangle()
        rectangle.x, rectangle.y, rectangle.width, rectangle.height = int(pos_x), int(pos_y), 1, 1
        popover.set_pointing_to(rectangle)
        popover.connect("closed", lambda *_args: GLib.idle_add(popover.unparent))
        popover.popup()

    def on_file_row_pressed(self, gesture, _num_press, pos_x, pos_y, list_item):

        position = list_item.get_position()

        if position == Gtk.INVALID_LIST_POSITION or position >= len(self.file_rows):
            return

        if not self.file_selection.is_selected(position):
            self.file_selection.select_item(position, True)

        database = _get_database()

        if database is None:
            return

        selected_paths = self._get_selected_paths()
        modes = [database.get_effective_rule(path)[1] for path in selected_paths]
        row = self.file_rows[position]

        menu = Gio.Menu()
        section = Gio.Menu()
        open_path = row["path"] if row["is_folder"] else os.path.dirname(row["path"])
        item = Gio.MenuItem.new(_("Open in File Manager"), None)
        item.set_action_and_target_value("myshares.open-folder", GLib.Variant("s", open_path))
        section.append_item(item)
        menu.append_section(None, section)

        section = Gio.Menu()

        if any(mode == PathMode.PUBLIC for mode in modes):
            section.append(_("Lock With Permission"), "myshares.lock")

        if any(mode != PathMode.PUBLIC for mode in modes):
            section.append(_("Remove Lock"), "myshares.unlock")

        if self.revoke_all_button.get_sensitive():
            section.append(_("Remove All Access"), "myshares.revoke-all")

        if all(mode == PathMode.INVISIBLE for mode in modes):
            section.append(_("Make Visible"), "myshares.visible")
        else:
            section.append(_("Make Invisible"), "myshares.invisible")

        menu.append_section(None, section)

        if len(selected_paths) == 1:
            section = Gio.Menu()
            section.append(_("Public Note…"), "myshares.note")
            menu.append_section(None, section)

        widget = gesture.get_widget()
        popover = Gtk.PopoverMenu(menu_model=menu, has_arrow=False, halign=Gtk.Align.START)
        popover.set_parent(widget)
        rectangle = Gdk.Rectangle()
        rectangle.x, rectangle.y, rectangle.width, rectangle.height = int(pos_x), int(pos_y), 1, 1
        popover.set_pointing_to(rectangle)
        popover.connect("closed", lambda *_args: GLib.idle_add(popover.unparent))
        popover.popup()

    def on_make_invisible_action(self, *_args):
        self._apply_lock(PermissionLevel.TRUSTED, keep_invisible=False)

    def on_make_visible_action(self, *_args):
        self._apply_lock(PermissionLevel.BUDDY, keep_invisible=False)

    @staticmethod
    def on_open_folder_action(_action, parameter):
        open_folder_path(parameter.get_string())

    def on_stop_sharing_action(self, _action, parameter):
        """Stop sharing a folder (D-313). Nothing is deleted from the computer, and the locks and accesses
        stay saved: if you share the folder again, they are back."""

        folder_path = parameter.get_string()

        def on_response(*_args):
            if core.shares.remove_share(folder_path):
                config.write_configuration()
                core.shares.rescan_shares()

        OptionDialog(
            application=self.window.application,
            title=_("Stop Sharing This Folder?"),
            message=_("People won't see «%s» any more. Nothing is deleted from your computer, and if you share "
                      "it again, its locks and accesses will still be there.") % folder_path,
            buttons=[("cancel", _("_Cancel")), ("ok", _("Stop Sharing"))],
            destructive_response_id="ok",
            callback=on_response
        ).present()

    def on_add_folder(self, *_args):

        def on_selected(selected, _data):

            added = False

            for folder_path in selected:
                added = bool(core.shares.add_share(folder_path)) or added

            if added:
                config.write_configuration()
                core.shares.rescan_shares()

        FolderChooser(
            application=self.window.application,
            title=_("Add Folder"),
            callback=on_selected,
            select_multiple=True
        ).present()

    def _get_root_path(self, folder_path):

        for root_path in getattr(self, "root_paths", ()):
            if folder_path and (folder_path == root_path or folder_path.startswith(root_path.rstrip(os.sep) + os.sep)):
                return root_path

        return None

    def on_folder_selected(self, selection, _param):

        position = selection.get_selected()

        if position == Gtk.INVALID_LIST_POSITION or position >= len(self.folder_paths):
            return

        self.current_folder = self.folder_paths[position][1]
        self.refresh_files()

    def _describe_who(self, path, database):
        """The «Qui ho pot baixar» column: Tothom, N persones, Grup «x», Ningú encara."""

        if database is None:
            return PathMode.PUBLIC, _("Everyone")

        _rule_path, mode, _note = database.get_effective_rule(path)

        if mode == PathMode.PUBLIC:
            return mode, _("Everyone")

        grants = database.get_grants(path)
        groups = sorted({grant["group_name"] for grant in grants if grant["group_name"]})
        people = {grant["username"] for grant in grants if grant["username"]}

        if groups and not people:
            text = _("Group «%(group)s»") % {"group": ", ".join(groups)}
        elif people and not groups:
            text = ngettext("%(num)s person", "%(num)s people", len(people)) % {"num": len(people)}
        elif groups and people:
            text = ngettext("Group «%(group)s» and %(num)s person", "Group «%(group)s» and %(num)s people",
                            len(people)) % {"group": ", ".join(groups), "num": len(people)}
        else:
            text = _("Nobody yet")

        return mode, text

    def refresh_files(self):

        self.file_rows = []
        database = _get_database()
        origins = self._get_origins(database)

        if self.current_folder:
            folder_sizes = self._get_folder_sizes(self.current_folder)
            self.path_label.set_text(self._breadcrumb(self.current_folder))
            root_path = self._get_root_path(self.current_folder) or self.current_folder
            self.root_label.set_text(root_path)

            try:
                with os.scandir(encode_path(self.current_folder, prefix=False)) as entries:
                    for entry in sorted(entries, key=lambda e: (not e.is_dir(), natural_sort_key(
                            e.name.decode("utf-8", "replace")))):
                        if entry.name.startswith(b"."):
                            continue

                        path = os.path.join(self.current_folder, entry.name.decode("utf-8", "replace"))

                        if self.preview_as is None:
                            mode, who = self._describe_who(path, database)
                            locked_look = (mode != PathMode.PUBLIC)
                        else:
                            mode, who, locked_look = self._describe_preview(path, database)

                            if who is None:
                                # Invisible for this person
                                continue

                        self.file_rows.append({
                            "path": path,
                            "name": os.path.basename(path),
                            "is_folder": entry.is_dir(),
                            "size": folder_sizes.get(entry.name.decode("utf-8", "replace"))
                            if entry.is_dir() else entry.stat().st_size,
                            "mode": mode,
                            "who": who,
                            "locked_look": locked_look,
                            "origin": self._describe_origin(path, entry.is_dir(), origins),
                            "note": database.get_public_note(path) if database is not None else None
                        })

            except OSError:
                pass
        else:
            self.path_label.set_text("")

        self.file_store.splice(0, self.file_store.get_n_items(), [row["path"] for row in self.file_rows])
        self._update_action_bar()

    @staticmethod
    def _get_folder_sizes(folder_path):
        """Size of each folder inside, from the scanned shares (PC review of 2f251d1, R5: it said «—»).
        Only shared files count; a folder with nothing scanned has no size."""

        sizes = {}

        if core.shares is None:
            return sizes

        prefix = folder_path.rstrip("\\/") + os.sep
        prefix_length = len(prefix)

        for destination in ("public_files", "buddy_files", "trusted_files"):
            files = core.shares.share_dbs.get(destination) or {}

            for file_path, file_data in files.items():
                if not file_path.startswith(prefix):
                    continue

                name, separator, _rest = file_path[prefix_length:].partition(os.sep)

                if separator:
                    sizes[name] = sizes.get(name, 0) + (file_data[1] or 0)

        return sizes

    def _get_origins(self, database):
        """Who each downloaded file came from (the Origen column): {local path: (user, when)}."""

        origins = {}

        if database is None or not self.current_folder:
            return origins

        folder_key = database.normalize_path(self.current_folder)

        for row in database.get_transfers(direction="down", limit=5000):
            if row["result"] != "done" or not row["local_path"]:
                continue

            key = database.normalize_path(row["local_path"])

            if key not in origins and database.is_inside(key, folder_key):
                origins[key] = (row["username"], row["finished_at"])

        return origins

    def _describe_origin(self, path, is_folder, origins):
        """«laia_m · 3 nov.»; «—» when we don't know (made by you, or downloaded with another program)."""

        database = _get_database()

        if database is None:
            return "—"

        key = database.normalize_path(path)
        found = origins.get(key)

        if found is None and is_folder:
            inside = [value for file_key, value in origins.items() if database.is_inside(file_key, key)]
            found = max(inside, key=lambda value: value[1] or 0) if inside else None

        if found is None:
            return "—"

        username, finished_at = found
        return f"{username} · {_format_day(finished_at)}" if finished_at else username

    def _describe_preview(self, path, database):
        """What someone else sees: (mode, text, shown with a lock). Text None: they
        don't see it."""

        if database is None:
            return PathMode.PUBLIC, _("Can download it"), False

        mode = database.get_effective_rule(path)[1]

        if self.preview_as:
            access = database.check_access(self.preview_as, path)

            if access == Access.ALLOWED:
                return mode, _("Can download it"), False

            if access == Access.BANNED:
                return mode, None, False

        if mode == PathMode.PUBLIC:
            return mode, _("Can download it"), False

        if mode == PathMode.INVISIBLE:
            return mode, None, False

        return mode, _("Locked"), True

    def on_preview_clicked(self, *_args):

        database = _get_database()
        people = set()

        if database is not None:
            for grant in database.get_grants():
                if grant["group_id"] is not None:
                    people.update(database.get_group_members(grant["group_id"]))
                elif grant["username"]:
                    people.add(grant["username"])

        self.preview_people = [""] + sorted(people, key=str.lower)
        self.preview_dropdown.set_model(Gtk.StringList(
            strings=[_("Anyone")] + self.preview_people[1:]))
        self.preview_dropdown.set_selected(0)
        self.preview_as = ""
        self.view_buttons["files"].set_active(True)
        self._set_preview_mode(True)

    def on_preview_person_changed(self, dropdown, _param):

        if self.preview_as is None:
            return

        position = dropdown.get_selected()
        self.preview_as = self.preview_people[position] if position < len(self.preview_people) else ""
        self._set_preview_mode(True)

    def on_preview_back(self, *_args):
        self.preview_as = None
        self._set_preview_mode(False)

    def _set_preview_mode(self, active):

        self.preview_bar.set_visible(active)
        self.action_bar.set_visible(not active)
        self.check_column.set_visible(not active)
        self.file_selection.unselect_all()
        self.path_hint.set_text(_("Only for looking: nothing can be changed here") if active
                                else _("Tick the boxes to choose more than one"))

        database = _get_database()
        ban = database.get_ban(self.preview_as) if active and self.preview_as and database is not None else None

        if ban is not None and ban["block_downloads"]:
            self.preview_hint.set_text(_("Banned: they can't see or download anything"))
        elif active and self.preview_as:
            self.preview_hint.set_text(_("With the access you gave them"))
        else:
            self.preview_hint.set_text(_("Locked things can be seen; invisible ones, no"))

        self.refresh_files()

    def on_note_clicked(self, *_args):

        paths = self._get_selected_paths()

        if len(paths) != 1:
            return

        path = paths[0]
        database = _get_database()
        note = database.get_public_note(path) if database is not None else None

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin_start=8, margin_end=8,
                      margin_top=8, margin_bottom=8)
        box.set_size_request(380, -1)
        box.append(_label(_("Public note of «%(item)s»") % {"item": os.path.basename(path)},
                          css_classes=("heading",)))
        entry = Gtk.Entry(text=note or "", max_length=80, activates_default=True)
        box.append(entry)
        note_help = _label(_("Shown next to the name to people who browse your folders. Only people who use "
                             "Souldigger see it. Up to 80 characters."), css_classes=("dim-label",), wrap=True)
        note_help.set_max_width_chars(48)
        box.append(note_help)

        buttons = Gtk.Box(spacing=8, halign=Gtk.Align.END)
        remove_button = Gtk.Button(label=_("Remove Note"), sensitive=bool(note))
        remove_button.add_css_class("flat")
        remove_button.connect("clicked", self.on_note_saved, path, None)
        save_button = Gtk.Button(label=_("Save"))
        save_button.add_css_class("suggested-action")
        save_button.connect("clicked", lambda *_a: self.on_note_saved(None, path, entry.get_text()))
        entry.connect("activate", lambda *_a: self.on_note_saved(None, path, entry.get_text()))
        buttons.append(remove_button)
        buttons.append(save_button)
        box.append(buttons)

        self.note_popover.set_child(box)
        self.note_popover.popup()
        entry.grab_focus()

    def on_note_saved(self, _button, path, note):

        database = _get_database()

        if database is not None:
            database.set_public_note(path, note)

        self.note_popover.popdown()
        self.refresh_files()

    def _breadcrumb(self, folder_path):
        """«D:\\Música › Stereolab»: the shared folder, then the subfolders."""

        root_path = self._get_root_path(folder_path)

        if root_path is not None:
            parts = [part for part in folder_path[len(root_path):].split(os.sep) if part]
            return "  ›  ".join([root_path] + parts)

        return folder_path

    def on_file_activated(self, _column_view, position):
        """Double click on a folder opens it."""

        if position >= len(self.file_rows) or not self.file_rows[position]["is_folder"]:
            return

        folder_path = self.file_rows[position]["path"]

        for index, (_depth, path, _mode) in enumerate(self.folder_paths):
            if path == folder_path:
                self.folder_selection.set_selected(index)
                return

        self.current_folder = folder_path
        self.refresh_files()

    def _get_selected_paths(self):

        bitset = self.file_selection.get_selection()
        return [self.file_rows[bitset.get_nth(index)]["path"] for index in range(bitset.get_size())
                if bitset.get_nth(index) < len(self.file_rows)]

    def on_file_selection_changed(self, *_args):
        self._sync_checks()
        self._update_action_bar()

    def _update_action_bar(self):

        if not hasattr(self, "file_selection"):
            return

        selected_paths = self._get_selected_paths()
        num_selected = len(selected_paths)
        self.action_bar.set_sensitive(num_selected > 0 and _get_database() is not None)
        self.note_button.set_sensitive(num_selected == 1)
        self.selection_label.set_text(_("%(num)s selected") % {"num": num_selected})

        database = _get_database()
        all_invisible = bool(selected_paths) and database is not None and all(
            database.get_effective_rule(path)[1] == PathMode.INVISIBLE for path in selected_paths)

        self.invisible_switch.handler_block(self.invisible_handler)
        self.invisible_switch.set_active(all_invisible)
        self.invisible_switch.handler_unblock(self.invisible_handler)

        # «Remove Lock» only for something with a lock, «Remove All Access» only for something with
        # access given to it (PC test: both were active for a file without a lock)
        any_locked = database is not None and any(
            database.get_effective_rule(path)[1] != PathMode.PUBLIC for path in selected_paths)
        any_access = database is not None and any(
            grant["path"] == database.normalize_path(path)
            for path in selected_paths for grant in database.get_grants(path))

        self.unlock_button.set_sensitive(any_locked)
        self.revoke_all_button.set_sensitive(any_access)

    def _apply_lock(self, level, group_id=None, keep_invisible=True):

        database = _get_database()
        selected_paths = self._get_selected_paths()

        if database is None or not selected_paths:
            return

        with database.transaction():
            for path in selected_paths:
                current_mode = database.get_effective_rule(path)[1]
                path_level = level

                if keep_invisible and level == PermissionLevel.BUDDY and current_mode == PathMode.INVISIBLE:
                    path_level = PermissionLevel.TRUSTED

                core.shares.set_locked_paths([path], path_level, rescan=False)

                if group_id is not None:
                    database.grant(path, group_id=group_id)

        core.shares.rescan_shares()
        self.refresh_files()
        self.refresh_folders()
        self.refresh_access()

    def on_lock_with_permission(self, *_args):
        self._apply_lock(PermissionLevel.BUDDY)

    def on_revoke_all_access(self, *_args):
        """Removes the access given to the selected things themselves; their lock stays."""

        database = _get_database()
        selected_paths = self._get_selected_paths()

        if database is None or not selected_paths:
            return

        with database.transaction():
            for path in selected_paths:
                normalized_path = database.normalize_path(path)

                for grant in database.get_grants(path):
                    if grant["path"] == normalized_path:
                        database.revoke_grant(grant["id"])

        self.refresh_files()
        self.refresh_folders()
        self.refresh_access()

    def on_unlock(self, *_args):
        self._apply_lock(None, keep_invisible=False)

    def on_invisible_toggled(self, switch, _param):

        level = PermissionLevel.TRUSTED if switch.get_active() else PermissionLevel.BUDDY
        self._apply_lock(level, keep_invisible=False)

    def on_group_popover_show(self, popover):

        database = _get_database()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, margin_start=6, margin_end=6,
                      margin_top=6, margin_bottom=6)

        for group in database.get_groups() if database is not None else []:
            button = Gtk.Button(label=f"{group['name']} ({group['num_members']})")
            button.add_css_class("flat")
            button.connect("clicked", self.on_group_chosen, group["id"])
            box.append(button)

        entry = Gtk.Entry(placeholder_text=_("New group…"))
        entry.connect("activate", self.on_new_group)
        box.append(entry)
        popover.set_child(box)

    def on_group_chosen(self, _button, group_id):

        self.group_popover.popdown()
        self._apply_lock(PermissionLevel.BUDDY, group_id=group_id)

    def on_new_group(self, entry):

        name = entry.get_text().strip()
        database = _get_database()

        if not name or database is None:
            return

        self.on_group_chosen(None, database.get_or_create_group(name))

    # Who has access #

    @staticmethod
    def _create_access_empty_state():
        return MyShares._create_empty_state(
            "sd-lock-symbolic", _("Nobody has access to your locked files"),
            _("When you give someone access to something with a lock, or accept their request, they'll show up "
              "here."))

    @staticmethod
    def _create_empty_state(icon_name, title_text, text, button=None):
        """As the other empty pages (W-Buides): icon, title, a short explanation and maybe a button
        (PC review E9, D-332)."""

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, valign=Gtk.Align.CENTER,
                      halign=Gtk.Align.CENTER, vexpand=True, margin_top=48, margin_bottom=48, margin_start=24,
                      margin_end=24)
        icon = Gtk.Image(icon_name=icon_name)
        icon.add_css_class("sd-empty-icon")
        title = _label(title_text, css_classes=("sd-empty-title",), xalign=0.5)
        text = _label(text, css_classes=("sd-empty-text",), xalign=0.5, wrap=True)
        text.set_justify(Gtk.Justification.CENTER)
        text.set_max_width_chars(60)

        for widget in (icon, title, text):
            box.append(widget)

        if button is not None:
            button.set_halign(Gtk.Align.CENTER)
            button.set_margin_top(8)
            box.append(button)

        return box

    def _build_access_view(self):
        """«People | Groups» (D-331): who can open your locked things, one by one or by group."""

        from pynicotine.gtkgui.sdgroups import GroupsList  # pylint: disable=import-outside-toplevel

        self.groups_list = GroupsList(self.window, changed_callback=self._groups_changed, real_name_func=_real_name)

        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        filter_bar = Gtk.Box(spacing=8)
        self.access_filter_buttons = {}
        group_button = None

        for filter_id, title in (("people", _("People")), ("groups", _("Groups"))):
            chip_box = Gtk.Box(spacing=6)
            chip_box.append(Gtk.Label(label=title))
            count_label = Gtk.Label()
            chip_box.append(count_label)
            button = Gtk.ToggleButton(child=chip_box, group=group_button, valign=Gtk.Align.CENTER)
            button.add_css_class("sd-chip")
            button.connect("toggled", self.on_access_filter_toggled, filter_id)
            filter_bar.append(button)
            self.access_filter_buttons[filter_id] = (button, count_label)
            group_button = group_button or button

        self.new_group_button = Gtk.Button(child=self._icon_and_label("sd-add-symbolic", _("New Group…")),
                                           hexpand=True, halign=Gtk.Align.END, visible=False)
        self.new_group_button.connect("clicked", self.groups_list.on_new_group)
        filter_bar.append(self.new_group_button)
        outer.append(filter_bar)

        self.access_stack = Gtk.Stack(vexpand=True, transition_type=Gtk.StackTransitionType.CROSSFADE)
        outer.append(self.access_stack)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        box.add_css_class("card")
        self.access_stack.add_named(box, "people")

        groups_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        groups_card.add_css_class("card")
        groups_card.append(self.groups_list.widget)
        self.access_stack.add_named(groups_card, "groups")
        self.access_filter_buttons["people"][0].set_active(True)

        summary_box = Gtk.Box(spacing=6, margin_start=12, margin_end=12, margin_top=8, margin_bottom=8)
        self.access_summary = _label(css_classes=("heading",), ellipsize=False)
        self.access_detail = _label(css_classes=("dim-label",), ellipsize=False)
        self.access_nobody = _label(css_classes=("dim-label",), xalign=1)
        self.access_nobody.set_hexpand(True)

        for widget in (self.access_summary, self.access_detail, self.access_nobody):
            summary_box.append(widget)

        self.access_list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self.access_list.add_css_class("sd-access-list")
        self.access_list.set_placeholder(self._create_access_empty_state())

        note = _label(_("If you remove someone's access, they aren't told. What they already downloaded can't be "
                        "removed from their computer, but they won't be able to download anything else."),
                      css_classes=("dim-label",), wrap=True)
        note.set_margin_start(12)
        note.set_margin_end(12)
        note.set_margin_top(8)
        note.set_margin_bottom(8)

        box.append(summary_box)
        box.append(Gtk.Separator())
        box.append(self._access_row_box(
            _label(_("Person"), css_classes=("dim-label",)),
            _label(_("What They Can Access"), css_classes=("dim-label",)),
            _label(_("How"), css_classes=("dim-label",)), _label(_("Expiry"), css_classes=("dim-label",)),
            None, header=True))
        box.append(Gtk.Separator())
        box.append(Gtk.ScrolledWindow(child=self.access_list, vexpand=True))
        box.append(Gtk.Separator())
        box.append(note)
        return outer

    def on_access_filter_toggled(self, button, filter_id):

        if not button.get_active():
            return

        self.access_stack.set_visible_child_name(filter_id)
        self.new_group_button.set_visible(filter_id == "groups")

    def show_groups(self):
        """«Change…» in a person's card, in Users, comes here (D-331)."""

        self.view_buttons["access"].set_active(True)
        self.access_filter_buttons["groups"][0].set_active(True)

    def _groups_changed(self):
        self.refresh_access()
        self.refresh_files()

    @staticmethod
    def _access_row_box(person, items, how, expiry, button, header=False):

        row_box = Gtk.Box(spacing=12, margin_start=12, margin_end=12,
                          margin_top=4 if header else 6, margin_bottom=4 if header else 6)
        # Narrow enough for the window at 1100 px (the columns made it 1216 px wide)
        person.set_size_request(160, -1)
        items.set_hexpand(True)
        items.set_size_request(200, -1)
        how.set_size_request(180, -1)
        expiry.set_size_request(160, -1)

        for widget in (person, items, how, expiry):
            row_box.append(widget)

        end = Gtk.Box(halign=Gtk.Align.END)
        end.set_size_request(120, -1)

        if button is not None:
            button.set_hexpand(True)
            button.set_halign(Gtk.Align.END)
            end.append(button)

        row_box.append(end)
        return row_box

    @staticmethod
    def _avatar(username, large=False, valign=Gtk.Align.CENTER):

        avatar = Gtk.Label(label=username[:1].upper(), valign=valign)
        avatar.add_css_class("sd-avatar")

        if large:
            avatar.add_css_class("large")

        return avatar

    @staticmethod
    def _icon_and_label(icon_name, text, css_classes=()):

        box = Gtk.Box(spacing=6)
        box.append(Gtk.Image(icon_name=icon_name))
        box.append(_label(text, css_classes=css_classes, ellipsize=False))
        return box

    def refresh_access(self):

        if not hasattr(self, "access_list"):
            return

        _clear(self.access_list)
        database = _get_database()

        # One row per person and way of access (D-018 mockup): the things are joined
        # with «·», and the button removes all of them
        rows = {}
        locked_without_access = []

        if database is not None:
            for grant in database.get_grants():
                item = _real_name(grant["path"])

                if grant["group_id"] is not None:
                    for username in database.get_group_members(grant["group_id"]):
                        key = (username, "group", grant["group_id"])
                        row = rows.setdefault(key, {
                            "username": username, "items": [], "grant_ids": [], "group_id": grant["group_id"],
                            "how": _("Group: %(group)s") % {"group": grant["group_name"]},
                            "expiry": _format_expiry(grant)})
                        row["items"].append(item)
                        row["grant_ids"].append(grant["id"])
                    continue

                expiry = _format_expiry(grant)
                key = (grant["username"], "person", expiry)
                row = rows.setdefault(key, {
                    "username": grant["username"], "items": [], "grant_ids": [], "group_id": None,
                    "how": _("Individual · request accepted") if grant["request_id"] else _("Individual"),
                    "expiry": expiry})
                row["items"].append(item)
                row["grant_ids"].append(grant["id"])

            granted_paths = {grant["path"] for grant in database.get_grants()}

            # Counted in files with a lock, as the status bar does (PC review of 2f251d1, R4: «1 locked»
            # there, «3 locked things» here). Invisible files don't count: nobody sees them anyway.
            locked_files = (core.shares.share_dbs.get("buddy_files") or {}) if core.shares is not None else {}

            for file_path in locked_files:
                if not any(path_is_inside(file_path, granted_path, database.case_insensitive_paths)
                           for granted_path in granted_paths):
                    locked_without_access.append(os.path.basename(file_path))

        people = {row["username"] for row in rows.values()}
        self.groups_list.refresh()
        self.access_filter_buttons["people"][1].set_text(humanize(len(people)))
        self.access_filter_buttons["groups"][1].set_text(humanize(self.groups_list.get_num_groups()))
        num_in_groups = len({row["username"] for row in rows.values() if row["group_id"] is not None})
        num_individual = len({row["username"] for row in rows.values() if row["group_id"] is None})

        self.access_summary.set_text(
            ngettext("%(num)s person has access to your locked files",
                     "%(num)s people have access to your locked files", len(people)) % {"num": len(people)})
        self.access_detail.set_text(
            "· " + _("%(groups)s by group, %(people)s individual") % {
                "groups": num_in_groups, "people": num_individual} if people else "")

        if len(locked_without_access) == 1:
            self.access_nobody.set_text(
                _("Nobody can download «%(item)s»") % {"item": locked_without_access[0]})
        elif locked_without_access:
            self.access_nobody.set_text(
                ngettext("Nobody can download %(num)s locked file", "Nobody can download %(num)s locked files",
                         len(locked_without_access)) % {"num": humanize(len(locked_without_access))})
        else:
            self.access_nobody.set_text("")

        for row in sorted(rows.values(), key=lambda row: (row["username"].lower(), row["how"])):
            person = Gtk.Box(spacing=8)
            person.append(self._avatar(row["username"]))
            person.append(_label(row["username"], css_classes=("heading",)))

            if row["group_id"] is not None:
                button = Gtk.Button(label=_("Remove from Group"))
                button.connect("clicked", self.on_remove_from_group, row["group_id"], row["username"])
                how_icon = "system-users-symbolic"
            else:
                button = Gtk.Button(label=_("Remove Access"))
                button.connect("clicked", self.on_remove_access, row["grant_ids"])
                how_icon = "avatar-default-symbolic"

            self.access_list.append(self._access_row_box(
                person,
                self._icon_and_label("sd-lock-symbolic", " · ".join(sorted(set(row["items"])))),
                self._icon_and_label(how_icon, row["how"], css_classes=("dim-label",)),
                _label(row["expiry"]),
                button))

    def on_remove_access(self, _button, grant_ids):

        database = _get_database()

        if database is not None:
            for grant_id in grant_ids:
                database.revoke_grant(grant_id)

        self.refresh_access()
        self.refresh_files()

    def on_remove_from_group(self, _button, group_id, username):

        database = _get_database()

        if database is not None:
            database.remove_group_member(group_id, username)

        self.refresh_access()
        self.refresh_files()

    # Access requests #

    def _build_requests_view(self):

        self.requests_stack = Gtk.Stack(vexpand=True)

        # «Pending | Answers | Automatic Rules» filter the list (D-330)
        header = Gtk.Box(spacing=8)

        group_button = None
        self.request_tab_buttons = {}

        for page_id, tab_title in (
            ("pending", _("Pending Requests")),
            ("answered", _("Answers")),
            ("rules", _("Automatic Rules"))
        ):
            tab_box = Gtk.Box(spacing=6)
            tab_box.append(Gtk.Label(label=tab_title))

            if page_id == "pending":
                self.pending_badge = Gtk.Label(visible=False)
                tab_box.append(self.pending_badge)

            button = Gtk.ToggleButton(child=tab_box, group=group_button)
            button.add_css_class("sd-chip")
            button.connect("toggled", self.on_request_tab_toggled, page_id)
            header.append(button)
            self.request_tab_buttons[page_id] = button
            group_button = group_button or button

        # Pending: three cards as in the mockup: the list, the request, and their library
        pending_box = Gtk.Box(spacing=12)
        self.request_list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
        self.request_list.add_css_class("sd-request-list")
        self.request_list.set_placeholder(self._create_empty_state(
            "sd-lock-symbolic", _("No pending requests"),
            _("When someone wants one of your gems, it will show up here.")))
        self.request_list.connect("row-selected", self.on_request_selected)
        request_list_card = Gtk.ScrolledWindow(child=self.request_list, vexpand=True, width_request=260,
                                               hscrollbar_policy=Gtk.PolicyType.NEVER)
        add_css_class(request_list_card, "sd-card")
        pending_box.append(request_list_card)

        self.request_detail = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin_start=16,
                                      margin_end=16, margin_top=16, margin_bottom=16)
        self.request_detail.add_css_class("sd-request-detail")
        detail_card = Gtk.ScrolledWindow(child=self.request_detail, vexpand=True, hexpand=True,
                                         hscrollbar_policy=Gtk.PolicyType.NEVER)
        add_css_class(detail_card, "sd-card")
        pending_box.append(detail_card)
        self.request_list_card = request_list_card
        self.request_detail_card = detail_card

        self.request_library = RequestLibrary(self.window)
        pending_box.append(self.request_library.widget)
        self.requests_stack.add_named(pending_box, "pending")

        # Answered
        self.answered_list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self.answered_list.add_css_class("sd-access-list")
        self.answered_list.set_placeholder(self._create_empty_state(
            "sd-history-symbolic", _("You haven't answered any request yet"),
            _("Your answers stay here, so you can see who you gave access to and who you said no to.")))
        answered_card = Gtk.ScrolledWindow(child=self.answered_list, vexpand=True,
                                           hscrollbar_policy=Gtk.PolicyType.NEVER)
        add_css_class(answered_card, "sd-card")
        self.requests_stack.add_named(answered_card, "answered")

        # Automatic rules
        self.requests_stack.add_named(self._build_rules(), "rules")
        self.request_tab_buttons["pending"].set_active(True)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        box.append(header)
        box.append(self.requests_stack)
        return box

    def on_request_tab_toggled(self, button, page_id):

        if button.get_active():
            self.requests_stack.set_visible_child_name(page_id)

    def _build_rules(self):

        # Each rule in its own card, as in Settings: 16 px inside, the switch away from the edge
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        options = config.sections["souldigger"]

        for key, title, description in (
            ("requests_accept_groups", _("Automatically accept people in your groups"),
             _("Someone in a group downloads what you gave to that group without asking. "
               "Following someone gives them no access.")),
            ("requests_accept_downloaded", _("Accept people who already downloaded from you without problems"),
             _("Useful for trusted people who aren't in any group yet.")),
            ("requests_ignore_repeats", _("Ignore repeated requests from the same user for 24 h"),
             _("So nobody can pester you."))
        ):
            row = Gtk.Box(spacing=16, margin_start=16, margin_end=16, margin_top=8, margin_bottom=8)
            text_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True,
                               valign=Gtk.Align.CENTER)
            text_box.append(_label(title, css_classes=("sd-settings-row-title",), wrap=True))
            text_box.append(_label(description, css_classes=("sd-t2", "sd-small"), wrap=True))
            switch = Gtk.Switch(active=options[key], valign=Gtk.Align.CENTER)
            switch.connect("notify::active", self.on_rule_toggled, key)
            row.append(text_box)
            row.append(switch)

            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            add_css_class(card, "sd-card")
            add_css_class(card, "sd-settings-card")
            card.append(row)
            box.append(card)

        note = _label(_("Rules answer the requests that match them automatically. The others wait for you "
                        "in Pending, also those that arrive while you're away."),
                      css_classes=("sd-t2", "sd-small"), wrap=True)
        note.set_margin_top(8)
        note.set_margin_start(16)
        box.append(note)
        return Gtk.ScrolledWindow(child=box, vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)

    @staticmethod
    def on_rule_toggled(switch, _param, key):
        config.sections["souldigger"][key] = switch.get_active()
        config.write_configuration()

    def refresh_requests(self):

        if not hasattr(self, "request_list"):
            return

        database = _get_database()
        pending = database.get_access_requests("pending") if database is not None else []

        _clear(self.request_list)
        selected_row = None

        for request in pending:
            items = database.get_access_request_items(request["id"])
            names = [item["name"] or _real_name(item["path"]) for item in items]
            item_text = names[0] if len(names) == 1 else _("%(item)s and %(num)s more") % {
                "item": names[0], "num": len(names) - 1}

            text_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True)
            top = Gtk.Box(spacing=6)
            top.append(_label(request["username"], css_classes=("sd-request-name",)))

            if core.souldigger.uses_souldigger(request["username"]):
                top.append(self._souldigger_mark())

            top.append(Gtk.Box(hexpand=True))
            top.append(_label(_format_when(request["created_at"]), css_classes=("dim-label",)))
            text_box.append(top)
            text_box.append(self._icon_and_label("sd-lock-symbolic", item_text))

            row_box = Gtk.Box(spacing=12, margin_top=6, margin_bottom=6, margin_start=6, margin_end=6)
            row_box.append(self._avatar(request["username"], valign=Gtk.Align.START))
            row_box.append(text_box)

            row = Gtk.ListBoxRow(child=row_box)
            row.request_id = request["id"]
            self.request_list.append(row)

            if request["id"] == self.current_request_id:
                selected_row = row

        if selected_row is None:
            selected_row = self.request_list.get_row_at_index(0)

        self.request_list.select_row(selected_row)

        if selected_row is None:
            self.current_request_id = None
            self._show_request_detail(None)

        # Answers
        _clear(self.answered_list)

        for request in database.get_access_requests("answered")[:200] if database is not None else []:
            for item in database.get_access_request_items(request["id"]):
                row_box = Gtk.Box(spacing=12, margin_start=12, margin_end=12, margin_top=6, margin_bottom=6)
                user_label = _label(request["username"], css_classes=("heading",))
                user_label.set_size_request(160, -1)
                item_label = _label(item["name"] or _real_name(item["path"]))
                item_label.set_hexpand(True)
                result = _("Access given") if item["result"] == "granted" else _("Denied")
                row_box.append(user_label)
                row_box.append(item_label)
                row_box.append(_label(result, css_classes=("dim-label",)))
                row_box.append(_label(_format_when(request["answered_at"]), css_classes=("dim-label",)))
                self.answered_list.append(row_box)

        # With nothing pending, the empty page takes the whole width (D-332)
        self.request_list_card.set_hexpand(not pending)
        self.request_detail_card.set_visible(bool(pending))
        self.request_library.widget.set_visible(bool(pending))

        # Number of pending requests on the buttons
        for badge in (self.requests_badge, self.pending_badge):
            badge.set_text(str(len(pending)))
            badge.set_visible(bool(pending))

    def on_request_selected(self, _list_box, row):

        if row is None:
            return

        self.current_request_id = row.request_id
        self._show_request_detail(row.request_id)

    def _show_request_detail(self, request_id):

        _clear(self.request_detail)
        self.request_item_switches = {}
        database = _get_database()

        if request_id is None or database is None:
            return

        request = database.get_access_request(request_id)

        if request is None:
            return

        username = request["username"]
        person = database.get_person(username)
        is_following = person is not None and bool(person["following"])
        relation = [_("You follow them") if is_following else _("You don't follow them")]

        if core.souldigger.uses_souldigger(username):
            relation.append(_("uses Souldigger"))

        self.request_library.show_user(username)

        # Who: avatar, name, Profile / Follow / Message
        header = Gtk.Box(spacing=12)
        header.append(self._avatar(username, large=True))
        name_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True, valign=Gtk.Align.CENTER)
        name_row = Gtk.Box(spacing=6)
        name_row.append(_label(username, css_classes=("sd-request-title",)))

        if core.souldigger.uses_souldigger(username):
            name_row.append(self._souldigger_mark())

        name_box.append(name_row)
        name_box.append(_label(" · ".join(relation), css_classes=("dim-label",), wrap=True))
        header.append(name_box)

        buttons = [
            ("sd-person-symbolic", _("Profile"), lambda *_a: core.userinfo.show_user(username))
        ]

        if not is_following:
            buttons.append(("sd-person-add-symbolic", _("Follow"),
                            lambda *_a: self.on_follow(username, request_id)))

        buttons.append(("sd-chat-symbolic", _("Message"), lambda *_a: core.privatechat.show_user(username)))

        for icon_name, label, callback in buttons:
            button = Gtk.Button(child=self._icon_and_label(icon_name, label), valign=Gtk.Align.CENTER)
            button.connect("clicked", callback)
            header.append(button)

        self.request_detail.append(header)
        self.request_detail.append(Gtk.Separator(margin_top=4, margin_bottom=4))

        # What we know about them, from our own history
        stats = self._create_request_stats(username, database, person)
        self.request_detail.append(stats)
        self.request_detail.append(Gtk.Separator(margin_top=4, margin_bottom=4))

        # What they ask for: one switch per thing when there's more than one (D-024)
        items = database.get_access_request_items(request_id)
        self.request_detail.append(_label(_("Asks for access to"), css_classes=("dim-label",)))

        for item in items:
            row = Gtk.Box(spacing=8)
            row.append(Gtk.Image(icon_name="sd-lock-symbolic"))
            row.append(_label(item["name"] or _real_name(item["path"]), css_classes=("sd-request-item",)))
            row.append(_label(self._describe_item(item["path"]), css_classes=("dim-label",)))

            if len(items) > 1:
                switch = Gtk.Switch(active=True, valign=Gtk.Align.CENTER, halign=Gtk.Align.END, hexpand=True)
                self.request_item_switches[item["path"]] = switch
                row.append(switch)

            self.request_detail.append(row)

        if len(items) == 1:
            mode = database.get_effective_rule(items[0]["path"])[1]
            current = {PathMode.LOCKED: _("With permission"), PathMode.INVISIBLE: _("Invisible")}.get(
                mode, _("No lock"))
            self.request_detail.append(_label(_("Current lock: %(lock)s") % {"lock": current},
                                              css_classes=("dim-label",)))

        if request["message"]:
            self.request_detail.append(_label(_("Their message"), css_classes=("dim-label",)))
            message = _label(request["message"], wrap=True)
            message.add_css_class("sd-quote")
            self.request_detail.append(message)

        self.request_detail.append(_label(_("Your reply · optional"), css_classes=("dim-label",)))
        self.reply_view = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR, accepts_tab=False,
                                       top_margin=8, bottom_margin=8, left_margin=10, right_margin=10)
        self.reply_view.add_css_class("sd-reply")
        self.reply_view.set_size_request(-1, 64)
        reply_placeholder = _label(
            _("For example: «I'll give it to you if you send me Haha Sound» · it arrives as a private message, "
              "whether you accept or not"), css_classes=("dim-label",), wrap=True)
        reply_placeholder.set_can_target(False)
        reply_placeholder.set_valign(Gtk.Align.START)
        reply_placeholder.set_margin_start(10)
        reply_placeholder.set_margin_top(8)
        reply_overlay = Gtk.Overlay(child=self.reply_view)
        reply_overlay.add_overlay(reply_placeholder)
        self.reply_view.get_buffer().connect(
            "changed", lambda buffer: reply_placeholder.set_visible(buffer.get_char_count() == 0))
        self.request_detail.append(reply_overlay)

        # «Dona accés · 7 dies» with the duration menu, and Deny
        last_duration = config.sections["souldigger"]["last_grant_duration"]
        self.grant_duration = last_duration if last_duration in DURATION_LABELS else GrantDuration.WEEK

        self.give_button = Gtk.Button()
        self.give_button.add_css_class("suggested-action")
        self.give_button.connect("clicked", self.on_give_access, request_id, items)

        duration_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)

        for duration, duration_label in DURATION_LABELS.items():
            duration_button = Gtk.Button(label=duration_label)
            duration_button.add_css_class("flat")
            duration_button.connect("clicked", self.on_duration_chosen, duration)
            duration_box.append(duration_button)

        self.duration_popover = Gtk.Popover(child=duration_box)
        duration_button = Gtk.MenuButton(popover=self.duration_popover)
        duration_button.add_css_class("suggested-action")

        split_button = Gtk.Box()
        split_button.add_css_class("linked")
        split_button.append(self.give_button)
        split_button.append(duration_button)
        self._update_give_button()

        deny_button = Gtk.Button(child=self._icon_and_label("sd-prohibited-symbolic", _("Deny")))
        deny_button.connect("clicked", self.on_deny, request_id)

        # The buttons stay at the bottom of the card, below a line
        self.request_detail.append(Gtk.Box(vexpand=True))
        self.request_detail.append(Gtk.Separator(margin_top=8))

        buttons = Gtk.Box(spacing=12, margin_top=4)
        buttons.append(split_button)
        remember_label = _label(_("We remember the last duration"), css_classes=("dim-label",))
        remember_label.set_ellipsize(Pango.EllipsizeMode.NONE)  # It was cut: in two lines when narrow
        remember_label.set_wrap(True)
        remember_label.set_hexpand(True)
        buttons.append(remember_label)
        buttons.append(deny_button)
        self.request_detail.append(buttons)

    @classmethod
    def _create_request_stats(cls, username, database, person):

        stats = Gtk.Box(spacing=32)
        watched_user = core.users.watched.get(username)
        browsed_user = core.userbrowse.users.get(username)
        num_shared = browsed_user.num_files if browsed_user is not None else None

        if num_shared is None and watched_user is not None:
            num_shared = watched_user.stats.num_files or None

        stat_rows = [
            (_("Shares"), cls._files_text(num_shared)) if num_shared is not None else None,
            (_("Downloaded From You"), cls._files_text(database.count_finished_transfers(username, "up"))),
            (_("You Downloaded From Them"), cls._files_text(database.count_finished_transfers(username, "down"))),
            (_("Your Rating"), None)
        ]

        for stat_row in stat_rows:
            if stat_row is None:
                continue

            title, value = stat_row
            stat = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            stat.append(_label(title, css_classes=("dim-label",)))
            stat.append(_label(value, css_classes=("heading",)) if value is not None
                        else cls._stars(person["stars"] if person is not None else None))
            stats.append(stat)

        return stats

    @staticmethod
    def _souldigger_mark():

        mark = Gtk.Image(icon_name="sd-logo-symbolic", tooltip_text=_("Uses Souldigger"))
        add_css_class(mark, "sd-accent-icon")
        return mark

    @staticmethod
    def _stars(stars):
        """Five stars, the given ones in the accent colour (W-Peticions)."""

        box = Gtk.Box(spacing=2, tooltip_text=_("Not rated") if stars is None else None)

        for index in range(5):
            # The same star icons as the rating in Users, not a ★ character (it was smaller and grey)
            is_on = stars is not None and index < stars
            star = Gtk.Image(icon_name="sd-star-filled-symbolic" if is_on else "sd-star-symbolic")
            add_css_class(star, "sd-star-on" if is_on else "sd-star-off")
            box.append(star)

        return box

    @staticmethod
    def _files_text(num):
        return ngettext("%(num)s file", "%(num)s files", num) % {"num": num}

    @staticmethod
    def _describe_item(path):
        """« · carpeta · 14 fitxers · 612 MB» or « · 18 MB»."""

        encoded_path = encode_path(path, prefix=False)

        try:
            if not os.path.isdir(encoded_path):
                return "· " + human_size(os.path.getsize(encoded_path))

            num_files = total_size = 0

            for folder_path, _folders, files in os.walk(encoded_path):
                for file_name in files:
                    num_files += 1
                    total_size += os.path.getsize(os.path.join(folder_path, file_name))

        except OSError:
            return ""

        return " · ".join(("", _("folder"), ngettext("%(num)s file", "%(num)s files", num_files) % {
            "num": num_files}, human_size(total_size))).strip()

    def _update_give_button(self):
        self.give_button.set_label(
            _("Give Access · %(duration)s") % {"duration": DURATION_LABELS[self.grant_duration].lower()})

    def on_duration_chosen(self, _button, duration):

        self.grant_duration = duration
        self.duration_popover.popdown()
        self._update_give_button()

    def on_follow(self, username, request_id):

        database = _get_database()

        if database is not None:
            database.follow(username)

        self._show_request_detail(request_id)

    def _get_reply(self):

        buffer = self.reply_view.get_buffer()
        return buffer.get_text(buffer.get_start_iter(), buffer.get_end_iter(), False).strip() or None

    def on_give_access(self, _button, request_id, items):

        duration = self.grant_duration
        granted_paths = [
            item["path"] for item in items
            if item["path"] not in self.request_item_switches or self.request_item_switches[item["path"]].get_active()
        ]
        core.accessrequests.answer(request_id, granted_paths, duration=duration,
                                   reply=self._get_reply())

    def on_deny(self, _button, request_id):
        core.accessrequests.deny(request_id, reply=self._get_reply())
