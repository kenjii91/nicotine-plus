# SPDX-FileCopyrightText: 2020-2026 Nicotine+ Contributors
# SPDX-FileCopyrightText: 2018 Mutnick <mutnick@techie.com>
# SPDX-FileCopyrightText: 2016-2017 Michael Labouebe <gfarmerfr@free.fr>
# SPDX-FileCopyrightText: 2008-2011 quinox <quinox@users.sf.net>
# SPDX-FileCopyrightText: 2009 hedonist <ak@sensi.org>
# SPDX-FileCopyrightText: 2006-2009 daelstorm <daelstorm@gmail.com>
# SPDX-FileCopyrightText: 2003-2004 Hyriand <hyriand@thegraveyard.org>
# SPDX-License-Identifier: GPL-3.0-or-later

import os
import time

from html import escape as escape_markup

from dataclasses import dataclass
from itertools import islice

from gi.repository import GLib
from gi.repository import GObject
from gi.repository import Gtk
from gi.repository import Pango

from pynicotine.config import config
from pynicotine.core import core
from pynicotine.gtkgui.application import GTK_API_VERSION
from pynicotine.gtkgui.dialogs.fileproperties import FileProperties
from pynicotine.gtkgui.widgets import clipboard
from pynicotine.gtkgui.widgets import ui
from pynicotine.gtkgui.widgets.accelerator import Accelerator
from pynicotine.gtkgui.widgets.popupmenu import PopupMenu
from pynicotine.gtkgui.widgets.popupmenu import FilePopupMenu
from pynicotine.gtkgui.widgets.popupmenu import UserPopupMenu
from pynicotine.gtkgui.widgets.theme import SOULDIGGER_THEME_ENABLED
from pynicotine.gtkgui.widgets.theme import add_css_class
from pynicotine.gtkgui.widgets.theme import get_file_type_icon_name
from pynicotine.gtkgui.widgets.theme import get_souldigger_semantic_color
from pynicotine.gtkgui.widgets.theme import remove_css_class
from pynicotine.gtkgui.widgets.columnview import ColumnTreeView
from pynicotine.gtkgui.widgets.columnview import format_quality
from pynicotine.gtkgui.widgets.columnview import get_list_view_class
from pynicotine.gtkgui.widgets.treeview import create_grouping_menu
from pynicotine.slskmessages import TransferRejectReason
from pynicotine.sddb import TO_LISTEN_TAG
from pynicotine.transfers import Transfer
from pynicotine.transfers import TransferStatus
from pynicotine.utils import UINT64_LIMIT
from pynicotine.utils import human_length
from pynicotine.utils import human_size
from pynicotine.utils import human_speed
from pynicotine.utils import humanize


@dataclass(slots=True, eq=False)
class TransferParent:
    username: str
    folder_path: str | None = None
    status: str | None = None
    current_byte_offset: int | None = None
    size: int = 0
    speed: float = 0
    time_elapsed: float = 0


class Transfers:

    STATUSES = {
        TransferStatus.QUEUED: _("Queued"),
        TransferStatus.QUEUED_PRIORITIZED: _("Queued (prioritized)"),
        TransferStatus.QUEUED_PRIVILEGED: _("Queued (privileged)"),
        TransferStatus.GETTING_STATUS: _("Getting status"),
        TransferStatus.TRANSFERRING: _("Transferring"),
        TransferStatus.CONNECTION_CLOSED: _("Connection closed"),
        TransferStatus.CONNECTION_TIMEOUT: _("Connection timeout"),
        TransferStatus.USER_LOGGED_OFF: _("User logged off"),
        TransferStatus.PAUSED: _("Paused"),
        TransferStatus.CANCELLED: _("Cancelled"),
        TransferStatus.FINISHED: _("Finished"),
        TransferStatus.FILTERED: _("Filtered"),
        TransferStatus.DOWNLOAD_FOLDER_ERROR: _("Download folder error"),
        TransferStatus.LOCAL_FILE_ERROR: _("Local file error"),
        TransferStatus.NOT_ENOUGH_SHARED_FILES: _("Paused: not enough shared files"),
        TransferRejectReason.BANNED: _("Banned"),
        TransferRejectReason.FILE_NOT_SHARED: _("File not shared"),
        TransferRejectReason.PENDING_SHUTDOWN: _("Pending shutdown"),
        TransferRejectReason.FILE_READ_ERROR: _("File read error")
    }
    STATUS_PRIORITIES = {
        TransferStatus.FILTERED: 0,
        TransferStatus.FINISHED: 1,
        TransferStatus.PAUSED: 2,
        TransferStatus.NOT_ENOUGH_SHARED_FILES: 3,
        TransferStatus.CANCELLED: 3,
        TransferStatus.QUEUED: 4,
        TransferStatus.QUEUED_PRIORITIZED: 4,
        TransferStatus.QUEUED_PRIVILEGED: 4,
        TransferStatus.USER_LOGGED_OFF: 5,
        TransferStatus.CONNECTION_CLOSED: 6,
        TransferStatus.CONNECTION_TIMEOUT: 7,
        TransferRejectReason.FILE_NOT_SHARED: 8,
        TransferRejectReason.PENDING_SHUTDOWN: 9,
        TransferRejectReason.FILE_READ_ERROR: 10,
        TransferStatus.LOCAL_FILE_ERROR: 11,
        TransferStatus.DOWNLOAD_FOLDER_ERROR: 12,
        TransferRejectReason.BANNED: 13,
        TransferStatus.GETTING_STATUS: 9998,
        TransferStatus.TRANSFERRING: 9999
    }
    PENDING_ITERATOR_REBUILD = 0
    PENDING_ITERATOR_ADD = 1
    PENDING_ITERATORS = {PENDING_ITERATOR_REBUILD, PENDING_ITERATOR_ADD}
    UNKNOWN_STATUS_PRIORITY = 1000

    retry_label = abort_label = None
    transfer_page = user_counter = file_counter = expand_button = expand_icon = grouping_button = status_label = None

    def __init__(self, window, transfer_type):

        (
            self.clear_all_button,
            self.clear_all_label,
            self.container,
            self.tree_container
        ) = ui.load(scope=self, path=f"{transfer_type}s.ui")

        self.window = window
        self.type = transfer_type

        if GTK_API_VERSION >= 4:
            inner_button = next(iter(self.clear_all_button))
            self.clear_all_button.set_has_frame(False)
            self.clear_all_label.set_mnemonic_widget(inner_button)

        self.transfer_list = {}
        self.users = {}
        self.paths = {}
        self.pending_folder_rows = set()
        self.pending_user_rows = set()
        self.grouping_mode = None
        self.row_id = 0
        self.file_properties = None
        self.initialized = False

        # Use dict instead of list for faster membership checks
        self.selected_users = {}
        self.selected_transfers = {}

        list_view_class = get_list_view_class()

        # Souldigger: one row per album (folder), with the user in it, as in the mockup
        self.sd_albums = list_view_class is ColumnTreeView

        self.tree_view = list_view_class(
            window, parent=self.tree_container, name=transfer_type,
            multi_select=True, persistent_sort=True, activate_row_callback=self.on_row_activated,
            delete_accelerator_callback=self.on_remove_transfers_accelerator,
            **({"column_overrides": self.get_album_column_overrides()} if self.sd_albums else {}),
            columns={
                # Visible columns
                "user": {
                    "column_type": "text",
                    "title": _("User"),
                    "width": 200,
                    "tooltip_callback": self.on_username_tooltip,
                    "sensitive_column": "is_sensitive_data",
                    "text_underline_column": "username_underline_data"
                },
                "path": {
                    "column_type": "text",
                    "title": _("Folder"),
                    "width": 200,
                    "expand_column": True,
                    "tooltip_callback": self.on_folder_path_tooltip,
                    "sensitive_column": "is_sensitive_data"
                },
                "file_type": {
                    "column_type": "icon",
                    "title": _("File Type"),
                    "width": 40,
                    "hide_header": True,
                    "sensitive_column": "is_sensitive_data"
                },
                "filename": {
                    "column_type": "text",
                    "title": _("Filename"),
                    "width": 200,
                    "expand_column": True,
                    "tooltip_callback": self.on_file_path_tooltip,
                    "sensitive_column": "is_sensitive_data"
                },
                "quality": {
                    "column_type": "text",
                    "title": _("Quality"),
                    "width": 150,
                    "sensitive_column": "is_sensitive_data"
                },
                "status": {
                    "column_type": "text",
                    "title": _("Status"),
                    "width": 140,
                    "sensitive_column": "is_sensitive_data"
                },
                "queue_position": {
                    "column_type": "number",
                    "title": _("Queue"),
                    "width": 90,
                    "sort_column": "queue_position_data"
                },
                "percent": {
                    "column_type": "progress",
                    "title": _("Percent"),
                    "width": 90,
                    "sensitive_column": "is_sensitive_data"
                },
                "size": {
                    "column_type": "number",
                    "title": _("Size"),
                    "width": 180,
                    "sort_column": "size_data",
                    "sensitive_column": "is_sensitive_data"
                },
                "speed": {
                    "column_type": "number",
                    "title": _("Speed"),
                    "width": 100,
                    "sort_column": "speed_data",
                    "sensitive_column": "is_sensitive_data"
                },
                "time_elapsed": {
                    "column_type": "number",
                    "title": _("Time Elapsed"),
                    "width": 140,
                    "sort_column": "time_elapsed_data",
                    "sensitive_column": "is_sensitive_data"
                },
                "time_left": {
                    "column_type": "number",
                    "title": _("Time Left"),
                    "width": 140,
                    "sort_column": "time_left_data",
                    "sensitive_column": "is_sensitive_data"
                },

                # Hidden data columns
                "size_data": {"data_type": GObject.TYPE_UINT64},
                "current_bytes_data": {"data_type": GObject.TYPE_UINT64},
                "speed_data": {"data_type": GObject.TYPE_UINT64},
                "queue_position_data": {"data_type": GObject.TYPE_UINT},
                "time_elapsed_data": {"data_type": GObject.TYPE_INT},
                "time_left_data": {"data_type": GObject.TYPE_UINT64},
                "is_sensitive_data": {"data_type": GObject.TYPE_BOOLEAN},
                "username_underline_data": {"data_type": Pango.Underline},
                "transfer_data": {"data_type": GObject.TYPE_PYOBJECT},
                "id_data": {
                    "data_type": GObject.TYPE_INT,
                    "default_sort_type": "ascending",
                    "iterator_key": True
                }
            }
        )

        self.sd_summary_label = None
        self.sd_show_bar = self.sd_toolbar_actions = None
        self.sd_summary_timer_id = None
        self.sd_show = "all"
        self.sd_show_chips = {}
        self.sd_search_entry = None
        self.sd_to_listen = None
        self.sd_pending_clear = None
        self.sd_undo_revealer = None
        self.sd_undo_label = None
        self.sd_undo_progress = None
        self.sd_undo_timer_id = None
        self.sd_undo_start = 0
        self.sd_incomplete = frozenset()
        self.sd_num_albums = 0

        if self.sd_albums:
            self.tree_view.group_row_class = "sd-group-row"

        Accelerator("<Primary>t", self.tree_view.widget, self.on_abort_transfers_accelerator)
        Accelerator("<Primary>s", self.tree_view.widget, self.on_retry_transfers_accelerator)
        Accelerator("<Alt>Return", self.tree_view.widget, self.on_file_properties_accelerator)

        self.expanding = False
        self.expand_mode = config.sections["transfers"][f"expand_{transfer_type}s"]
        self.expand_button.set_active(self.expand_mode != "none")
        self.expand_button.connect("toggled", self.on_toggle_expand_all)
        self.update_expand_state()

        menu = create_grouping_menu(
            window, config.sections["transfers"][f"group{transfer_type}s"], self.on_toggle_grouping)
        self.grouping_button.set_menu_model(menu)

        if GTK_API_VERSION >= 4:
            inner_button = next(iter(self.grouping_button))
            add_css_class(widget=inner_button, css_class="image-button")

            # Workaround for GTK bug where clicks stop working after clicking inside popover once
            if os.environ.get("GDK_BACKEND") == "broadway":
                popover = list(self.grouping_button)[-1]
                popover.set_has_arrow(False)

        self.popup_menu_users = UserPopupMenu(window.application, tab_name="transfers")
        self.popup_menu_clear = PopupMenu(window.application)
        self.popup_menu_clear.set_menu_button(self.clear_all_button)

        self.popup_menu_copy_search = PopupMenu(window.application)
        self.popup_menu_copy_search.add_items(
            ("#" + _("Copy File Path"), self.on_copy_file_path),
            ("#" + _("Copy File URL"), self.on_copy_file_url),
            ("#" + _("Copy Folder URL"), self.on_copy_folder_url),
            ("", None),
            ("#" + _("Search for Folder Name"), self.on_search_folder_name),
            ("#" + _("Search for File Name"), self.on_search_filename)
        )

        self.popup_menu = FilePopupMenu(
            window.application, parent=self.tree_view.widget, callback=self.on_popup_menu
        )
        if SOULDIGGER_THEME_ENABLED:
            self._sd_add_popup_items()

        elif not self.window.application.isolated_mode:
            self.popup_menu.add_items(
                ("#" + "open_file", self.on_open_file),
                ("#" + _("Open in File _Manager"), self.on_open_file_manager)
            )
        if not SOULDIGGER_THEME_ENABLED:
            self._add_nicotine_popup_items()

    def _sd_add_popup_items(self):
        """The file menu of the B-Win11 mockup (D-297)."""

        if not self.window.application.isolated_mode:
            self.popup_menu.add_items(
                ("#" + "open_file", self.on_open_file),
                ("#" + _("Open Folder"), self.on_open_file_manager),
                ("", None)
            )

        # As in the mockup: Pause, Try Again, Find Another Source, Remove | Copy Link, the person ›, Clear ›
        is_downloads = (type(self).__name__ == "Downloads")
        self.popup_menu.add_items(
            ("#" + (_("Pause") if is_downloads else _("Abort")), self.on_abort_transfer),
            ("#" + (_("Try Again") if is_downloads else _("Retry")), self.on_retry_transfer)
        )

        if is_downloads:
            self.popup_menu.add_items(("#" + _("Find Another Source"), self._on_sd_find_another_source))

        self.sd_popup_menu_clear = PopupMenu(self.window.application)
        self.sd_popup_menu_clear.add_items(
            ("#" + _("The Finished Ones"), self.on_clear_finished),  # pylint: disable=no-member
            ("#" + _("The Failed Ones"), self._on_sd_clear_failed),
            *((("#" + _("The Paused Ones"), self.on_clear_paused),) if is_downloads else ()),
            ("", None),
            ("#" + _("Everything…"), self.on_try_clear_all)  # pylint: disable=no-member
        )
        self.sd_popup_menu_clear.update_model()

        self.popup_menu.add_items(
            ("#" + _("Remove From List"), self.on_remove_transfer),
            ("", None),
            ("#" + _("Copy Link"), self.on_copy_file_url),
            (">" + "user_actions", self.popup_menu_users),
            (">" + _("Clear"), self.sd_popup_menu_clear)
        )
        self.popup_menu.update_model()
        self.popup_menu.set_accel_label(_("Remove From List"), "Delete")

        if not self.window.application.isolated_mode:
            self.popup_menu.set_accel_label("open_file", "Return")

    def _on_sd_clear_failed(self, *_args):
        self.clear_with_undo(statuses={
            TransferStatus.CANCELLED, TransferStatus.USER_LOGGED_OFF, TransferStatus.CONNECTION_CLOSED,
            TransferStatus.CONNECTION_TIMEOUT, TransferStatus.DOWNLOAD_FOLDER_ERROR,
            TransferStatus.LOCAL_FILE_ERROR, TransferStatus.NOT_ENOUGH_SHARED_FILES})

    def _on_sd_find_another_source(self, *_args):

        transfers = list(self.selected_transfers)

        if transfers:
            self.search_album(transfers[0].virtual_path.rpartition("\\")[0], transfers)

    def _add_nicotine_popup_items(self):

        self.popup_menu.add_items(
            ("#" + _("F_ile Properties"), self.on_file_properties),
            ("", None),
            ("#" + self.retry_label, self.on_retry_transfer),
            ("#" + self.abort_label, self.on_abort_transfer),
            ("#" + _("Remove"), self.on_remove_transfer),
            ("", None),
            ("#" + _("View User _Profile"), self.on_user_profile),
            ("#" + _("_Browse Folder"), self.on_browse_folder),
            ("", None),
            (">" + _("_Copy & Search"), self.popup_menu_copy_search),
            (">" + _("Clear All"), self.popup_menu_clear),
            (">" + _("User Actions"), self.popup_menu_users)
        )

    @staticmethod
    def get_quality_markup(view, row):
        """Quality column with "24 bits" in the accent colour (D-186)."""

        transfer = view.get_row_value(row, "transfer_data")

        if not isinstance(transfer, Transfer):
            return escape_markup(view.get_row_value(row, "quality") or "", quote=False)

        return format_quality(transfer.virtual_path.rpartition("\\")[2], transfer.file_attributes, markup=True)

    def get_album_column_overrides(self):
        """Columns of the mockup, in order: File, Size, Quality, Status, Progress, Speed."""

        hidden = {"default_visible": False}
        return {
            "filename": {"title": _("File"), "expander_column": True, "use_markup": True, "position": 0},
            "size": {"position": 1, "width": 90},
            "quality": {"position": 2, "use_markup": True, "text_callback": self.get_quality_markup},
            "status": {"position": 3, "width": 170, "use_markup": True, "text_callback": self.get_status_markup},
            "percent": {"title": _("Progress"), "position": 4, "width": 100},
            "speed": {"position": 5, "width": 80},
            **({"to_listen": {"virtual": True, "column_type": "button", "title": "", "hide_header": True,
                              "position": 6, "width": 170, "label_callback": self.get_to_listen_button,
                              "click_callback": self.on_to_listen_clicked,
                              "css_classes": ("sd-row-tag-on", "sd-row-tag-off", "sd-row-neutral")}}
               if self.type == "download" else {}),
            "sd_more": {"virtual": True, "column_type": "button", "title": "", "hide_header": True,
                        "position": 7, "width": 40, "label_callback": self._get_sd_more_button,
                        "click_callback": self._on_sd_more_clicked, "pass_widget": True,
                        "css_classes": ("sd-row-more",)},
            "user": hidden,
            "path": hidden,
            "file_type": hidden,
            "queue_position": hidden,
            "time_elapsed": hidden,
            "time_left": hidden
        }

    def create_album_toolbar(self):
        """Toolbar of the mockup: "3 albums · 1.2 MB/s" and the actions at the top,
        instead of the counters at the top and the actions at the bottom."""

        if not self.sd_albums:
            return

        # Users / Files counters → summary
        for counter in (self.user_counter, self.file_counter):
            counter.get_parent().get_parent().set_visible(False)

        self.sd_summary_label = Gtk.Label(valign=Gtk.Align.CENTER, margin_start=12)
        add_css_class(self.sd_summary_label, "sd-toolbar-summary")
        self.toolbar_start_content.append(self.sd_summary_label)  # pylint: disable=no-member

        # Expand and grouping buttons: albums are opened and closed one by one
        self.expand_button.get_parent().set_visible(False)

        actions = Gtk.Box(spacing=2, valign=Gtk.Align.CENTER)
        add_css_class(actions, "sd-toolbar-actions")
        buttons = [
            ("sd-resume-symbolic", self.retry_label, self.on_retry_transfer),
            ("sd-pause-symbolic", self.abort_label, self.on_abort_transfer)
        ]

        if type(self).__name__ == "Downloads":
            # As in the mockup, also for failed downloads (Resume is for paused ones)
            buttons.append(("sd-retry-symbolic", _("_Try Again"), self.on_retry_transfer))

        if not self.window.application.isolated_mode:
            buttons.append(("sd-folder-open-symbolic", _("_Open Folder"), self.on_open_file_manager))

        buttons += [
            None,
            ("sd-remove-symbolic", _("_Remove"), self.on_remove_transfer),
            ("sd-clear-symbolic", _("Clear _Finished"), self.on_clear_finished)  # pylint: disable=no-member
        ]

        for button_data in buttons:
            if button_data is None:
                separator = Gtk.Separator(orientation=Gtk.Orientation.VERTICAL)
                add_css_class(separator, "sd-tab-sep")
                actions.append(separator)
                continue

            icon_name, label, callback = button_data
            content = Gtk.Box(spacing=6)
            content.append(Gtk.Image(icon_name=icon_name))
            content.append(Gtk.Label(label=label, use_underline=True))
            button = Gtk.Button(child=content)
            add_css_class(button, "flat")
            add_css_class(button, "sd-toolbar-button")
            button.connect("clicked", callback)
            actions.append(button)

        self.toolbar_end_content.append(actions)  # pylint: disable=no-member
        self.sd_toolbar_actions = actions

        # The old action bar at the bottom of the list
        self.container.get_last_child().set_visible(False)

        if self.type == "download":
            self.create_show_bar()

        self.create_undo_bar()

        self.update_album_summary()
        self.sd_summary_timer_id = GLib.timeout_add_seconds(1, self.update_album_summary)

    # Clear and remove with «Undo» for about 6 seconds, and Ctrl+Z (D-087) #

    UNDO_SECONDS = 6

    def create_undo_bar(self):

        undo_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        add_css_class(undo_box, "sd-undo-bar")

        content = Gtk.Box(spacing=12, margin_start=12, margin_end=6)
        self.sd_undo_label = Gtk.Label(hexpand=True, xalign=0, valign=Gtk.Align.CENTER)
        content.append(self.sd_undo_label)

        undo_button = Gtk.Button(label=_("_Undo"), use_underline=True, valign=Gtk.Align.CENTER)
        add_css_class(undo_button, "flat")
        add_css_class(undo_button, "sd-undo-button")
        undo_button.connect("clicked", self.on_undo_clear)
        content.append(undo_button)
        undo_box.append(content)

        # A bar that empties while «Undo» is possible
        self.sd_undo_progress = Gtk.ProgressBar(fraction=1)
        add_css_class(self.sd_undo_progress, "sd-undo-progress")
        undo_box.append(self.sd_undo_progress)

        self.sd_undo_revealer = Gtk.Revealer(
            child=undo_box, reveal_child=False, margin_start=12, margin_end=12, margin_bottom=12,
            transition_type=Gtk.RevealerTransitionType.SLIDE_UP)
        self.container.append(self.sd_undo_revealer)

        Accelerator("<Primary>z", self.container, self.on_undo_clear_accelerator)

    def _get_core_transfers(self):
        return core.downloads.transfers if self.type == "download" else core.uploads.transfers

    def _commit_clear(self, transfers):
        """Really clear them, once «Undo» is no longer possible."""

        core_transfers = self._get_core_transfers()
        transfers = [transfer for transfer in transfers
                     if core_transfers.get(transfer.username + transfer.virtual_path) is transfer]

        if not transfers:
            return

        if self.type == "download":
            core.downloads.clear_downloads(downloads=transfers)
        else:
            core.uploads.clear_uploads(uploads=transfers)

    def clear_with_undo(self, transfers=None, statuses=None):
        """Clear transfers (all, of some statuses, or the given ones). They disappear
        from the list at once, and stay in Souldigger for a few seconds, for «Undo»."""

        bulk_clear = transfers is None

        if transfers is None:
            transfers = self._get_core_transfers().values()

        transfers = [transfer for transfer in transfers
                     if isinstance(transfer, Transfer) and (not statuses or transfer.status in statuses)]

        if bulk_clear and self.sd_to_listen:
            # «Clear Finished» and the like leave albums marked «To Listen» in the list.
            # Only «Remove» (with the album selected) takes them away.
            transfers = [transfer for transfer in transfers
                         if self._get_album_local_path([transfer]) not in self.sd_to_listen]

        if not self.sd_albums or self.sd_undo_revealer is None:
            self._commit_clear(transfers)
            return

        # Only one «Undo» at a time: what was waiting is cleared now
        self.finish_pending_clear()

        if not transfers:
            return

        pending = set(transfers)
        hidden_rows = {transfer.iterator for transfer in transfers if transfer.iterator is not None}

        for album_iterator, album_transfers in self.paths.values():
            if album_transfers and all(transfer in pending for transfer in album_transfers):
                hidden_rows.add(album_iterator)

        self.sd_pending_clear = transfers
        self.sd_undo_start = time.monotonic()
        self.tree_view.set_hidden_rows(hidden_rows)

        num_files = len(transfers)
        self.sd_undo_label.set_text(
            _("1 file removed") if num_files == 1 else _("%(num)s files removed") % {"num": humanize(num_files)})
        self.sd_undo_progress.set_fraction(1)
        self.sd_undo_revealer.set_reveal_child(True)
        self.sd_undo_timer_id = GLib.timeout_add(100, self._on_undo_tick)

    def _on_undo_tick(self):

        remaining = 1 - ((time.monotonic() - self.sd_undo_start) / self.UNDO_SECONDS)

        if remaining <= 0:
            self.sd_undo_timer_id = None
            self.finish_pending_clear()
            return False

        self.sd_undo_progress.set_fraction(remaining)
        return True

    def _stop_undo_timer(self):

        if self.sd_undo_timer_id is not None:
            GLib.source_remove(self.sd_undo_timer_id)
            self.sd_undo_timer_id = None

        if self.sd_undo_revealer is not None:
            self.sd_undo_revealer.set_reveal_child(False)

    def finish_pending_clear(self):

        self._stop_undo_timer()
        transfers = self.sd_pending_clear
        self.sd_pending_clear = None

        if transfers:
            self._commit_clear(transfers)
            self.tree_view.set_hidden_rows(())

    def on_undo_clear(self, *_args):

        if self.sd_pending_clear is None:
            return False

        self._stop_undo_timer()
        self.sd_pending_clear = None
        self.tree_view.set_hidden_rows(())
        return True

    def on_undo_clear_accelerator(self, *_args):
        """Ctrl+Z: bring back what was just cleared."""
        return self.on_undo_clear()

    # «Show: All / To Listen / Incomplete Albums» and the search field (D-090) #

    def create_show_bar(self):

        # «Show» 24 px from the window edge, as in the mockup (PC review M7)
        show_bar = Gtk.Box(spacing=8, margin_start=19, margin_end=12, margin_top=8, margin_bottom=8)
        add_css_class(show_bar, "sd-show-bar")

        show_label = Gtk.Label(label=_("Show"), valign=Gtk.Align.CENTER)
        add_css_class(show_label, "sd-show-label")
        show_bar.append(show_label)

        group = None

        for show_id in ("all", "to_listen", "incomplete"):
            chip = Gtk.ToggleButton(valign=Gtk.Align.CENTER, active=(show_id == "all"))
            add_css_class(chip, "sd-chip")

            if group is None:
                group = chip
            else:
                chip.set_group(group)

            chip.connect("toggled", self.on_show_chip_toggled, show_id)
            show_bar.append(chip)
            self.sd_show_chips[show_id] = chip

        self.sd_search_entry = Gtk.SearchEntry(
            placeholder_text=_("Search downloads"), hexpand=True, halign=Gtk.Align.END, width_chars=26,
            valign=Gtk.Align.CENTER)
        add_css_class(self.sd_search_entry, "sd-show-search")
        self.sd_search_entry.connect("search-changed", self.on_show_search_changed)

        # «Ctrl+F» in grey inside the field, as in the mockup; it hides while you type
        search_overlay = Gtk.Overlay(child=self.sd_search_entry, hexpand=True, halign=Gtk.Align.END)
        shortcut_hint = Gtk.Label(label=_("Ctrl+F"), halign=Gtk.Align.END, valign=Gtk.Align.CENTER,
                                  margin_end=12, can_target=False)
        add_css_class(shortcut_hint, "sd-shortcut-hint")
        search_overlay.add_overlay(shortcut_hint)
        self.sd_search_entry.connect(
            "changed", lambda entry: shortcut_hint.set_visible(not entry.get_text()))
        show_bar.append(search_overlay)

        Accelerator("<Primary>f", self.container, self.on_show_search_accelerator)

        self.sd_show_bar = show_bar
        list_box = self.tree_container.get_parent()
        list_box.get_parent().insert_child_after(show_bar, list_box.get_prev_sibling())
        self.tree_view.set_root_filter(self.is_album_shown)
        self.update_show_chips()

    @staticmethod
    def get_database():

        souldigger = getattr(core, "souldigger", None)

        if souldigger is not None and souldigger.db is not None and souldigger.db.is_open:
            return souldigger.db

        return None

    def get_album_transfers(self, row):
        """The file transfers of an album row."""

        transfer = self.tree_view.get_row_value(row, "transfer_data")

        if isinstance(transfer, Transfer) or transfer is None:
            return []

        album = self.paths.get(transfer.username + transfer.folder_path)
        return album[1] if album else []

    @staticmethod
    def _get_album_local_path(transfers):
        """Where the album is downloaded: what «To Listen» marks."""

        for transfer in transfers:
            if transfer.folder_path:
                return transfer.folder_path

        if not transfers:
            return None

        # Downloaded to the default folder
        transfer = transfers[0]
        return core.downloads.get_folder_destination(transfer.username, transfer.virtual_path.rpartition("\\")[0])

    @staticmethod
    def _is_album_finished(transfers):
        return bool(transfers) and all(transfer.status == TransferStatus.FINISHED for transfer in transfers)

    @staticmethod
    def is_album_incomplete(transfers):
        return Transfers._count_missing(transfers) > 0

    @staticmethod
    def _count_missing(transfers):
        """Files that won't arrive by themselves: they failed, or the other user
        doesn't share them any more. Files that are paused, queued or waiting for
        the user to come back are still on their way."""

        on_their_way = {
            TransferStatus.QUEUED, TransferStatus.QUEUED_PRIORITIZED, TransferStatus.QUEUED_PRIVILEGED,
            TransferStatus.GETTING_STATUS, TransferStatus.TRANSFERRING, TransferStatus.PAUSED,
            TransferStatus.USER_LOGGED_OFF, TransferStatus.FINISHED
        }
        return sum(1 for transfer in transfers if transfer.status not in on_their_way)

    def is_album_shown(self, row):

        transfers = self.get_album_transfers(row)

        if not transfers:
            # Rows that aren't albums (e.g. while switching modes)
            return True

        if self.sd_show == "to_listen" and self._get_album_local_path(transfers) not in (self.sd_to_listen or ()):
            return False

        if self.sd_show == "incomplete" and not self.is_album_incomplete(transfers):
            return False

        search_text = self.sd_search_entry.get_text().strip().lower() if self.sd_search_entry else ""

        if search_text:
            transfer = self.tree_view.get_row_value(row, "transfer_data")
            haystack = " ".join(
                [transfer.username, transfer.folder_path]
                + [file_transfer.virtual_path.rpartition("\\")[2] for file_transfer in transfers]).lower()

            if not all(word in haystack for word in search_text.split()):
                return False

        return True

    def update_show_chips(self):

        if not self.sd_show_chips:
            return

        if self.sd_to_listen is None:
            # The database opens after the window is built
            database = self.get_database()

            if database is None:
                return

            self.sd_to_listen = set(database.get_tagged(TO_LISTEN_TAG))
            self.tree_view.refilter()

            for iterator, _children in self.paths.values():
                for cell in iterator.cells:
                    cell.update()

        albums = [self.get_album_transfers(iterator) for iterator, _children in self.paths.values()]
        incomplete = frozenset(id(transfers) for transfers in albums if self.is_album_incomplete(transfers))

        if incomplete != self.sd_incomplete and self.sd_show == "incomplete":
            # Albums come and go from this view as their files finish or fail
            self.tree_view.refilter()

        if self.sd_show != "all" and len(albums) != self.sd_num_albums:
            # A new album: is it one to show?
            self.tree_view.refilter()

        self.sd_incomplete = incomplete
        self.sd_num_albums = len(albums)
        counts = {
            "all": len(albums),
            "to_listen": sum(1 for transfers in albums if self._get_album_local_path(transfers) in self.sd_to_listen),
            "incomplete": len(incomplete)
        }
        labels = {"all": _("All"), "to_listen": _("To Listen"), "incomplete": _("Incomplete Albums")}

        for show_id, chip in self.sd_show_chips.items():
            text = f"{labels[show_id]}  {humanize(counts[show_id])}"

            if chip.get_label() != text:
                chip.set_label(text)

    def on_show_chip_toggled(self, chip, show_id):

        if not chip.get_active():
            return

        self.sd_show = show_id
        self.tree_view.refilter()

    def on_show_search_changed(self, *_args):
        self.tree_view.refilter()

    def on_show_search_accelerator(self, *_args):
        """Ctrl+F: search the downloads."""

        self.sd_search_entry.grab_focus()
        return True

    def get_to_listen_button(self, _view, row):
        """Album rows: the «To Listen» mark when it's on, or to put it on a finished album."""

        transfers = self.get_album_transfers(row)

        if not transfers:
            return "", None

        if self._get_album_local_path(transfers) in (self.sd_to_listen or ()):
            return _("To Listen"), "sd-row-tag-on", "sd-headphones-symbolic"

        if self._count_missing(transfers):
            # Neutral button with a magnifier, as in the mockup (PC review M9)
            return _("Find Missing"), "sd-row-neutral", "sd-search-symbolic"

        if self._is_album_finished(transfers):
            return _("To Listen"), "sd-row-tag-off", "sd-headphones-symbolic"

        return "", None

    def _get_sd_more_button(self, _view, row):
        """«···» at the end of each album row, as in the mockup."""

        if not self.get_album_transfers(row):
            return "", None

        return "", "sd-row-more", "sd-more-symbolic"

    def _on_sd_more_clicked(self, view, row, button):

        view.unselect_all_rows()
        view.select_row(row, expand_rows=False, should_scroll=False)

        success, bounds = button.compute_bounds(view.widget)

        if not success:
            return

        pos_x = bounds.get_x() + bounds.get_width() / 2
        pos_y = bounds.get_y() + bounds.get_height()
        self.popup_menu._callback(pos_x=pos_x, pos_y=pos_y)  # pylint: disable=protected-access

    def find_missing(self, transfers):
        """«Find Missing» (D-081): search the album, with the same filters as
        «Find Another Source». Only downloads have it."""

        if transfers:
            self.search_album(transfers[0].virtual_path.rpartition("\\")[0], transfers)

    def search_album(self, folder_path, transfers):
        """Downloads search the album again; uploads don't."""

    def on_to_listen_clicked(self, _view, row):

        transfers = self.get_album_transfers(row)

        if (self._count_missing(transfers)
                and self._get_album_local_path(transfers) not in (self.sd_to_listen or ())):
            self.find_missing(transfers)
            return

        local_path = self._get_album_local_path(transfers)
        database = self.get_database()

        if local_path is None or self.sd_to_listen is None:
            return

        if local_path in self.sd_to_listen:
            self.sd_to_listen.discard(local_path)

            if database is not None:
                database.remove_tag(local_path, TO_LISTEN_TAG)
        else:
            self.sd_to_listen.add(local_path)

            if database is not None:
                database.add_tag(local_path, TO_LISTEN_TAG)

        for cell in row.cells:
            cell.update()

        self.update_show_chips()

        if self.sd_show == "to_listen":
            self.tree_view.refilter()

    def update_album_summary(self):

        if self.sd_summary_label is None:
            return False

        if self.window.current_page_id != self.transfer_page.id:
            return True

        num_albums = len(self.paths)
        speed = sum(transfer.speed for transfer in self.transfer_list
                    if transfer.status == TransferStatus.TRANSFERRING)
        text = _("%(num)s albums") % {"num": humanize(num_albums)} if num_albums != 1 else _("1 album")

        if not num_albums:
            # Nothing next to the tabs: the empty card already says it («nothing in progress» looked like a
            # stray text, Víctor 12-12)
            text = ""

        for widget in (self.sd_show_bar, self.sd_toolbar_actions):
            if widget is not None:
                widget.set_visible(bool(num_albums))

        if speed > 0:
            text += " · " + human_speed(speed)

        if self.sd_summary_label.get_text() != text:
            self.sd_summary_label.set_text(text)

        self.update_show_chips()
        return True

    def destroy(self):

        # What «Undo» was still keeping is cleared for real
        self.finish_pending_clear()

        if self.sd_summary_timer_id is not None:
            GLib.source_remove(self.sd_summary_timer_id)
            self.sd_summary_timer_id = None

        self.clear_model()
        self.tree_view.destroy()
        self.popup_menu.destroy()
        self.popup_menu_users.destroy()
        self.popup_menu_clear.destroy()
        self.popup_menu_copy_search.destroy()

        self.__dict__.clear()

    def on_focus(self, *_args):

        self.update_model()
        self.window.notebook.remove_tab_changed(self.transfer_page)

        if self.container.get_parent().get_visible():
            self.tree_view.grab_focus()
            return True

        return False

    def init_transfers(self, transfer_list):

        self.transfer_list = transfer_list

        for transfer in transfer_list:
            # Tab highlights are only used when transfers are appended, but we
            # won't create a transfer row until the tab is active. To prevent
            # spurious highlights when a previously added transfer changes, but
            # the tab wasn't activated yet (iterator is None), mark the iterator
            # as pending.
            transfer.iterator = self.PENDING_ITERATOR_REBUILD

        self.container.get_parent().set_visible(bool(transfer_list))

    def select_transfers(self):

        self.selected_transfers.clear()
        self.selected_users.clear()

        for iterator in self.tree_view.get_selected_rows():
            transfer = self.tree_view.get_row_value(iterator, "transfer_data")
            self.select_transfer(transfer, select_user=True)

    def select_child_transfers(self, transfer):

        if not isinstance(transfer, TransferParent):
            return

        username = transfer.username
        folder_path = self.get_transfer_folder_path(transfer)

        if folder_path is not None:
            user_folder_path = username + folder_path
            row_data = self.paths[user_folder_path]
        else:
            row_data = self.users[username]

        _row_iter, child_transfers = row_data

        for i_transfer in child_transfers:
            self.select_transfer(i_transfer)

    def select_transfer(self, transfer, select_user=False):

        if isinstance(transfer, Transfer) and transfer not in self.selected_transfers:
            self.selected_transfers[transfer] = None

        if select_user and transfer.username not in self.selected_users:
            self.selected_users[transfer.username] = None

        self.select_child_transfers(transfer)

    def on_search_filename(self, *_args):

        transfer = next(iter(self.selected_transfers), None)

        if not transfer:
            return

        _folder_path, _separator, basename = transfer.virtual_path.rpartition("\\")
        basename_no_extension, _extension = os.path.splitext(basename)

        self.window.search_entry.set_text(basename_no_extension)
        self.window.change_main_page(self.window.search_page)

    def on_search_folder_name(self, *_args):

        transfer = next(iter(self.selected_transfers), None)

        if not transfer:
            return

        folder_path, _separator, _basename = transfer.virtual_path.rpartition("\\")
        folder_name = folder_path.rpartition("\\")[-1]

        self.window.search_entry.set_text(folder_name)
        self.window.change_main_page(self.window.search_page)

    def get_status_text(self, transfer, status):

        if self.type == "download" and status == TransferStatus.QUEUED:
            # Rejected because their queue is full: back to the queue by itself (D-178)
            username = transfer.username

            if transfer.virtual_path in core.downloads.failed_users.get(username, {}):
                retry_time = core.downloads.get_queue_full_retry_time(username)

                if retry_time is not None:
                    return _("Queue full · back at %s") % time.strftime("%H:%M", time.localtime(retry_time))

        if self.type == "download" and status == TransferStatus.FINISHED and core.filechecker is not None:
            # Result of checking the file (D-083, D-084, D-187)
            result = core.filechecker.get_result(transfer.username, transfer.virtual_path)
            is_flac = transfer.virtual_path.lower().endswith(".flac")

            if result == "suspect":
                return _("FLAC suspect")

            if result == "broken":
                return _("Broken file")

            if result == "ok" and is_flac:
                return _("Finished · FLAC checked")

        return self.translate_status(status)

    def get_status_markup(self, view, row):
        """Status in colour when the check found something (D-083, D-084)."""

        text = escape_markup(view.get_row_value(row, "status") or "", quote=False)
        transfer = view.get_row_value(row, "transfer_data")

        if not isinstance(transfer, Transfer) or core.filechecker is None:
            return text

        result = core.filechecker.get_result(transfer.username, transfer.virtual_path)

        if result in {"suspect", "broken"} and transfer.status == TransferStatus.FINISHED:
            color = get_souldigger_semantic_color("warn" if result == "suspect" else "red")
            return f"<span foreground='{color}'>⚠ {text}</span>"

        return text

    def translate_status(self, status):

        translated_status = self.STATUSES.get(status)

        if translated_status:
            return translated_status

        return status

    def update_limits(self):
        """Underline status bar bandwidth labels when alternative speed limits
        are active."""

        if config.sections["transfers"][f"use_{self.type}_speed_limit"] == "alternative":
            add_css_class(self.status_label, "underline")
            return

        remove_css_class(self.status_label, "underline")

    def update_num_users_files(self):
        self.user_counter.set_text(humanize(len(self.users)))
        self.file_counter.set_text(humanize(len(self.transfer_list)))

    def update_model(self, transfer=None, update_parent=True):

        if self.window.current_page_id != self.transfer_page.id:
            if transfer is not None and transfer.iterator is None:
                self.window.notebook.request_tab_changed(self.transfer_page)
                transfer.iterator = self.PENDING_ITERATOR_ADD

            # No need to do unnecessary work if transfers are not visible
            return

        has_disabled_sorting = False
        has_selected_parent = False
        update_counters = False
        use_reverse_file_path = config.sections["ui"]["reverse_file_paths"]

        if transfer is not None:
            update_counters = self.update_specific(transfer, use_reverse_file_path=use_reverse_file_path)

        elif self.transfer_list:
            for transfer_i in self.transfer_list:
                select_parent = (not has_selected_parent and transfer_i.iterator == self.PENDING_ITERATOR_ADD)
                row_added = self.update_specific(transfer_i, select_parent, use_reverse_file_path)

                if select_parent:
                    has_selected_parent = True

                if not row_added:
                    continue

                update_counters = True

                if not has_disabled_sorting:
                    # Optimization: disable sorting while adding rows
                    self.tree_view.freeze()
                    has_disabled_sorting = True

        if update_parent:
            self.update_parent_rows(transfer)

        if update_counters:
            self.update_num_users_files()

        if has_disabled_sorting:
            self.tree_view.unfreeze()

        if not self.initialized:
            self.update_expand_state()
            self.initialized = True

        self.tree_view.redraw()

    def _update_pending_parent_rows(self):

        for user_folder_path in self.pending_folder_rows:
            if user_folder_path not in self.paths:
                continue

            user_folder_path_iter, user_folder_path_child_transfers = self.paths[user_folder_path]
            self.update_parent_row(
                user_folder_path_iter, user_folder_path_child_transfers, user_folder_path=user_folder_path)

        for username in self.pending_user_rows:
            if username not in self.users:
                continue

            user_iter, user_child_transfers = self.users[username]

            if user_iter is None:
                # Album rows: there is no user row to update
                if not user_child_transfers and self.sd_albums:
                    del self.users[username]
                continue

            self.update_parent_row(user_iter, user_child_transfers, username=username)

        self.pending_folder_rows.clear()
        self.pending_user_rows.clear()

    def update_parent_rows(self, transfer=None):

        if self.grouping_mode == "ungrouped":
            return

        if transfer is not None:
            username = transfer.username

            if self.paths:
                user_folder_path = username + self.get_transfer_folder_path(transfer)
                self.pending_folder_rows.add(user_folder_path)

            self.pending_user_rows.add(username)
            return

        if self.paths:
            for user_folder_path, (user_folder_path_iter, child_transfers) in self.paths.copy().items():
                self.update_parent_row(user_folder_path_iter, child_transfers, user_folder_path=user_folder_path)

        for username, (user_iter, child_transfers) in self.users.copy().items():
            if user_iter is None:
                # Album rows: there is no user row to update
                if not child_transfers and self.sd_albums:
                    del self.users[username]
                continue

            self.update_parent_row(user_iter, child_transfers, username=username)

    @staticmethod
    def get_quality_text(transfer):

        if not isinstance(transfer, Transfer):
            return ""

        return format_quality(transfer.virtual_path.rpartition("\\")[2], transfer.file_attributes)

    @staticmethod
    def get_album_markup(username, folder_path, quality):
        """Album row: "Artist — Album" (normal weight, as in the mockup; PC test M8), then the user
        and the quality in grey."""

        parts = [part for part in folder_path.split("\\") if part]
        title = parts[-1] if parts else folder_path

        if len(parts) >= 2 and not parts[-2].startswith("@@"):
            title = f"{parts[-2]} — {title}"

        details = "   ·   ".join(part for part in (username, quality) if part)
        return (f"{escape_markup(title, quote=False)}"
                f"    <span alpha='60%'>{escape_markup(details, quote=False)}</span>")

    def get_album_status(self, child_transfers, speed, total_size, current_byte_offset):
        """Album row status, as in the mockup: "2 of 18 · 19 % · about 9 min left"."""

        num_files = len(child_transfers)
        num_finished = sum(1 for transfer in child_transfers if transfer.status == TransferStatus.FINISHED)
        num_missing = self._count_missing(child_transfers) if self.type == "download" else 0

        if num_missing:
            # «9 of 11 · 2 missing» and the «Find Missing» button (D-081)
            return _("%(finished)s of %(total)s · %(missing)s missing") % {
                "finished": num_finished, "total": num_files, "missing": num_missing}

        text = _("%(finished)s of %(total)s · %(percent)s %%") % {
            "finished": num_finished,
            "total": num_files,
            "percent": self.get_percent(current_byte_offset, total_size)
        }

        if speed > 0 and total_size > current_byte_offset:
            left = (total_size - current_byte_offset) / speed
            text += " · " + _("about %s left") % human_length(left)

        return text

    @staticmethod
    def get_hqueue_position(queue_position):
        return str(queue_position) if queue_position > 0 else ""

    @staticmethod
    def get_hsize(current_byte_offset, size):

        if current_byte_offset >= size:
            return human_size(size)

        return f"{human_size(current_byte_offset)} / {human_size(size)}"

    def get_size_text(self, current_byte_offset, size):
        # The mockup shows only the size of the file; the progress is in its own column
        return human_size(size) if self.sd_albums else self.get_hsize(current_byte_offset, size)

    @staticmethod
    def get_hspeed(speed):
        return human_speed(speed) if speed > 0 else ""

    @staticmethod
    def get_helapsed(elapsed):
        return human_length(elapsed) if elapsed > 0 else ""

    @staticmethod
    def get_hleft(left):
        return human_length(left) if left >= 1 else ""

    @staticmethod
    def get_percent(current_byte_offset, size):

        if current_byte_offset > size or size <= 0:
            return 100

        # Multiply first to avoid decimals
        return (100 * current_byte_offset) // size

    def update_parent_row(self, iterator, child_transfers, username=None, user_folder_path=None):

        speed = 0.0
        total_size = current_byte_offset = 0
        elapsed = 0
        parent_status = TransferStatus.FINISHED

        if not child_transfers:
            # Remove parent row if no children are present anymore
            if user_folder_path:
                transfer = self.tree_view.get_row_value(iterator, "transfer_data")
                _user_iter, user_child_transfers = self.users[transfer.username]
                user_child_transfers.remove(transfer)
                del self.paths[user_folder_path]
            else:
                del self.users[username]

            self.tree_view.remove_row(iterator)

            if not self.tree_view.iterators:
                # Show tab description
                self.container.get_parent().set_visible(False)

            self.update_num_users_files()
            return

        for transfer in child_transfers:
            status = transfer.status

            if status == TransferStatus.TRANSFERRING:
                # "Transferring" status always has the highest priority
                parent_status = status
                speed += transfer.speed

            elif parent_status in self.STATUS_PRIORITIES:
                parent_status_priority = self.STATUS_PRIORITIES[parent_status]
                status_priority = self.STATUS_PRIORITIES.get(status, self.UNKNOWN_STATUS_PRIORITY)

                if status_priority > parent_status_priority:
                    parent_status = status

            if status == TransferStatus.FILTERED and isinstance(transfer, Transfer):
                # We don't want to count filtered files when calculating the progress
                continue

            elapsed += transfer.time_elapsed
            total_size += transfer.size
            current_byte_offset += transfer.current_byte_offset or 0

        transfer = self.tree_view.get_row_value(iterator, "transfer_data")

        if total_size > UINT64_LIMIT:  # pylint: disable=consider-using-min-builtin
            total_size = UINT64_LIMIT

        if current_byte_offset > UINT64_LIMIT:  # pylint: disable=consider-using-min-builtin
            current_byte_offset = UINT64_LIMIT

        should_update_size = False
        column_ids = []
        column_values = []

        if self.sd_albums:
            album_status = self.get_album_status(child_transfers, speed, total_size, current_byte_offset)

            if self.tree_view.get_row_value(iterator, "status") != album_status:
                column_ids.append("status")
                column_values.append(album_status)

        if self.sd_albums:
            # An album row is greyed out only when everyone in it is offline
            is_sensitive = any(child.status != TransferStatus.USER_LOGGED_OFF for child in child_transfers)

            if self.tree_view.get_row_value(iterator, "is_sensitive_data") != is_sensitive:
                column_ids.append("is_sensitive_data")
                column_values.append(is_sensitive)

            transfer.status = parent_status

        if transfer.status != parent_status:
            column_ids.append("status")
            column_values.append(self.translate_status(parent_status))

            if parent_status == TransferStatus.USER_LOGGED_OFF:
                column_ids.append("is_sensitive_data")
                column_values.append(False)

            elif transfer.status == TransferStatus.USER_LOGGED_OFF:
                column_ids.append("is_sensitive_data")
                column_values.append(True)

            transfer.status = parent_status

        if transfer.speed != speed:
            column_ids.extend(("speed", "speed_data"))
            column_values.extend((self.get_hspeed(speed), speed))

            transfer.speed = speed

        if transfer.time_elapsed != elapsed:
            left = (total_size - current_byte_offset) / speed if speed and total_size > current_byte_offset else 0
            column_ids.extend(("time_elapsed", "time_left", "time_elapsed_data", "time_left_data"))
            column_values.extend((self.get_helapsed(elapsed), self.get_hleft(left), elapsed, left))

            transfer.time_elapsed = elapsed

        if transfer.current_byte_offset != current_byte_offset:
            column_ids.append("current_bytes_data")
            column_values.append(current_byte_offset)

            transfer.current_byte_offset = current_byte_offset
            should_update_size = True

        if transfer.size != total_size:
            column_ids.append("size_data")
            column_values.append(total_size)

            transfer.size = total_size
            should_update_size = True

        if should_update_size:
            column_ids.extend(("percent", "size"))
            column_values.extend((
                self.get_percent(current_byte_offset, total_size),
                "" if self.sd_albums else self.get_hsize(current_byte_offset, total_size)
            ))

        if column_ids:
            self.tree_view.set_row_values(iterator, column_ids, column_values)

    def update_specific(self, transfer, select_parent=False, use_reverse_file_path=True):

        current_byte_offset = transfer.current_byte_offset or 0
        queue_position = transfer.queue_position
        status = transfer.status or ""
        translated_status = self.get_status_text(transfer, status)
        size = transfer.size
        # Only a file that is moving has a speed: a finished one keeps its last speed in core (PC review E4)
        speed = transfer.speed if transfer.status == TransferStatus.TRANSFERRING else 0
        elapsed = transfer.time_elapsed
        left = transfer.time_left
        iterator = transfer.iterator

        # Modify old transfer
        if iterator and iterator not in self.PENDING_ITERATORS:
            should_update_size = False
            old_translated_status = self.tree_view.get_row_value(iterator, "status")
            column_ids = []
            column_values = []

            if old_translated_status != translated_status:
                column_ids.append("status")
                column_values.append(translated_status)

                if transfer.status == TransferStatus.USER_LOGGED_OFF:
                    column_ids.append("is_sensitive_data")
                    column_values.append(False)

                elif old_translated_status == _("User logged off"):
                    column_ids.append("is_sensitive_data")
                    column_values.append(True)

            if self.tree_view.get_row_value(iterator, "speed_data") != speed:
                column_ids.extend(("speed", "speed_data"))
                column_values.extend((self.get_hspeed(speed), speed))

            if self.tree_view.get_row_value(iterator, "time_elapsed_data") != elapsed:
                column_ids.extend(("time_elapsed", "time_left", "time_elapsed_data", "time_left_data"))
                column_values.extend((self.get_helapsed(elapsed), self.get_hleft(left), elapsed, left))

            if self.tree_view.get_row_value(iterator, "current_bytes_data") != current_byte_offset:
                column_ids.append("current_bytes_data")
                column_values.append(current_byte_offset)
                should_update_size = True

            if self.tree_view.get_row_value(iterator, "size_data") != size:
                column_ids.append("size_data")
                column_values.append(size)
                should_update_size = True

            if self.tree_view.get_row_value(iterator, "queue_position_data") != queue_position:
                column_ids.extend(("queue_position", "queue_position_data"))
                column_values.extend((self.get_hqueue_position(queue_position), queue_position))

            if should_update_size:
                column_ids.extend(("percent", "size"))
                column_values.extend((
                    self.get_percent(current_byte_offset, size),
                    self.get_size_text(current_byte_offset, size)
                ))

            if column_ids:
                self.tree_view.set_row_values(iterator, column_ids, column_values)

            return False

        expand_allowed = self.initialized
        expand_user = False
        expand_folder = False
        user_iterator = None
        user_folder_path_iterator = None
        parent_iterator = None
        select_iterator = None

        username = transfer.username
        folder_path, _separator, basename = transfer.virtual_path.rpartition("\\")
        original_folder_path = folder_path = self.get_transfer_folder_path(transfer)
        is_sensitive = (status != TransferStatus.USER_LOGGED_OFF)
        username_underline_data = Pango.Underline.SINGLE if username in core.buddies.users else Pango.Underline.NONE

        if use_reverse_file_path:
            parts = folder_path.split("\\")
            parts.reverse()
            folder_path = "\\".join(parts)

        if not self.tree_view.iterators:
            # Hide tab description
            self.container.get_parent().set_visible(True)

        if self.grouping_mode != "ungrouped":
            # Group by folder or user

            empty_int = 0
            empty_str = ""

            if username not in self.users and self.sd_albums:
                # Album rows: no user row, the user is shown in the album row
                self.users[username] = (None, [])

            elif username not in self.users:
                # Create parent if it doesn't exist
                iterator = self.tree_view.add_row(
                    [
                        username,
                        empty_str,
                        empty_str,
                        empty_str,
                        empty_str,
                        translated_status,
                        empty_str,
                        empty_int,
                        empty_str,
                        empty_str,
                        empty_str,
                        empty_str,
                        empty_int,
                        empty_int,
                        empty_int,
                        empty_int,
                        empty_int,
                        empty_int,
                        is_sensitive,
                        username_underline_data,
                        TransferParent(username, status=status),
                        self.row_id
                    ], select_row=False
                )

                if expand_allowed:
                    expand_user = self.grouping_mode == "folder_grouping" or self.expand_mode != "none"

                self.row_id += 1
                self.users[username] = (iterator, [])

            user_iterator, user_child_transfers = self.users[username]
            parent_iterator = user_iterator

            if select_parent:
                select_iterator = parent_iterator

            if self.grouping_mode == "folder_grouping":
                # Group by folder

                # Make sure we don't add files to the wrong user in the TreeView
                user_folder_path = username + original_folder_path

                if user_folder_path not in self.paths:
                    path_transfer = TransferParent(
                        username, folder_path=original_folder_path, status=status
                    )
                    album_title = album_quality = empty_str

                    if self.sd_albums:
                        album_quality = self.get_quality_text(transfer)
                        album_title = self.get_album_markup(username, original_folder_path, album_quality)

                    iterator = self.tree_view.add_row(
                        [
                            username,
                            folder_path,
                            empty_str,
                            album_title,
                            empty_str,
                            translated_status,
                            empty_str,
                            empty_int,
                            empty_str,
                            empty_str,
                            empty_str,
                            empty_str,
                            empty_int,
                            empty_int,
                            empty_int,
                            empty_int,
                            empty_int,
                            empty_int,
                            is_sensitive,
                            username_underline_data,
                            path_transfer,
                            self.row_id
                        ], select_row=False, parent_iterator=user_iterator
                    )
                    user_child_transfers.append(path_transfer)

                    if self.sd_albums:
                        expand_folder = expand_allowed and self.expand_mode != "none"
                    else:
                        expand_folder = expand_allowed and self.expand_mode == "all"
                    self.row_id += 1
                    self.paths[user_folder_path] = (iterator, [])

                user_folder_path_iterator, user_folder_path_child_transfers = self.paths[user_folder_path]
                parent_iterator = user_folder_path_iterator
                user_folder_path_child_transfers.append(transfer)

                if select_parent and (user_iterator is None or expand_user
                                      or self.tree_view.is_row_expanded(user_iterator)):
                    select_iterator = parent_iterator

                # Group by folder, path not visible in file rows
                folder_path = ""
            else:
                user_child_transfers.append(transfer)
        else:
            # No grouping
            if username not in self.users:
                self.users[username] = (None, [])

            user_iterator, user_child_transfers = self.users[username]
            user_child_transfers.append(transfer)

        # Add a new transfer
        transfer.iterator = self.tree_view.add_row([
            username,
            folder_path,
            get_file_type_icon_name(basename),
            escape_markup(basename, quote=False) if self.sd_albums else basename,
            self.get_quality_text(transfer),
            translated_status,
            self.get_hqueue_position(queue_position),
            self.get_percent(current_byte_offset, size),
            self.get_size_text(current_byte_offset, size),
            self.get_hspeed(speed),
            self.get_helapsed(elapsed),
            self.get_hleft(left),
            size,
            current_byte_offset,
            speed,
            queue_position,
            elapsed,
            left,
            is_sensitive,
            username_underline_data,
            transfer,
            self.row_id
        ], select_row=False, parent_iterator=parent_iterator)
        self.row_id += 1

        if expand_user and user_iterator is not None:
            self.tree_view.expand_row(user_iterator)

        if expand_folder and user_folder_path_iterator is not None:
            self.tree_view.expand_row(user_folder_path_iterator)

        if select_iterator and (not self.tree_view.is_row_selected(select_iterator)
                                or self.tree_view.get_num_selected_rows() != 1):
            # Select parent row of newly added transfer, and scroll to it.
            # Unselect any other rows to prevent accidental actions on previously
            # selected transfers.
            self.tree_view.unselect_all_rows()
            self.tree_view.select_row(select_iterator, expand_rows=False)

        return True

    def clear_model(self):

        self.initialized = False
        self.users.clear()
        self.paths.clear()
        self.pending_folder_rows.clear()
        self.pending_user_rows.clear()
        self.selected_transfers.clear()
        self.selected_users.clear()
        self.tree_view.clear()
        self.row_id = 0

        for transfer in self.transfer_list:
            transfer.iterator = self.PENDING_ITERATOR_REBUILD

    def get_transfer_folder_path(self, transfer):

        if isinstance(transfer, Transfer):
            folder_path, _separator, _basename = transfer.virtual_path.rpartition("\\")
            return folder_path

        return transfer.folder_path

    def retry_selected_transfers(self):
        # Implemented in subclasses
        raise NotImplementedError

    def abort_selected_transfers(self):
        # Implemented in subclasses
        raise NotImplementedError

    def remove_selected_transfers(self):
        # Implemented in subclasses
        raise NotImplementedError

    def abort_transfer(self, transfer, status_message=None, update_parent=True):
        if status_message is not None and status_message != TransferStatus.QUEUED:
            self.update_model(transfer, update_parent=update_parent)

    def abort_transfers(self, _transfers, _status_message=None):
        self.update_parent_rows()

    def clear_transfer(self, transfer, update_parent=True):

        iterator = transfer.iterator
        transfer.iterator = None

        if not iterator or iterator in self.PENDING_ITERATORS:
            return

        username = transfer.username

        if self.grouping_mode == "folder_grouping":
            user_folder_path = username + self.get_transfer_folder_path(transfer)
            _user_folder_path_iter, user_folder_path_child_transfers = self.paths[user_folder_path]
            user_folder_path_child_transfers.remove(transfer)
        else:
            _user_iter, user_child_transfers = self.users[username]
            user_child_transfers.remove(transfer)

            if self.grouping_mode == "ungrouped" and not user_child_transfers:
                del self.users[username]

        self.tree_view.remove_row(iterator)

        if update_parent:
            self.update_parent_rows(transfer)
            self.update_num_users_files()

        if not self.tree_view.iterators:
            # Show tab description
            self.container.get_parent().set_visible(False)

    def clear_transfers(self, *_args):
        self.update_parent_rows()

    def update_buddy(self, username, user_data=None):

        if username not in self.users:
            return

        column_key = "username_underline_data"
        underline_data = Pango.Underline.SINGLE if user_data is not None else Pango.Underline.NONE
        user_iterator, user_child_transfers = self.users[username]

        if user_iterator is not None:
            self.tree_view.set_row_value(user_iterator, column_key, underline_data)

        for transfer in user_child_transfers:
            if isinstance(transfer, Transfer):
                self.tree_view.set_row_value(transfer.iterator, column_key, underline_data)
                continue

            user_folder_path = transfer.username + self.get_transfer_folder_path(transfer)
            user_folder_path_data = self.paths.get(user_folder_path)

            if not user_folder_path_data:
                continue

            user_folder_path_iter, user_folder_path_child_transfers = user_folder_path_data
            self.tree_view.set_row_value(user_folder_path_iter, column_key, underline_data)

            for i_transfer in user_folder_path_child_transfers:
                self.tree_view.set_row_value(i_transfer.iterator, column_key, underline_data)

    def add_popup_menu_user(self, popup, user):

        popup.add_items(
            ("", None),
            ("#" + _("Select User's Transfers"), self.on_select_user_transfers, user)
        )
        popup.update_model()
        popup.toggle_user_items()

    def populate_popup_menu_users(self):

        self.popup_menu_users.clear()

        if not self.selected_users:
            return

        # Multiple users, create submenus for some of them
        if len(self.selected_users) > 1:
            for username in islice(self.selected_users, 20):
                popup = UserPopupMenu(self.window.application, username=username, tab_name="transfers")
                self.add_popup_menu_user(popup, username)
                self.popup_menu_users.add_items((">" + username, popup))
                self.popup_menu_users.update_model()
            return

        # Single user, add items directly to "User Actions" submenu
        username = next(iter(self.selected_users), None)
        self.popup_menu_users.setup_user_menu(username)
        self.add_popup_menu_user(self.popup_menu_users, username)

    def update_expand_state(self):

        if not self.expand_button.get_visible():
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

        config.sections["transfers"][f"expand_{self.type}s"] = self.expand_mode
        config.write_configuration()

    def on_toggle_grouping(self, action, state):

        mode = state.get_string()

        if self.sd_albums:
            # Souldigger always groups by album; the grouping menu is hidden
            mode = "folder_grouping"
            self.grouping_button.set_visible(False)

        active = mode != "ungrouped"
        popover = self.grouping_button.get_popover()

        if popover is not None:
            popover.set_visible(False)

        if GTK_API_VERSION >= 4:
            # Ensure buttons are flat in libadwaita
            css_class_function = add_css_class if active else remove_css_class
            css_class_function(widget=self.grouping_button.get_parent(), css_class="linked")

        if not self.sd_albums:
            config.sections["transfers"][f"group{self.type}s"] = mode

        self.tree_view.set_show_expanders(active)
        self.expand_button.set_visible(active)

        self.grouping_mode = mode

        self.clear_model()
        self.tree_view.has_tree = active
        self.tree_view.create_model()

        if self.transfer_list:
            self.update_model()

        action.set_state(state)

    def on_popup_menu(self, menu, _widget):

        self.select_transfers()

        num_files = len(self.selected_transfers)
        menu.set_num_selected_files(num_files)

        if not self.window.application.isolated_mode:
            menu.update_item_label("open_file", _("_Open File") if num_files == 1 else _("_Open Files"))

        self.populate_popup_menu_users()

        if SOULDIGGER_THEME_ENABLED:
            self._sd_update_popup_sensitivity(menu)

            # The user's submenu has their name, as in the mockup
            menu.update_item_label(
                "user_actions", next(iter(self.selected_users)).replace("_", "__") if len(self.selected_users) == 1
                else _("User Actions"))

    def _sd_update_popup_sensitivity(self, menu):
        """Windows 11 menus (D-297): what would do nothing is greyed out (PC test F4)."""

        is_downloads = (type(self).__name__ == "Downloads")
        statuses = {transfer.status for transfer in self.selected_transfers}
        finished = {TransferStatus.FINISHED, TransferStatus.FILTERED}
        running = {TransferStatus.QUEUED, TransferStatus.QUEUED_PRIORITIZED, TransferStatus.QUEUED_PRIVILEGED,
                   TransferStatus.GETTING_STATUS, TransferStatus.TRANSFERRING}

        for label, enabled in (
            (_("Pause") if is_downloads else _("Abort"), bool(statuses & running)),
            (_("Try Again") if is_downloads else _("Retry"), bool(statuses - running - finished)),
            (_("Find Another Source"), bool(statuses - finished)),
            # Only finished downloads can be opened; an album header opens its folder instead
            ("open_file", not is_downloads or bool(statuses & finished))
        ):
            action = menu.actions.get(label)

            if action is not None:
                action.set_enabled(enabled)

    def on_username_tooltip(self, treeview, iterator):

        username = treeview.get_row_value(iterator, "user")
        username_underline = treeview.get_row_value(iterator, "username_underline_data")

        if username_underline != Pango.Underline.NONE:
            return _("%(username)s (%(status)s)") % {"username": username, "status": _("Buddy")}

        return username

    def on_folder_path_tooltip(self, treeview, iterator):
        transfer = treeview.get_row_value(iterator, "transfer_data")
        return self.get_transfer_folder_path(transfer)

    def on_file_path_tooltip(self, treeview, iterator):
        transfer = treeview.get_row_value(iterator, "transfer_data")
        return transfer.virtual_path if isinstance(transfer, Transfer) else None

    def on_row_activated(self, _treeview, iterator, _column_id):

        if self.tree_view.collapse_row(iterator):
            return

        if self.tree_view.expand_row(iterator):
            return

        self.select_transfers()
        action = config.sections["transfers"][f"{self.type}_doubleclick"]

        if self.window.application.isolated_mode and action in {1, 2}:
            # External applications not available in isolated_mode mode
            return

        if action == 1:    # Open File
            self.on_open_file()

        elif action == 2:  # Open in File Manager
            self.on_open_file_manager()

        elif action == 3:  # Search
            self.on_search_filename()

        elif action == 4:  # Pause / Abort
            self.abort_selected_transfers()

        elif action == 5:  # Remove
            self.remove_selected_transfers()

        elif action == 6:  # Resume / Retry
            self.retry_selected_transfers()

        elif action == 7:  # Browse Folder
            self.on_browse_folder()

    def on_select_user_transfers(self, _action, _parameter, selected_user):

        if not self.selected_users:
            return

        _user_iterator, user_child_transfers = self.users[selected_user]

        self.tree_view.unselect_all_rows()

        for transfer in user_child_transfers:
            if isinstance(transfer, Transfer):
                self.tree_view.select_row(transfer.iterator, should_scroll=False)
                continue

            user_folder_path = transfer.username + self.get_transfer_folder_path(transfer)
            user_folder_path_data = self.paths.get(user_folder_path)

            if not user_folder_path_data:
                continue

            _user_folder_path_iter, user_folder_path_child_transfers = user_folder_path_data

            for i_transfer in user_folder_path_child_transfers:
                self.tree_view.select_row(i_transfer.iterator, should_scroll=False)

    def on_abort_transfers_accelerator(self, *_args):
        """T - abort transfer."""

        self.select_transfers()
        self.abort_selected_transfers()
        return True

    def on_retry_transfers_accelerator(self, *_args):
        """R - retry transfers."""

        self.select_transfers()
        self.retry_selected_transfers()
        return True

    def on_remove_transfers_accelerator(self, *_args):
        """Delete - remove transfers."""

        self.select_transfers()
        self.remove_selected_transfers()
        return True

    def on_file_properties_accelerator(self, *_args):
        """Alt+Return - show file properties dialog."""

        self.select_transfers()
        self.on_file_properties()
        return True

    def on_user_profile(self, *_args):

        username = next(iter(self.selected_users), None)

        if username:
            core.userinfo.show_user(username)

    def on_file_properties(self, *_args):

        data = []
        selected_size = 0
        selected_length = 0

        for transfer in self.selected_transfers:
            username = transfer.username
            watched_user = core.users.watched.get(username)
            speed = 0
            file_path = transfer.virtual_path
            file_size = transfer.size
            file_attributes = transfer.file_attributes
            selected_size += file_size

            if file_attributes.length:
                selected_length += file_attributes.length

            folder_path, _separator, basename = file_path.rpartition("\\")

            if watched_user is not None:
                speed = watched_user.stats.upload_speed or 0

            data.append({
                "user": transfer.username,
                "file_path": file_path,
                "basename": basename,
                "virtual_folder_path": folder_path,
                "real_folder_path": transfer.folder_path,
                "queue_position": transfer.queue_position,
                "speed": speed,
                "size": file_size,
                "file_attributes": file_attributes,
                "country_code": core.users.countries.get(username)
            })

        if data:
            if self.file_properties is None:
                self.file_properties = FileProperties(self.window.application)

            self.file_properties.update_properties(data, selected_size, selected_length)
            self.file_properties.present()

    def on_copy_file_url(self, *_args):
        # Implemented in subclasses
        raise NotImplementedError

    def on_copy_folder_url(self, *_args):
        # Implemented in subclasses
        raise NotImplementedError

    def on_copy_file_path(self, *_args):

        transfer = next(iter(self.selected_transfers), None)

        if transfer:
            clipboard.copy_text(transfer.virtual_path)

    def on_open_file(self, *_args):
        # Implemented in subclasses
        raise NotImplementedError

    def on_open_file_manager(self, *_args):
        # Implemented in subclasses
        raise NotImplementedError

    def on_browse_folder(self, *_args):
        # Implemented in subclasses
        raise NotImplementedError

    def on_retry_transfer(self, *_args):
        self.select_transfers()
        self.retry_selected_transfers()

    def on_abort_transfer(self, *_args):
        self.select_transfers()
        self.abort_selected_transfers()

    def on_remove_transfer(self, *_args):
        self.select_transfers()
        self.remove_selected_transfers()
