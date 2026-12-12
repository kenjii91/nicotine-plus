# SPDX-FileCopyrightText: 2026 Souldigger Contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Souldigger: the first-run assistant in 4 steps (D-153; mockup W-Assistent).

Your account, your folders, locks (optional) and how it looks, then «All set!»
with a summary, the port check and the offer of the guided tour (D-192, D-286).
Everything here can be changed later in Settings.
"""

import os
import threading

from gi.repository import GLib
from gi.repository import Gtk

from pynicotine.config import config
from pynicotine.core import core
from pynicotine.events import events
from pynicotine.gtkgui.widgets.dialogs import Dialog
from pynicotine.gtkgui.widgets.filechooser import FolderChooser
from pynicotine.gtkgui.widgets.theme import add_css_class
from pynicotine.gtkgui.widgets.theme import remove_css_class
from pynicotine.slskmessages import UserStatus
from pynicotine.utils import humanize

MAX_FILES_COUNTED = 200000


def _count_files(folder_path):
    """Files and folders under a folder, without following links. Stops at MAX_FILES_COUNTED."""

    num_files = num_folders = 0

    for _root, folder_names, file_names in os.walk(folder_path):
        num_folders += len(folder_names)
        num_files += len(file_names)

        if num_files >= MAX_FILES_COUNTED:
            break

    return num_files, num_folders


def _label(text="", css_class=None, wrap=True, xalign=0, **kwargs):

    label = Gtk.Label(label=text, wrap=wrap, xalign=xalign, **kwargs)

    if wrap:
        label.set_max_width_chars(60)

    if css_class:
        add_css_class(label, css_class)

    return label


class SouldiggerWizard(Dialog):

    STEPS = 4

    def __init__(self, application):

        self.invalid_password = False
        self.invalid_username = False
        self.step = 0
        self.folder_counts = {}   # folder path: (files, folders) or None while counting
        self.port_result = None
        self.wants_tour = False
        self._updating = False
        self._port_timer_id = None

        content = Gtk.Box(vexpand=True, hexpand=True)
        add_css_class(content, "sd-wizard")

        content.append(self._create_sidebar())

        right = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True, vexpand=True)

        # «Step 1 of 4» above the content, in grey, as in mockup 4 (PC review A2)
        self.step_label = _label("", "dim-label", wrap=False)
        add_css_class(self.step_label, "sd-wizard-step-count")
        right.append(self.step_label)
        self.stack = Gtk.Stack(vexpand=True, transition_type=Gtk.StackTransitionType.CROSSFADE)
        self.pages = [
            self._create_account_page(),
            self._create_folders_page(),
            self._create_locks_page(),
            self._create_appearance_page(),
            self._create_done_page()
        ]

        for page in self.pages:
            scrolled = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True, child=page)
            self.stack.add_child(scrolled)

        right.append(self.stack)
        right.append(self._create_footer())
        content.append(right)

        super().__init__(
            application=application,
            content_box=content,
            show_callback=self.on_show,
            close_callback=self.on_close,
            title=_("Welcome to Souldigger"),
            width=860,
            height=600,
            resizable=False,
            show_title=False
        )

        events.connect("server-login", self._server_login)
        events.connect("check-port-status", self._check_port_status)

    def destroy(self):

        for event_name, callback in (("server-login", self._server_login),
                                     ("check-port-status", self._check_port_status)):
            try:
                events.disconnect(event_name, callback)

            except ValueError:
                # Already gone: on shutdown the events are cleared first
                pass

        super().destroy()

    # Sidebar: the 4 steps #

    def _create_sidebar(self):

        sidebar = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, width_request=220)
        add_css_class(sidebar, "sd-wizard-sidebar")

        brand = Gtk.Box(spacing=8, margin_bottom=16)
        brand.append(Gtk.Image(icon_name="sd-logo-symbolic"))
        brand.append(_label("Souldigger", "sd-brand", wrap=False))
        sidebar.append(brand)

        self.step_rows = []
        names = (_("Your Account"), _("Your Folders"), _("Locks (optional)"), _("Appearance"))

        # As in mockup 4: only the names, with the current step marked (no numbers or ✓, PC review A3)
        for name in names:
            row = Gtk.Box(spacing=8)
            add_css_class(row, "sd-wizard-step")
            row.append(_label(name, wrap=False))
            sidebar.append(row)
            self.step_rows.append(row)

        return sidebar

    def _create_footer(self):

        footer = Gtk.Box(spacing=8)
        add_css_class(footer, "sd-wizard-footer")

        footer.append(_label(_("You can change everything later in Settings"), "dim-label", hexpand=True))

        self.back_button = Gtk.Button(label=_("Back"))
        self.back_button.connect("clicked", self.on_back)
        self.next_button = Gtk.Button(label=_("Next"))
        add_css_class(self.next_button, "suggested-action")
        self.next_button.connect("clicked", self.on_next)

        footer.append(self.back_button)
        footer.append(self.next_button)
        return footer

    @staticmethod
    def _page():

        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        add_css_class(page, "sd-wizard-page")
        return page

    @staticmethod
    def _field(title, widget, subtitle=None):

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        box.append(_label(title, "sd-wizard-field-title", wrap=False))
        box.append(widget)

        if subtitle:
            box.append(_label(subtitle, "dim-label"))

        return box

    # Step 1: your account #

    def _create_account_page(self):

        from pynicotine.i18n import OFFERED_LANGUAGES

        page = self._page()
        page.append(_label(_("Hi!"), "sd-wizard-title"))
        page.append(_label(_("In a few minutes you'll have everything ready to share music and discover new "
                             "music.")))

        # Only complete languages (D-296): with just one, there is nothing to choose
        self.languages = list(OFFERED_LANGUAGES)
        self.language_dropdown = Gtk.DropDown.new_from_strings([name for _code, name in self.languages])
        self.language_dropdown.set_halign(Gtk.Align.START)
        self.language_dropdown.connect("notify::selected", self.on_language_changed)
        language_field = self._field(_("Language"), self.language_dropdown,
                                     _("It changes the next time you open Souldigger"))
        language_field.set_visible(len(self.languages) > 1)
        page.append(language_field)

        self.account_error_label = _label("", "error")
        page.append(self.account_error_label)

        page.append(_label(_("If you already have a Soulseek username, use the same one. If it doesn't exist, it "
                             "will be created automatically with this password.")))

        self.username_entry = Gtk.Entry(max_length=core.users.USERNAME_MAX_LENGTH, width_chars=28,
                                        halign=Gtk.Align.START)
        self.password_entry = Gtk.PasswordEntry(show_peek_icon=True, width_chars=28, halign=Gtk.Align.START)

        for entry in (self.username_entry, self.password_entry):
            entry.connect("changed", self.on_entry_changed)
            entry.connect("activate", self.on_entry_activate)

        page.append(self._field(_("Username"), self.username_entry))
        page.append(self._field(_("Password"), self.password_entry))

        # W-Importa: an offer to bring the data of Nicotine+, if it's on this computer. Compact and under
        # the form, so that the step fits without scrolling (PC review A4)
        self.import_card = Gtk.Box(spacing=12)
        add_css_class(self.import_card, "sd-wizard-note")
        import_text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True)
        import_text.append(_label(_("Coming from Nicotine+?"), "sd-wizard-field-title"))
        import_text.append(_label(_("We found it on this computer. We can bring the people, the bans, the "
                                    "folders and the wishes.")))
        import_button = Gtk.Button(label=_("Bring It…"), valign=Gtk.Align.CENTER)
        add_css_class(import_button, "suggested-action")
        import_button.connect("clicked", self.on_import)
        self.import_card.append(import_text)
        self.import_card.append(import_button)
        page.append(self.import_card)

        other_button = Gtk.Button(label=_("Coming from SoulseekQt or another folder?"), halign=Gtk.Align.START)
        add_css_class(other_button, "flat")
        add_css_class(other_button, "sd-wizard-inline-link")  # Its text on the same edge as the fields
        other_button.connect("clicked", self.on_import)
        page.append(other_button)
        return page

    def on_import(self, *_args):
        self.application.show_import(done_callback=self.on_imported)

    def on_imported(self):

        self.username_entry.set_text(config.sections["server"]["login"])
        self.password_entry.set_text(config.sections["server"]["passw"])
        self.import_card.set_visible(False)
        self.update_shares()
        self.update_download_folder()
        self.update_buttons()

    def on_language_changed(self, *_args):

        selected = self.language_dropdown.get_selected()

        if 0 <= selected < len(self.languages):
            config.sections["ui"]["language"] = self.languages[selected][0]

    def on_entry_changed(self, *_args):
        self.update_buttons()

    def on_entry_activate(self, *_args):

        if not self.username_entry.get_text():
            self.username_entry.grab_focus()
            return

        if not self.password_entry.get_text():
            self.password_entry.grab_focus()
            return

        self.on_next()

    # Step 2: your folders #

    def _create_folders_page(self):

        page = self._page()
        page.append(_label(_("Your Folders"), "sd-wizard-title"))

        note = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        add_css_class(note, "sd-wizard-note")
        note.append(_label(_("This works because we all share."), "sd-wizard-field-title"))
        self.sharing_label = _label("")
        note.append(self.sharing_label)
        page.append(note)

        self.shares_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        add_button = Gtk.Button(label=_("Add Another"), halign=Gtk.Align.START)
        add_css_class(add_button, "flat")
        add_button.connect("clicked", self.on_add_share)

        shares_field = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        shares_field.append(_label(_("Music you share"), "sd-wizard-field-title", wrap=False))
        shares_field.append(self.shares_box)
        shares_field.append(add_button)
        page.append(shares_field)

        download_row = Gtk.Box(spacing=8)
        self.download_label = _label("", "sd-wizard-path", wrap=False, hexpand=True, ellipsize=2)
        choose_button = Gtk.Button(label=_("Choose…"))
        choose_button.connect("clicked", self.on_choose_download_folder)
        download_row.append(self.download_label)
        download_row.append(choose_button)
        page.append(self._field(_("Downloads"), download_row))

        share_downloads_row = Gtk.Box(spacing=12)
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True)
        text.append(_label(_("Share what you download too"), wrap=False))
        text.append(_label(_("Recommended: this way the network works better for everyone."), "dim-label"))
        self.share_downloads_switch = Gtk.Switch(valign=Gtk.Align.CENTER)
        share_downloads_row.append(text)
        share_downloads_row.append(self.share_downloads_switch)
        page.append(share_downloads_row)
        return page

    def _get_own_shares(self):

        from pynicotine.shares import Shares
        downloads_name = getattr(Shares, "DOWNLOADS_SHARE_NAME", None)
        shares = []

        for virtual_name, folder_path, *_unused in config.sections["transfers"]["shared"]:
            if virtual_name != downloads_name:
                shares.append((virtual_name, folder_path))

        for virtual_name, folder_path, *_unused in config.sections["transfers"]["buddyshared"]:
            shares.append((virtual_name, folder_path))

        return shares

    def update_shares(self):

        while (child := self.shares_box.get_first_child()) is not None:
            self.shares_box.remove(child)

        shares = self._get_own_shares()

        if not shares:
            empty = Gtk.Box(spacing=8)
            empty.append(_label(_("You don't share any folder yet"), "dim-label", hexpand=True))
            choose_button = Gtk.Button(label=_("Choose…"))
            choose_button.connect("clicked", self.on_add_share)
            empty.append(choose_button)
            self.shares_box.append(empty)

        for virtual_name, folder_path in shares:
            row = Gtk.Box(spacing=8)
            text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True)
            text.append(_label(folder_path, "sd-wizard-path", wrap=False, ellipsize=2))
            text.append(_label(self._get_count_text(folder_path), "dim-label", wrap=False))
            remove_button = Gtk.Button(icon_name="window-close-symbolic", tooltip_text=_("Stop Sharing"),
                                       valign=Gtk.Align.CENTER)
            add_css_class(remove_button, "flat")
            remove_button.connect("clicked", self.on_remove_share, virtual_name)
            row.append(text)
            row.append(remove_button)
            self.shares_box.append(row)

            if folder_path not in self.folder_counts:
                self._start_counting(folder_path)

        self.update_sharing_text()

    def _get_count_text(self, folder_path):

        counts = self.folder_counts.get(folder_path)

        if counts is None:
            return _("Counting files…")

        num_files, num_folders = counts
        text = _("%(files)s files · %(folders)s folders") % {
            "files": humanize(num_files), "folders": humanize(num_folders)}

        if num_files >= self._get_minimum():
            text += " · " + _("you can already download")

        return text

    @staticmethod
    def _get_minimum():
        return core.leechrules.get_minimum() if core.leechrules is not None else 0

    def _start_counting(self, folder_path):

        self.folder_counts[folder_path] = None

        def count():
            counts = _count_files(os.path.expandvars(folder_path))
            GLib.idle_add(self._counted, folder_path, counts)

        threading.Thread(target=count, name="SouldiggerCountFiles", daemon=True).start()

    def _counted(self, folder_path, counts):

        self.folder_counts[folder_path] = counts

        if self.widget.get_visible():
            self.update_shares()

        return False

    def update_sharing_text(self):

        minimum = self._get_minimum()

        if minimum:
            text = _("There's no server full of music: each record is on the computer of someone who wanted to "
                     "share it. To download, we ask you to share at least %(min)s files. You have a month "
                     "to get there.") % {"min": humanize(minimum)}
        else:
            text = _("There's no server full of music: each record is on the computer of someone who wanted to "
                     "share it.")

        self.sharing_label.set_label(text)

    def on_add_share_selected(self, selected, _data):

        for folder_path in selected:
            core.shares.add_share(folder_path)

        self.update_shares()

    def on_add_share(self, *_args):

        FolderChooser(
            application=self.application,
            title=_("Music You Share"),
            callback=self.on_add_share_selected,
            select_multiple=True
        ).present()

    def on_remove_share(self, _button, virtual_name):
        core.shares.remove_share(virtual_name)
        self.update_shares()

    def on_download_folder_selected(self, selected, _data):

        for folder_path in selected:
            config.sections["transfers"]["downloaddir"] = folder_path
            break

        self.update_download_folder()

    def on_choose_download_folder(self, *_args):

        FolderChooser(
            application=self.application,
            title=_("Downloads"),
            callback=self.on_download_folder_selected,
            initial_folder=core.downloads.get_default_download_folder()
        ).present()

    def update_download_folder(self):
        self.download_label.set_label(core.downloads.get_default_download_folder())

    # Step 3: locks (optional) #

    def _create_locks_page(self):

        page = self._page()
        page.append(_label(_("Locks (optional)"), "sd-wizard-title"))

        page.append(_label(_("What is a lock for?"), "sd-wizard-field-title"))
        page.append(_label(_("You can keep your gems under lock (rarities, digitized vinyl, unreleased "
                             "recordings) and use them for trades: you let someone download something special and "
                             "they give you something of theirs in return. Everything else stays open to "
                             "everyone.")))

        mark_row = Gtk.Box(spacing=12)
        mark = Gtk.Image(icon_name="sd-logo-symbolic", valign=Gtk.Align.START)
        add_css_class(mark, "sd-souldigger-mark")
        mark_row.append(mark)
        mark_row.append(_label(_("This mark next to a name means the other person uses Souldigger too: you'll "
                                 "be able to ask them for access with a message and trade gems."), hexpand=True))
        page.append(mark_row)

        self.minimum_note_label = _label("", "dim-label")
        page.append(self.minimum_note_label)

        locks_row = Gtk.Box(spacing=12, margin_top=8)
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True)
        text.append(_label(_("I want to lock some folders now"), wrap=False))
        text.append(_label(_("We'll open My Shares for you when you finish."), "dim-label"))
        self.locks_switch = Gtk.Switch(valign=Gtk.Align.CENTER)
        locks_row.append(text)
        locks_row.append(self.locks_switch)
        page.append(locks_row)
        return page

    def update_minimum_note(self):

        minimum = self._get_minimum()

        if minimum:
            text = _("By default, people who share fewer than %(min)s files can't download anything from you. "
                     "You can change it in Settings (with 0 it works like Soulseek).") % {
                "min": humanize(minimum)}
        else:
            text = _("Anyone can download from you, as in Soulseek. You can ask for a minimum of shared files "
                     "in Settings.")

        self.minimum_note_label.set_label(text)

    # Step 4: appearance #

    def _create_appearance_page(self):

        from pynicotine.gtkgui.sdsettings import accent_labels
        from pynicotine.gtkgui.widgets import sdtheme

        page = self._page()
        page.append(_label(_("How do you like it?"), "sd-wizard-title"))

        theme_box = Gtk.Box(halign=Gtk.Align.START)
        add_css_class(theme_box, "linked")
        self.theme_buttons = {}
        group_button = None

        for theme_id, name in (("light", _("Light")), ("dark", _("Dark")), ("system", _("Same as Windows"))):
            button = Gtk.ToggleButton(label=name)

            if group_button is None:
                group_button = button
            else:
                button.set_group(group_button)

            button.connect("toggled", self.on_theme_toggled, theme_id)
            theme_box.append(button)
            self.theme_buttons[theme_id] = button

        page.append(self._field(_("Theme"), theme_box))

        accents = accent_labels()
        self.accent_names = accents
        # Small circles in one row, with a ring round the chosen one, as in Settings and mockup 23 (PC review A7)
        flow = Gtk.Box(spacing=8, halign=Gtk.Align.START)
        add_css_class(flow, "sd-swatches")
        self.accent_buttons = {}
        group_button = None

        for accent_id in (*sdtheme.ACCENTS, sdtheme.WINDOWS_ACCENT):
            button = Gtk.ToggleButton(tooltip_text=accents.get(accent_id, accent_id), group=group_button,
                                      valign=Gtk.Align.CENTER)
            add_css_class(button, "sd-swatch")
            add_css_class(button, f"sd-swatch-{accent_id.replace('_', '-')}")

            if accent_id == sdtheme.WINDOWS_ACCENT:
                button.set_child(Gtk.Image(icon_name="sd-windows-symbolic"))
                add_css_class(button, "sd-swatch-windows")

            button.connect("toggled", self.on_accent_clicked, accent_id)
            flow.append(button)
            self.accent_buttons[accent_id] = button
            group_button = group_button or button

        self.accent_label = _label("", "dim-label", wrap=False)
        accent_field = self._field(_("Accent color"), flow)
        accent_field.append(self.accent_label)
        page.append(accent_field)
        return page

    def update_appearance(self):

        from pynicotine.gtkgui.sdsettings import _get_theme  # pylint: disable=import-private-name
        from pynicotine.gtkgui.widgets import sdtheme

        theme_id = _get_theme()
        button = self.theme_buttons.get(theme_id)

        if button is not None and not button.get_active():
            self._updating = True
            button.set_active(True)
            self._updating = False

        accent = config.sections["ui"]["sd_accent"] or sdtheme.DEFAULT_ACCENT

        button = self.accent_buttons.get(accent)

        if button is not None and not button.get_active():
            self._updating = True
            button.set_active(True)
            self._updating = False

        self.accent_label.set_label(_("Chosen: %s") % self.accent_names.get(accent, accent))

    def on_theme_toggled(self, button, theme_id):

        if self._updating or not button.get_active():
            return

        from pynicotine.gtkgui.sdsettings import _set_theme  # pylint: disable=import-private-name
        from pynicotine.gtkgui.widgets.theme import set_dark_mode

        _set_theme(theme_id)
        set_dark_mode(config.sections["ui"]["dark_mode"])

        chrome = getattr(self.application.window, "sd_chrome", None)

        if chrome is not None:
            chrome.update_theme_button()

    def on_accent_clicked(self, button, accent_id):

        if self._updating or not button.get_active():
            return

        from pynicotine.gtkgui.widgets.theme import update_souldigger_css

        config.sections["ui"]["sd_accent"] = accent_id
        update_souldigger_css()
        self.update_appearance()

    # All set #

    def _create_done_page(self):

        page = self._page()
        page.append(_label(_("All set!"), "sd-wizard-title"))

        self.summary_label = _label("")
        page.append(self.summary_label)

        port_row = Gtk.Box(spacing=12)
        add_css_class(port_row, "sd-wizard-note")
        port_text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True)
        self.port_title_label = _label("", "sd-wizard-field-title")
        self.port_subtitle_label = _label("", "dim-label")
        port_text.append(self.port_title_label)
        port_text.append(self.port_subtitle_label)
        self.port_fix_button = Gtk.Button(label=_("How to Fix It"), valign=Gtk.Align.CENTER, visible=False)
        self.port_fix_button.connect("clicked", self.on_fix_port)
        port_row.append(port_text)
        port_row.append(self.port_fix_button)
        page.append(port_row)

        tour = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin_top=8)
        tour.append(_label(_("Want a guided tour?"), "sd-wizard-field-title"))
        tour.append(_label(_("We'll show you where everything is with small bubbles, one per area of the "
                             "screen. It takes about 2 minutes and you can skip it whenever you want. If you "
                             "don't want it, press «Start».")))
        tour_button = Gtk.Button(label=_("Take the Tour"), halign=Gtk.Align.START)
        tour_button.connect("clicked", self.on_take_tour)
        tour.append(tour_button)
        tour.append(_label(_("You can take it again whenever you want from the menu ··· › Guided Tour."),
                           "dim-label"))
        page.append(tour)
        return page

    def update_summary(self):

        shares = self._get_own_shares()
        num_files = sum((self.folder_counts.get(path) or (0, 0))[0] for _name, path in shares)
        lines = []

        if shares:
            folders = ", ".join(path for _name, path in shares)

            if self.share_downloads_switch.get_active():
                lines.append(_("You share %(files)s files from %(folders)s, and also what you download.") % {
                    "files": humanize(num_files), "folders": folders})
            else:
                lines.append(_("You share %(files)s files from %(folders)s.") % {
                    "files": humanize(num_files), "folders": folders})

        elif self.share_downloads_switch.get_active():
            lines.append(_("You share what you download."))
        else:
            lines.append(_("You don't share anything yet."))

        lines.append(_("Downloads will go to %s.") % core.downloads.get_default_download_folder())
        minimum = self._get_minimum()

        if minimum:
            lines.append(_("Minimum to download from you: %s files.") % humanize(minimum))

        self.summary_label.set_label("\n".join(lines))
        self.update_port_text()

    def update_port_text(self):

        if self.port_result is None:
            title = _("Checking the connection…")
            subtitle = _("We're checking that other people can reach you")
        elif self.port_result:
            title = _("Connection checked: the port is open.")
            subtitle = _("Everyone will be able to download from you without problems")
        else:
            title = _("Port closed: fewer people will be able to download from you.")
            subtitle = _("You can download anyway. In Settings › Connection you can try again or change it")

        self.port_title_label.set_label(title)
        self.port_subtitle_label.set_label(subtitle)
        self.port_fix_button.set_visible(self.port_result is False)

    def _log_in(self):

        username = self.username_entry.get_text()
        password = self.password_entry.get_text()
        server_config = config.sections["server"]
        account_changed = (username != server_config["login"] or password != server_config["passw"])

        if account_changed or self.invalid_password or self.invalid_username or config.need_config():
            self._wait_for_login()
            core.users.log_in_as(username, password)

        elif core.users.login_status == UserStatus.OFFLINE:
            self._wait_for_login()
            core.connect()

        else:
            self._check_port()

    def _wait_for_login(self):

        self.port_result = None
        self._cancel_port_timer()
        self._port_timer_id = GLib.timeout_add_seconds(30, self._port_check_timed_out)

    def _check_port(self):

        if core.port_checker is None:
            self.port_result = None
            self.port_title_label.set_label(_("We couldn't check the connection"))
            self.port_subtitle_label.set_label(_("You can check it later in Settings › Connection"))
            return

        self.port_result = None
        self.update_port_text()
        self._cancel_port_timer()
        self._port_timer_id = GLib.timeout_add_seconds(20, self._port_check_timed_out)
        core.port_checker.check_status(config.sections["server"]["portrange"][0])

    def _cancel_port_timer(self):

        if self._port_timer_id is not None:
            GLib.source_remove(self._port_timer_id)
            self._port_timer_id = None

    def _port_check_timed_out(self):

        self._port_timer_id = None

        if self.port_result is None:
            self.port_title_label.set_label(_("We couldn't check the connection"))
            self.port_subtitle_label.set_label(_("You can check it later in Settings › Connection"))

        return False

    def _server_login(self, msg):

        if self.widget.get_visible() and getattr(msg, "success", False):
            self._check_port()

    def _check_port_status(self, _port, is_successful):

        if not self.widget.get_visible():
            return

        self._cancel_port_timer()

        if is_successful is None:
            self._port_check_timed_out()
            return

        self.port_result = bool(is_successful)
        self.update_port_text()

    def on_fix_port(self, *_args):
        self.close()
        self.application.on_preferences(None, None)

        settings = getattr(self.application, "sd_settings", None)

        if settings is not None:
            settings.show_section("connection")

    def on_take_tour(self, *_args):
        self.wants_tour = True
        self.on_finished()

    # Moving between steps #

    def set_step(self, step):

        self.step = max(0, min(step, self.STEPS))
        self.stack.set_visible_child(self.stack.get_pages().get_item(self.step).get_child())

        for index, row in enumerate(self.step_rows):
            if index == self.step:
                add_css_class(row, "sd-wizard-step-current")
            else:
                remove_css_class(row, "sd-wizard-step-current")

        if self.step < self.STEPS:
            self.step_label.set_label(_("Step %(num)s of %(total)s") % {"num": self.step + 1, "total": self.STEPS})
        else:
            self.step_label.set_label(_("Done"))

        if self.step == 1:
            self.update_shares()
            self.update_download_folder()

        elif self.step == 2:
            self.update_minimum_note()

        elif self.step == 3:
            self.update_appearance()

        elif self.step == self.STEPS:
            self._log_in()
            self.update_summary()

        if self.step == 0:
            self.username_entry.grab_focus_without_selecting()

        self.update_buttons()

    def update_buttons(self):

        complete = True

        if self.step == 0:
            complete = bool(self.username_entry.get_text() and self.password_entry.get_text())

        self.back_button.set_visible(self.step > 0)
        self.next_button.set_label(_("Start") if self.step == self.STEPS else _("Next"))
        self.next_button.set_sensitive(complete)

    def on_next(self, *_args):

        if not self.next_button.get_sensitive():
            return

        if self.step == self.STEPS:
            self.on_finished()
            return

        if self.step == 1:
            core.shares.set_share_downloads(False)
            core.shares.set_share_downloads(self.share_downloads_switch.get_active())

        self.set_step(self.step + 1)

    def on_back(self, *_args):
        self.set_step(self.step - 1)

    def on_finished(self, *_args):

        core.shares.rescan_shares()
        config.write_configuration()

        wants_locks = self.locks_switch.get_active()
        wants_tour = self.wants_tour
        window = self.application.window
        self.close()

        if wants_locks and getattr(window, "myshares", None) is not None:
            window.change_main_page(window.myshares.page)

        if wants_tour:
            self.application.start_tour()

    def on_close(self, *_args):
        self._cancel_port_timer()
        self.invalid_password = False
        self.invalid_username = False
        self.wants_tour = False

    def on_show(self, *_args):

        transition_type = self.stack.get_transition_type()
        self.stack.set_transition_type(Gtk.StackTransitionType.NONE)

        language = config.sections["ui"]["language"]
        codes = [code for code, _name in self.languages]
        self.language_dropdown.set_selected(codes.index(language) if language in codes else 0)

        self.username_entry.set_text(config.sections["server"]["login"])
        self.password_entry.set_text(config.sections["server"]["passw"])
        self.share_downloads_switch.set_active(config.sections["transfers"]["sd_share_downloads"])

        from pynicotine.sdimport import find_nicotine
        self.import_card.set_visible(not config.sections["souldigger"]["last_import"]
                                     and find_nicotine(config.defaults) is not None)
        self.locks_switch.set_active(False)
        self.port_result = None

        if self.invalid_password:
            self.account_error_label.set_label(
                _("The user %s already exists and the password is wrong. If this is your first time, choose "
                  "another username.") % config.sections["server"]["login"])

        elif self.invalid_username:
            self.account_error_label.set_label(
                _("The username %s isn't valid. Choose another one: only letters (A-Z), numbers and "
                  "spaces.") % config.sections["server"]["login"])

        self.account_error_label.set_visible(self.invalid_password or self.invalid_username)
        self.set_step(0)
        self.stack.set_transition_type(transition_type)
