# SPDX-FileCopyrightText: 2026 Souldigger
# SPDX-License-Identifier: GPL-3.0-or-later

"""PROVA: la pantalla de Transferències de la maqueta (B-Win11), copiada peça per peça amb GTK 4.

No forma part del programa: les dades són inventades i els botons no fan res.
La llista és un Gtk.ColumnView amb seccions (les capçaleres d'àlbum ocupen tota l'amplada).
Icones: Fluent UI System Icons (MIT), a icons/.

Execució: python3 proves/gtk-win11/transferencies.py [--clar]
"""

import os
import sys

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gdk, Gio, GLib, GObject, Gtk, Pango  # noqa: E402

ACCENT = ["#35a295"]
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", ".."))

from pynicotine.gtkgui.widgets import sdtheme  # noqa: E402
CSS_THEME = os.path.join(HERE, "..", "..", "pynicotine", "gtkgui", "css", "style_souldigger.css")

# Amplades de columna de la maqueta (px)
COLUMNS = (("Fitxer", 450), ("Mida", 70), ("Qualitat", 168), ("Estat", 169), ("Progrés", 120), ("Velocitat", 95))

# Només el que és propi d'aquesta pantalla: la resta ve del tema (style_souldigger.css)
CSS = """
.filters { min-height: 36px; padding: 0 12px; box-shadow: inset 0 -1px var(--sd-l1); }
.cmdsep { min-width: 1px; min-height: 16px; margin: 8px 4px; background-color: var(--sd-l4); }
.vsep { min-width: 1px; min-height: 18px; margin: 0 2px 0 8px; background-color: var(--sd-l2); }
/* "Fitxer" alineat amb els noms (la maqueta té la columna de la icona a part) */
columnview > header > button:first-child { padding-left: 35px; }
.sd-statusbar .sd-dot { min-width: 7px; min-height: 7px; }
.listsearch { min-height: 26px; min-width: 240px; border-radius: 4px; padding: 0 4px 0 8px;
    background-color: var(--sd-win); box-shadow: inset 0 0 0 1px var(--sd-l2); font-size: var(--sd-fs-list); }
.explain { font-size: var(--sd-fs-list); color: var(--sd-t2); }
"""


class Item(GObject.Object):
    album = GObject.Property(type=str)

    def __init__(self, album, kind="file", **data):
        super().__init__(album=album)
        self.kind = kind
        self.data = data


ALBUMS = {
    "1": dict(title="Boards of Canada — Music Has the Right to Children", user="vinil_bcn", mark=True,
              fmt="FLAC · 24 bits · 96 kHz", status="2 de 18 · 19 %", extra=" · queden uns 9 min", progress=0.19),
    "2": dict(title="Broadcast — Tender Buttons", user="pere.k", fmt="MP3 · 320 kbps", status="0 de 14 · 0 %",
              progress=0.0),
    "3": dict(title="Portishead — Dummy", user="xavi_lp", fmt="MP3 · ~245 kbps · VBR", status="9 de 11 · en falten 2",
              button="Busca les que falten", listen=True, progress=0.82),
    "4": dict(title="Stereolab — Emperor Tomato Ketchup", user="laia_m", mark=True, fmt="FLAC · 16 bits · 44,1 kHz",
              warn="1 FLAC sospitós", status="13 de 13 · 100 %", listen=True, progress=1.0),
}

FILES = [
    Item("1", name="01 - Wildlife Analysis.flac", size="4,1 MB", q=("FLAC", " 24 bits · 96 kHz", True),
         st=("Fet · FLAC comprovat", "sd-t2"), p=1.0, sp="—", icon="play"),
    Item("1", name="02 - An Eagle in Your Mind.flac", size="41,8 MB", q=("FLAC", " 24 bits · 96 kHz", True),
         st=("Baixant", "sd-t00"), p=0.66, sp="1,2 MB/s", sel=True),
    Item("1", name="03 - The Color of the Fire.flac", size="12,0 MB", q=("FLAC", " 24 bits · 96 kHz", True),
         st=("A la cua · posició 2", "sd-t0"), p=0.0, sp="—"),
    Item("2", name="01 - I Found the F.mp3", size="6,2 MB", q=("MP3", " 320 kbps", False),
         st=("Fa 6 h que esperes", "sd-warn"), p=0.0, sp="—"),
    Item("2", kind="explain"),
    Item("3", name="02 - Sour Times.mp3", size="9,8 MB", q=("MP3", " ~245 kbps · VBR", False),
         st=("Fet", "sd-t2"), p=1.0, sp="—", icon="play"),
    Item("3", name="03 - Strangers.mp3", size="—", q=("—", "", False), st=("Falta · no era a la carpeta", "sd-t3"),
         p=0.0, sp="—", dim=True),
    Item("3", name="10 - Biscuit.mp3", size="—", q=("—", "", False), st=("Falta · no era a la carpeta", "sd-t3"),
         p=0.0, sp="—", dim=True),
    Item("4", name="04 - Metronomic Underground.flac", size="58,2 MB", q=("FLAC", " 16 bits · 44,1 kHz", False),
         st=("Fet · FLAC comprovat", "sd-t2"), p=1.0, sp="—", icon="speaker-2"),
    Item("4", name="05 - Cybele's Reverie.flac", size="27,9 MB", q=("FLAC", " 16 bits · 44,1 kHz", False),
         st=("FLAC sospitós", "sd-warn"), p=1.0, sp="—", icon="play", warn=True),
]


def icon(name, size=16, css=None, margin=0):
    image = Gtk.Image(icon_name=f"sd-{name}-symbolic", pixel_size=size, margin_start=margin)
    if css:
        image.add_css_class(css)
    return image


def label(text, *css, xalign=0, **kwargs):
    widget = Gtk.Label(label=text, xalign=xalign, **kwargs)
    for css_class in css:
        widget.add_css_class(css_class)
    return widget


def button(text=None, icon_name=None, css="sd-cmd", spacing=8):
    box = Gtk.Box(spacing=spacing)
    if icon_name:
        box.append(icon(icon_name))
    if text:
        box.append(Gtk.Label(label=text))
    widget = Gtk.Button(child=box)
    widget.add_css_class(css)
    return widget


def titlebar():
    bar = Gtk.Box(spacing=12)
    bar.add_css_class("sd-titlebar")
    logo = Gtk.Image.new_from_paintable(souldigger_mark(16))
    bar.append(logo)
    bar.append(label("Souldigger", "sd-strong"))
    beta = label("BETA", "sd-badge", valign=Gtk.Align.CENTER)
    bar.append(beta)
    bar.append(Gtk.Box(hexpand=True))
    for name in ("subtract", "maximize", "dismiss"):
        widget = Gtk.Button(child=icon(name, 16))
        widget.add_css_class("sd-winbtn")
        bar.append(widget)
    return bar


def souldigger_mark(size):
    svg = (f"<svg xmlns='http://www.w3.org/2000/svg' width='{size}' height='{size}' viewBox='0 0 16 16'>"
           "<circle cx='8' cy='8' r='6.4' fill='none' stroke='#35a295' stroke-width='1.6'/>"
           "<circle cx='8' cy='8' r='2.6' fill='#35a295'/></svg>")
    return Gtk.Svg.new_from_bytes(GLib.Bytes.new(svg.encode().replace(b"#35a295", ACCENT[0].encode())))


def tabs(active="Transferències"):
    bar = Gtk.Box(spacing=0)
    bar.add_css_class("sd-tabbar")
    entries = (("search", "Cerca", None), ("arrow-swap", "Transferències", None), ("chat", "Xat", "3"),
               ("folder", "Navega", None), ("people", "Usuaris", None), ("lock-closed", "Les meves comparticions", None))
    for index, (icon_name, text, count) in enumerate(entries):
        if index:
            sep = Gtk.Box()
            sep.add_css_class("sd-tabsep")
            bar.append(sep)
        box = Gtk.Box(spacing=8)
        box.append(icon(icon_name))
        box.append(Gtk.Label(label=text))
        if count:
            box.append(label(count, "sd-badge", xalign=0.5, valign=Gtk.Align.CENTER))
        widget = Gtk.ToggleButton(child=box, active=text == active)
        widget.add_css_class("sd-tab")
        bar.append(widget)
    bar.append(Gtk.Box(hexpand=True))
    bell = Gtk.Overlay(child=icon("alert"), halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
    dot = Gtk.Box(halign=Gtk.Align.END, valign=Gtk.Align.START, margin_end=0, margin_top=0)
    dot.add_css_class("sd-dot")
    dot.add_css_class("sd-new")
    bell.add_overlay(dot)
    theme_icon = "weather-moon" if "--clar" in sys.argv else "weather-sunny"   # com la maqueta: en clar surt la lluna
    for child in (bell, icon(theme_icon), icon("settings"), icon("more-horizontal")):
        widget = Gtk.Button(child=child, valign=Gtk.Align.CENTER)
        widget.add_css_class("sd-icon")
        bar.append(widget)
    return bar


def subheader():
    bar = Gtk.Box(spacing=12, margin_start=13, margin_end=8, margin_top=14, margin_bottom=8)
    subtabs = Gtk.Box(spacing=4)
    bar.append(subtabs)
    for text, count, on in (("Baixades", "7", True), ("Pujades", "6", False)):
        box = Gtk.Box(spacing=4)
        box.append(Gtk.Label(label=text))
        box.append(label(count, "sd-t2", "sd-small" if not on else "sd-t2"))
        widget = Gtk.ToggleButton(child=box, active=on)
        widget.add_css_class("sd-subtab")
        subtabs.append(widget)
    bar.append(label("3 àlbums · 1,2 MB/s", "sd-t2", valign=Gtk.Align.CENTER))
    bar.append(Gtk.Box(hexpand=True))
    commands = Gtk.Box(spacing=2)
    for entry in (("play", "Reprèn"), ("pause", "Pausa"), ("arrow-clockwise", "Torna a provar"),
                            ("folder-open", "Obre la carpeta"), None, ("delete", "Treu"), ("broom", "Neteja les acabades")):
        if entry is None:
            sep = Gtk.Box(valign=Gtk.Align.CENTER)
            sep.add_css_class("cmdsep")
            commands.append(sep)
            continue
        icon_name, text = entry
        commands.append(button(text, icon_name))
    bar.append(commands)
    return bar


def filters():
    bar = Gtk.Box(spacing=8)
    bar.add_css_class("filters")
    bar.append(label("Mostra", "sd-t2", "sd-small", margin_end=4))
    for text, count, on in (("Tot", "4", True), ("Per escoltar", "2", False), ("Àlbums incomplets", "1", False)):
        box = Gtk.Box(spacing=4)
        box.append(Gtk.Label(label=text))
        box.append(label(count, "sd-t2"))
        chip = Gtk.ToggleButton(child=box, valign=Gtk.Align.CENTER, active=on)
        chip.add_css_class("sd-chip")
        bar.append(chip)
    bar.append(Gtk.Box(hexpand=True))
    search = Gtk.Box(spacing=8, valign=Gtk.Align.CENTER, hexpand=False)
    search.set_size_request(240, 26)
    search.add_css_class("listsearch")
    search.append(icon("search", 12, "sd-t2"))
    search.append(label("Cerca a les baixades", "sd-t2", hexpand=True, ellipsize=Pango.EllipsizeMode.END))
    search.append(label("Ctrl+F", "sd-kbd", valign=Gtk.Align.CENTER))
    bar.append(search)
    return bar


def album_header(album_id):
    album = ALBUMS[album_id]
    box = Gtk.Box(spacing=6)
    box.append(icon("chevron-down", 12, "sd-t2"))
    box.append(label(album["title"], "sd-t00", margin_start=4, ellipsize=Pango.EllipsizeMode.END))
    box.append(label(album["user"], "sd-t2", margin_start=4))
    box.append(label("ES", "sd-t3"))
    if album.get("mark"):
        box.append(Gtk.Image.new_from_paintable(souldigger_mark(11)))
    fmt = label("· " + album["fmt"], "sd-t2")
    box.append(fmt)
    box.append(icon("info", 12, "sd-t2"))
    if album.get("warn"):
        warn = Gtk.Box(spacing=4, margin_start=8)
        warn.append(icon("warning", 12, "sd-warn"))
        warn.append(label(album["warn"], "sd-warn"))
        box.append(warn)
    box.append(Gtk.Box(hexpand=True))
    status = label(album["status"], "sd-t0")
    box.append(status)
    if album.get("extra"):
        box.append(label(album["extra"], "sd-t2"))
    if album.get("button"):
        box.append(button(album["button"], "search", "sd-rowbtn", spacing=6))
    if album.get("listen"):
        box.append(button("Per escoltar", "headphones", "sd-pill", spacing=6))
    bar = Gtk.ProgressBar(fraction=album["progress"], valign=Gtk.Align.CENTER, margin_start=8)
    bar.set_size_request(90, -1)
    box.append(bar)
    more = Gtk.Button(child=icon("more-horizontal", 16, "sd-t0"), margin_start=8)
    more.add_css_class("sd-rowbtn")
    box.append(more)
    return box


def build_list():
    store = Gio.ListStore(item_type=Item)
    for item in FILES:
        store.append(item)

    section_sorter = Gtk.StringSorter(expression=Gtk.PropertyExpression.new(Item, None, "album"))
    model = Gtk.SortListModel(model=store, section_sorter=section_sorter)
    selection = Gtk.SingleSelection(model=model, selected=1, can_unselect=True)
    view = Gtk.ColumnView(model=selection, reorderable=False)


    def make_cell(column_index):
        def setup(_f, cell):
            cell.set_child(Gtk.Box(spacing=6))

        def bind(_f, cell):
            item = cell.get_item()
            box = cell.get_child()
            while box.get_first_child():
                box.remove(box.get_first_child())
            data = item.data

            if item.kind == "explain":
                cell.set_activatable(False)
                cell.set_selectable(False)
                if column_index == 0:
                    text = ("Ets el 7è a la cua de pere.k i fa 6 h que no avança. Podem buscar el mateix àlbum, "
                            "amb la mateixa qualitat, en algú que tingui lloc lliure.")
                    widget = label(text, "explain", wrap=True, margin_top=4, margin_bottom=8, margin_start=35)
                    widget.set_size_request(690, -1)
                    box.append(widget)
                    allow_overflow(box)
                elif column_index == 3:
                    buttons = Gtk.Box(spacing=8, margin_start=0)
                    buttons.append(button("Busca una altra font", "arrow-clockwise", "sd-rowbtn", spacing=6))
                    buttons.append(button("Continua esperant", None, "sd-rowbtn"))
                    buttons.set_margin_start(74)
                    buttons.set_halign(Gtk.Align.START)
                    box.append(buttons)
                    allow_overflow(box)
                return

            muted = None   # la maqueta no apaga les files que falten: només l'estat va en gris
            if column_index == 0:
                icon_name = data.get("icon")
                box.set_margin_start(6)
                box.append(icon(icon_name, 12, "sd-t2") if icon_name else Gtk.Box(width_request=12))
                box.append(label(data["name"], muted or "sd-t0", ellipsize=Pango.EllipsizeMode.END, margin_start=2))
            elif column_index == 1:
                box.append(label(data["size"], muted or "sd-t0"))
            elif column_index == 2:
                fmt, rest, high = data["q"]
                if muted:
                    box.append(label(fmt, "sd-t0"))
                else:
                    widget = Gtk.Label(xalign=0)
                    fmt_class = "sd-accent" if high else "sd-t0"
                    widget.add_css_class(fmt_class)
                    widget.set_markup(f"{fmt}<span>{GLib.markup_escape_text(rest)}</span>")
                    box.append(widget)
            elif column_index == 3:
                text, css = data["st"]
                if data.get("warn"):
                    box.append(icon("warning", 12, "sd-warn"))
                box.append(label(text, css))
            elif column_index == 4:
                bar = Gtk.ProgressBar(fraction=data["p"], valign=Gtk.Align.CENTER, hexpand=True)
                box.append(bar)
            elif column_index == 5:
                box.append(label(data["sp"], "sd-t0" if data["sp"] != "—" else "sd-t2"))

        factory = Gtk.SignalListItemFactory()
        factory.connect("setup", setup)
        factory.connect("bind", bind)
        return factory

    for index, (title, width) in enumerate(COLUMNS):
        column = Gtk.ColumnViewColumn(title=title, factory=make_cell(index), resizable=True, expand=index == 0)
        if width:
            column.set_fixed_width(width)
        view.append_column(column)

    def header_setup(_f, header):
        header.set_child(Gtk.Box())

    def header_bind(_f, header):
        holder = header.get_child()
        while holder.get_first_child():
            holder.remove(holder.get_first_child())
        content = album_header(header.get_item().album)
        content.set_hexpand(True)
        holder.append(content)

    header_factory = Gtk.SignalListItemFactory()
    header_factory.connect("setup", header_setup)
    header_factory.connect("bind", header_bind)
    view.set_header_factory(header_factory)

    scrolled = Gtk.ScrolledWindow(child=view, vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
    return scrolled


def allow_overflow(widget):
    """Deixa que el contingut d'una cel·la passi per sobre de les del costat (la fila d'explicació)."""

    def on_map(*_args):
        parent = widget
        for _level in range(3):
            parent = parent.get_parent()
            if parent is None:
                break
            parent.set_overflow(Gtk.Overflow.VISIBLE)

    widget.connect("map", on_map) if os.environ.get("SD_OVERFLOW", "1") == "1" else None


def player():
    bar = Gtk.Box(spacing=12)
    bar.add_css_class("sd-player")
    pause = Gtk.Button(child=icon("pause-filled"), valign=Gtk.Align.CENTER)
    pause.add_css_class("sd-play")
    bar.append(pause)
    texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER, margin_start=4)
    texts.set_size_request(230, -1)
    texts.append(label("Metronomic Underground", "sd-t00", "sd-small", "sd-strong"))
    texts.append(label("Stereolab · Emperor Tomato Ketchup · FLAC", "sd-t2", "sd-small",
                       ellipsize=Pango.EllipsizeMode.END, max_width_chars=30))
    bar.append(texts)
    bar.append(label("2:58", "sd-t2", "sd-small", xalign=1, width_request=30))
    position = Gtk.Scale(adjustment=Gtk.Adjustment(value=38, upper=100), hexpand=True, valign=Gtk.Align.CENTER)
    bar.append(position)
    bar.append(label("7:41", "sd-t2", "sd-small", width_request=30))
    bar.append(icon("speaker-2", 16, "sd-t0", margin=8))
    volume = Gtk.Scale(adjustment=Gtk.Adjustment(value=70, upper=100), valign=Gtk.Align.CENTER)
    volume.set_size_request(76, -1)
    bar.append(volume)
    sep = Gtk.Box(valign=Gtk.Align.CENTER)
    sep.add_css_class("vsep")
    bar.append(sep)
    for name in ("open", "dismiss"):
        widget = Gtk.Button(child=icon(name, 16, "sd-t0"), valign=Gtk.Align.CENTER)
        widget.add_css_class("sd-icon")
        bar.append(widget)
    return bar


def statusbar():
    bar = Gtk.Box(spacing=16)
    bar.add_css_class("sd-statusbar")
    dot = Gtk.Box(valign=Gtk.Align.CENTER)
    dot.add_css_class("sd-dot")
    dot.add_css_class("sd-online")
    me = Gtk.Box(spacing=4)
    me.append(dot)
    me.append(label("Connectat"))
    bar.append(me)
    bar.append(label("Comparteixes 4.212 fitxers (38 amb candau) · mínim per baixar-te: 10 fitxers"))
    bar.append(Gtk.Box(hexpand=True))
    for name, text in (("arrow-download", "1,2 MB/s"), ("arrow-upload", "310 kB/s")):
        speed = Gtk.Box(spacing=4)
        speed.append(icon(name, 12))
        speed.append(label(text))
        bar.append(speed)
    return bar


def main():
    light = "--clar" in sys.argv
    ACCENT[0] = sdtheme.adjust_accent(
        sdtheme.ACCENTS.get(os.environ.get("SOULDIGGER_ACCENT", "turquesa"), "#2a9d8f"), dark=not light)
    Adw.init()
    Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.FORCE_LIGHT if light else Adw.ColorScheme.FORCE_DARK)

    display = Gdk.Display.get_default()
    Gtk.IconTheme.get_for_display(display).add_search_path(os.path.join(HERE, "icons"))

    provider = Gtk.CssProvider()
    with open(CSS_THEME, encoding="utf-8") as file_handle:
        provider.load_from_string(file_handle.read() + sdtheme.get_css(
            os.environ.get("SOULDIGGER_ACCENT", sdtheme.DEFAULT_ACCENT),
            os.environ.get("SOULDIGGER_FONT_SIZE", sdtheme.DEFAULT_FONT_SIZE)) + CSS)
    provider.props.prefers_color_scheme = Gtk.InterfaceColorScheme.LIGHT if light else Gtk.InterfaceColorScheme.DARK
    Gtk.StyleContext.add_provider_for_display(display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

    window = Gtk.Window(title="Souldigger", default_width=1100, default_height=660, decorated=False)
    root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
    root.add_css_class("sd-main")
    root.append(titlebar())
    root.append(tabs())
    root.append(subheader())

    card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, margin_start=12, margin_end=12, margin_bottom=12,
                   overflow=Gtk.Overflow.HIDDEN)
    card.add_css_class("sd-card")
    card.append(filters())
    card.append(build_list())
    root.append(card)
    root.append(player())
    root.append(statusbar())
    window.set_child(root)
    window.present()

    loop = GLib.MainLoop()
    window.connect("close-request", lambda *_a: loop.quit())
    loop.run()


if __name__ == "__main__":
    main()
