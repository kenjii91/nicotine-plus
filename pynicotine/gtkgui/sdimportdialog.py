# SPDX-FileCopyrightText: 2026 Souldigger Contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Souldigger: «Bring Your Data» from Nicotine+ or SoulseekQt (D-224, D-241 to D-246;
mockup W-Importa).

Three steps: where from, what you bring, done. The other program is never
touched. If you already have data, only what's missing is added and options
start unchecked (D-242).
"""

import time

from gi.repository import Gtk

from pynicotine.config import config
from pynicotine.core import core
from pynicotine.gtkgui.widgets.dialogs import Dialog
from pynicotine.gtkgui.widgets.filechooser import FileChooser
from pynicotine.gtkgui.widgets.filechooser import FolderChooser
from pynicotine.gtkgui.widgets.theme import add_css_class
from pynicotine.utils import humanize


def _label(text="", css_class=None, wrap=True, **kwargs):

    label = Gtk.Label(label=text, xalign=0, wrap=wrap, **kwargs)

    if wrap:
        label.set_max_width_chars(70)

    if css_class:
        add_css_class(label, css_class)

    return label


def _card(*children, css_class="sd-wizard-note"):

    card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
    add_css_class(card, css_class)

    for child in children:
        card.append(child)

    return card


def last_import_text():
    """«Last time: 11/12/2026, from Nicotine+», or "" if never."""

    value = config.sections["souldigger"].get("last_import") or ""
    when, _separator, source_name = value.partition("|")

    if not when.isdigit():
        return ""

    return _("Last time: %(date)s, from %(program)s") % {
        "date": time.strftime("%x", time.localtime(int(when))), "program": source_name}


class ImportDialog(Dialog):

    def __init__(self, application, done_callback=None):

        self.done_callback = done_callback
        self.source = None          # NicotineSource, or SoulseekQtData
        self.source_name = ""
        self.items = {}
        self.checks = {}
        self.has_data = False
        self.is_running = False
        self.running_card = None

        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_top=8, margin_bottom=16,
                          margin_start=24, margin_end=24)
        self.steps_label = _label("", "dim-label", wrap=False)
        content.append(self.steps_label)

        self.stack = Gtk.Stack(vexpand=True, transition_type=Gtk.StackTransitionType.CROSSFADE)
        self.stack.add_named(self._create_source_page(), "source")
        self.items_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        self.stack.add_named(Gtk.ScrolledWindow(child=self.items_box, hscrollbar_policy=Gtk.PolicyType.NEVER,
                                                min_content_height=420), "items")
        self.done_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        self.stack.add_named(self.done_box, "done")
        content.append(self.stack)

        self.cancel_button = Gtk.Button(label=_("Cancel"))
        self.cancel_button.connect("clicked", lambda *_args: self.close())
        self.back_button = Gtk.Button(label=_("Back"))
        self.back_button.connect("clicked", self.on_back)
        self.bring_button = Gtk.Button(label=_("Bring It"))
        add_css_class(self.bring_button, "suggested-action")
        self.bring_button.connect("clicked", self.on_bring)
        self.continue_button = Gtk.Button(label=_("Continue"))
        add_css_class(self.continue_button, "suggested-action")
        self.continue_button.connect("clicked", lambda *_args: self.close())

        super().__init__(
            application=application,
            content_box=content,
            buttons_start=(self.cancel_button, self.back_button),
            buttons_end=(self.bring_button, self.continue_button),
            title=_("Bring Your Data"),
            width=640,
            height=600
        )
        self.set_page("source")

    # Step 1: where from #

    def _create_source_page(self):

        from pynicotine.sdimport import find_nicotine

        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        page.append(_label(_("We copy your data to Souldigger. The other program isn't touched: you can keep "
                             "using it.")))

        found = find_nicotine(config.defaults)
        nicotine_button = Gtk.Button(label=_("Next"), halign=Gtk.Align.START, sensitive=found is not None)
        nicotine_button.connect("clicked", self.on_nicotine_found, found)

        if found is not None:
            details = [_("Found on this computer"), _("user «%s»") % found.sections["server"]["login"]]

            if found.last_used:
                details.append(_("used %s") % humanize_time_ago(found.last_used))

            subtitle = " · ".join(details)
            add_css_class(nicotine_button, "suggested-action")
        else:
            subtitle = _("Not found on this computer. If you have it in another folder, choose it below")

        page.append(_card(_label("Nicotine+", "sd-wizard-field-title"), _label(subtitle, "dim-label"),
                          *([_label(found.label, "dim-label")] if found is not None else []), nicotine_button))

        qt_button = Gtk.Button(label=_("Choose the File…"), halign=Gtk.Align.START)
        qt_button.connect("clicked", self.on_choose_soulseekqt)
        page.append(_card(
            _label("SoulseekQt", "sd-wizard-field-title"),
            _label(_("First export your data there: in SoulseekQt, Options › Extras › Export Client "
                     "Configuration Data. Then choose here the file it saved."), "dim-label"),
            qt_button))

        other_buttons = Gtk.Box(spacing=8)
        folder_button = Gtk.Button(label=_("Choose a Folder…"))
        folder_button.connect("clicked", self.on_choose_folder)
        backup_button = Gtk.Button(label=_("Choose a Backup…"))
        backup_button.connect("clicked", self.on_choose_backup)
        other_buttons.append(folder_button)
        other_buttons.append(backup_button)
        page.append(_card(
            _label(_("Another folder or a backup"), "sd-wizard-field-title"),
            _label(_("Nicotine+ portable, a folder from another computer or a backup of its settings "
                     "(.tar.bz2)"), "dim-label"),
            other_buttons))

        self.source_error_label = _label("", "error", visible=False)
        page.append(self.source_error_label)
        return page

    def show_source_error(self, text):
        self.source_error_label.set_label(text)
        self.source_error_label.set_visible(True)

    def on_nicotine_found(self, _button, source):
        self.load_nicotine(source)

    def on_choose_folder(self, *_args):
        FolderChooser(application=self.application, title=_("Nicotine+ Folder"),
                      callback=self.on_folder_selected).present()

    def on_folder_selected(self, selected, _data):

        from pynicotine.sdimport import load_nicotine_folder

        source = load_nicotine_folder(selected[0], config.defaults)

        if source is None:
            self.show_source_error(_("There are no Nicotine+ settings in this folder. Choose the folder that "
                                     "has a «config» folder inside."))
            return

        self.load_nicotine(source)

    def on_choose_backup(self, *_args):
        FileChooser(application=self.application, title=_("Nicotine+ Backup"),
                    callback=self.on_backup_selected).present()

    def on_backup_selected(self, selected, _data):

        from pynicotine.sdimport import load_nicotine_backup

        source = load_nicotine_backup(selected[0], config.defaults)

        if source is None:
            self.show_source_error(_("We couldn't read this backup. Choose a .tar.bz2 file made with Nicotine+ "
                                     "(File › Back Up Config)."))
            return

        self.load_nicotine(source)

    def on_choose_soulseekqt(self, *_args):
        FileChooser(application=self.application, title=_("SoulseekQt File"),
                    callback=self.on_soulseekqt_selected).present()

    def on_soulseekqt_selected(self, selected, _data):

        from pynicotine.sdimport import load_soulseekqt

        try:
            data = load_soulseekqt(selected[0])

        except (OSError, ValueError):
            self.show_source_error(_("This file isn't from SoulseekQt, or it's damaged. Nothing was brought. In "
                                     "SoulseekQt, go to Options › Extras › Export Client Configuration Data, save "
                                     "it again and choose the file you just saved."))
            return

        self.source = data
        self.source_name = "SoulseekQt"
        self.source_error_label.set_visible(False)
        self.show_items()

    def load_nicotine(self, source):
        self.source = source
        self.source_name = "Nicotine+"
        self.source_error_label.set_visible(False)
        self.show_items()

    # Step 2: what you bring #

    def _item_texts(self, key, item):  # pylint: disable=too-many-return-statements
        """(title, explanation, amount) of each row."""

        if key == "account":
            return (_("Your account"), _("Username and password. You won't need to type them again"), item.detail)

        if key == "following":
            return (_("People you follow"), _("They go to «Following», with your private notes and the alerts "
                                              "when they connect"), str(item.total))

        if key == "groups":
            return (_("Special lists"), _("«Trusted» and «Prioritized» become groups with the same name"),
                    humanize(item.total))

        if key == "bans":
            return (_("Banned and ignored"), _("Banned forever. Banned = «Can't download anything from me»; "
                                               "ignored = «I don't want to see their messages»"), str(item.total))

        if key == "ignored":
            return (_("Ignored"), _("Banned forever with «I don't want to see their messages»"), str(item.total))

        if key == "unshared":
            return (_("People you don't share with"), _("Banned forever with «Can't download anything from me»"),
                    str(item.total))

        if key == "shares":
            text = _("Folders that were only for your buddies stay invisible, with access for the «Friends» "
                     "group, as until now")

            if item.missing:
                text += "\n" + _("%s doesn't exist on this computer, so it stays out. When you find it, share "
                                 "it in My Shares") % ", ".join(item.missing)

            return (_("Folders you share"), text, str(item.total))

        if key == "download_folders":
            return (_("Where you download"), _("Downloads, half-finished downloads and received files: %s")
                    % item.detail, str(item.total))

        if key == "downloads":
            return (_("Pending downloads"), _("They go back to the queue. If you also bring «Where you "
                                              "download», half-finished ones continue where they were"),
                    str(item.total))

        if key == "wishes":
            return (_("Wishes"), _("They go to Wishes as «Pending», with «Download automatically» off"),
                    str(item.total))

        if key == "rooms":
            return (_("Chat rooms"), _("The rooms you join automatically"), str(item.total))

        if key == "profile":
            return (_("Profile and interests"), _("The text, the picture and what you like or dislike"), "")

        return (_("Options"), _("Speed limits, port, queue… The ones that don't exist in Souldigger stay out"),
                str(item.total))

    def show_items(self):

        from pynicotine.sdimport import NicotineSource
        from pynicotine.sdimport import summarize_nicotine
        from pynicotine.sdimport import summarize_soulseekqt

        db = core.souldigger.db
        self.has_data = bool(config.sections["server"]["login"] or db.get_following())

        if isinstance(self.source, NicotineSource):
            self.items = summarize_nicotine(db, self.source, config.defaults)
        else:
            self.items = summarize_soulseekqt(db, self.source)

        if self.has_data and config.sections["server"]["login"]:
            # Your account stays the one you have
            self.items.pop("account", None)

        while child := self.items_box.get_first_child():
            self.items_box.remove(child)

        self.checks.clear()
        self.items_box.append(_label(_("What You Bring from %s") % self.source_name, "sd-wizard-title"))

        if self.has_data:
            self.items_box.append(_card(_label(
                _("You already have data in Souldigger. We only add what's missing: nothing is deleted and what "
                  "you have doesn't change."))))
        else:
            self.items_box.append(_label(_("We can bring all this. Uncheck what you don't want.")))

        self.running_card = _card(
            _label(_("Close Nicotine+ first"), "sd-wizard-field-title"),
            _label(_("Nicotine+ is open. Close it before you go on: this way it saves its last data and you "
                     "don't disconnect each other (Soulseek only lets you in once with the same username).")))
        check_again_button = Gtk.Button(label=_("Check Again"), halign=Gtk.Align.START)
        check_again_button.connect("clicked", lambda *_args: self.update_running())
        self.running_card.append(check_again_button)
        self.items_box.append(self.running_card)

        if not self.items:
            self.items_box.append(_label(_("There's nothing to bring."), "dim-label"))

        for key, item in self.items.items():
            title, explanation, amount = self._item_texts(key, item)

            merges = key in {"following", "bans", "ignored", "unshared", "wishes"}

            if self.has_data and merges and item.new != item.total:
                amount = _("%(total)s · %(new)s new") % {"total": item.total, "new": item.new}

            # D-242: with data, options and folders you already chose start unchecked
            active = not (self.has_data and key in {"options", "download_folders"})
            check = Gtk.CheckButton(active=active, valign=Gtk.Align.START)
            check.connect("toggled", self.update_bring_button)
            text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True)
            text.append(_label(title, "sd-wizard-field-title"))
            text.append(_label(explanation, "dim-label"))
            row = Gtk.Box(spacing=12)
            row.append(check)
            row.append(text)
            row.append(_label(amount, "dim-label", wrap=False, valign=Gtk.Align.START))
            self.items_box.append(row)
            self.checks[key] = check

        if self.source_name == "SoulseekQt":
            self.items_box.append(_label(
                _("SoulseekQt doesn't put your folders, account or options in this file: you choose them in "
                  "Settings. Chats and user groups can't be read yet."), "dim-label"))

        self.set_page("items")
        self.update_running()

    def update_running(self):

        from pynicotine.sdimport import is_nicotine_running

        self.is_running = self.source_name == "Nicotine+" and is_nicotine_running()
        self.running_card.set_visible(self.is_running)
        self.update_bring_button()

    def get_chosen(self):
        return {key for key, check in self.checks.items() if check.get_active()}

    def update_bring_button(self, *_args):

        num_chosen = len(self.get_chosen())
        label = _("Add It (%s)") if self.has_data else _("Bring It (%s)")
        self.bring_button.set_label(label % num_chosen)
        self.bring_button.set_sensitive(bool(num_chosen) and not self.is_running)

    def on_back(self, *_args):
        self.set_page("source")

    # Step 3: done #

    def on_bring(self, *_args):

        from pynicotine.sdimport import NicotineSource
        from pynicotine.sdimport import bring_nicotine
        from pynicotine.sdimport import import_soulseekqt

        keys = self.get_chosen()
        db = core.souldigger.db
        done = {}

        try:
            if isinstance(self.source, NicotineSource):
                result, done = bring_nicotine(db, config.sections, config.defaults, self.source, keys,
                                              downloads=core.downloads)
            else:
                result = import_soulseekqt(db, self.source, keys)
                config.sections["souldigger"]["last_import"] = f"{int(time.time())}|SoulseekQt"

        except Exception as error:  # pylint: disable=broad-except
            self.show_source_error(_("Nothing was brought, because something failed: %s") % error)
            self.set_page("source")
            return

        config.write_configuration()

        if done.get("shares"):
            core.shares.rescan_shares()

        self.show_done(result, done)

        if self.done_callback is not None:
            self.done_callback()

    def show_done(self, result, done):

        while child := self.done_box.get_first_child():
            self.done_box.remove(child)

        self.done_box.append(_label(_("Done!"), "sd-wizard-title"))
        self.done_box.append(_label(_("You now have in Souldigger what you used in %s.") % self.source_name))

        lines = []

        if done.get("account"):
            lines.append(_("Your account"))

        for amount, text in (
            (result.following, ngettext("%s person you follow", "%s people you follow", result.following)),
            (result.bans, ngettext("%s ban", "%s bans", result.bans)),
            (len(result.groups), ngettext("%s group", "%s groups", len(result.groups))),
            (result.wishes, ngettext("%s wish", "%s wishes", result.wishes)),
            (done.get("shares", 0), ngettext("%s folder you share", "%s folders you share", done.get("shares", 0))),
            (done.get("downloads", 0),
             ngettext("%s download in the queue", "%s downloads in the queue", done.get("downloads", 0))),
            (done.get("rooms", 0), ngettext("%s chat room", "%s chat rooms", done.get("rooms", 0))),
            (done.get("options", 0), ngettext("%s option", "%s options", done.get("options", 0)))
        ):
            if amount:
                lines.append(text % humanize(amount))

        if result.skipped:
            lines.append(_("%s things you already had, left as they were") % humanize(result.skipped))

        self.done_box.append(_label("\n".join(lines) or _("Nothing new: you already had everything.")))

        missing = self.items.get("shares").missing if "shares" in self.items and done.get("shares") else []

        if missing:
            self.done_box.append(_card(
                _label(_("Something to check:"), "sd-wizard-field-title"),
                _label(_("%s doesn't exist on this computer, so we didn't share it. If it's on a disk that isn't "
                         "connected, connect it and share it in My Shares.") % ", ".join(missing))))

        if self.source_name == "Nicotine+":
            self.done_box.append(_label(
                _("Nicotine+ stays as it was. Remember: don't use it at the same time with the same username, "
                  "because Soulseek would keep disconnecting one or the other."), "dim-label"))

        self.set_page("done")

    def set_page(self, page_name):

        self.stack.set_visible_child_name(page_name)
        step = {"source": 1, "items": 2, "done": 3}[page_name]
        self.steps_label.set_label(" › ".join(
            f"[{name}]" if index == step else name
            for index, name in enumerate((_("Where from"), _("What you bring"), _("Done")), start=1)))

        self.cancel_button.set_visible(page_name != "done")
        self.back_button.set_visible(page_name == "items")
        self.bring_button.set_visible(page_name == "items")
        self.continue_button.set_visible(page_name == "done")


def humanize_time_ago(timestamp):

    days = int((time.time() - timestamp) // 86400)

    if days <= 0:
        return _("today")

    if days == 1:
        return _("yesterday")

    return _("%s days ago") % humanize(days)
