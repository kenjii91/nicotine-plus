# SPDX-FileCopyrightText: 2020-2026 Nicotine+ Contributors
# SPDX-FileCopyrightText: 2016-2017 Michael Labouebe <gfarmerfr@free.fr>
# SPDX-FileCopyrightText: 2016-2018 Mutnick <mutnick@techie.com>
# SPDX-FileCopyrightText: 2013 eLvErDe <gandalf@le-vert.net>
# SPDX-FileCopyrightText: 2008-2012 quinox <quinox@users.sf.net>
# SPDX-FileCopyrightText: 2009 hedonist <ak@sensi.org>
# SPDX-FileCopyrightText: 2006-2009 daelstorm <daelstorm@gmail.com>
# SPDX-FileCopyrightText: 2003-2004 Hyriand <hyriand@thegraveyard.org>
# SPDX-License-Identifier: GPL-3.0-or-later

import os
import time

from gi.repository import Gtk

from pynicotine.core import core
from pynicotine.events import events
from pynicotine.gtkgui.application import GTK_API_VERSION
from pynicotine.gtkgui.popovers.downloadspeeds import DownloadSpeeds
from pynicotine.gtkgui.transfers import Transfers
from pynicotine.gtkgui.widgets import clipboard
from pynicotine.gtkgui.widgets.dialogs import OptionDialog
from pynicotine.transfers import TransferStatus
from pynicotine.utils import human_speed
from pynicotine.utils import humanize
from pynicotine.utils import open_file_path
from pynicotine.utils import open_folder_path


class Downloads(Transfers):

    def __init__(self, window):

        self.retry_label = _("_Resume")
        self.abort_label = _("P_ause")

        self.transfer_page = self.page = window.downloads_page
        self.page.id = "downloads"
        self.toolbar = window.downloads_toolbar
        self.toolbar_start_content = window.downloads_title
        self.toolbar_end_content = window.downloads_end
        self.toolbar_default_widget = window.download_users_button

        self.user_counter = window.download_users_label
        self.file_counter = window.download_files_label
        self.expand_button = window.downloads_expand_button
        self.expand_icon = window.downloads_expand_icon
        self.grouping_button = window.downloads_grouping_button
        self.status_label = window.download_status_label

        super().__init__(window, transfer_type="download")
        self.create_album_toolbar()

        if GTK_API_VERSION >= 4:
            window.downloads_content.append(self.container)
        else:
            window.downloads_content.add(self.container)

        self._create_own_minimum_banner()

        self.popup_menu_clear.add_items(
            ("#" + _("Finished / Filtered"), self.on_clear_finished_filtered),
            ("", None),
            ("#" + _("Finished"), self.on_clear_finished),
            ("#" + _("Paused"), self.on_clear_paused),
            ("#" + _("Filtered"), self.on_clear_filtered),
            ("#" + _("Deleted"), self.on_clear_deleted),
            ("#" + _("Queued…"), self.on_try_clear_queued),
            ("", None),
            ("#" + _("Everything…"), self.on_try_clear_all),
        )
        self.popup_menu_clear.update_model()

        for event_name, callback in (
            ("abort-download", self.abort_transfer),
            ("abort-downloads", self.abort_transfers),
            ("add-buddy", self.update_buddy),
            ("clear-download", self.clear_transfer),
            ("clear-downloads", self.clear_transfers),
            ("download-large-folder", self.download_large_folder),
            ("folder-download-finished", self.folder_download_finished),
            ("remove-buddy", self.update_buddy),
            ("set-connection-stats", self.set_connection_stats),
            ("shares-ready", self.update_own_minimum_banner),
            ("start", self.start),
            ("update-download", self.update_model),
            ("update-download-limits", self.update_limits)
        ):
            events.connect(event_name, callback)

        self.download_speeds = DownloadSpeeds(window)

    def start(self):
        self.init_transfers(core.downloads.transfers.values())
        self.update_own_minimum_banner()

    # Souldigger: the minimum of shared files also applies to you (W-Leecher, D-176, D-177) #

    def _create_own_minimum_banner(self):

        self.own_minimum_banner = None

        if GTK_API_VERSION < 4:
            return

        self.own_minimum_banner = Gtk.Box(spacing=12, visible=False)
        self.own_minimum_banner.add_css_class("sd-own-minimum")

        self.own_minimum_icon = Gtk.Image(icon_name="dialog-information-symbolic", valign=Gtk.Align.CENTER)
        text_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True, valign=Gtk.Align.CENTER)
        self.own_minimum_title = Gtk.Label(xalign=0, wrap=True)
        self.own_minimum_title.add_css_class("sd-banner-title")
        self.own_minimum_text = Gtk.Label(xalign=0, wrap=True)
        share_button = Gtk.Button(label=_("Share a Folder"), valign=Gtk.Align.CENTER)
        share_button.add_css_class("suggested-action")
        share_button.connect("clicked", self.on_share_folder)

        text_box.append(self.own_minimum_title)
        text_box.append(self.own_minimum_text)

        for widget in (self.own_minimum_icon, text_box, share_button):
            self.own_minimum_banner.append(widget)

        # Under the toolbar, so that it's also seen when the list is empty
        self.toolbar.get_parent().insert_child_after(self.own_minimum_banner, self.toolbar)

    def update_own_minimum_banner(self, *_args):

        leechrules = core.leechrules

        if self.own_minimum_banner is None:
            return

        if leechrules is None or leechrules.is_disabled():
            self.own_minimum_banner.set_visible(False)
            return

        minimum = leechrules.get_minimum()
        num_files = leechrules.get_own_num_files()

        if num_files is None or num_files >= minimum:
            self.own_minimum_banner.set_visible(False)
            return

        days_left = leechrules.get_own_grace_days_left()

        if days_left > 0:
            end_time = time.localtime(time.time() + days_left * 24 * 60 * 60)
            end_date = f"{end_time.tm_mday} {time.strftime('%B', end_time)}"

            self.own_minimum_banner.remove_css_class("sd-blocked")
            self.own_minimum_icon.set_from_icon_name("alarm-symbolic")
            self.own_minimum_title.set_text(
                _("You have %(days)s days left to share at least %(minimum)s files") % {
                    "days": days_left, "minimum": minimum})
            self.own_minimum_text.set_text(
                _("You share %(num)s now. Until %(date)s you can download anyway; after that, Souldigger asks "
                  "you for the same minimum you ask of others.") % {"num": num_files, "date": end_date})
        else:
            self.own_minimum_banner.add_css_class("sd-blocked")
            self.own_minimum_icon.set_from_icon_name("action-unavailable-symbolic")
            self.own_minimum_title.set_text(
                _("You can't download anything until you share at least %s files") % minimum)
            self.own_minimum_text.set_text(
                _("You share %(num)s now and the month of grace is over. You ask others for %(minimum)s files, "
                  "and you have to meet that minimum too. You can change it in Settings › Shares and Locks "
                  "(0 = like the Soulseek of always).") % {"num": num_files, "minimum": minimum})

        self.own_minimum_banner.set_visible(True)

    def on_share_folder(self, *_args):
        self.window.application.on_preferences(page_id="shares")

    def destroy(self):
        self.download_speeds.destroy()
        super().destroy()

    def retry_selected_transfers(self):
        core.downloads.retry_downloads(self.selected_transfers)

    def abort_selected_transfers(self):
        core.downloads.abort_downloads(self.selected_transfers)

    def remove_selected_transfers(self):
        core.downloads.clear_downloads(downloads=self.selected_transfers)

    def set_connection_stats(self, download_bandwidth=0, **_kwargs):

        # Sync parent row updates with connection stats
        self._update_pending_parent_rows()

        download_bandwidth = human_speed(download_bandwidth)
        active_users = len(core.downloads.active_users)
        download_bandwidth_text = f"{download_bandwidth} ( {active_users} )"

        if self.window.download_status_label.get_text() == download_bandwidth_text:
            return

        self.window.download_status_label.set_text(download_bandwidth_text)
        self.window.application.tray_icon.set_download_status(
            _("Downloading: %(speed)s ( %(active_users)s )") % {
                "speed": download_bandwidth,
                "active_users": active_users
            }
        )

    def on_try_clear_queued(self, *_args):

        OptionDialog(
            application=self.window.application,
            title=_("Clear Queued Downloads"),
            message=_("Do you really want to clear all queued downloads?"),
            buttons=[
                ("cancel", _("_Cancel")),
                ("ok", _("Clear All"))
            ],
            destructive_response_id="ok",
            callback=self.on_clear_queued
        ).present()

    def on_clear_all_response(self, *_args):
        core.downloads.clear_downloads()

    def on_try_clear_all(self, *_args):

        OptionDialog(
            application=self.window.application,
            title=_("Clear All Downloads"),
            message=_("Do you really want to clear all downloads?"),
            buttons=[
                ("cancel", _("_Cancel")),
                ("ok", _("Clear All"))
            ],
            destructive_response_id="ok",
            callback=self.on_clear_all_response
        ).present()

    def folder_download_response(self, _dialog, _response_id, data):
        download_callback, callback_args = data
        download_callback(*callback_args)

    def folder_download_finished(self, _folder_path):
        if self.window.current_page_id != self.transfer_page.id:
            self.window.notebook.request_tab_changed(self.transfer_page, is_important=True)

    def download_large_folder(self, username, folder, num_files, download_callback, callback_args):

        OptionDialog(
            application=self.window.application,
            title=ngettext(
                "Download %(num)s File?",
                "Download %(num)s Files?",
                num_files
            ) % {"num": humanize(num_files)},
            message=ngettext(
                "Do you really want to download %(num)s file from %(user)s's folder %(folder)s?",
                "Do you really want to download %(num)s files from %(user)s's folder %(folder)s?",
                num_files
            ) % {"num": humanize(num_files), "user": username, "folder": folder},
            buttons=[
                ("cancel", _("_Cancel")),
                ("download", _("_Download"))
            ],
            callback=self.folder_download_response,
            callback_data=(download_callback, callback_args)
        ).present()

    def on_copy_file_url(self, *_args):

        transfer = next(iter(self.selected_transfers), None)

        if transfer:
            url = core.userbrowse.get_soulseek_url(transfer.username, transfer.virtual_path)
            clipboard.copy_text(url)

    def on_copy_folder_url(self, *_args):

        transfer = next(iter(self.selected_transfers), None)

        if transfer:
            folder_path, separator, _basename = transfer.virtual_path.rpartition("\\")
            url = core.userbrowse.get_soulseek_url(transfer.username, folder_path + separator)

            clipboard.copy_text(url)

    def on_open_file_manager(self, *_args):

        folder_path = None

        for transfer in self.selected_transfers:
            file_path = core.downloads.get_current_download_file_path(transfer)
            folder_path = os.path.dirname(file_path)

            if transfer.status == TransferStatus.FINISHED:
                # Prioritize finished downloads
                break

        open_folder_path(folder_path)

    def on_open_file(self, *_args):

        for transfer in self.selected_transfers:
            file_path = core.downloads.get_current_download_file_path(transfer)
            open_file_path(file_path)

    def on_browse_folder(self, *_args):

        transfer = next(iter(self.selected_transfers), None)

        if not transfer:
            return

        username = transfer.username
        path = transfer.virtual_path

        core.userbrowse.browse_user(username, path=path)

    def on_clear_queued(self, *_args):
        core.downloads.clear_downloads(statuses={TransferStatus.QUEUED})

    def on_clear_finished(self, *_args):
        core.downloads.clear_downloads(statuses={TransferStatus.FINISHED})

    def on_clear_paused(self, *_args):
        core.downloads.clear_downloads(statuses={TransferStatus.PAUSED})

    def on_clear_finished_filtered(self, *_args):
        core.downloads.clear_downloads(statuses={TransferStatus.FINISHED, TransferStatus.FILTERED})

    def on_clear_filtered(self, *_args):
        core.downloads.clear_downloads(statuses={TransferStatus.FILTERED})

    def on_clear_deleted(self, *_args):
        core.downloads.clear_downloads(clear_deleted=True)
