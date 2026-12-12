# SPDX-FileCopyrightText: 2026 Souldigger Contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Souldigger: «Delete My Data» and «Report an Error» (D-271, D-273; mockup W-Dades)."""

from gi.repository import Gtk

from pynicotine.config import config
from pynicotine.core import core
from pynicotine.gtkgui.widgets import clipboard
from pynicotine.gtkgui.widgets.dialogs import Dialog
from pynicotine.gtkgui.widgets.theme import add_css_class
from pynicotine.utils import human_size
from pynicotine.utils import open_uri


def _label(text, css_class=None, wrap=True, **kwargs):

    label = Gtk.Label(label=text, xalign=0, wrap=wrap, **kwargs)

    if wrap:
        label.set_max_width_chars(70)

    if css_class:
        add_css_class(label, css_class)

    return label


class DeleteDataDialog(Dialog):

    def __init__(self, application):

        from pynicotine.sdprivacy import get_data_items

        self.checks = {}
        self.items = {}
        titles = {
            "config": (_("Settings and database"),
                       _("Groups, permissions, requests, notes, bans, wishes, history and all the options")),
            "backups": (_("Backups"), ""),
            "logs": (_("Saved chats and logs"), ""),
            "incomplete": (_("Half-downloaded files"),
                           _("If you delete them, pending downloads will start from zero"))
        }

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_top=8, margin_bottom=16,
                      margin_start=24, margin_end=24)
        box.append(_label(_("Choose what you want to remove from this computer. It can't be undone.")))

        for item_id, paths, size, checked in get_data_items():
            title, subtitle = titles[item_id]
            details = [" · ".join(paths) if paths else _("Nothing here"), human_size(size)]

            if subtitle:
                details.insert(0, subtitle)

            check = Gtk.CheckButton(active=checked and bool(paths), sensitive=bool(paths), valign=Gtk.Align.START)
            text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            text.append(_label(title, "sd-wizard-field-title"))
            text.append(_label(" · ".join(details), "dim-label"))
            row = Gtk.Box(spacing=12)
            row.append(check)
            row.append(text)
            box.append(row)

            self.checks[item_id] = check
            self.items[item_id] = paths

        note = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        add_css_class(note, "sd-wizard-note")
        note.append(_label(_("Your music is never touched. Finished downloads and the folders you share stay "
                             "where they are.")))
        box.append(note)
        box.append(_label(_("Your Soulseek account isn't deleted: it belongs to the Soulseek server and "
                            "Souldigger can't remove it. Afterwards, Souldigger closes. If you open it again, it "
                            "starts from zero, with the assistant."), "dim-label"))

        delete_button = Gtk.Button(label=_("Delete and Close"))
        add_css_class(delete_button, "destructive-action")
        delete_button.connect("clicked", self.on_delete)
        cancel_button = Gtk.Button(label=_("Cancel"))
        cancel_button.connect("clicked", lambda *_args: self.close())

        super().__init__(
            application=application,
            content_box=box,
            buttons_start=(cancel_button,),
            buttons_end=(delete_button,),
            title=_("Delete My Data"),
            width=600
        )

    def on_delete(self, *_args):

        from pynicotine.sdprivacy import delete_data

        paths = []

        for item_id, check in self.checks.items():
            if check.get_active():
                paths += self.items[item_id]

        if not paths:
            self.close()
            return

        delete_data(paths)

        # Don't save the settings again on the way out
        config.config_loaded = False
        self.close()
        core.quit()


class ReportErrorDialog(Dialog):

    def __init__(self, application, extra=None):

        self.extra = extra

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin_top=8, margin_bottom=16,
                      margin_start=24, margin_end=24)
        box.append(_label(_("What happened?"), "sd-wizard-field-title"))

        self.description_view = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR, accepts_tab=False,
                                             top_margin=8, bottom_margin=8, left_margin=8, right_margin=8)
        add_css_class(self.description_view, "sd-report-text")
        description_scrolled = Gtk.ScrolledWindow(child=self.description_view, min_content_height=64,
                                                  hscrollbar_policy=Gtk.PolicyType.NEVER)
        box.append(description_scrolled)
        self.description_view.get_buffer().connect("changed", self.update_preview)

        log_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        add_css_class(log_card, "sd-wizard-note")
        log_row = Gtk.Box(spacing=12)
        log_text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True)
        log_text.append(_label(_("Add the log"), "sd-wizard-field-title"))
        log_text.append(_label(_("The last lines of what the program did. Never chats or messages"),
                               "dim-label"))
        self.log_switch = Gtk.Switch(active=True, valign=Gtk.Align.CENTER)
        self.log_switch.connect("notify::active", self.update_preview)
        log_row.append(log_text)
        log_row.append(self.log_switch)
        log_card.append(log_row)

        self.preview_view = Gtk.TextView(editable=False, monospace=True, wrap_mode=Gtk.WrapMode.WORD_CHAR,
                                         top_margin=8, bottom_margin=8, left_margin=8, right_margin=8)
        preview_scrolled = Gtk.ScrolledWindow(child=self.preview_view, min_content_height=140,
                                              hscrollbar_policy=Gtk.PolicyType.NEVER)
        self.preview_expander = Gtk.Expander(label=_("See what will be sent"), child=preview_scrolled)
        log_card.append(self.preview_expander)
        log_card.append(_label(_("We've changed usernames to [you], [user-1]… and removed IP addresses, the "
                                 "names of folders and files and your Windows name. Read it before sending it: "
                                 "you can still edit it on GitHub."), "dim-label"))
        box.append(log_card)

        box.append(_label(_("Nothing is sent automatically. We copy the report and GitHub opens in the browser so "
                            "that you publish it (you need a GitHub account). If you don't have one, copy it "
                            "and send it however you like."), "dim-label"))

        open_button = Gtk.Button(label=_("Copy and Open GitHub"))
        add_css_class(open_button, "suggested-action")
        open_button.connect("clicked", self.on_copy_and_open)
        copy_button = Gtk.Button(label=_("Copy"))
        copy_button.connect("clicked", self.on_copy)
        cancel_button = Gtk.Button(label=_("Cancel"))
        cancel_button.connect("clicked", lambda *_args: self.close())

        super().__init__(
            application=application,
            content_box=box,
            buttons_start=(cancel_button,),
            buttons_end=(copy_button, open_button),
            show_callback=self.update_preview,
            title=_("Report an Error"),
            width=640
        )

    def get_report(self):

        from pynicotine.sdprivacy import build_report
        from pynicotine.sdprivacy import get_known_usernames

        text_buffer = self.description_view.get_buffer()
        description = text_buffer.get_text(text_buffer.get_start_iter(), text_buffer.get_end_iter(), True)
        log_lines = None

        if self.log_switch.get_active() and core.privacy is not None:
            log_lines = core.privacy.error_log.get_last_lines()

        return build_report(description, log_lines, own_username=config.sections["server"]["login"],
                            usernames=get_known_usernames(), extra=self.extra)

    def update_preview(self, *_args):
        self.preview_view.get_buffer().set_text(self.get_report())

    def on_copy(self, *_args):
        clipboard.copy_text(self.get_report())

    def on_copy_and_open(self, *_args):

        from pynicotine.sdprivacy import ISSUES_URL

        self.on_copy()
        open_uri(ISSUES_URL)
