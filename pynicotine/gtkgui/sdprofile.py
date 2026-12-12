# SPDX-FileCopyrightText: 2026 Souldigger Contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Your own profile, with the history and the statistics of uploads and downloads (D-336,
mockups «El meu perfil», W-Historial and W-Estadístiques)."""

import os
import re
import threading
import time

from collections import Counter
from collections import defaultdict

from gi.repository import Gio
from gi.repository import GLib
from gi.repository import Gtk
from gi.repository import Pango

from pynicotine.config import config
from pynicotine.core import core
from pynicotine.gtkgui.widgets.sdclamp import Clamp
from pynicotine.gtkgui.widgets.theme import add_css_class
from pynicotine.gtkgui.widgets.theme import remove_css_class
from pynicotine.logfacility import log
from pynicotine.slskmessages import UserStatus
from pynicotine.utils import human_size
from pynicotine.utils import human_speed
from pynicotine.utils import humanize
from pynicotine.utils import unescape

DAY = 24 * 60 * 60
PERIODS = (("7", 7 * DAY), ("30", 30 * DAY), ("365", 365 * DAY), ("all", None))
DONE_RESULTS = {"done"}
REFUSED_RESULTS = {"denied", "banned"}
AUDIO_EXTENSIONS = {"mp3", "flac", "ogg", "oga", "opus", "m4a", "aac", "wav", "aif", "aiff", "wma", "ape", "wv", "mpc"}

# Not an artist: compilations («V.A», «Various Artists»…) and numbered folders such as «2. TROPICAL BASS»
# (PC review of 2f251d1: they topped «The Artists I Share Most»)
NOT_ARTIST_PATTERN = re.compile(
    r"^(v\W*a\W*|vv\W*aa\W*|various(\s+artists?)?|varios(\s+artistas)?|diversos(\s+artistes)?|"
    r"compilations?|soundtracks?|ost|unknown(\s+artist)?|desconegut)$", re.IGNORECASE)
NUMBERED_FOLDER_PATTERN = re.compile(r"^\s*\d+\s*[.)\-_]\s*")
# «[2020] VA», «(2018) V.A.», «2016 - Various»: a year or a number in front doesn't make it an artist
LEADING_YEAR_PATTERN = re.compile(r"^\s*(?:[\[(]\s*\d+\s*[\])]|\d{4}\s*[-–.]?)\s*")
COMPILATION_WORD_PATTERN = re.compile(r"(?:^|[\s\[\]()_.-])(?:v\.?\s?a\.?|various|varios|diversos)(?:$|[\s\[\]()_.-])",
                                      re.IGNORECASE)


def _get_database():

    if core.souldigger is None:
        return None

    return core.souldigger.db


def _label(text="", css_classes=(), xalign=0, ellipsize=True, wrap=False, hexpand=False):

    label = Gtk.Label(label=text, xalign=xalign, wrap=wrap, hexpand=hexpand)

    if wrap:
        label.set_wrap_mode(Pango.WrapMode.WORD_CHAR)

    elif ellipsize:
        label.set_ellipsize(Pango.EllipsizeMode.END)

    for css_class in css_classes:
        add_css_class(label, css_class)

    return label


def _clear(box):

    child = box.get_first_child()

    while child is not None:
        next_child = child.get_next_sibling()
        box.remove(child)
        child = next_child


def _card(title=None, spacing=8):

    card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=spacing)
    add_css_class(card, "sd-card")
    add_css_class(card, "sd-profile-card")

    if title is not None:
        card.append(_label(title, css_classes=("sd-profile-card-title",)))

    return card


def _bar(fraction, css_class=None):
    """A thin bar, as in the mockups (3 px, rounded), filled up to a fraction."""

    level = Gtk.LevelBar(min_value=0, max_value=1, value=max(0.0, min(1.0, fraction)), valign=Gtk.Align.CENTER,
                         hexpand=True)
    add_css_class(level, "sd-profile-bar")

    if css_class:
        add_css_class(level, css_class)

    for offset_name in ("low", "high", "full"):
        level.remove_offset_value(offset_name)

    return level


def _split_path(virtual_path):
    return [part for part in virtual_path.replace("/", "\\").split("\\") if part and not part.endswith(":")]


def _folder_of(virtual_path):

    parts = _split_path(virtual_path)
    return "\\".join(parts[:-1]) if len(parts) > 1 else ""


def is_artist_name(name):
    """False for compilations, numbered folders and empty names."""

    name = (name or "").strip()

    if not name or NUMBERED_FOLDER_PATTERN.match(name):
        return False

    name = LEADING_YEAR_PATTERN.sub("", name).strip()
    return bool(name) and not NOT_ARTIST_PATTERN.match(name) and not COMPILATION_WORD_PATTERN.search(name)


def _artist_and_album_from_path(virtual_path):
    """Without tags: «Artist - Album» in the folder name, or the folder above the album if it can be an
    artist (never «V.A» or «2. TROPICAL BASS»)."""

    parts = _split_path(virtual_path)

    if len(parts) < 2:
        return None, None

    album_folder = parts[-2]

    if " - " in album_folder:
        artist, _separator, album = album_folder.partition(" - ")

        if is_artist_name(artist):
            return artist.strip(), album.strip()

    if len(parts) >= 3 and is_artist_name(parts[-3]):
        return parts[-3], album_folder

    return None, album_folder


def _artist_from_folder_name(folder_name):
    """«Artist - Album» → Artist, or None: a folder name alone isn't taken as an artist."""

    if " - " not in folder_name:
        return None

    artist = LEADING_YEAR_PATTERN.sub("", folder_name.partition(" - ")[0]).strip()
    return artist if is_artist_name(artist) else None


def read_folder_artist(file_path):
    """The album artist (or the artist) in the tags of a file; "" for compilations (then the folder name isn't
    used either: «[2020] VA» isn't an artist); None when the file has no artist tags or can't be read."""

    from pynicotine.external.tinytag import TinyTag  # pylint: disable=import-outside-toplevel
    from pynicotine.utils import encode_path  # pylint: disable=import-outside-toplevel

    try:
        tag = TinyTag.get(encode_path(file_path), tags=True, duration=False, image=False)

    except Exception:  # pylint: disable=broad-except
        return None

    for value in (tag.albumartist, tag.artist):
        value = (value or "").strip()

        if is_artist_name(value):
            return value

        if value:
            # «Various Artists» as album artist: the track artist would only give one of many
            return ""

    return None


def format_when(timestamp, now=None):
    """«today 03:58», «yesterday 23:05», «Mon 20:15», or the date, as in W-Historial."""

    if not timestamp:
        return "—"

    if now is None:
        now = time.time()

    moment = time.localtime(timestamp)
    today = time.localtime(now)
    clock = time.strftime("%H:%M", moment)
    days_ago = (time.mktime((today.tm_year, today.tm_mon, today.tm_mday, 0, 0, 0, 0, 0, -1))
                - time.mktime((moment.tm_year, moment.tm_mon, moment.tm_mday, 0, 0, 0, 0, 0, -1))) // DAY

    if days_ago <= 0:
        return _("today %s") % clock

    if days_ago == 1:
        return _("yesterday %s") % clock

    if days_ago < 7:
        weekdays = (_("Mon"), _("Tue"), _("Wed"), _("Thu"), _("Fri"), _("Sat"), _("Sun"))
        return f"{weekdays[moment.tm_wday]} {clock}"

    return time.strftime("%d/%m/%Y", moment)


def describe_result(row):
    """The «Result» column, and its colour: ok, red, accent or dim."""

    result = row["result"]
    reason = row["reason"] if "reason" in row.keys() else None

    if result == "done":
        if row["locked"]:
            return _("Lock · with access"), "accent"

        return _("Done"), "ok"

    if result == "banned":
        return _("Banned"), "red"

    if result == "denied":
        if reason == "no_share":
            return _("Denied · doesn't share"), "red"

        if reason == "locked":
            return _("Lock · denied"), "red"

        return _("Denied"), "red"

    if result == "cancelled":
        return _("Cancelled by the user"), "dim"

    return _("Failed"), "dim"


_FOLDER_ARTISTS = {}     # shared folder (real path): artist from the tags, or None
_ARTIST_READING = {"thread": None, "callbacks": [], "pending": False}


def own_artists_pending():
    """True while the tags of your shares are still being read."""
    return _ARTIST_READING["pending"]


def get_own_top_artists(limit, on_read=None):
    """Files per artist in your shares: the artist from the tags of one file per folder (read in a thread;
    on_read is called when it's done), or «Artist - Album» in the folder name. Folders without either don't
    count, so compilations and genre folders don't show up as artists. Used by the profile and by Discover."""

    file_paths = getattr(core.shares, "file_path_index", None) if core.shares is not None else None

    if not file_paths:
        return []

    folders = {}

    for file_path in file_paths:
        folder_path = os.path.dirname(file_path)
        folder = folders.get(folder_path)

        if folder is None:
            folder = folders[folder_path] = [0, None]

        folder[0] += 1

        if folder[1] is None and file_path.rpartition(".")[2].lower() in AUDIO_EXTENSIONS:
            folder[1] = file_path

    missing = {folder_path: audio_file for folder_path, (_count, audio_file) in folders.items()
               if audio_file is not None and folder_path not in _FOLDER_ARTISTS}

    _ARTIST_READING["pending"] = bool(missing)

    if missing:
        _read_folder_artists(missing, on_read)

    counts = Counter()

    for folder_path, (count, _audio_file) in folders.items():
        artist = _FOLDER_ARTISTS.get(folder_path)

        if artist is None:
            artist = _artist_from_folder_name(os.path.basename(folder_path))

        if artist:
            counts[artist] += count

    return counts.most_common(limit)


def _read_folder_artists(missing, on_read):

    if on_read is not None and on_read not in _ARTIST_READING["callbacks"]:
        _ARTIST_READING["callbacks"].append(on_read)

    thread = _ARTIST_READING["thread"]

    if thread is not None and thread.is_alive():
        return

    def read():
        found = {}

        for index, (folder_path, audio_file) in enumerate(missing.items()):
            found[folder_path] = read_folder_artist(audio_file) if index < 5000 else None

        GLib.idle_add(_folder_artists_read, found)

    thread = _ARTIST_READING["thread"] = threading.Thread(target=read, name="SouldiggerArtists", daemon=True)
    thread.start()


def _folder_artists_read(found):

    _FOLDER_ARTISTS.update(found)
    callbacks = _ARTIST_READING["callbacks"]
    _ARTIST_READING["callbacks"] = []

    for callback in callbacks:
        callback()

    return False


def get_peak_hours(hours):
    """The busiest hours, in colour; the rest grey (W-Estadístiques). With only a few hours used, only the
    busiest one: otherwise every bar was coloured (PC review of c901ac4)."""

    maximum = max(hours, default=0)

    if not maximum:
        return set()

    ranked = sorted((hour for hour in range(24) if hours[hour]), key=lambda hour: -hours[hour])
    peaks = {hour for hour in ranked[:4] if hours[hour] >= maximum * 0.6}

    if len(peaks) >= len(ranked):
        peaks = {hour for hour in ranked if hours[hour] == maximum}

        if len(peaks) >= len(ranked) > 1:
            return set()

    return peaks


class ProportionalStrip(Gtk.Widget):
    """The bar of formats: one coloured piece per format, as wide as its share. Made of widgets, not drawn
    with cairo: the Windows build has no cairo for Python, and drawing made Souldigger close (PC review)."""

    __gtype_name__ = "SouldiggerProportionalStrip"

    def __init__(self, fractions):

        super().__init__(hexpand=True, overflow=Gtk.Overflow.HIDDEN)
        self.fractions = fractions

        for index, _fraction in enumerate(fractions):
            piece = Gtk.Box()
            add_css_class(piece, f"sd-format-{index}")
            piece.set_parent(self)

    def do_measure(self, orientation, _for_size):

        if orientation == Gtk.Orientation.VERTICAL:
            return 8, 8, -1, -1

        return 0, 0, -1, -1

    def do_size_allocate(self, width, height, _baseline):

        from gi.repository import Graphene  # pylint: disable=import-outside-toplevel
        from gi.repository import Gsk  # pylint: disable=import-outside-toplevel

        position = 0.0
        piece = self.get_first_child()

        for fraction in self.fractions:
            if piece is None:
                break

            part_width = width * fraction
            point = Graphene.Point()
            point.x = round(position)
            point.y = 0
            piece.allocate(max(1, round(position + part_width) - round(position) - 2), height, -1,
                           Gsk.Transform().translate(point))
            position += part_width
            piece = piece.get_next_sibling()

    def do_dispose(self):

        while (piece := self.get_first_child()) is not None:
            piece.unparent()


class HistoryData:
    """Everything the two pages show, worked out once per direction and period."""

    def __init__(self, rows, direction):

        self.rows = rows
        self.direction = direction
        done = [row for row in rows if row["result"] in DONE_RESULTS]
        self.num_files = len(done)
        self.num_bytes = sum(row["size"] or 0 for row in done)
        self.num_people = len({row["username"] for row in rows})
        self.num_refused = sum(1 for row in rows if row["result"] in REFUSED_RESULTS)
        self.num_albums = len({_folder_of(row["virtual_path"]) for row in done if _folder_of(row["virtual_path"])})

        people = defaultdict(lambda: [0, 0])
        self.not_sharing = set()
        self.num_refused_by_user = Counter()

        for row in rows:
            if row["result"] in DONE_RESULTS:
                people[row["username"]][0] += 1
                people[row["username"]][1] += row["size"] or 0

            elif row["reason"] == "no_share":
                people[row["username"]][0] += 0
                self.not_sharing.add(row["username"])
                self.num_refused_by_user[row["username"]] += 1

        self.top_people = sorted(
            people.items(), key=lambda item: (-item[1][0], -self.num_refused_by_user[item[0]], item[0]))[:8]

        # Formats and hours from the paths and times. Artists, albums and genres come from the tags of the
        # files (OwnProfileView.tags): a folder name is never taken as an artist («Playlists», «music»)
        formats = Counter()
        hours = [0] * 24

        for row in done:
            formats[self._get_format(row)] += 1

            if row["finished_at"]:
                hours[time.localtime(row["finished_at"]).tm_hour] += 1

        self.formats = formats.most_common()
        self.hours = hours

        countries = Counter()

        for username in {row["username"] for row in done}:
            country_code = core.users.countries.get(username) if core.users is not None else None

            if country_code:
                countries[country_code] += sum(1 for row in done if row["username"] == username)

        self.countries = countries.most_common(5)
        self.num_country_files = sum(countries.values())

    @staticmethod
    def _get_format(row):

        quality = row["quality"] if "quality" in row.keys() else None
        extension = os.path.splitext(row["virtual_path"])[1].lstrip(".").upper()

        if quality:
            return f"{extension} {quality}".strip()

        return extension or _("Other")


class OwnProfileView:
    """Perfil · Historial · Estadístiques, with ← back to the list of people."""

    CONTENT_WIDTH = 1000  # as Windows 11 Settings (D-345)
    WIDE_CONTENT_WIDTH = 1400  # History and Statistics: lists and charts, not a column of text (D-355)
    STATS_BLOCKS = ("genres", "artists", "people", "formats", "countries", "hours")

    def __init__(self, users_view):

        self.users_view = users_view
        self.page_id = "profile"
        self.direction = "up"
        self.period = "30"
        self.data = None
        self.tags = {}              # local path: (genre, artist, album), read from the files' tags in a thread
        self._tag_thread = None
        self.history_filter = ""
        self.about_label = None
        self._history_rows = []

        self.widget = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_start=12, margin_end=12,
                              margin_bottom=12, hexpand=True, vexpand=True)
        add_css_class(self.widget, "sd-own-profile")

        # Reading pages: no wider than a readable column, centred (D-345), the tabs above lined up with it
        self.toolbar_clamp = Clamp(self._build_toolbar(), self.CONTENT_WIDTH)
        self.widget.append(self.toolbar_clamp)

        self.stack = Gtk.Stack(hexpand=True, vexpand=True, transition_type=Gtk.StackTransitionType.CROSSFADE)
        self.profile_box = Gtk.Box(spacing=12, hexpand=True, vexpand=True)
        self.history_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, hexpand=True, vexpand=True)
        self.stats_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, hexpand=True, vexpand=True)
        self.stack.add_named(Gtk.ScrolledWindow(child=Clamp(self.profile_box, self.CONTENT_WIDTH),
                                                hscrollbar_policy=Gtk.PolicyType.NEVER), "profile")
        self.stack.add_named(Clamp(self.history_box, self.WIDE_CONTENT_WIDTH), "history")
        self.stack.add_named(Gtk.ScrolledWindow(child=Clamp(self.stats_box, self.WIDE_CONTENT_WIDTH),
                                                hscrollbar_policy=Gtk.PolicyType.NEVER), "stats")
        self.widget.append(self.stack)
        self._create_stats_actions()

    # Toolbar #

    def _build_toolbar(self):

        toolbar = Gtk.Box(spacing=8, margin_top=8)
        add_css_class(toolbar, "sd-own-profile-bar")

        back_button = Gtk.Button(icon_name="sd-arrow-left-symbolic", tooltip_text=_("Back to Users"),
                                 valign=Gtk.Align.CENTER)
        add_css_class(back_button, "flat")
        add_css_class(back_button, "sd-icon-button")
        back_button.connect("clicked", self.on_back)
        toolbar.append(back_button)

        tabs = Gtk.Box(spacing=4)
        add_css_class(tabs, "sd-subtabs")
        self.page_buttons = {}
        group_button = None

        for page_id, title in (("profile", _("Profile")), ("history", _("History")), ("stats", _("Statistics"))):
            button = Gtk.ToggleButton(label=title, group=group_button, active=(page_id == self.page_id))
            add_css_class(button, "sd-view-tab")
            button.connect("toggled", self.on_page_toggled, page_id)
            tabs.append(button)
            self.page_buttons[page_id] = button
            group_button = group_button or button

        toolbar.append(tabs)
        toolbar.append(Gtk.Box(hexpand=True))

        self.summary_label = _label(css_classes=("sd-t2",), ellipsize=False)
        toolbar.append(self.summary_label)

        # D-355: «Customize» (which blocks, in what order) and «Export CSV», only on Statistics/History
        self.stats_menu_button = Gtk.MenuButton(icon_name="sd-more-symbolic", tooltip_text=_("More"),
                                                valign=Gtk.Align.CENTER)
        add_css_class(self.stats_menu_button, "flat")
        menu = Gio.Menu()
        menu.append(_("Customize Statistics…"), "sdstats.customize")
        menu.append(_("Export as CSV…"), "sdstats.export")
        self.stats_menu_button.set_menu_model(menu)

        self.direction_box = self._segmented(
            (("up", _("Uploads")), ("down", _("Downloads"))), self.direction, self.on_direction_toggled)
        toolbar.append(self.direction_box)

        self.period_label = _label(_("Period:"), css_classes=("sd-t2",), ellipsize=False)
        self.period_label.set_margin_start(8)
        toolbar.append(self.period_label)

        self.period_box = self._segmented(
            (("7", _("7 days")), ("30", _("30 days")), ("365", _("1 year")), ("all", _("Always"))),
            self.period, self.on_period_toggled)
        toolbar.append(self.period_box)
        toolbar.append(self.stats_menu_button)
        return toolbar

    @staticmethod
    def _segmented(choices, current, callback):

        box = Gtk.Box(valign=Gtk.Align.CENTER)
        add_css_class(box, "sd-segmented")
        group_button = None

        for value, label in choices:
            button = Gtk.ToggleButton(label=label, group=group_button, active=(value == current))
            button.connect("toggled", callback, value)
            box.append(button)
            group_button = group_button or button

        return box

    def _update_toolbar(self):

        is_profile = (self.page_id == "profile")

        for widget in (self.direction_box, self.period_label, self.period_box, self.stats_menu_button):
            widget.set_visible(not is_profile)

        self.summary_label.set_visible(self.page_id == "stats" and self.data is not None)

        if self.data is not None:
            text = (ngettext("%(num)s file uploaded", "%(num)s files uploaded", self.data.num_files)
                    if self.direction == "up" else
                    ngettext("%(num)s file downloaded", "%(num)s files downloaded", self.data.num_files))
            self.summary_label.set_label(
                text % {"num": humanize(self.data.num_files)} + " · " + human_size(self.data.num_bytes))

    # Showing #

    def show(self, page_id=None):

        if page_id is not None:
            self.page_buttons[page_id].set_active(True)

        self.refresh()

    def refresh(self):

        self.page_id = next(page_id for page_id, button in self.page_buttons.items() if button.get_active())
        self.stack.set_visible_child_name(self.page_id)

        # The tabs above line up with the page below
        maximum = self.CONTENT_WIDTH if self.page_id == "profile" else self.WIDE_CONTENT_WIDTH

        if self.toolbar_clamp.maximum != maximum:
            self.toolbar_clamp.maximum = maximum
            self.toolbar_clamp.queue_resize()

        if self.page_id == "profile":
            self._fill_profile()
        else:
            self._load_data()

            if self.page_id == "history":
                self._fill_history()
            else:
                self._fill_stats()

        self._update_toolbar()

    def _load_data(self):

        database = _get_database()
        seconds = dict(PERIODS)[self.period]
        since = int(time.time() - seconds) if seconds else None
        rows = database.get_history(self.direction, since) if database is not None else []
        self.data = HistoryData(rows, self.direction)

    def on_back(self, *_args):
        self.users_view.hide_own_profile()

    def on_page_toggled(self, button, _page_id):

        if button.get_active():
            self.refresh()

    def on_direction_toggled(self, button, direction):

        if button.get_active():
            self.direction = direction
            self.refresh()

    def on_period_toggled(self, button, period):

        if button.get_active():
            self.period = period
            self.refresh()

    # Profile #

    def _fill_profile(self):

        _clear(self.profile_box)
        username = core.users.login_username or config.sections["server"]["login"] or "—"

        # Left: who you are and your numbers
        left = _card(spacing=12)
        left.set_size_request(320, -1)
        left.set_hexpand(False)
        left.set_valign(Gtk.Align.START)  # only as tall as what it holds (D-346)

        picture_path = config.sections["userinfo"]["pic"]

        if picture_path and os.path.isfile(picture_path):
            picture = Gtk.Picture.new_for_filename(picture_path)
            picture.set_can_shrink(True)
            picture.set_content_fit(Gtk.ContentFit.COVER)
            picture.set_size_request(-1, 160)
            add_css_class(picture, "sd-profile-picture")
            left.append(picture)

        name_row = Gtk.Box(spacing=8)
        name_row.append(_label(username, css_classes=("sd-user-card-name",)))
        status = core.users.login_status if core.users is not None else UserStatus.OFFLINE
        dot = Gtk.Box(valign=Gtk.Align.CENTER)
        add_css_class(dot, "sd-status-dot")
        add_css_class(dot, {UserStatus.ONLINE: "sd-status-online", UserStatus.AWAY: "sd-status-away"}.get(
            status, "sd-status-offline"))
        name_row.append(dot)
        left.append(name_row)

        status_text = {UserStatus.ONLINE: _("Online now"), UserStatus.AWAY: _("Away")}.get(status, _("Offline"))
        left.append(_label(status_text, css_classes=("sd-t2",)))

        database = _get_database()
        first_start = database.get_meta("first_start_at") if database is not None else None

        if first_start:
            since_row = Gtk.Box(spacing=8)
            since_row.append(Gtk.Image(icon_name="sd-logo-symbolic", valign=Gtk.Align.START))
            month = time.strftime("%m/%Y", time.localtime(int(float(first_start))))
            since_row.append(_label(_("Souldigger user since %s") % month, wrap=True))
            left.append(since_row)

        left.append(Gtk.Separator())

        num_files = core.shares.get_num_shared_files() if core.shares is not None else 0
        own_stats = core.users.watched.get(username) if core.users is not None else None
        upload_speed = own_stats.stats.upload_speed if own_stats is not None else 0
        slots = config.sections["transfers"]["uploadslots"]
        num_active = sum(len(uploads) for uploads in core.uploads.active_users.values()) \
            if core.uploads is not None else 0
        free_slots = max(0, slots - num_active)
        database_up = database.count_all_finished("up") if database is not None else 0

        for title, value in (
            (_("You share"), ngettext("%(num)s file", "%(num)s files", num_files) % {"num": humanize(num_files)}),
            (_("Upload speed"), human_speed(upload_speed) if upload_speed else "—"),
            (_("Upload slots"), _("%(free)s free of %(total)s") % {"free": free_slots, "total": slots}),
            (_("Uploaded (total)"),
             ngettext("%(num)s file", "%(num)s files", database_up) % {"num": humanize(database_up)})
        ):
            row = Gtk.Box(spacing=8)
            row.append(_label(title, css_classes=("sd-t2",), hexpand=True))
            row.append(_label(value, css_classes=("sd-profile-value",), ellipsize=False))
            left.append(row)

        self.profile_box.append(left)

        # Right: what others read
        right = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, hexpand=True)

        description = unescape(config.sections["userinfo"]["descr"] or "").strip()
        about = self._text_block_card(_("About Me"), None, self.on_edit_about, is_empty=not description,
                                      example=_("Others see this text in your profile, in any program."))
        self.about_label = None

        if description:
            self.about_label = _label(description, wrap=True)
            about.append(self.about_label)

        right.append(about)

        self._build_text_blocks(right)

        artists = self._get_own_top_artists()
        artists_card = _card(_("The Artists I Share Most"))

        if artists:
            maximum = artists[0][1]

            for index, (artist, count) in enumerate(artists, start=1):
                line = Gtk.Box(spacing=12)
                position = _label(str(index), css_classes=("sd-t2",))
                position.set_width_chars(2)
                line.append(position)
                # The bar starts right after the name, as in the mockup (it was halfway along the row)
                name = _label(artist)
                name.set_width_chars(18)
                name.set_max_width_chars(18)
                line.append(name)
                line.append(_bar(count / maximum))
                value = _label(humanize(count), xalign=1, css_classes=("sd-t2",))
                value.set_width_chars(6)
                line.append(value)
                artists_card.append(line)
        else:
            artists_card.append(_label(_("When you share folders, the artists with most files show up here."),
                                       css_classes=("sd-t2",), wrap=True))

        right.append(artists_card)
        self.profile_box.append(right)

    def _build_text_blocks(self, right):

        # «My Rules» and other sections travel inside the same text, each with who sees it (D-341)
        from pynicotine.sdprofiletext import get_rules, get_sections

        rules = get_rules()
        rules_card = self._text_block_card(
            _("My Rules"), "profile_rules_visible", self.on_edit_rules, is_empty=not rules,
            example=_("For example: «Ask before downloading a whole discography.»"))

        for rule in rules:
            # A line of accent colour before each rule, as in W-Perfils
            rules_card.append(_label(rule, css_classes=("sd-profile-rule",), wrap=True))

        right.append(rules_card)

        sections = get_sections()
        sections_card = self._text_block_card(
            _("More About Me"), "profile_sections_visible", self.on_edit_sections, is_empty=not sections,
            example=_("Short lines such as «Looking for: Japanese jazz from the 70s» or "
                      "«Favourite labels: Warp, Ninja Tune»."))

        for title, text in sections:
            line = Gtk.Box(spacing=12)
            if title:
                title_label = _label(title, css_classes=("sd-t2",), ellipsize=False)
                title_label.set_width_chars(14)
                title_label.set_valign(Gtk.Align.START)
                line.append(title_label)
            line.append(_label(text, wrap=True, hexpand=True))
            sections_card.append(line)

        right.append(sections_card)

    VISIBILITY_CHOICES = (
        ("everyone", "sd-globe-symbolic"),
        ("following", "sd-person-symbolic"),
        ("nobody", "sd-eye-off-symbolic")
    )

    @staticmethod
    def _visibility_text(value):
        return {"everyone": _("Everyone"), "following": _("People I Follow"), "nobody": _("Only Me")}[value]

    def _text_block_card(self, title, visibility_key, edit_callback, is_empty=False, example=None):
        """A block of the profile text. Empty, it's a single line with «Add…» (D-346); who sees it is a small
        icon that only says it in words when it isn't «Everyone»."""

        card = _card(spacing=8)
        header = Gtk.Box(spacing=8)
        header.append(_label(title, css_classes=("sd-profile-card-title",), hexpand=True))

        if visibility_key is not None:
            header.append(self._visibility_button(visibility_key))

        if is_empty:
            button = Gtk.Button(child=self._icon_and_label("sd-add-symbolic", _("Add…")), tooltip_text=example)
        else:
            button = Gtk.Button(child=self._icon_and_label("sd-edit-symbolic", _("Edit")))

        add_css_class(button, "flat")
        button.connect("clicked", edit_callback)
        header.append(button)
        card.append(header)
        return card

    def _visibility_button(self, visibility_key):

        current = config.sections["souldigger"].get(visibility_key, "everyone")
        icons = dict(self.VISIBILITY_CHOICES)

        if current not in icons:
            current = "everyone"

        content = Gtk.Box(spacing=6)
        content.append(Gtk.Image(icon_name=icons[current]))

        if current != "everyone":
            content.append(Gtk.Label(label=self._visibility_text(current)))

        button = Gtk.MenuButton(child=content, valign=Gtk.Align.CENTER, has_frame=False,
                                tooltip_text=_("Who sees it: %s") % self._visibility_text(current))

        menu = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        popover = Gtk.Popover(child=menu, has_arrow=False)
        add_css_class(popover, "menu")

        for value, icon_name in self.VISIBILITY_CHOICES:
            item = Gtk.Button(child=self._icon_and_label(icon_name, self._visibility_text(value)))
            add_css_class(item, "sd-menuitem")
            add_css_class(item, "flat")
            item.connect("clicked", self.on_visibility_chosen, popover, visibility_key, value)
            menu.append(item)

        button.set_popover(popover)
        return button

    def on_visibility_chosen(self, _button, popover, visibility_key, value):

        popover.popdown()
        config.sections["souldigger"][visibility_key] = value
        config.write_configuration()
        GLib.idle_add(self.refresh)

    def _edit_lines(self, title, message, current, callback):

        from pynicotine.gtkgui.widgets.dialogs import EntryDialog

        EntryDialog(
            application=self.users_view.window.application,
            title=title,
            message=message,
            default=current,
            multiline=True,
            action_button_label=_("_Save"),
            callback=callback
        ).present()

    def on_edit_rules(self, *_args):

        from pynicotine.sdprofiletext import get_rules
        self._edit_lines(_("My Rules"), _("One rule per line. Others read them in your profile."),
                         "\n".join(get_rules()), self.on_rules_saved)

    def on_rules_saved(self, dialog, *_args):

        lines = [line.strip().lstrip("·-• ").strip() for line in dialog.get_entry_value().splitlines()]
        config.sections["souldigger"]["profile_rules"] = [line for line in lines if line]
        config.write_configuration()
        self.refresh()

    def on_edit_sections(self, *_args):

        from pynicotine.sdprofiletext import get_sections
        current = "\n".join(f"{title}: {text}" if title and text else (title or text)
                            for title, text in get_sections())
        self._edit_lines(_("More About Me"), _("One line each, as «Title: text»."), current, self.on_sections_saved)

    def on_sections_saved(self, dialog, *_args):

        sections = []

        for line in dialog.get_entry_value().splitlines():
            title, separator, text = line.partition(":")

            if not separator:
                title, text = "", title

            if title.strip() or text.strip():
                sections.append([title.strip(), text.strip()])

        config.sections["souldigger"]["profile_sections"] = sections
        config.write_configuration()
        self.refresh()

    @staticmethod
    def _icon_and_label(icon_name, text):

        content = Gtk.Box(spacing=8)
        content.append(Gtk.Image(icon_name=icon_name))
        content.append(Gtk.Label(label=text))
        return content

    def _get_own_top_artists(self):
        return get_own_top_artists(6, self._on_folder_artists_read)

    def _on_folder_artists_read(self):

        if self.page_id == "profile" and self.widget.get_mapped():
            self.refresh()

    def on_edit_about(self, *_args):

        from pynicotine.gtkgui.widgets.dialogs import EntryDialog

        current = unescape(config.sections["userinfo"]["descr"] or "")
        EntryDialog(
            application=self.users_view.window.application,
            title=_("About Me"),
            message=_("Others see this text in your profile, in any Soulseek program."),
            default=current,
            multiline=True,
            action_button_label=_("_Save"),
            callback=self.on_about_saved
        ).present()

    def on_about_saved(self, dialog, *_args):

        text = dialog.get_entry_value().strip()
        config.sections["userinfo"]["descr"] = repr(text)
        config.write_configuration()
        self.refresh()

    # History #

    def _fill_history(self):

        _clear(self.history_box)
        data = self.data
        is_up = (self.direction == "up")

        tiles = Gtk.Box(spacing=12, homogeneous=True)
        refused_title = _("Denied Requests") if is_up else _("Albums")
        refused_value = humanize(data.num_refused) if is_up else humanize(data.num_albums)

        for title, value, css_class in (
            (_("Files Uploaded") if is_up else _("Files Downloaded"), humanize(data.num_files), None),
            (_("Data Sent") if is_up else _("Data Received"), human_size(data.num_bytes), None),
            (_("Different People"), humanize(data.num_people), None),
            (refused_title, refused_value, "sd-profile-red" if is_up and data.num_refused else None)
        ):
            tile = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            add_css_class(tile, "sd-card")
            add_css_class(tile, "sd-profile-tile")
            tile.append(_label(title, css_classes=("sd-t2",)))
            value_label = _label(value, css_classes=("sd-profile-tile-value",))

            if css_class:
                add_css_class(value_label, css_class)

            tile.append(value_label)
            tiles.append(tile)

        self.history_box.append(tiles)

        body = Gtk.Box(spacing=12, vexpand=True)
        body.append(self._build_top_people(data, is_up))
        body.append(self._build_history_list(data, is_up))
        self.history_box.append(body)

    def _build_top_people(self, data, is_up):

        card = _card(_("Who Downloads Most From You") if is_up else _("Who You Download Most From"))
        card.set_size_request(320, -1)
        card.set_hexpand(False)

        if not data.top_people:
            card.append(_label(_("Nothing in this period."), css_classes=("sd-t2",)))
            return card

        maximum = max(numbers[0] for _username, numbers in data.top_people) or 1

        for index, (username, (num_files, num_bytes)) in enumerate(data.top_people, start=1):
            line = Gtk.Box(spacing=12)
            position = _label(str(index), css_classes=("sd-t2",))
            position.set_width_chars(2)
            line.append(position)

            name_button = Gtk.Button(child=_label(username), tooltip_text=_("Profile"))
            add_css_class(name_button, "flat")
            add_css_class(name_button, "sd-profile-name-button")
            name_button.set_size_request(120, -1)
            name_button.connect("clicked", self.on_person_clicked, username)
            line.append(name_button)

            is_leech = is_up and username in data.not_sharing
            level = _bar(num_files / maximum, "sd-profile-bar-red" if is_leech else None)
            level.set_size_request(48, -1)
            level.set_hexpand(False)
            line.append(level)

            if is_leech and not num_files:
                num_refused = data.num_refused_by_user[username]
                level.set_value(min(1.0, num_refused / maximum))
                text = ngettext("%(num)s denied", "%(num)s denied", num_refused) % {"num": humanize(num_refused)}
            else:
                files_text = ngettext("%(num)s file", "%(num)s files", num_files) % {"num": humanize(num_files)}
                text = f"{files_text} · {human_size(num_bytes)}"

            line.append(_label(text, xalign=1, css_classes=("sd-t2",), hexpand=True))
            card.append(line)

        if is_up and data.not_sharing:
            note = _label(_("In red, people who don't share: they count as denied requests."),
                          css_classes=("sd-t2", "sd-small"), wrap=True)
            note.set_max_width_chars(40)  # A wrapping text asks for its whole width: the card grew to 450 px
            note.set_margin_top(4)
            card.append(note)

        return card

    def _build_history_list(self, data, is_up):

        card = _card(spacing=0)
        card.set_hexpand(True)
        add_css_class(card, "sd-profile-history")

        header = Gtk.Box(spacing=12, margin_start=16, margin_end=12, margin_top=8, margin_bottom=8)
        header.append(_label(_("All Uploads") if is_up else _("All Downloads"),
                             css_classes=("sd-profile-card-title",), hexpand=True))
        search_entry = Gtk.SearchEntry(placeholder_text=_("Filter by user or file"), text=self.history_filter)
        add_css_class(search_entry, "sd-panel-search")
        search_entry.set_size_request(240, -1)
        header.append(search_entry)
        card.append(header)

        rows = data.rows
        store = Gtk.StringList()
        self._history_rows = rows

        for index in range(len(rows)):
            store.append(str(index))

        string_filter = Gtk.CustomFilter.new(self._filter_history_row, search_entry)
        filter_model = Gtk.FilterListModel(model=store, filter=string_filter)
        search_entry.connect("search-changed", self.on_history_filter_changed, string_filter)

        selection = Gtk.NoSelection(model=filter_model)
        view = Gtk.ColumnView(model=selection, show_column_separators=False, show_row_separators=True,
                              reorderable=False, vexpand=True)
        add_css_class(view, "sd-profile-history-view")

        for title, key, expand in (
            (_("When"), "when", False),
            (_("User"), "user", False),
            (_("File"), "file", True),
            (_("Size"), "size", False),
            (_("Result"), "result", False)
        ):
            factory = Gtk.SignalListItemFactory()
            factory.connect("setup", self._setup_history_cell)
            factory.connect("bind", self._bind_history_cell, key)
            column = Gtk.ColumnViewColumn(title=title, factory=factory, expand=expand, resizable=True)

            if key == "when":
                column.set_fixed_width(130)
            elif key == "user":
                column.set_fixed_width(140)

            view.append_column(column)

        scroll = Gtk.ScrolledWindow(child=view, vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
        card.append(scroll)

        if not rows:
            empty = _label(_("Nothing in this period.") if is_up or self.direction == "down" else "",
                           css_classes=("sd-t2",), xalign=0.5)
            empty.set_margin_top(24)
            empty.set_margin_bottom(24)
            card.append(empty)
            scroll.set_visible(False)

        return card

    def _filter_history_row(self, item, search_entry):

        text = search_entry.get_text().strip().lower()

        if not text:
            return True

        row = self._history_rows[int(item.get_string())]
        return text in row["username"].lower() or text in row["virtual_path"].lower()

    def on_history_filter_changed(self, entry, string_filter):
        self.history_filter = entry.get_text()
        string_filter.changed(Gtk.FilterChange.DIFFERENT)

    @staticmethod
    def _setup_history_cell(_factory, list_item):

        # No extra margin: the cell's own padding puts the text under its column title
        list_item.set_child(_label())

    def _bind_history_cell(self, _factory, list_item, key):

        label = list_item.get_child()
        row = self._history_rows[int(list_item.get_item().get_string())]

        for css_class in ("sd-ok", "sd-red", "sd-accent", "sd-t2"):
            remove_css_class(label, css_class)

        label.set_tooltip_text(None)

        if key == "when":
            label.set_label(format_when(row["finished_at"]))
            add_css_class(label, "sd-t2")

        elif key == "user":
            label.set_label(row["username"])

        elif key == "file":
            label.set_label(self._history_file_text(row["virtual_path"]))
            label.set_tooltip_text(row["virtual_path"])

        elif key == "size":
            label.set_label(human_size(row["size"]) if row["size"] else "—")

        else:
            text, colour = describe_result(row)
            label.set_label(text)
            add_css_class(label, {"ok": "sd-ok", "red": "sd-red", "accent": "sd-accent"}.get(colour, "sd-t2"))

    @staticmethod
    def _history_file_text(virtual_path):
        """«Aphex Twin - Xtal.flac» or «Bootlegs/Live 1996.flac», as in W-Historial: the file name
        alone («01 - Track.flac») says little."""

        parts = _split_path(virtual_path)

        if not parts:
            return virtual_path

        file_name = parts[-1]
        artist, album = _artist_and_album_from_path(virtual_path)

        if artist and not artist.startswith("@@") and artist.lower() not in file_name.lower():
            return f"{artist} - {file_name}"

        if not artist and album and not album.startswith("@@"):
            return f"{album}/{file_name}"

        return file_name

    def on_person_clicked(self, _button, username):
        self.users_view.hide_own_profile()
        self.users_view.show_user(username)

    # Statistics #

    def _fill_stats(self):

        _clear(self.stats_box)
        data = self.data
        is_up = (self.direction == "up")
        artists, albums = self._get_tag_artists_and_albums(data)

        self.stats_box.append(self._build_figures(data, is_up, artists))

        if data.num_files < 5:
            # Kind, not empty: what fills these blocks (D-355)
            note = Gtk.Box(spacing=8)
            add_css_class(note, "sd-card")
            add_css_class(note, "sd-profile-card")
            note.append(Gtk.Image(icon_name="sd-info-symbolic", valign=Gtk.Align.START))
            note.append(_label(
                _("Still few uploads in this period: the statistics fill up as people download from you.")
                if is_up else
                _("Still few downloads in this period: the statistics fill up as you download."),
                css_classes=("sd-t2",), wrap=True, hexpand=True))
            self.stats_box.append(note)

        builders = {
            "genres": lambda: self._build_genres(data, is_up),
            "artists": lambda: self._build_artists(artists, albums, is_up),
            "people": lambda: self._build_top_people(data, is_up),
            "formats": lambda: self._build_formats_card(data),
            "countries": lambda: self._build_countries(data, is_up),
            "hours": lambda: self._build_hours_card(data, is_up)
        }
        grid = Gtk.Grid(column_spacing=12, row_spacing=12, column_homogeneous=True)
        row = column = 0

        for block_id in self._get_stats_order():
            if block_id in config.sections["souldigger"]["stats_hidden"]:
                continue

            card = builders[block_id]()
            card.set_valign(Gtk.Align.FILL if block_id == "hours" else Gtk.Align.START)
            card.set_hexpand(True)
            card.set_size_request(-1, -1)

            if block_id == "hours":
                # The hours chart across the whole width (D-355)
                if column:
                    row += 1

                grid.attach(card, 0, row, 3, 1)
                row += 1
                column = 0
                continue

            grid.attach(card, column, row, 1, 1)
            column += 1

            if column == 3:
                row += 1
                column = 0

        self.stats_box.append(grid)

    def _get_stats_order(self):

        order = [block_id for block_id in config.sections["souldigger"]["stats_order"]
                 if block_id in self.STATS_BLOCKS]
        return order + [block_id for block_id in self.STATS_BLOCKS if block_id not in order]

    def _build_figures(self, data, is_up, artists):
        """Files, size, different artists, different users and favourite hour, as in History."""

        tiles = Gtk.Box(spacing=12, homogeneous=True)
        favourite_hour = max(range(24), key=lambda hour: data.hours[hour]) if any(data.hours) else None

        for title, value in (
            (_("Files Uploaded") if is_up else _("Files Downloaded"), humanize(data.num_files)),
            (_("Data Sent") if is_up else _("Data Received"), human_size(data.num_bytes)),
            (_("Different Artists"), humanize(len(artists)) if artists is not None else "…"),
            (_("Different Users"), humanize(data.num_people)),
            (_("Favourite Hour"), f"{favourite_hour}–{(favourite_hour + 1) % 24} h"
             if favourite_hour is not None else "—")
        ):
            tile = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            add_css_class(tile, "sd-card")
            add_css_class(tile, "sd-profile-tile")
            tile.append(_label(title, css_classes=("sd-t2",)))
            tile.append(_label(value, css_classes=("sd-profile-tile-value",)))
            tiles.append(tile)

        return tiles

    def _build_artists(self, artists, albums, is_up):

        card = _card(_("Most Downloaded Artists") if is_up else _("Artists You Download Most"))

        if artists is None:
            card.append(_label(_("Reading the tags of the files…"), css_classes=("sd-t2",)))
            return card

        if not artists:
            card.append(_label(_("Nothing in this period."), css_classes=("sd-t2",)))
            return card

        maximum = artists[0][1]

        for artist, count in artists:
            line = self._stat_line(artist, count / maximum,
                                   ngettext("%(num)s file", "%(num)s files", count) % {"num": humanize(count)})
            card.append(self._clickable(line, self._item_menu(artist)))

        if albums:
            title = _label(_("Star Albums"), css_classes=("sd-profile-card-title",))
            title.set_margin_top(12)
            card.append(title)

            for album, times, num_bytes, artist, users in albums:
                line = Gtk.Box(spacing=12)
                line.append(_label(album, hexpand=True))
                line.append(_label(ngettext("%(num)s time", "%(num)s times", times) % {"num": humanize(times)}
                                   + " · " + human_size(num_bytes), css_classes=("sd-t2",), ellipsize=False))
                term = f"{artist} {album}".strip()
                card.append(self._clickable(line, self._item_menu(term, users=users, is_up=is_up)))

        return card

    @staticmethod
    def _item_menu(term, users=(), is_up=False):
        """Search, add to Wishes, and see who it came from or went to (D-355)."""

        menu = Gio.Menu()
        menu.append(_("Search for «%s»") % term,
                    Gio.Action.print_detailed_name("sdstats.search", GLib.Variant("s", term)))
        menu.append(_("Add to Wishes"), Gio.Action.print_detailed_name("sdstats.wish", GLib.Variant("s", term)))

        for username in list(users)[:3]:
            label = (_("View %s's Profile") if is_up else _("Browse %s")) % username
            action = "sdstats.profile" if is_up else "sdstats.browse"
            menu.append(label, Gio.Action.print_detailed_name(action, GLib.Variant("s", username)))

        return menu

    @staticmethod
    def _clickable(line, menu):

        button = Gtk.MenuButton(child=line, menu_model=menu, always_show_arrow=False)
        add_css_class(button, "flat")
        add_css_class(button, "sd-stat-row")
        return button

    def _build_formats_card(self, data):

        card = _card(_("Formats"))
        card.append(self._build_formats(data))
        return card

    def _build_countries(self, data, is_up):

        card = _card(_("Where They Download From") if is_up else _("Where You Download From"))

        if not data.countries:
            # The country is known once Soulseek gives the person's address (W-Estadístiques)
            card.append(_label(_("No countries yet: they show up as Soulseek tells us where people connect "
                                 "from."), css_classes=("sd-t2",), wrap=True))
            return card

        maximum = data.countries[0][1]

        for country_code, count in data.countries:
            percent = round(100 * count / data.num_country_files)
            card.append(self._stat_line(country_code, count / maximum, f"{percent} %"))

        return card

    def _build_hours_card(self, data, is_up):

        card = _card(_("What Time They Download From You") if is_up else _("What Time You Download"))
        card.append(self._build_hours(data, height=180))
        return card

    # Statistics menu #

    def _create_stats_actions(self):

        group = Gio.SimpleActionGroup()

        for name, callback, parameter_type in (
            ("search", self.on_stats_search, "s"), ("wish", self.on_stats_wish, "s"),
            ("browse", self.on_stats_browse, "s"), ("profile", self.on_stats_profile, "s"),
            ("discover", self.on_stats_discover, "s"), ("customize", self.on_stats_customize, None),
            ("export", self.on_stats_export, None)
        ):
            action = Gio.SimpleAction(name=name, parameter_type=GLib.VariantType(parameter_type)
                                      if parameter_type else None)
            action.connect("activate", callback)
            group.add_action(action)

        self.widget.insert_action_group("sdstats", group)

    def on_stats_search(self, _action, parameter):

        from pynicotine.search import SearchMode  # pylint: disable=import-outside-toplevel
        core.search.do_search(parameter.get_string(), SearchMode.GLOBAL)

    @staticmethod
    def on_stats_wish(_action, parameter):
        core.wishes.add(parameter.get_string())

    @staticmethod
    def on_stats_browse(_action, parameter):
        core.userbrowse.browse_user(parameter.get_string())

    def on_stats_profile(self, _action, parameter):
        self.users_view.hide_own_profile()
        self.users_view.show_user(parameter.get_string())

    def on_stats_discover(self, _action, parameter):
        """A genre: into your tastes, and to Discover, to find people who like it."""

        core.interests.add_thing_i_like(parameter.get_string())
        self.users_view.window.search.show_discover()

    def on_stats_customize(self, *_args):

        popover = Gtk.Popover(has_arrow=False)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, margin_start=8, margin_end=8, margin_top=8,
                      margin_bottom=8)
        box.append(_label(_("Blocks to show, and their order"), css_classes=("sd-profile-card-title",)))
        names = {
            "genres": _("Genres"), "artists": _("Artists and Star Albums"), "people": _("People"),
            "formats": _("Formats"), "countries": _("Countries"), "hours": _("Hours")
        }
        order = self._get_stats_order()
        hidden = config.sections["souldigger"]["stats_hidden"]

        for index, block_id in enumerate(order):
            line = Gtk.Box(spacing=4)
            check = Gtk.CheckButton(label=names[block_id], active=block_id not in hidden, hexpand=True)
            check.connect("toggled", self.on_stats_block_toggled, block_id)
            line.append(check)

            for icon_name, step, tooltip in (("sd-chevron-down-symbolic", 1, _("Move Down")),
                                             ("sd-chevron-down-symbolic", -1, _("Move Up"))):
                button = Gtk.Button(icon_name=icon_name, tooltip_text=tooltip,
                                    sensitive=0 <= index + step < len(order))
                add_css_class(button, "flat")

                if step < 0:
                    add_css_class(button, "sd-flip-vertical")

                button.connect("clicked", self.on_stats_block_moved, block_id, step, popover)
                line.append(button)

            box.append(line)

        popover.set_child(box)
        popover.set_parent(self.stats_menu_button)
        popover.connect("closed", lambda widget: GLib.idle_add(widget.unparent))
        popover.popup()

    def on_stats_block_toggled(self, check, block_id):

        hidden = config.sections["souldigger"]["stats_hidden"]

        if check.get_active() and block_id in hidden:
            hidden.remove(block_id)

        elif not check.get_active() and block_id not in hidden:
            hidden.append(block_id)

        config.write_configuration()
        self._fill_stats()

    def on_stats_block_moved(self, _button, block_id, step, popover):

        order = self._get_stats_order()
        index = order.index(block_id)
        order[index], order[index + step] = order[index + step], order[index]
        config.sections["souldigger"]["stats_order"] = order
        config.write_configuration()
        popover.popdown()
        self._fill_stats()
        GLib.idle_add(self.on_stats_customize)

    def on_stats_export(self, *_args):

        from pynicotine.gtkgui.widgets.filechooser import FileChooserSave  # pylint: disable=import-outside-toplevel

        FileChooserSave(
            application=self.users_view.window.application,
            title=_("Export as CSV…"),
            callback=self.on_stats_export_file_selected,
            initial_file=f"souldigger-{'uploads' if self.direction == 'up' else 'downloads'}.csv"
        ).present()

    def on_stats_export_file_selected(self, selected_file_paths, _data):
        """Every upload or download of the period, one per line, to open in a spreadsheet."""

        import csv  # pylint: disable=import-outside-toplevel

        file_path = next(iter(selected_file_paths), None)

        if not file_path or self.data is None:
            return

        try:
            with open(file_path, "w", encoding="utf-8-sig", newline="") as file_handle:
                writer = csv.writer(file_handle)
                writer.writerow(("date", "user", "file", "size", "result"))

                for row in self.data.rows:
                    finished_at = row["finished_at"]
                    writer.writerow((
                        time.strftime("%Y-%m-%d %H:%M", time.localtime(finished_at)) if finished_at else "",
                        row["username"], row["virtual_path"], row["size"] or 0, row["result"]))

        except OSError as error:
            log.add(_("Cannot write %(path)s: %(error)s"), {"path": file_path, "error": error})

    @staticmethod
    def _stat_line(name, fraction, value_text):

        line = Gtk.Box(spacing=12)
        name_label = _label(name)
        name_label.set_width_chars(16)
        name_label.set_max_width_chars(16)
        line.append(name_label)
        line.append(_bar(fraction))
        value = _label(value_text, xalign=1, css_classes=("sd-t2",), ellipsize=False)
        value.set_width_chars(9)
        line.append(value)
        return line

    def _build_genres(self, data, is_up):

        card = _card(_("Genres They Download Most") if is_up else _("Genres You Download Most"))
        done = [row for row in data.rows if row["result"] in DONE_RESULTS and row["local_path"]]

        if not done:
            card.append(_label(_("Nothing in this period."), css_classes=("sd-t2",)))
            return card

        missing = [row["local_path"] for row in done if row["local_path"] not in self.tags]

        if missing:
            # Reading the tags takes a while: in a thread, and the page is drawn again when it's done
            card.append(_label(_("Reading the genre tags of the files…"), css_classes=("sd-t2",)))
            self._read_tags(missing)
            return card

        genres = Counter(self.tags[row["local_path"]][0] for row in done)
        untagged = genres.pop(None, 0)
        total = sum(genres.values()) + untagged
        top = genres.most_common(7)
        others = sum(genres.values()) - sum(count for _genre, count in top)

        if others:
            top.append((_("Others"), others))

        if untagged:
            # As one more row, so the percentages add up to 100 (PC review of c901ac4)
            top.append((_("Without a Genre Tag"), untagged))

        maximum = max((count for _genre, count in top), default=1)

        for genre, count in top:
            line = self._stat_line(genre, count / maximum, f"{round(100 * count / total)} %")

            if genre in (_("Others"), _("Without a Genre Tag")):
                card.append(line)
                continue

            # A genre: search for it, or find people who like it in Discover (D-355)
            menu = Gio.Menu()
            menu.append(_("Search for «%s»") % genre,
                        Gio.Action.print_detailed_name("sdstats.search", GLib.Variant("s", genre)))
            menu.append(_("Find People Who Like It"),
                        Gio.Action.print_detailed_name("sdstats.discover", GLib.Variant("s", genre)))
            card.append(self._clickable(line, menu))

        note = _label(_("From the genre tag of the files."), css_classes=("sd-t2", "sd-small"), wrap=True)
        note.set_margin_top(4)
        card.append(note)
        return card

    def _get_tag_artists_and_albums(self, data):
        """Artists and star albums from the tags of the files (track artist; album tag). Files without an
        artist tag don't count; a folder name is never an artist. (None, None) while the tags are read."""

        done = [row for row in data.rows if row["result"] in DONE_RESULTS and row["local_path"]]
        missing = [row["local_path"] for row in done if row["local_path"] not in self.tags]

        if missing:
            self._read_tags(missing)
            return None, None

        artists = Counter()
        album_people = defaultdict(set)
        album_bytes = Counter()

        for row in done:
            _genre, artist, album = self.tags[row["local_path"]]

            if artist:
                artists[artist] += 1

            if not album:
                # Without an album tag, the folder name without «[2002]» in front
                album = LEADING_YEAR_PATTERN.sub("", os.path.basename(os.path.dirname(row["local_path"]))).strip()

            if album:
                key = (album, artist or "")
                album_people[key].add(row["username"])
                album_bytes[key] += row["size"] or 0

        albums = sorted(
            ((album, len(users), album_bytes[(album, artist)], artist, sorted(users))
             for (album, artist), users in album_people.items()),
            key=lambda item: (-item[1], -item[2]))[:3]
        return artists.most_common(6), albums

    def _read_tags(self, local_paths):

        if self._tag_thread is not None and self._tag_thread.is_alive():
            return

        def read():
            from pynicotine.external.tinytag import TinyTag
            from pynicotine.utils import encode_path

            found = {}

            for local_path in local_paths[:5000]:
                found[local_path] = (None, None, None)

                try:
                    tag = TinyTag.get(encode_path(local_path), tags=True, duration=False, image=False)

                except Exception:  # pylint: disable=broad-except
                    continue

                genre = (tag.genre or "").strip()
                artist = next((value.strip() for value in (tag.artist, tag.albumartist)
                               if is_artist_name((value or "").strip())), None)
                album = LEADING_YEAR_PATTERN.sub("", (tag.album or "").strip()).strip()
                found[local_path] = (genre.title() if genre else None, artist, album or None)

            for local_path in local_paths[5000:]:
                found[local_path] = (None, None, None)

            GLib.idle_add(self._tags_read, found)

        self._tag_thread = threading.Thread(target=read, name="SouldiggerTags", daemon=True)
        self._tag_thread.start()

    def _tags_read(self, found):

        self.tags.update(found)

        if self.page_id == "stats" and self.widget.get_mapped():
            self.refresh()

        return False

    @staticmethod
    def _build_formats(data):

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        total = sum(count for _format, count in data.formats)

        if not total:
            box.append(_label(_("Nothing in this period."), css_classes=("sd-t2",)))
            return box

        top = data.formats[:3]
        others = total - sum(count for _format, count in top)

        if others:
            top.append((_("Others"), others))

        legend = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, column_spacing=12, row_spacing=4,
                             max_children_per_line=4)
        fractions = [count / total for _name, count in top]
        strip = ProportionalStrip(fractions)
        add_css_class(strip, "sd-format-strip")

        for index, (name, count) in enumerate(top):
            item = Gtk.Box(spacing=6)
            swatch = Gtk.Box(valign=Gtk.Align.CENTER)
            add_css_class(swatch, "sd-format-swatch")
            add_css_class(swatch, f"sd-format-{index}")
            item.append(swatch)
            item.append(_label(name, ellipsize=False))
            item.append(_label(f"{round(100 * count / total)} %", css_classes=("sd-t2",), ellipsize=False))
            legend.append(item)

        box.append(strip)
        box.append(legend)
        return box

    @staticmethod
    def _build_hours(data, height=120):

        maximum = max(data.hours) or 1
        top_hours = get_peak_hours(data.hours)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        bars = Gtk.Box(spacing=4, height_request=height, homogeneous=True, vexpand=False)

        for hour, count in enumerate(data.hours):
            column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, tooltip_text=f"{hour} h · {humanize(count)}",
                             valign=Gtk.Align.END)
            hour_bar = Gtk.Box()
            hour_bar.set_size_request(-1, max(2, int((height - 4) * count / maximum)))
            add_css_class(hour_bar, "sd-hour-bar")

            if hour in top_hours and count:
                add_css_class(hour_bar, "sd-hour-bar-top")

            column.append(hour_bar)
            bars.append(column)

        box.append(bars)

        axis = Gtk.Box(homogeneous=True)

        for hour in (0, 6, 12, 18, 23):
            axis.append(_label(f"{hour} h", css_classes=("sd-t2", "sd-small"),
                               xalign=0 if hour == 0 else (1 if hour == 23 else 0.5)))

        box.append(axis)
        return box
