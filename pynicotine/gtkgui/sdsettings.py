# SPDX-FileCopyrightText: 2026 Souldigger Contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Souldigger: Settings in 12 sections (D-126, D-190, D-191; mockup B-Config).

Each section shows the basic options first and, at the bottom, a block of
«Advanced Options» that doesn't hide. Every change applies at once, as in
Windows 11: there's no «Apply» button. Only what the program already does is
here; the rest of the mockup comes with its feature.
"""

import os

from gi.repository import Gdk
from gi.repository import Gio
from gi.repository import GLib
from gi.repository import Graphene
from gi.repository import Gsk
from gi.repository import Gtk

import pynicotine

from pynicotine.config import config
from pynicotine.core import core
from pynicotine.gtkgui.sdimportdialog import last_import_text
from pynicotine.gtkgui.widgets.accelerator import Accelerator
from pynicotine.gtkgui.widgets.dialogs import EntryDialog
from pynicotine.gtkgui.widgets.filechooser import FolderChooser
from pynicotine.gtkgui.widgets import sdtheme
from pynicotine.gtkgui.widgets.theme import add_css_class
from pynicotine.gtkgui.widgets.theme import remove_css_class
from pynicotine.slskmessages import UserStatus
from pynicotine.utils import humanize
from pynicotine.utils import open_folder_path
from pynicotine.sdprivacy import DONATION_URL
from pynicotine.utils import open_uri

SOURCE_URL = "https://github.com/kenjii91/nicotine-plus"
NICOTINE_URL = "https://github.com/nicotine-plus/nicotine-plus"
LICENSE_URL = "https://www.gnu.org/licenses/gpl-3.0.html"


def accent_labels():

    return {
        "windows": _("Same as Windows"),
        "turquesa": _("Turquoise"),
        "taronja_vinil": _("Vinyl Orange"),
        "terracota": _("Terracotta"),
        "mostassa": _("Mustard"),
        "sorra": _("Sand"),
        "oliva": _("Olive"),
        "salvia": _("Sage"),
        "blau_acer": _("Steel Blue"),
        "lavanda": _("Lavender"),
        "malva": _("Mauve"),
        "cirera": _("Cherry"),
        "pissarra": _("Slate")
    }


class Row:
    """One option: a title, a line that explains it, and its control."""

    def __init__(self, kind, title, subtitle="", section=None,  # pylint: disable=too-many-positional-arguments
                 key=None, options=None, minimum=0, maximum=0,
                 unit="", get=None, set=None,  # pylint: disable=redefined-builtin
                 apply=None, button=None, callback=None, sensitive=None, link=None):

        self.kind = kind
        self.title = title
        self.subtitle = subtitle
        self.section = section
        self.key = key
        self.options = options or []
        self.minimum = minimum
        self.maximum = maximum
        self.unit = unit
        self.getter = get
        self.setter = set
        self.apply = apply
        self.button = button
        self.callback = callback
        self.sensitive = sensitive
        self.link = link  # "page": goes to another place in Souldigger (›); "web": opens the browser (↗)
        self.widget = None

    changed_callback = None

    def get_value(self):

        if self.getter is not None:
            return self.getter()

        return config.sections[self.section][self.key]

    def set_value(self, value):

        if self.setter is not None:
            self.setter(value)
        else:
            config.sections[self.section][self.key] = value

        config.write_configuration()

        if self.apply is not None:
            self.apply()

        if Row.changed_callback is not None:
            Row.changed_callback()

    def get_default(self):

        if self.section is None or self.key is None:
            return None

        return config.defaults[self.section][self.key]

    def matches(self, text):
        return text in self.title.lower() or text in self.subtitle.lower()


def group(title):
    return Row("group", title)


ADVANCED = Row("advanced", "")


# Values that are more than one key #

def _get_censored_words():
    return ", ".join(config.sections["words"]["censored"])


def _set_censored_words(value):
    config.sections["words"]["censored"] = [word.strip() for word in value.split(",") if word.strip()]


def _get_logs_folder():
    return os.path.dirname(config.sections["logging"]["privatelogsdir"].replace(
        "${NICOTINE_DATA_HOME}", config.data_folder_path))


def _get_public_feed():
    return core.chatrooms.GLOBAL_ROOM_NAME in core.chatrooms.joined_rooms


def _set_public_feed(value):

    room_name = core.chatrooms.GLOBAL_ROOM_NAME

    if value:
        if room_name not in core.chatrooms.joined_rooms:
            core.chatrooms.show_room(room_name, switch_page=False)
        return

    core.chatrooms.remove_room(room_name)


def _get_limit(direction):

    section = config.sections["transfers"]

    if section[f"use_{direction}_speed_limit"] == "unlimited":
        return 0

    return section[f"{direction}limit"]


def _set_limit(direction, value):

    section = config.sections["transfers"]
    section[f"use_{direction}_speed_limit"] = "unlimited" if value <= 0 else "primary"

    if value > 0:
        section[f"{direction}limit"] = value


def _apply_limits():
    core.downloads.update_transfer_limits()
    core.uploads.update_transfer_limits()


def _get_theme():

    if config.sections["ui"]["dark_mode"]:
        return "dark"

    return config.sections["ui"].get("sd_theme") or "system"


def _set_theme(value):
    config.sections["ui"]["sd_theme"] = value
    config.sections["ui"]["dark_mode"] = (value == "dark")


def _apply_theme():

    from pynicotine.gtkgui.widgets.theme import set_dark_mode
    set_dark_mode(config.sections["ui"]["dark_mode"])


def _apply_css():

    from pynicotine.gtkgui.widgets.theme import update_souldigger_css
    update_souldigger_css()


def _get_version():

    return f"{pynicotine.__version__} · Nicotine+ {pynicotine.__nicotine_version__}"


def _get_privilege_days():

    seconds = core.users.privileges_left

    if seconds is None:
        return _("We'll know when you connect")

    return humanize(seconds // 86400)


def _get_port():
    return config.sections["server"]["portrange"][0]


def _set_port(value):
    config.sections["server"]["portrange"] = (value, value)


def _reconnect():

    if core.users.login_status != UserStatus.OFFLINE:
        core.reconnect()


def _apply_upnp():

    if core.portmapper is None:
        return

    if config.sections["server"]["upnp"]:
        core.portmapper.add_port_mapping()
    else:
        core.portmapper.remove_port_mapping()


def _get_who_sends():

    section = config.sections["transfers"]

    if not section["remotedownloads"]:
        return "nobody"

    return {1: "following", 2: "following", 3: "groups", 4: "everyone"}.get(section["uploadallowed"], "groups")


def _set_who_sends(value):

    section = config.sections["transfers"]
    section["remotedownloads"] = (value != "nobody")
    section["uploadallowed"] = {"following": 2, "groups": 3, "everyone": 4}.get(value, section["uploadallowed"])


def _get_notification_kind(kind):

    if kind == "pm":
        return config.sections["notifications"]["notification_popup_private_message"]

    if kind == "done":
        return config.sections["notifications"]["notification_popup_folder"]

    from pynicotine.sdactivity import is_kind_enabled
    return is_kind_enabled(kind)


def _set_notification_kind(kind, value):

    notifications = config.sections["notifications"]

    # The pop-ups that Nicotine+ already did keep their own option
    if kind == "pm":
        notifications["notification_popup_private_message"] = value
        notifications["notification_popup_private_mention"] = value

    elif kind == "done":
        notifications["notification_popup_folder"] = value

    kinds = dict(notifications.get("sd_kinds") or {})
    kinds[kind] = value
    notifications["sd_kinds"] = kinds


class _Clamp(Gtk.Widget):
    """The content of a section no wider than a readable column, centred, as in Windows 11 Settings (D-338).
    Without it, on a big screen the controls ended up far away from their text."""

    __gtype_name__ = "SouldiggerSettingsClamp"

    def __init__(self, child, maximum):

        super().__init__(hexpand=True)
        self.child = child
        self.maximum = maximum
        child.set_parent(self)

    def _get_maximum(self):

        from pynicotine.gtkgui.widgets.theme import get_ui_scale
        return int(self.maximum * get_ui_scale())

    def do_measure(self, orientation, for_size):

        if orientation == Gtk.Orientation.HORIZONTAL:
            minimum, natural, _min_baseline, _nat_baseline = self.child.measure(orientation, for_size)
            return minimum, max(minimum, min(natural, self._get_maximum())), -1, -1

        if for_size >= 0:
            child_minimum, _natural, _min_baseline, _nat_baseline = self.child.measure(
                Gtk.Orientation.HORIZONTAL, -1)
            for_size = max(child_minimum, min(for_size, self._get_maximum()))

        minimum, natural, _min_baseline, _nat_baseline = self.child.measure(orientation, for_size)
        return minimum, natural, -1, -1

    def do_size_allocate(self, width, height, baseline):

        child_minimum, _natural, _min_baseline, _nat_baseline = self.child.measure(Gtk.Orientation.HORIZONTAL, -1)
        child_width = max(child_minimum, min(width, self._get_maximum()))
        position = Graphene.Point()
        position.x = (width - child_width) // 2
        position.y = 0
        self.child.allocate(child_width, height, baseline, Gsk.Transform().translate(position))

    def do_dispose(self):

        if self.child is not None:
            self.child.unparent()
            self.child = None


class SouldiggerSettings:
    """Settings inside the main window, as in B-Config (Víctor, 12-12: «in the big window, integrated»)."""

    LONG_TEXT_KEYS = {"leecher_message", "autoreply", "lock_message", "unlock_message"}
    RESTORABLE_TEXT_KEYS = {"leecher_message", "lock_message", "unlock_message"}

    CONTENT_WIDTH = 1000  # Windows 11 Settings keeps its cards about this wide

    def __init__(self, application):

        self.application = application
        self.sections = self._get_sections()
        self.section_boxes = {}
        self.sidebar_rows = {}
        self.all_rows = []
        Row.changed_callback = self.update_sensitivity

        container = Gtk.Box()
        add_css_class(container, "sd-settings")

        # Sidebar: search field and the 12 sections
        sidebar = Gtk.Box(css_classes=["sd-settings-nav"], orientation=Gtk.Orientation.VERTICAL, spacing=8,
                          width_request=240, margin_start=12, margin_end=12, margin_top=12, margin_bottom=12)
        self.search_entry = Gtk.SearchEntry(placeholder_text=_("Search settings"))
        self.search_entry.connect("search-changed", self.on_search_changed)
        sidebar.append(self.search_entry)

        self.sidebar = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
        add_css_class(self.sidebar, "sd-settings-sidebar")
        self.sidebar.connect("row-selected", self.on_section_selected)
        sidebar.append(self.sidebar)
        container.append(sidebar)

        self.stack = Gtk.Stack(hexpand=True, vexpand=True, transition_type=Gtk.StackTransitionType.CROSSFADE)
        container.append(self.stack)

        for section_id, title, icon_name, rows in self.sections:
            label_box = Gtk.Box(spacing=12, margin_top=6, margin_bottom=6, margin_start=8)
            label_box.append(Gtk.Image(icon_name=icon_name))
            label_box.append(Gtk.Label(label=title, xalign=0))
            list_row = Gtk.ListBoxRow(child=label_box)
            list_row.section_id = section_id
            self.sidebar.append(list_row)
            self.sidebar_rows[section_id] = list_row

            page = self._create_page(section_id, title, rows)
            self.stack.add_named(page, section_id)

        # Results of the search: every option that matches, from all sections
        self.results_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, margin_start=24,
                                   margin_end=24, margin_top=20, margin_bottom=24)
        results_scrolled = Gtk.ScrolledWindow(child=_Clamp(self.results_box, self.CONTENT_WIDTH),
                                              hscrollbar_policy=Gtk.PolicyType.NEVER)
        self.stack.add_named(results_scrolled, "search-results")

        # Esc goes back to where you were, as the ← in the title bar
        self.widget = container
        Accelerator("Escape", container, self.on_escape)

        self.sidebar.select_row(self.sidebar_rows["general"])

    # Sections #

    def _get_sections(self):  # pylint: disable=too-many-locals

        from pynicotine.i18n import OFFERED_LANGUAGES

        # Only complete languages (D-296): with just one, the section isn't shown
        languages = list(OFFERED_LANGUAGES)
        accents = accent_labels()
        accent_options = [(accent_id, accents.get(accent_id, accent_id))
                          for accent_id in (sdtheme.WINDOWS_ACCENT, *sdtheme.ACCENTS)]
        speeds = [(0, _("No limit"))] + [(value, f"{value} kB/s") for value in (50, 100, 250, 500, 1000, 2000, 5000)]
        slow_speeds = [(value, f"{value} kB/s") for value in (10, 20, 50, 100, 250, 500)]

        general = [
            group(_("Start and Window")),
            Row("switch", _("When you close the window, stay in the tray"),
                _("Keeps sharing and downloading with the window closed"), "ui", "trayicon",
                apply=self._apply_tray),
            Row("switch", _("Open hidden in the tray"),
                _("Connects and shares without opening the window. If you open it yourself, it shows as usual"),
                "ui", "startup_hidden"),
            *([group(_("Language")),
               Row("choice", _("Language"), _("You need to restart the program"), "ui", "language",
                   options=languages)] if len(languages) > 1 else []),
            group(_("Updates")),
            Row("switch", _("Check for new versions"),
                _("Once a day, on GitHub. It only tells you: it doesn't download or install anything unless you "
                  "say so"), "souldigger", "check_updates"),
            ADVANCED,
            Row("choice", _("If you close while someone is downloading from you"),
                _("So as not to cut their upload halfway"), "ui", "exitdialog",
                options=[(1, _("Ask me")), (2, _("Stay in the tray")), (0, _("Close anyway"))]),
            Row("switch", _("Tell me about beta versions too"),
                _("Test versions with the news before anyone else. They can have bugs. As always, it only "
                  "tells you: it doesn't install anything by itself."), "souldigger", "beta_updates")
        ]

        appearance = [
            Row("choice", _("Theme"), _("Light, dark or the same as Windows"), get=_get_theme, set=_set_theme,
                apply=self._apply_theme_and_button,
                options=[("light", _("Light")), ("dark", _("Dark")), ("system", _("System"))]),
            Row("choice", _("Accent color"),
                _("Used on the active tab, the progress bars and the lock. We make it lighter or darker by "
                  "ourselves, so that text can always be read"), "ui", "sd_accent", options=accent_options,
                apply=_apply_css),
            Row("choice", _("Font size"), _("Makes all the texts of the program bigger or smaller"), "ui",
                "sd_font_size", options=[("petita", _("Small")), ("normal", _("Normal")), ("gran", _("Large"))],
                apply=_apply_css),
            # D-324: with arrows, the usual way on Windows and with the keyboard (no dragging)
            Row("order", _("Order of the tabs"), _("The first one is on the left"), "souldigger", "tab_order"),
            ADVANCED,
            Row("switch", _("Theme button in the top bar"),
                _("Shows the sun and moon icon next to the gear to switch between light and dark with one "
                  "click"), "ui", "sd_theme_button", apply=self._apply_theme_and_button)
        ]

        shares = [
            group(_("What You Share")),
            Row("button", _("Shared folders"),
                _("You can add more and put locks on them in My Shares"), button=_("Go There"),
                callback=self.on_show_my_shares, link="page"),
            group(_("Rules")),
            Row("choice", _("Minimum files to download from you"),
                _("Whoever shares fewer can't download anything from you, and you also have to meet it to "
                  "download (after the grace period). With 0 there's no minimum, as in Soulseek"),
                "souldigger", "min_shared_files", options=[(value, str(value)) for value in (0, 5, 10, 20, 50, 100)]),
            Row("choice", _("Grace period to get started"),
                _("The first days after installing Souldigger you can download even if you share less than the "
                  "minimum. It only affects you"), "souldigger", "own_minimum_grace_days",
                options=[(0, _("None"))] + [(value, _("%s days") % value) for value in (7, 14, 30, 60)]),
            group(_("Access Requests")),
            # One place for the rules, where the requests are (D-338); here, the way there
            Row("button", _("Automatic rules"),
                _("Who is accepted without asking you and which repeated requests are ignored"),
                callback=self.on_show_request_rules, link="page"),
            ADVANCED,
            Row("switch", _("Rescan shares every day"),
                _("Changes are also detected while the program is open"), "transfers", "rescan_shares_daily",
                apply=core.shares.start_rescan_daily_timer),
            Row("choice", _("Folder tree when opening"), _("In Shared Folders"), "souldigger", "myshares_tree",
                options=[("folded", _("Folded")), ("remember", _("As I left it"))]),
            group(_("Those Who Don't Share")),
            Row("switch", _("Slow down whoever downloads a lot without sharing anything"),
                _("An optional rule, on top of the minimum"), "souldigger", "heavy_downloaders"),
            Row("choice", _("If someone has downloaded more than"), _("files from me and shares nothing"),
                "souldigger", "heavy_downloaders_files",
                options=[(value, str(value)) for value in (20, 50, 100, 200, 500)],
                sensitive=lambda: config.sections["souldigger"]["heavy_downloaders"]),
            Row("choice", _("Then"), "", "souldigger", "heavy_downloaders_action",
                options=[("slow", _("Slow them down")), ("deny", _("Don't let them download"))],
                sensitive=lambda: config.sections["souldigger"]["heavy_downloaders"]),
            Row("text", _("Message for those who don't share"),
                # xgettext:no-python-format
                _("In English, so that everyone understands it. %files% is the minimum"), "souldigger",
                "leecher_message"),
            # D-325
            group(_("Automatic Messages of the Lock")),
            Row("text", _("Message when someone tries to download something locked"),
                _("In English, so that everyone understands it. It's sent once a day at most"), "souldigger",
                "lock_message"),
            Row("text", _("Message when you give access"),
                # xgettext:no-python-format
                _("In English, so that everyone understands it. %item% is what you unlocked"), "souldigger",
                "unlock_message"),
            group(_("Souldigger Users")),
            Row("switch", _("Let other Souldigger users find me"),
                _("Adds the public interest «souldigger». Without it, only the hidden mark"), "souldigger",
                "public_interest", set=core.souldigger.set_public_interest)
        ]

        downloads = [
            group(_("Where and How")),
            Row("folder", _("Download folder"), "", "transfers", "downloaddir"),
            Row("switch", _("Also share what you download"),
                _("Recommended: this way the network works better for everyone"), "transfers",
                "sd_share_downloads", set=core.shares.set_share_downloads),
            Row("switch", _("Number on the Transfers tab"),
                _("How many files are downloading right now"), "souldigger", "transfers_tab_count",
                apply=self._update_counts),
            ADVANCED,
            group(_("Folders")),
            Row("folder", _("Folder for files being downloaded"),
                _("When they finish, they move to the download folder by themselves"), "transfers",
                "incompletedir"),
            Row("folder", _("Folder for what you're sent"),
                _("Where the folders that others send you are saved"), "transfers", "uploaddir"),
            Row("choice", _("Who can send you folders"),
                _("When someone sends you something without you asking for it. Never those you've banned"),
                get=_get_who_sends, set=_set_who_sends,
                options=[("nobody", _("Nobody")), ("following", _("People I follow")),
                         ("groups", _("People in my groups")), ("everyone", _("Everyone"))]),
            group(_("While Downloading")),
            Row("choice", _("Download limit"),
                _("To leave part of the connection free. Without a limit, they download as fast as they can"),
                get=lambda: _get_limit("download"), set=lambda value: _set_limit("download", value),
                apply=_apply_limits, options=speeds),
            Row("choice", _("Ask before downloading a big folder"),
                _("If a folder has more files than this, we ask you before starting and tell you its size"),
                "transfers", "sd_large_folder_files",
                options=[(0, _("Never"))] + [(value, _("%s files") % value) for value in (200, 500, 1000, 2000)]),
            Row("choice", _("Tell me if I wait too long in a queue"),
                _("We suggest looking for another source. We never change the source on our own: you decide"),
                "transfers", "sd_stuck_queue_hours",
                options=[(0, _("Never"))] + [(value, _("After %s h") % value) for value in (1, 3, 6, 12, 24)]),
            Row("switch", _("Skip junk files when you download a folder"),
                _("Links and files made by Windows or the Mac that are no use. Covers, .cue and .log files are "
                  "downloaded"), "transfers", "enablefilters",
                apply=core.downloads.update_download_filters),
            group(_("When a Download Finishes")),
            Row("switch", _("Remove finished ones automatically"),
                _("Finished downloads disappear from the list. The files are never touched"), "transfers",
                "autoclear_downloads"),
            Row("switch", _("Check the files when they finish"),
                _("Tells you if a FLAC looks like a converted MP3 or if a file is cut or can't be opened. "
                  "It never deletes anything by itself"), "transfers", "sd_check_files")
        ]

        uploads = [
            # A page whose later cards have a group title starts with one too (D-342)
            group(_("Speed and Queue")),
            Row("choice", _("Upload limit"),
                _("The maximum speed. To slow them down at certain hours, in full screen or on battery, see "
                  "«Slow Down Uploads» below"), get=lambda: _get_limit("upload"),
                set=lambda value: _set_limit("upload", value), apply=_apply_limits, options=speeds),
            Row("choice", _("Queue order"),
                _("Who goes first when people are waiting. Soulseek's privileged users always go first"),
                "souldigger", "queue_order",
                options=[("levels", _("Privileged, then your groups, then the rest")),
                         ("privileged", _("Privileged, then everyone else"))]),
            ADVANCED,
            Row("choice", _("Within each level"),
                _("Taking turns: each person gets a file and then the next one, so that someone who asks for 300 "
                  "doesn't make everyone wait"), "transfers", "fifoqueue",
                options=[(False, _("Taking turns")), (True, _("In order of arrival"))]),
            group(_("Slow Down Uploads")),
            Row("switch", _("On a schedule"),
                _("Every day, during these hours, uploads slow down to the limit you choose. Downloads are not "
                  "touched"), "souldigger", "slowdown_schedule"),
            Row("text", _("From"), _("For example, 09:00"), "souldigger", "slowdown_schedule_from",
                sensitive=lambda: config.sections["souldigger"]["slowdown_schedule"]),
            Row("text", _("To"), _("For example, 18:00"), "souldigger", "slowdown_schedule_to",
                sensitive=lambda: config.sections["souldigger"]["slowdown_schedule"]),
            Row("choice", _("Limit during those hours"), _("Downloads are not touched"),
                "souldigger", "slowdown_schedule_speed",
                options=slow_speeds, sensitive=lambda: config.sections["souldigger"]["slowdown_schedule"]),
            Row("switch", _("In full screen"),
                _("If you play or watch a video in full screen. When you leave it, everything goes back to normal"),
                "souldigger", "slowdown_fullscreen"),
            Row("choice", _("Limit in full screen"), _("Downloads are not touched"),
                "souldigger", "slowdown_fullscreen_speed",
                options=slow_speeds, sensitive=lambda: config.sections["souldigger"]["slowdown_fullscreen"]),
            Row("switch", _("On battery"),
                _("On a laptop that isn't plugged in. When you plug it in, everything goes back to normal"),
                "souldigger", "slowdown_battery"),
            Row("choice", _("Limit on battery"), _("Downloads are not touched"),
                "souldigger", "slowdown_battery_speed",
                options=slow_speeds, sensitive=lambda: config.sections["souldigger"]["slowdown_battery"]),
            group(_("Slots and Queue")),
            Row("choice", _("Upload slots per user"), _("How many files the same person can download at once"),
                "souldigger", "upload_slots_per_user", options=[(value, str(value)) for value in (1, 2, 3, 4, 5)]),
            Row("choice", _("Maximum in queue per user"),
                _("How much the same person can have waiting, adding up the size of all their files"), "transfers",
                "queuelimit", options=[(value, f"{value // 1024} GB" if value >= 1024 else f"{value} MB")
                                       for value in (256, 512, 1024, 2048, 5120)]),
            Row("switch", _("Small files go without waiting"),
                _("Those under 100 kB (covers, .cue, .log) don't queue"), "souldigger", "small_files_now"),
            Row("switch", _("Your groups have no queue limit"),
                _("People in your groups can queue as much as they want, without the maximum per user"),
                "souldigger", "groups_no_limits")
        ]

        search = [
            Row("switch", _("Save the search history"),
                _("The last searches appear when you type in the search bar"), "searches", "enable_history",
                apply=self.on_populate_search_history),
            Row("button", _("Clear the search history"), "", button=_("Delete"), callback=self.on_clear_history),
            ADVANCED,
            Row("choice", _("Maximum results per search"),
                _("More results take longer to arrive and use more memory"), "searches", "maxresults",
                options=[(value, str(value)) for value in (100, 300, 500, 1000)])
        ]

        chat = [
            group(_("Away")),
            Row("choice", _("Set me as away automatically"),
                _("If you don't touch the computer during this time"), "server", "autoaway",
                options=[(0, _("Never"))] + [(value, _("After %s min") % value) for value in (5, 10, 15, 30, 60)]),
            Row("text", _("Automatic reply when you're away"), _("Empty: no reply"), "server", "autoreply"),
            group(_("Messages and Rooms")),
            # D-319
            Row("switch", _("Separate messages from strangers"),
                _("Messages from people you don't follow and who aren't in your groups wait in «Message "
                  "Requests», without notifications, until you reply"), "souldigger", "separate_strangers"),
            # D-320
            Row("choice", _("Show who joins and leaves rooms"),
                _("The list on the right always says who's in the room"), "souldigger", "room_joins",
                options=[("followed", _("Only people I follow")), ("all", _("Everyone")), ("none", _("Nobody"))]),
            ADVANCED,
            Row("switch", _("Hide messages with filtered words"),
                _("They're only hidden on your screen; nobody else knows"), "words", "censorwords"),
            Row("text", _("Filtered words"), _("Separated by commas"), get=_get_censored_words,
                set=_set_censored_words, sensitive=lambda: config.sections["words"]["censorwords"]),
            Row("switch", _("Accept invitations to private rooms"), "", "server", "private_chatrooms",
                apply=lambda: self.application.room_list.toggle_room_invitations(
                    config.sections["server"]["private_chatrooms"])),
            # D-219, D-315: only here, off by default
            Row("switch", _("Read all public rooms at once"),
                _("Adds «All Public Rooms» to your rooms: the messages of every room, as they're written. You "
                  "can only read them"), get=_get_public_feed, set=_set_public_feed)
        ]

        privacy = [
            group(_("What Souldigger Sends")),
            Row("note", _("We don't collect anything about you. No usage statistics, no ads. What leaves the "
                          "computer is what Soulseek needs, or what you ask for. Soulseek is not encrypted: the "
                          "server and other users can see your username, your IP address and what you share.")),
            Row("button", _("How it works"), _("We explain it in the help, with what the server and others see"),
                button=_("Read It"), callback=self.on_privacy_help, link="page"),
            group(_("Your Profile")),
            # What others read about you, and who sees your rules and sections (D-341), is edited there
            Row("button", _("About Me, My Rules and who sees them"),
                _("In My Profile, where you also see your history and statistics"),
                callback=self.on_show_my_profile, link="page"),
            Row("switch", _("Show my picture"), _("Soulseek shows it to everyone, in any program"), "userinfo",
                "picture_visible")
        ]

        notifications = [
            group(_("In General")),
            Row("switch", _("Do not disturb"),
                _("Silences all notifications until you turn it off. They wait in the bell"), "notifications",
                "sd_dnd"),
            Row("switch", _("Sounds"), _("For notifications and messages"), "notifications",
                "notification_popup_sound"),
            Row("choice", _("Flash the icon on the taskbar"),
                _("When the window isn't in front. In a busy room, «Everything» flashes very often"),
                "souldigger", "taskbar_flash",
                options=[("mentions", _("Private messages and when they write your name")),
                         ("private", _("Only private messages")), ("never", _("Never")),
                         ("all", _("Everything: also people you follow and keywords"))]),
            group(_("Tell Me When…")),
        ]

        for kind, title, subtitle, is_advanced in (
            ("request", _("Access requests"), _("When someone asks you for access to locked files"), False),
            ("wish", _("Wishes found"), _("When something from your wishlist shows up"), False),
            ("pm", _("Private messages"), _("When someone writes to you"), False),
            ("done", _("Finished albums"), _("When an album download is whole"), True),
            ("version", _("New versions"),
             _("When there's a new version of Souldigger. It never installs by itself"), True),
            ("leech", _("Blocked leechers"),
             _("When Souldigger blocks someone who shares less than the minimum you chose"), True)
        ):
            if is_advanced and ADVANCED not in notifications:
                notifications.append(ADVANCED)

            notifications.append(Row(
                "switch", title, subtitle,
                get=lambda kind=kind: _get_notification_kind(kind),
                set=lambda value, kind=kind: _set_notification_kind(kind, value)))

        notifications.append(Row(
            "note", _("Everything also goes to the bell, for 30 days. When someone takes something with a lock, "
                      "there's only a discreet note in the bell, without a sound or a Windows notification.")))

        connection = [
            group(_("Your Account")),
            Row("label", _("Username"), _("Your Soulseek username. It can't be changed: if you want another one, "
                                          "you have to create a new account"),
                get=lambda: config.sections["server"]["login"] or "—"),
            Row("button", _("Password"), "", button=_("Change Password…"), callback=self.on_change_password),
            Row("button", _("Session"), _("Disconnects from Soulseek. You'll need your password to log in again"),
                button=_("Log Out"), callback=self.on_log_out),
            group(_("Network")),
            Row("button", _("Can others connect to you?"), _("We check that your port is open"),
                button=_("Check the Connection"), callback=self.on_check_port),
            Row("switch", _("Open the port automatically (UPnP)"),
                _("Souldigger asks the router to open the port. It works in most homes"), "server", "upnp",
                apply=_apply_upnp),
            ADVANCED,
            Row("text", _("Connect only through"),
                _("A network interface or a VPN, by name. If it goes down, Souldigger disconnects instead of "
                  "carrying on without it. Empty: any"), "server", "interface", apply=_reconnect),
            Row("number", _("Port"), _("Change it only if your router or your provider blocks it"),
                get=_get_port, set=_set_port, minimum=1024, maximum=65535, apply=_reconnect)
        ]

        tools = [
            group(_("Backup")),
            Row("switch", _("Make a backup every week"),
                _("Saves your groups, the permissions you've given, wishes, bans and notes about users. Files "
                  "and shares are not included"), "souldigger", "backup_weekly"),
            Row("folder", _("Backup folder"),
                _("Tip: if you choose your Google Drive, OneDrive or Dropbox folder, the backup goes up to the "
                  "cloud by itself"), get=core.souldigger.get_backup_folder, section="souldigger",
                key="backup_folder"),
            Row("choice", _("How many backups we keep"), _("When there are more, we delete the oldest one"),
                "souldigger", "backup_keep", options=[(value, str(value)) for value in (2, 4, 8, 12)]),
            Row("button", _("Backup"), "", button=_("Make a Backup Now"), callback=self.on_backup_now),
            group(_("Logs")),
            Row("switch", _("Save private chats"), _("To be able to read them again"), "logging", "privatechat"),
            Row("switch", _("Save chat rooms"), "", "logging", "chatrooms"),
            Row("switch", _("Save the transfer history"), _("All downloads and uploads, with date and user"),
                "logging", "transfers"),
            Row("button", _("Logs folder"), _get_logs_folder(), button=_("Open"), callback=self.on_open_logs,
                link="web"),
            Row("switch", _("Save a log for errors"),
                _("Only what the program does, never chats. 7 days, and only on this computer. If something "
                  "fails, «Report an Error» can add it"), "logging", "sd_error_log"),
            group(_("Your Data")),
            Row("button", _("Bring data from another program"),
                " · ".join(text for text in (
                    _("From Nicotine+ or SoulseekQt: the people you follow, bans, folders and wishes. Only "
                      "what's missing is added"), last_import_text()) if text),
                button=_("Bring It…"), callback=self.on_import),
            Row("button", _("Delete my data"),
                _("Settings, database, backups and logs of this computer. Your music is never touched"),
                button=_("Delete My Data…"), callback=self.on_delete_data),
            ADVANCED,
            group(_("Plugins")),
            Row("switch", _("Enable plugins"),
                _("Extensions made by other people. Turn them on only if you trust them"), "plugins", "enable"),
        ]

        about = [
            group(_("Version")),
            Row("label", _("Souldigger"), _("A Soulseek client to discover music"),
                get=_get_version),
            Row("button", _("Updates"), "", button=_("Check for New Versions"), callback=self.on_check_updates),
            group(_("Credits")),
            Row("note", _("Souldigger wouldn't exist without the work of the people who made Nicotine+, and "
                          "before it Nicotine and PySoulSeek, since 2002. The network was created by Nir Arbel in "
                          "2001. Souldigger is an independent fork of Nicotine+, not related to the Nicotine+ "
                          "team or to Soulseek, and neither of them endorses it.")),
            group(_("License and Source Code")),
            Row("button", _("Free software · GPL 3.0 or later"),
                _("You can use it, study it, change it and share it under this license. It comes as it is, "
                  "without any warranty"), button=_("Read the License"),
                callback=lambda *_args: open_uri(LICENSE_URL), link="web"),
            Row("button", _("Source code"), SOURCE_URL.replace("https://", ""), button=_("Open on GitHub"),
                callback=lambda *_args: open_uri(SOURCE_URL), link="web"),
            Row("button", _("Original project: Nicotine+"), NICOTINE_URL.replace("https://", ""),
                button=_("Open"), callback=lambda *_args: open_uri(NICOTINE_URL), link="web"),
            group(_("Support Soulseek")),
            Row("label", _("Privilege days you have left"),
                _("You can gift some to someone from their menu: Gift Privilege Days"), get=_get_privilege_days),
            Row("button", _("Become privileged"),
                _("The Soulseek network lives on donations. If you make one, you get «privileges» for a while: "
                  "you go first in everyone's queues. It's done on the official Soulseek website and Souldigger "
                  "gets nothing from it"), button=_("Open slsknet.org"),
                callback=lambda *_args: core.users.request_check_privileges(should_open_url=True), link="web"),
            # D-261 to D-264: only when there's a donation link
            *([group(_("Support Souldigger")),
               Row("button", _("Make a donation"),
                   _("Souldigger is free and open source. A donation doesn't put you ahead in any queue: it's just "
                     "a way of saying thank you"), button=_("Open GitHub Sponsors"),
                   callback=lambda *_args: open_uri(DONATION_URL), link="web")] if DONATION_URL else []),
            group(_("Help and Suggestions")),
            Row("button", _("Help and keyboard shortcuts"), _("A short guide to Soulseek and all the shortcuts (F1)"),
                button=_("Open the Help"), callback=self.on_help, link="page"),
            Row("button", _("Something doesn't work?"),
                _("We prepare a report you can read before sending it. Nothing is sent by itself"),
                button=_("Report an Error…"), callback=self.on_report_error)
        ]

        return [
            ("general", _("General"), "sd-config-general-symbolic", general),
            ("appearance", _("Appearance"), "sd-config-appearance-symbolic", appearance),
            ("shares", _("Shared Folders"), "sd-shared-folder-symbolic", shares),
            ("downloads", _("Downloads"), "sd-config-downloads-symbolic", downloads),
            ("uploads", _("Uploads"), "sd-config-uploads-symbolic", uploads),
            ("search", _("Search"), "sd-config-search-symbolic", search),
            ("chat", _("Chat"), "sd-config-chat-symbolic", chat),
            ("privacy", _("Privacy"), "sd-config-privacy-symbolic", privacy),
            ("notifications", _("Notifications"), "sd-config-notifications-symbolic", notifications),
            ("connection", _("Connection"), "sd-config-connection-symbolic", connection),
            ("tools", _("Tools"), "sd-config-tools-symbolic", tools),
            ("about", _("About"), "sd-config-about-symbolic", about)
        ]

    # Building #

    def _create_page(self, section_id, title, rows):

        # 4 px between cards, as in Windows 11 Settings (D-338)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, margin_start=24, margin_end=24,
                      margin_top=20, margin_bottom=24)

        header = Gtk.Box(spacing=12, margin_bottom=8)
        title_label = Gtk.Label(label=title, xalign=0, hexpand=True)
        add_css_class(title_label, "sd-settings-title")
        header.append(title_label)

        num_advanced = sum(1 for row in rows[rows.index(ADVANCED) + 1:] if row.kind not in {"group", "note"}) \
            if ADVANCED in rows else 0

        if num_advanced:
            link = Gtk.Button(label=ngettext("%s advanced option below ↓", "%s advanced options below ↓",
                                             num_advanced) % num_advanced, valign=Gtk.Align.CENTER)
            add_css_class(link, "sd-link")
            add_css_class(link, "flat")
            header.append(link)

        box.append(header)
        card = None
        advanced_box = None

        for row in rows:
            if row is ADVANCED:
                advanced_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, margin_top=24)
                separator = Gtk.Separator(margin_bottom=12)
                advanced_box.append(separator)
                # A small heading (14), not a big title, as in mockup 23 (PC review M11)
                advanced_title = Gtk.Label(label=_("Advanced Options"), xalign=0)
                add_css_class(advanced_title, "sd-advanced-title")
                advanced_box.append(advanced_title)
                advanced_note = Gtk.Label(
                    label=_("For those who want to control everything. If you don't touch anything, it already "
                            "works well."), xalign=0, wrap=True, margin_bottom=8)
                add_css_class(advanced_note, "sd-t2")
                advanced_box.append(advanced_note)
                box.append(advanced_box)
                card = None

                if num_advanced:
                    link.connect("clicked", self.on_scroll_to, advanced_box)
                continue

            parent = advanced_box if advanced_box is not None else box

            if row.kind == "group":
                label = Gtk.Label(label=row.title, xalign=0, margin_top=20, margin_bottom=4)
                add_css_class(label, "sd-group-title")
                parent.append(label)
                card = None
                continue

            if card is None:
                card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
                add_css_class(card, "sd-card")
                add_css_class(card, "sd-settings-card")
                parent.append(card)

            row_widget = self._create_row(row)

            if card.get_first_child() is not None:
                card.append(Gtk.Separator())

            card.append(row_widget)
            self.all_rows.append((section_id, row))

            # Each option in its own card, the advanced ones too, as in Windows 11 Settings (D-338)
            card = None

        if section_id not in {"about", "privacy"}:
            restore = Gtk.Button(label=_("Restore This Section"), halign=Gtk.Align.START, margin_top=24)
            restore.connect("clicked", self.on_restore_section, rows, title)
            box.append(restore)

        scrolled = Gtk.ScrolledWindow(child=_Clamp(box, self.CONTENT_WIDTH), hscrollbar_policy=Gtk.PolicyType.NEVER)
        self.section_boxes[section_id] = scrolled
        return scrolled

    def _create_row(self, row):

        if row.kind == "note":
            label = Gtk.Label(label=row.title, xalign=0, wrap=True, margin_start=16, margin_end=16, margin_top=12,
                              margin_bottom=12)
            add_css_class(label, "sd-t2")
            return label

        box = Gtk.Box(spacing=16, margin_start=16, margin_end=16, margin_top=8, margin_bottom=8)
        texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True, valign=Gtk.Align.CENTER)
        title = Gtk.Label(label=row.title, xalign=0, wrap=True)
        add_css_class(title, "sd-settings-row-title")
        texts.append(title)

        if row.subtitle:
            # The accent colour's explanation in two short lines, as in mockup 23 (PC review M12)
            subtitle = Gtk.Label(label=row.subtitle, xalign=0, wrap=True,
                                 max_width_chars=40 if row.key == "sd_accent" else 70)
            add_css_class(subtitle, "sd-t2")
            add_css_class(subtitle, "sd-small")
            texts.append(subtitle)
            row.subtitle_label = subtitle

        box.append(texts)

        if row.kind == "order":
            # The title above and the control below, full width (D-337): the list on the right was lost
            box.set_orientation(Gtk.Orientation.VERTICAL)
            box.set_spacing(12)
            box.append(self._create_order(row))

            if row.sensitive is not None:
                row.row_box = box
                box.set_sensitive(bool(row.sensitive()))

            return box

        if row.link is not None:
            # The whole card takes you there, with › (or ↗ for the web), as in Windows 11 Settings (D-338)
            icon = Gtk.Image(icon_name="sd-chevron-right-symbolic" if row.link == "page" else "external-link-symbolic",
                             valign=Gtk.Align.CENTER)
            add_css_class(icon, "sd-t2")
            box.append(icon)
            link_button = Gtk.Button(child=box, tooltip_text=row.button if row.link == "web" else None)
            add_css_class(link_button, "sd-settings-link")
            link_button.connect("clicked", lambda *_args: row.callback())
            return link_button

        control = self._create_control(row)

        if control is not None:
            control.set_valign(Gtk.Align.CENTER)
            box.append(control)

        if row.sensitive is not None:
            # Rows that depend on a switch above are greyed out while it's off (PC review C4)
            row.row_box = box
            box.set_sensitive(bool(row.sensitive()))

        return box

    def update_sensitivity(self):

        for _section_id, row in self.all_rows:
            box = getattr(row, "row_box", None)

            if box is not None:
                box.set_sensitive(bool(row.sensitive()))

    def _create_control(self, row):

        if row.kind == "switch":
            # «On» / «Off» next to the switch, as in Windows 11 Settings (D-338)
            box = Gtk.Box(spacing=12)
            state_label = Gtk.Label(xalign=1)
            add_css_class(state_label, "sd-switch-state")
            row.widget = Gtk.Switch(active=bool(row.get_value()), valign=Gtk.Align.CENTER)
            row.widget.connect("notify::active", lambda switch, _param: row.set_value(switch.get_active()))
            row.widget.connect("notify::active", self._on_switch_state, state_label)
            self._on_switch_state(row.widget, None, state_label)
            box.append(state_label)
            box.append(row.widget)
            return box

        if row.kind == "choice":
            values = [value for value, _label in row.options]
            current = row.get_value()

            if current not in values:
                # A value set by hand in the config file: keep it on the list
                row.options += [(current, str(current))]
                values.append(current)

            if row.key == "sd_accent":
                return self._create_swatches(row, values, current)

            # Side by side only when the choices are short; long ones squeezed the title (PC test)
            if len(row.options) <= 3 and sum(len(str(label)) for _value, label in row.options) <= 40:
                return self._create_segmented(row, values, current)

            row.widget = Gtk.DropDown.new_from_strings([label for _value, label in row.options])
            row.widget.set_selected(values.index(current))
            row.values = values
            row.widget.connect("notify::selected",
                               lambda dropdown, _param: row.set_value(values[dropdown.get_selected()]))
            return row.widget

        if row.kind == "number":
            row.widget = Gtk.SpinButton.new_with_range(row.minimum, row.maximum, 1)
            row.widget.set_value(row.get_value())
            row.widget.connect("value-changed", lambda spin: row.set_value(spin.get_value_as_int()))
            return row.widget

        if row.kind == "text":
            row.widget = Gtk.Entry(text=str(row.get_value() or ""), width_chars=28)
            row.widget.connect("changed", self.on_text_changed, row)

            if row.key not in self.LONG_TEXT_KEYS:
                return row.widget

            long_text = self._create_long_text(row)

            if row.key not in self.RESTORABLE_TEXT_KEYS:
                return long_text

            # «Restore Text» (D-325): back to the text that comes with the program
            box = Gtk.Box(spacing=8)
            box.append(long_text)
            restore = Gtk.Button(icon_name="sd-retry-symbolic", tooltip_text=_("Restore Text"),
                                 valign=Gtk.Align.CENTER)
            add_css_class(restore, "flat")
            restore.connect("clicked", lambda *_args: row.widget.set_text(row.get_default()))
            box.append(restore)
            return box

        if row.kind == "folder":
            box = Gtk.Box(spacing=8)
            row.widget = Gtk.Label(label=self._get_folder_text(row), ellipsize=1, max_width_chars=32)
            add_css_class(row.widget, "sd-t2")
            button = Gtk.Button(label=_("Change…"))
            button.connect("clicked", self.on_change_folder, row)
            box.append(row.widget)
            box.append(button)
            return box

        if row.kind == "button":
            button = Gtk.Button(label=row.button)
            button.connect("clicked", lambda *_args: row.callback())
            return button

        if row.kind == "label":
            # Not selectable: it came up highlighted when opening the section (PC review C8)
            row.widget = Gtk.Label(label=str(row.get_value()))
            add_css_class(row.widget, "sd-t2")
            return row.widget

        return None

    @staticmethod
    def _on_switch_state(switch, _param, label):
        label.set_label(_("On") if switch.get_active() else _("Off"))

    def _create_order(self, row):
        """The order of the tabs at the top (D-324, D-337): a preview of the bar as it will look, and a list
        that can be dragged by its handle, or moved with the ··· menu or Alt+↑/↓, as in Windows 11 lists."""

        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        add_css_class(card, "sd-order")

        # The preview and the list share one width, so their edges line up (D-342)
        same_width = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, halign=Gtk.Align.START)
        card.append(same_width)

        row.order_preview = Gtk.Box(spacing=0)
        add_css_class(row.order_preview, "sd-order-preview")
        same_width.append(row.order_preview)

        row.widget = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        add_css_class(row.widget, "sd-order-list")
        same_width.append(row.widget)

        restore = Gtk.Button(label=_("Restore Classic Order"), halign=Gtk.Align.START)
        add_css_class(restore, "flat")
        add_css_class(restore, "sd-link-button")
        restore.connect("clicked", self.on_order_restore, row)
        card.append(restore)
        row.order_restore = restore

        self._fill_order(row)
        return card

    def _get_order(self, row):

        chrome = getattr(self.application.window, "sd_chrome", None)
        groups = {group[0]: group for group in chrome.GROUPS} if chrome is not None else {}
        order = [group_id for group_id in row.get_value() if group_id in groups]
        order += [group_id for group_id in groups if group_id not in order]
        return order, groups

    def _fill_order(self, row, focus_index=None):

        order, groups = self._get_order(row)

        # The preview: the tabs as they'll be at the top, with their lines between them
        child = row.order_preview.get_first_child()

        while child is not None:
            next_child = child.get_next_sibling()
            row.order_preview.remove(child)
            child = next_child

        for index, group_id in enumerate(order):
            _group_id, label, icon_name, *_rest = groups[group_id]

            if index:
                separator = Gtk.Separator(orientation=Gtk.Orientation.VERTICAL)
                add_css_class(separator, "sd-tab-sep")
                row.order_preview.append(separator)

            tab = Gtk.Box(spacing=6)
            add_css_class(tab, "sd-order-preview-tab")
            tab.append(Gtk.Image(icon_name=icon_name))
            tab.append(Gtk.Label(label=label))
            row.order_preview.append(tab)

        # The list
        row.widget.remove_all()
        last = len(order) - 1

        for index, group_id in enumerate(order):
            _group_id, label, icon_name, *_rest = groups[group_id]

            line = Gtk.Box(spacing=12)
            add_css_class(line, "sd-order-line")

            handle = Gtk.Image(icon_name="sd-drag-handle-symbolic", tooltip_text=_("Drag to move"))
            add_css_class(handle, "sd-order-handle")
            line.append(handle)

            position = Gtk.Label(label=str(index + 1), width_chars=2, xalign=1)
            add_css_class(position, "sd-t2")
            line.append(position)
            line.append(Gtk.Image(icon_name=icon_name))
            line.append(Gtk.Label(label=label, xalign=0, hexpand=True))

            menu_button = Gtk.MenuButton(icon_name="sd-more-symbolic", tooltip_text=_("Move"), has_frame=False,
                                         valign=Gtk.Align.CENTER)
            add_css_class(menu_button, "sd-order-more")
            line.append(menu_button)

            list_row = Gtk.ListBoxRow(child=line, activatable=False)
            menu_button.set_popover(self._create_order_menu(list_row, row, index, last))
            list_row.order_index = index
            row.widget.append(list_row)

            # Drag by the handle (or anywhere on the line) to another place in the list
            drag_source = Gtk.DragSource(actions=Gdk.DragAction.MOVE)
            drag_source.connect("prepare", self._on_order_drag_prepare, index)
            drag_source.connect("drag-begin", self._on_order_drag_begin, list_row)
            list_row.add_controller(drag_source)

            drop_target = Gtk.DropTarget.new(int, Gdk.DragAction.MOVE)
            drop_target.connect("enter", self._on_order_drop_enter, list_row)
            drop_target.connect("leave", self._on_order_drop_leave, list_row)
            drop_target.connect("drop", self._on_order_drop, row, index)
            list_row.add_controller(drop_target)

            # Alt+↑ / Alt+↓, as in Windows lists that can be put in order
            key_controller = Gtk.EventControllerKey()
            key_controller.connect("key-pressed", self._on_order_key_pressed, row, index)
            list_row.add_controller(key_controller)
            list_row.set_focusable(True)

        is_classic = order == list(row.get_default() or order)
        row.order_restore.set_visible(not is_classic)

        if focus_index is not None:
            focus_row = row.widget.get_row_at_index(focus_index)

            if focus_row is not None:
                focus_row.grab_focus()

    def _create_order_menu(self, list_row, row, index, last):
        """«Move Up / Down / to the Start / to the End», a menu like the others (D-297)."""

        actions = Gio.SimpleActionGroup()
        menu = Gio.Menu()
        section = Gio.Menu()

        for name, text, target, enabled in (("up", _("Move Up"), index - 1, index > 0),
                                            ("down", _("Move Down"), index + 1, index < last),
                                            ("start", _("Move to the Start"), 0, index > 0),
                                            ("end", _("Move to the End"), last, index < last)):
            action = Gio.SimpleAction(name=name, enabled=enabled)
            action.connect("activate", self._on_order_action, row, index, target)
            actions.add_action(action)

            if name == "start":
                menu.append_section(None, section)
                section = Gio.Menu()

            section.append(text, f"order.{name}")

        menu.append_section(None, section)
        list_row.insert_action_group("order", actions)
        return Gtk.PopoverMenu.new_from_model(menu)

    def _on_order_action(self, _action, _parameter, row, index, target):
        GLib.idle_add(self._move_order_item, row, index, target)

    def _move_order_item(self, row, index, target):

        order, _groups = self._get_order(row)

        if index == target or not 0 <= target < len(order):
            return False

        order.insert(target, order.pop(index))
        row.set_value(order)
        self._fill_order(row, focus_index=target)

        chrome = getattr(self.application.window, "sd_chrome", None)

        if chrome is not None:
            chrome.update_tab_order()

        return False

    def on_order_restore(self, _button, row):

        row.set_value(list(row.get_default()))
        self._fill_order(row)

        chrome = getattr(self.application.window, "sd_chrome", None)

        if chrome is not None:
            chrome.update_tab_order()

    def _on_order_key_pressed(self, _controller, keyval, _keycode, state, row, index):

        if not state & Gdk.ModifierType.ALT_MASK:
            return False

        if keyval in (Gdk.KEY_Up, Gdk.KEY_KP_Up):
            self._move_order_item(row, index, index - 1)
            return True

        if keyval in (Gdk.KEY_Down, Gdk.KEY_KP_Down):
            self._move_order_item(row, index, index + 1)
            return True

        return False

    @staticmethod
    def _on_order_drag_prepare(_source, _x, _y, index):
        return Gdk.ContentProvider.new_for_value(index)

    @staticmethod
    def _on_order_drag_begin(source, _drag, list_row):
        source.set_icon(Gtk.WidgetPaintable(widget=list_row), 16, 16)

    @staticmethod
    def _on_order_drop_enter(_target, _x, _y, list_row):
        add_css_class(list_row, "sd-order-drop")
        return Gdk.DragAction.MOVE

    @staticmethod
    def _on_order_drop_leave(_target, list_row):
        remove_css_class(list_row, "sd-order-drop")

    def _on_order_drop(self, _target, value, _x, _y, row, index):

        GLib.idle_add(self._move_order_item, row, int(value), index)
        return True

    @staticmethod
    def _create_long_text(row):
        """A long message (PC review E8): the field shows it cut with «…», and you edit it in place
        when you click it. Enter, Esc or clicking elsewhere shows it whole again."""

        stack = Gtk.Stack(hhomogeneous=True, vhomogeneous=True)
        # An empty text looks empty, with a grey hint, not «—» (PC review C6)
        preview_label = Gtk.Label(label=row.widget.get_text() or _("Click to write"), ellipsize=3, xalign=0,
                                  max_width_chars=28)

        if not row.widget.get_text():
            add_css_class(preview_label, "sd-t2")
        preview_button = Gtk.Button(child=preview_label, tooltip_text=row.widget.get_text() or None)
        add_css_class(preview_button, "sd-text-preview")
        stack.add_child(preview_button)
        stack.add_child(row.widget)

        def show_preview(*_args):
            text = row.widget.get_text()
            preview_label.set_label(text or _("Click to write"))

            if text:
                preview_label.remove_css_class("sd-t2")
            else:
                add_css_class(preview_label, "sd-t2")
            preview_button.set_tooltip_text(text or None)
            stack.set_visible_child(preview_button)

        def edit(*_args):
            stack.set_visible_child(row.widget)
            row.widget.grab_focus()

        focus_controller = Gtk.EventControllerFocus()
        focus_controller.connect("leave", show_preview)
        row.widget.add_controller(focus_controller)
        row.widget.connect("activate", show_preview)
        row.widget.connect("notify::text", lambda *_args: (
            None if stack.get_visible_child() is row.widget else show_preview()))
        preview_button.connect("clicked", edit)
        Accelerator("Escape", row.widget, lambda *_args: (show_preview(), True)[1])
        return stack

    @staticmethod
    def _create_segmented(row, values, current):
        """Two or three choices: buttons side by side, as in B-Config (Light · Dark · System)."""

        box = Gtk.Box(homogeneous=True)
        add_css_class(box, "sd-segmented")
        group_button = None

        for value, label in row.options:
            button = Gtk.ToggleButton(label=label, active=(value == current), group=group_button)
            button.connect("toggled", lambda button, value: button.get_active() and row.set_value(value), value)
            box.append(button)
            group_button = group_button or button

        row.widget = box
        row.values = values
        return box

    def _create_swatches(self, row, values, current):
        """The accent colours as circles, and Windows' own at the end (B-Config)."""

        box = Gtk.Box(spacing=8)
        add_css_class(box, "sd-swatches")
        group_button = None
        labels = accent_labels()
        css = []
        # A colour of one's own (#rrggbb) goes on the palette button at the end, not as one more circle
        ordered = [value for value in values
                   if value != sdtheme.WINDOWS_ACCENT and not str(value).startswith("#")]

        if sdtheme.WINDOWS_ACCENT in values:
            ordered.append(sdtheme.WINDOWS_ACCENT)

        for value in ordered:
            button = Gtk.ToggleButton(active=(value == current), group=group_button, valign=Gtk.Align.CENTER,
                                      tooltip_text=labels.get(value, str(value)))
            add_css_class(button, "sd-swatch")

            if value == sdtheme.WINDOWS_ACCENT:
                button.set_child(Gtk.Image(icon_name="sd-windows-symbolic"))
                add_css_class(button, "sd-swatch-windows")
            else:
                css_name = "sd-swatch-" + "".join(char for char in str(value) if char.isalnum())
                add_css_class(button, css_name)
                css.append(f"button.{css_name} {{ background-color: {sdtheme.resolve_accent(value)}; }}")

            button.connect("toggled", self.on_swatch_toggled, row, value)
            box.append(button)
            group_button = group_button or button

        provider = Gtk.CssProvider()
        provider.load_from_string("\n".join(css))
        Gtk.StyleContext.add_provider_for_display(  # pylint: disable=no-member
            box.get_display(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 1)

        # Any colour, with the system's colour picker, after a line, as in mockup 23
        box.append(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL, margin_start=4, margin_end=4))
        custom_button = Gtk.Button(valign=Gtk.Align.CENTER, tooltip_text=_("Custom Color…"),
                                   child=Gtk.Image(icon_name="sd-palette-symbolic"))
        add_css_class(custom_button, "sd-swatch")
        add_css_class(custom_button, "sd-swatch-custom")
        custom_button.connect("clicked", self.on_custom_accent_clicked, row)
        box.append(custom_button)

        row.custom_button = custom_button
        row.custom_provider = Gtk.CssProvider()
        Gtk.StyleContext.add_provider_for_display(  # pylint: disable=no-member
            box.get_display(), row.custom_provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 2)
        row.widget = box
        row.values = values
        self._update_custom_swatch(row)
        self._update_accent_subtitle(row)
        return box

    @staticmethod
    def _update_custom_swatch(row):
        """The palette button takes the colour of one's own, with the ring, when it's the one in use."""

        value = str(row.get_value())
        is_custom = value.startswith("#")
        css = f"button.sd-swatch-custom.sd-swatch-on {{ background-color: {value}; }}" if is_custom else ""
        row.custom_provider.load_from_string(css)

        if is_custom:
            add_css_class(row.custom_button, "sd-swatch-on")
            row.custom_button.get_child().set_visible(False)
        else:
            remove_css_class(row.custom_button, "sd-swatch-on")
            row.custom_button.get_child().set_visible(True)

    def on_custom_accent_clicked(self, button, row):

        initial = Gdk.RGBA()
        initial.parse(sdtheme.resolve_accent(row.get_value()))
        parent = button.get_root()

        if hasattr(Gtk, "ColorDialog"):
            dialog = Gtk.ColorDialog(title=_("Custom Color"), with_alpha=False, modal=True)
            dialog.choose_rgba(parent, initial, None, self._on_custom_accent_chosen, row)
            return

        dialog = Gtk.ColorChooserDialog(title=_("Custom Color"), transient_for=parent, modal=True,
                                        use_alpha=False, rgba=initial)
        dialog.connect("response", self._on_custom_accent_response, row)
        dialog.present()

    def _on_custom_accent_chosen(self, dialog, result, row):

        try:
            rgba = dialog.choose_rgba_finish(result)
        except GLib.Error:
            # Closed without choosing
            return

        self._set_custom_accent(row, rgba)

    def _on_custom_accent_response(self, dialog, response_id, row):

        if response_id == Gtk.ResponseType.OK:
            self._set_custom_accent(row, dialog.get_rgba())

        dialog.destroy()

    def _set_custom_accent(self, row, rgba):

        value = f"#{round(rgba.red * 255):02x}{round(rgba.green * 255):02x}{round(rgba.blue * 255):02x}"

        # None of the circles stays ringed
        button = row.custom_button.get_parent().get_first_child()

        while button is not None:
            if isinstance(button, Gtk.ToggleButton):
                button.set_active(False)

            button = button.get_next_sibling()

        row.set_value(value)
        self._update_custom_swatch(row)
        self._update_accent_subtitle(row)

    def on_swatch_toggled(self, button, row, value):

        if not button.get_active():
            return

        row.set_value(value)
        self._update_custom_swatch(row)
        self._update_accent_subtitle(row)

    @staticmethod
    def _update_accent_subtitle(row):
        """«Now: Turquoise. Used on the active tab…», as in the mockup."""

        subtitle_label = getattr(row, "subtitle_label", None)

        if subtitle_label is None:
            return

        value = str(row.get_value())
        name = (_("Custom (%s)") % value.upper()) if value.startswith("#") else accent_labels().get(value, value)
        subtitle_label.set_label(_("Now: %(name)s. %(text)s") % {"name": name, "text": row.subtitle})

    @staticmethod
    def _get_folder_text(row):

        value = row.get_value()
        return os.path.normpath(os.path.expandvars(value)) if value else "—"

    def update_values(self):
        """What changed elsewhere (the theme button, the share downloads switch…)."""

        for _section_id, row in self.all_rows:
            if row.widget is None:
                continue

            value = row.get_value()

            if row.kind == "switch" and row.widget.get_active() != bool(value):
                row.widget.set_active(bool(value))

            elif row.kind == "label":
                row.widget.set_label(str(value))

    # Events #

    def present(self):

        chrome = getattr(self.application.window, "sd_chrome", None)

        if chrome is not None:
            chrome.show_settings(self.widget)

        self.on_show()

    def close(self):

        chrome = getattr(self.application.window, "sd_chrome", None)

        if chrome is not None:
            chrome.hide_settings()

    def destroy(self):
        """Nothing to do: the main window takes it away."""

    def on_escape(self, *_args):
        self.close()
        return True

    def on_show(self, *_args):
        self.update_values()
        GLib.idle_add(self._scroll_sections_to_top)

    def _scroll_sections_to_top(self):
        """The first control that takes the focus scrolled the section to the middle (PC test, D-295)."""

        for scrolled in self.section_boxes.values():
            scrolled.get_vadjustment().set_value(0)

        return False

    def show_section(self, section_id):

        list_row = self.sidebar_rows.get(section_id)

        if list_row is not None:
            self.sidebar.select_row(list_row)

    def on_section_selected(self, _list_box, list_row):

        if list_row is None:
            return

        self.search_entry.set_text("")
        self.stack.set_visible_child_name(list_row.section_id)
        GLib.idle_add(self._scroll_sections_to_top)

    def on_scroll_to(self, _button, widget):

        scrolled = widget.get_ancestor(Gtk.ScrolledWindow)
        result = widget.compute_point(scrolled.get_child(), Graphene.Point())

        if result[0]:
            scrolled.get_vadjustment().set_value(result[1].y)

    def on_search_changed(self, entry):

        text = entry.get_text().strip().lower()

        while (child := self.results_box.get_first_child()) is not None:
            self.results_box.remove(child)

        if not text:
            selected = self.sidebar.get_selected_row()

            if selected is not None:
                self.stack.set_visible_child_name(selected.section_id)
            return

        titles = {section_id: title for section_id, title, _icon, _rows in self.sections}
        num_found = 0

        for section_id, row in self.all_rows:
            if row.kind == "note" or not row.matches(text):
                continue

            num_found += 1
            button = Gtk.Button(halign=Gtk.Align.FILL)
            add_css_class(button, "flat")
            label_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            title = Gtk.Label(label=row.title, xalign=0)
            where = Gtk.Label(label=titles[section_id], xalign=0)
            add_css_class(where, "sd-t3")
            add_css_class(where, "sd-small")
            label_box.append(title)
            label_box.append(where)
            button.set_child(label_box)
            button.connect("clicked", self.on_search_result_clicked, section_id)
            self.results_box.append(button)

        if not num_found:
            label = Gtk.Label(label=_("No option matches «%s»") % entry.get_text().strip(), xalign=0)
            add_css_class(label, "sd-t2")
            self.results_box.append(label)

        self.stack.set_visible_child_name("search-results")

    def on_search_result_clicked(self, _button, section_id):

        self.search_entry.set_text("")
        self.sidebar.select_row(self.sidebar_rows[section_id])
        self.stack.set_visible_child_name(section_id)

    @staticmethod
    def on_text_changed(entry, row):

        if getattr(row, "timer_id", None):
            GLib.source_remove(row.timer_id)

        def save():
            row.timer_id = None
            row.set_value(entry.get_text())
            return False

        # Saved when you stop typing
        row.timer_id = GLib.timeout_add(600, save)

    def on_change_folder(self, _button, row):

        def on_selected(selected, _data):

            folder_path = next(iter(selected), None)

            if folder_path:
                row.set_value(folder_path)
                row.widget.set_label(self._get_folder_text(row))

        FolderChooser(
            application=self.application,
            title=row.title,
            callback=on_selected,
            initial_folder=row.get_value()
        ).present()

    def on_restore_section(self, _button, rows, title):

        from pynicotine.gtkgui.widgets.dialogs import OptionDialog

        def on_response(_dialog, response_id, _data):

            if response_id != "ok":
                return

            for row in rows:
                default = row.get_default()

                if default is None or row.kind not in {"switch", "choice", "number", "text", "folder", "order"}:
                    continue

                row.set_value(list(default) if row.kind == "order" else default)

                if row.kind == "order":
                    self._fill_order(row)
                    chrome = getattr(self.application.window, "sd_chrome", None)

                    if chrome is not None:
                        chrome.update_tab_order()

                if row.kind == "switch":
                    row.widget.set_active(bool(default))

                elif row.kind == "choice":
                    values = [value for value, _label in row.options]

                    if default in values:
                        row.widget.set_selected(values.index(default))

                elif row.kind == "number":
                    row.widget.set_value(default)

                elif row.kind == "text":
                    row.widget.set_text(str(default))

                elif row.kind == "folder":
                    row.widget.set_label(self._get_folder_text(row))

        OptionDialog(
            application=self.application,
            title=_("Restore This Section"),
            message=_("We'll put the factory values back in «%s». Your data (groups, permissions, wishes and "
                      "notes) is not touched.") % title,
            buttons=[("cancel", _("_Cancel")), ("ok", _("Restore"))],
            callback=on_response
        ).present()

    # Actions #

    def _apply_tray(self):

        if config.sections["ui"]["trayicon"]:
            self.application.tray_icon.load()
        else:
            self.application.tray_icon.unload(is_shutdown=False)

    def _update_counts(self):

        chrome = getattr(self.application.window, "sd_chrome", None)

        if chrome is not None:
            chrome.update_counts()

    def _apply_theme_and_button(self):

        _apply_theme()
        chrome = getattr(self.application.window, "sd_chrome", None)

        if chrome is not None:
            chrome.update_theme_button()

    def on_show_my_shares(self):
        self.close()
        self.application.window.change_main_page(self.application.window.myshares.page)

    def on_populate_search_history(self):
        self.application.window.search.populate_search_history()

    def on_clear_history(self):
        self.application.window.search.clear_search_history()

    def on_show_request_rules(self):

        self.on_show_my_shares()
        self.application.window.myshares.show_requests("rules")

    def on_show_my_profile(self):
        self.close()
        self.application.on_sd_my_profile()

    def on_privacy_help(self):
        self.application.show_help("privacy")

    def on_help(self):
        self.application.show_help()

    def on_import(self):
        self.application.show_import()

    def on_delete_data(self):
        self.application.show_delete_data()

    def on_report_error(self):
        self.application.show_report_error()

    def on_change_password(self):

        def on_response(dialog, _response_id, _data):

            password = dialog.get_entry_value()

            if password:
                core.users.request_change_password(password)

        EntryDialog(
            application=self.application,
            title=_("Change Password"),
            message=_("Enter a new password for your Soulseek account:"),
            visibility=False,
            action_button_label=_("_Change"),
            callback=on_response
        ).present()

    def on_log_out(self):
        core.disconnect()

    def on_check_port(self):

        if core.port_checker is not None:
            core.port_checker.check_status(_get_port())

    def on_backup_now(self):
        core.souldigger.backup_now()

    @staticmethod
    def on_open_logs():
        open_folder_path(_get_logs_folder())

    def on_check_updates(self):

        if core.privacy is None:
            return

        from pynicotine.events import events

        def on_result(new_version, error, force):

            events.disconnect("souldigger-new-version", on_result)

            if not force:
                return

            from pynicotine.gtkgui.widgets.dialogs import MessageDialog

            if error:
                message = _("We couldn't ask GitHub. Check your connection and try again later.")
            elif new_version:
                message = _("Souldigger %s is out. It doesn't install by itself: the download page is in the "
                            "bell.") % new_version[0]
            else:
                message = _("You have the latest version.")

            MessageDialog(application=self.application, title=_("Updates"), message=message).present()

        events.connect("souldigger-new-version", on_result)
        core.privacy.updates.check(force=True)
