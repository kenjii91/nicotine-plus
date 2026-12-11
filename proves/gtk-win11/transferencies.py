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
CSS_THEME = os.path.join(HERE, "..", "..", "pynicotine", "gtkgui", "css", "style_souldigger.css")

# Amplades de columna de la maqueta (px)
COLUMNS = (("Fitxer", 450), ("Mida", 70), ("Qualitat", 168), ("Estat", 169), ("Progrés", 120), ("Velocitat", 95))

CSS = """
:root { --sd-row2: #f9f9f9; --sd-sel: #ececec; --sd-status: #f0f0f0; --sd-ok: #0f7b0f; }
@media (prefers-color-scheme: dark) {
    :root { --sd-row2: #323232; --sd-sel: #393939; --sd-status: #2e2e2e; --sd-ok: #6ccb5f; }
}
window.sd { background: var(--sd-win); color: var(--sd-t0); font-size: 14px; }
.t00 { color: var(--sd-t00); } .t0 { color: var(--sd-t0); } .t2 { color: var(--sd-t2); } .t3 { color: var(--sd-t3); }
.acc { color: var(--sd-accent); } .warn { color: var(--sd-warn); } .okc { color: var(--sd-ok); }
.small { font-size: 12px; } .semi { font-weight: 600; }

/* Barra de títol */
.titlebar { min-height: 38px; padding-left: 16px; }
.beta { background: var(--sd-accent); color: var(--sd-onA); font-size: 12px; font-weight: 600; border-radius: 4px; padding: 0 6px; min-height: 18px; }
.winbtn { min-width: 46px; min-height: 38px; border-radius: 0; padding: 0; background: none; }
.winbtn:hover { background-color: var(--sd-hover); }
.winbtn image { -gtk-icon-size: 10px; }

/* Pestanyes principals */
.tabs { min-height: 38px; padding: 0 8px; box-shadow: inset 0 -1px var(--sd-l2); }
.tab { min-height: 38px; padding: 0 12px; border-radius: 4px; background: none; color: var(--sd-t2); font-size: 13px; }
.tab:hover { background-color: var(--sd-hover); color: var(--sd-t0); }
.tab.on { color: var(--sd-t00); font-weight: 600;
    background-image: linear-gradient(var(--sd-accent), var(--sd-accent)); background-size: 16px 3px;
    background-position: center bottom; background-repeat: no-repeat; }
.tabsep { min-width: 1px; min-height: 16px; background: var(--sd-l3); margin: 11px 0; }
.badge { background: var(--sd-accent); color: var(--sd-onA); font-size: 12px; font-weight: 600; border-radius: 4px; min-width: 16px; min-height: 16px; padding: 0 3px; }
.iconbtn { min-width: 32px; min-height: 32px; padding: 0; background: none; border-radius: 4px; }
.iconbtn:hover { background-color: var(--sd-hover); }
.dot { min-width: 6px; min-height: 6px; border-radius: 3px; background: var(--sd-accent); }

/* Subpestanyes i barra d'ordres */
.subtab { padding: 0 2px; min-height: 32px; font-size: 13px; color: var(--sd-t2); background: none; }
.subtab.on { color: var(--sd-t00); font-weight: 600;
    background-image: linear-gradient(var(--sd-accent), var(--sd-accent)); background-size: 16px 3px;
    background-position: left bottom; background-repeat: no-repeat; }
.cmd { min-height: 32px; padding: 0 6px; background: none; font-size: 13px; font-weight: normal; color: var(--sd-t0); }
.cmd:hover { background-color: var(--sd-hover); }

/* Targeta de la llista */
.card { background: var(--sd-card); border: 1px solid var(--sd-l2); border-radius: 8px; }
.filters { min-height: 40px; padding: 0 12px; }
.chip { min-height: 24px; padding: 0 10px; border-radius: 12px; border: 1px solid var(--sd-l3); background: none; font-size: 12px; font-weight: normal; color: var(--sd-t0); }
.chip.on { border-color: var(--sd-accent); background-color: var(--sd-tint); color: var(--sd-t00); }
.listsearch { min-height: 26px; min-width: 240px; border-radius: 4px; border: 1px solid var(--sd-l2); background: var(--sd-win); padding: 0 4px 0 8px; font-size: 12px; box-shadow: none; }
.kbd { font-size: 11px; color: var(--sd-t2); border: 1px solid var(--sd-l3); border-radius: 3px; padding: 0 4px; }

columnview.sdlist { background: var(--sd-card); font-size: 12px; }
columnview.sdlist > header { background: var(--sd-row2); box-shadow: inset 0 -1px var(--sd-l2), inset 0 1px var(--sd-l2); }
columnview.sdlist > header > button { min-height: 24px; padding: 0 8px; background: none; border-radius: 0; font-size: 13px; font-weight: normal; color: var(--sd-t2); box-shadow: inset -1px 0 var(--sd-l2); }
columnview.sdlist > header > button:last-child { box-shadow: none; }
columnview.sdlist > listview { background: var(--sd-card); }
columnview.sdlist > listview > row { min-height: 25px; padding: 0; border-radius: 0; }
columnview.sdlist > listview > row > cell { padding: 0 8px; }
columnview.sdlist > listview > row:hover { background-color: var(--sd-hover); }
columnview.sdlist > listview > row:selected { background-color: var(--sd-sel);
    background-image: linear-gradient(var(--sd-accent), var(--sd-accent)); background-size: 3px 14px;
    background-position: 2px center; background-repeat: no-repeat; color: inherit; }
columnview.sdlist > listview > header { min-height: 28px; font-weight: normal; font-size: 12px; background: var(--sd-row2); padding: 0 8px 0 12px;
    box-shadow: inset 0 1px var(--sd-l2), inset 0 -1px var(--sd-l2); }
.mark { min-width: 11px; min-height: 11px; }
.pill { min-height: 22px; padding: 0 10px; border-radius: 11px; border: 1px solid var(--sd-accent); color: var(--sd-accent); background: none; font-size: 12px; font-weight: normal; }
.hbtn { min-height: 24px; padding: 0 8px; border-radius: 4px; background: none; font-size: 12px; font-weight: normal; color: var(--sd-t0); }
.hbtn:hover { background-color: var(--sd-hover); }
.rowbtn { min-height: 24px; min-width: 24px; padding: 0; border-radius: 4px; background: none; }
.explain { font-size: 12px; color: var(--sd-t2); }

/* Progrés WinUI: fil d'1 px i indicador de 3 px */
progressbar.wp > trough { min-height: 3px; min-width: 60px; border: none; box-shadow: none; background-color: transparent;
    background-image: linear-gradient(var(--sd-l4), var(--sd-l4)); background-size: 100% 1px; background-position: center; background-repeat: no-repeat; }
progressbar.wp > trough > progress { min-height: 3px; background-color: var(--sd-accent); border-radius: 2px; border: none; }

/* Reproductor i barra d'estat */
.player { min-height: 44px; background: var(--sd-card); box-shadow: inset 0 1px var(--sd-l2); padding: 0 12px; }
.playbtn { min-width: 32px; min-height: 32px; border-radius: 16px; padding: 0; background: var(--sd-accent); color: var(--sd-onA); }
scale.sd { padding: 0; }
scale.sd > trough { min-height: 4px; border-radius: 2px; background: var(--sd-l4); }
scale.sd > trough > highlight { background: var(--sd-accent); border-radius: 2px; }
scale.sd > trough > slider { min-width: 12px; min-height: 12px; margin: -6px; border-radius: 10px; background: var(--sd-accent);
    border: 4px solid var(--sd-card); box-shadow: 0 0 0 1px var(--sd-l3); }
.statusbar { min-height: 24px; background: var(--sd-status); box-shadow: inset 0 1px var(--sd-l2); padding: 0 16px; font-size: 12px; }
.okdot { min-width: 7px; min-height: 7px; border-radius: 4px; background: var(--sd-ok); }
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
         st=("Fet · FLAC comprovat", "t2"), p=1.0, sp="—", icon="play"),
    Item("1", name="02 - An Eagle in Your Mind.flac", size="41,8 MB", q=("FLAC", " 24 bits · 96 kHz", True),
         st=("Baixant", "t00"), p=0.66, sp="1,2 MB/s", sel=True),
    Item("1", name="03 - The Color of the Fire.flac", size="12,0 MB", q=("FLAC", " 24 bits · 96 kHz", True),
         st=("A la cua · posició 2", "t0"), p=0.0, sp="—"),
    Item("2", name="01 - I Found the F.mp3", size="6,2 MB", q=("MP3", " 320 kbps", False),
         st=("Fa 6 h que esperes", "warn"), p=0.0, sp="—"),
    Item("2", kind="explain"),
    Item("3", name="02 - Sour Times.mp3", size="9,8 MB", q=("MP3", " ~245 kbps · VBR", False),
         st=("Fet", "t2"), p=1.0, sp="—", icon="play"),
    Item("3", name="03 - Strangers.mp3", size="—", q=("—", "", False), st=("Falta · no era a la carpeta", "t3"),
         p=0.0, sp="—", dim=True),
    Item("3", name="10 - Biscuit.mp3", size="—", q=("—", "", False), st=("Falta · no era a la carpeta", "t3"),
         p=0.0, sp="—", dim=True),
    Item("4", name="04 - Metronomic Underground.flac", size="58,2 MB", q=("FLAC", " 16 bits · 44,1 kHz", False),
         st=("Fet · FLAC comprovat", "t2"), p=1.0, sp="—", icon="speaker-2"),
    Item("4", name="05 - Cybele's Reverie.flac", size="27,9 MB", q=("FLAC", " 16 bits · 44,1 kHz", False),
         st=("FLAC sospitós", "warn"), p=1.0, sp="—", icon="play", warn=True),
]


def icon(name, size=16, css=None):
    image = Gtk.Image(icon_name=f"sd-{name}-symbolic", pixel_size=size)
    if css:
        image.add_css_class(css)
    return image


def label(text, *css, xalign=0, **kwargs):
    widget = Gtk.Label(label=text, xalign=xalign, **kwargs)
    for css_class in css:
        widget.add_css_class(css_class)
    return widget


def button(text=None, icon_name=None, css="cmd", spacing=8):
    box = Gtk.Box(spacing=spacing)
    if icon_name:
        box.append(icon(icon_name))
    if text:
        box.append(Gtk.Label(label=text))
    widget = Gtk.Button(child=box)
    widget.add_css_class(css)
    return widget


def titlebar():
    bar = Gtk.Box(spacing=8)
    bar.add_css_class("titlebar")
    logo = Gtk.Image.new_from_paintable(souldigger_mark(16))
    bar.append(logo)
    bar.append(label("Souldigger", "t00", "semi", margin_start=4))
    beta = label("BETA", "beta", valign=Gtk.Align.CENTER)
    bar.append(beta)
    bar.append(Gtk.Box(hexpand=True))
    for name in ("subtract", "maximize", "dismiss"):
        widget = Gtk.Button(child=icon(name, 10))
        widget.add_css_class("winbtn")
        bar.append(widget)
    return bar


def souldigger_mark(size):
    svg = (f"<svg xmlns='http://www.w3.org/2000/svg' width='{size}' height='{size}' viewBox='0 0 16 16'>"
           "<circle cx='8' cy='8' r='6.4' fill='none' stroke='#35a295' stroke-width='1.6'/>"
           "<circle cx='8' cy='8' r='2.6' fill='#35a295'/></svg>")
    return Gtk.Svg.new_from_bytes(GLib.Bytes.new(svg.encode().replace(b"#35a295", ACCENT[0].encode())))


def tabs():
    bar = Gtk.Box(spacing=0)
    bar.add_css_class("tabs")
    entries = (("search", "Cerca", None), ("arrow-swap", "Transferències", None), ("chat", "Xat", "3"),
               ("folder", "Navega", None), ("people", "Usuaris", None), ("lock-closed", "Les meves comparticions", None))
    for index, (icon_name, text, count) in enumerate(entries):
        if index:
            sep = Gtk.Box()
            sep.add_css_class("tabsep")
            bar.append(sep)
        box = Gtk.Box(spacing=8)
        box.append(icon(icon_name))
        box.append(Gtk.Label(label=text))
        if count:
            box.append(label(count, "badge", xalign=0.5, valign=Gtk.Align.CENTER))
        widget = Gtk.Button(child=box)
        widget.add_css_class("tab")
        if text == "Transferències":
            widget.add_css_class("on")
        bar.append(widget)
    bar.append(Gtk.Box(hexpand=True))
    bell = Gtk.Overlay(child=icon("alert"))
    dot = Gtk.Box(halign=Gtk.Align.END, valign=Gtk.Align.START)
    dot.add_css_class("dot")
    bell.add_overlay(dot)
    for child in (bell, icon("weather-sunny"), icon("settings"), icon("more-horizontal")):
        widget = Gtk.Button(child=child, valign=Gtk.Align.CENTER)
        widget.add_css_class("iconbtn")
        bar.append(widget)
    return bar


def subheader():
    bar = Gtk.Box(spacing=20, margin_start=24, margin_end=8, margin_top=8, margin_bottom=8)
    for text, count, on in (("Baixades", "7", True), ("Pujades", "6", False)):
        box = Gtk.Box(spacing=4)
        box.append(Gtk.Label(label=text))
        box.append(label(count, "t2", "small" if not on else "t2"))
        widget = Gtk.Button(child=box)
        widget.add_css_class("subtab")
        if on:
            widget.add_css_class("on")
        bar.append(widget)
    bar.append(label("3 àlbums · 1,2 MB/s", "t2", valign=Gtk.Align.CENTER))
    bar.append(Gtk.Box(hexpand=True))
    commands = Gtk.Box(spacing=2)
    for icon_name, text in (("play", "Reprèn"), ("pause", "Pausa"), ("arrow-clockwise", "Torna a provar"),
                            ("folder-open", "Obre la carpeta"), ("delete", "Treu"), ("broom", "Neteja les acabades")):
        commands.append(button(text, icon_name, spacing=6))
    bar.append(commands)
    return bar


def filters():
    bar = Gtk.Box(spacing=8)
    bar.add_css_class("filters")
    bar.append(label("Mostra", "t2", "small", margin_end=4))
    for text, count, on in (("Tot", "4", True), ("Per escoltar", "2", False), ("Àlbums incomplets", "1", False)):
        box = Gtk.Box(spacing=4)
        box.append(Gtk.Label(label=text))
        box.append(label(count, "t2"))
        chip = Gtk.Button(child=box, valign=Gtk.Align.CENTER)
        chip.add_css_class("chip")
        if on:
            chip.add_css_class("on")
        bar.append(chip)
    bar.append(Gtk.Box(hexpand=True))
    search = Gtk.Box(spacing=8, valign=Gtk.Align.CENTER)
    search.add_css_class("listsearch")
    search.append(icon("search", 16, "t2"))
    search.append(label("Cerca a les baixades", "t2", hexpand=True))
    search.append(label("Ctrl+F", "kbd", valign=Gtk.Align.CENTER))
    bar.append(search)
    return bar


def album_header(album_id):
    album = ALBUMS[album_id]
    box = Gtk.Box(spacing=6)
    box.append(icon("chevron-down", 12, "t2"))
    box.append(label(album["title"], "t00", margin_start=4, ellipsize=Pango.EllipsizeMode.END))
    box.append(label(album["user"], "t2", margin_start=4))
    box.append(label("ES", "t3"))
    if album.get("mark"):
        box.append(Gtk.Image.new_from_paintable(souldigger_mark(11)))
    fmt = label("· " + album["fmt"] if not album.get("mark") else album["fmt"], "t2")
    box.append(fmt)
    box.append(icon("info", 12, "t2"))
    if album.get("warn"):
        warn = Gtk.Box(spacing=4, margin_start=8)
        warn.append(icon("warning", 12, "warn"))
        warn.append(label(album["warn"], "warn"))
        box.append(warn)
    box.append(Gtk.Box(hexpand=True))
    status = label(album["status"], "t0")
    box.append(status)
    if album.get("extra"):
        box.append(label(album["extra"], "t2"))
    if album.get("button"):
        box.append(button(album["button"], "search", "hbtn", spacing=6))
    if album.get("listen"):
        box.append(button("Per escoltar", "headphones", "pill", spacing=6))
    bar = Gtk.ProgressBar(fraction=album["progress"], valign=Gtk.Align.CENTER, margin_start=8)
    bar.set_size_request(90, -1)
    bar.add_css_class("wp")
    box.append(bar)
    more = Gtk.Button(child=icon("more-horizontal", 16, "t0"), margin_start=8)
    more.add_css_class("rowbtn")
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
    view.add_css_class("sdlist")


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
                    widget = label(text, "explain", wrap=True, margin_top=4, margin_bottom=8, margin_start=14)
                    widget.set_size_request(660, -1)
                    box.append(widget)
                    allow_overflow(box)
                elif column_index == 3:
                    buttons = Gtk.Box(spacing=8, margin_start=0)
                    buttons.append(button("Busca una altra font", "arrow-clockwise", "hbtn", spacing=6))
                    buttons.append(button("Continua esperant", None, "hbtn"))
                    buttons.set_size_request(370, -1)
                    buttons.set_margin_start(-4)
                    buttons.set_halign(Gtk.Align.END)
                    box.append(buttons)
                    allow_overflow(box)
                return

            muted = "t3" if data.get("dim") else None
            if column_index == 0:
                icon_name = data.get("icon")
                box.append(icon(icon_name, 12, "t2") if icon_name else Gtk.Box(width_request=12))
                box.append(label(data["name"], muted or "t0", ellipsize=Pango.EllipsizeMode.END, margin_start=2))
            elif column_index == 1:
                box.append(label(data["size"], muted or "t0"))
            elif column_index == 2:
                fmt, rest, high = data["q"]
                if muted:
                    box.append(label(fmt, "t3"))
                else:
                    widget = Gtk.Label(xalign=0)
                    fmt_class = "acc" if high else "t0"
                    widget.add_css_class(fmt_class)
                    widget.set_markup(f"{fmt}<span>{GLib.markup_escape_text(rest)}</span>")
                    box.append(widget)
            elif column_index == 3:
                text, css = data["st"]
                if data.get("warn"):
                    box.append(icon("warning", 12, "warn"))
                box.append(label(text, css))
            elif column_index == 4:
                bar = Gtk.ProgressBar(fraction=data["p"], valign=Gtk.Align.CENTER, hexpand=True)
                bar.add_css_class("wp")
                box.append(bar)
            elif column_index == 5:
                box.append(label(data["sp"], "t0" if data["sp"] != "—" else "t2"))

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
    bar.add_css_class("player")
    pause = Gtk.Button(child=icon("pause"), valign=Gtk.Align.CENTER)
    pause.add_css_class("playbtn")
    bar.append(pause)
    texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER, margin_start=4)
    texts.set_size_request(220, -1)
    texts.append(label("Metronomic Underground", "t00", "small", "semi"))
    texts.append(label("Stereolab · Emperor Tomato Ketchup · FLAC", "t2", "small",
                       ellipsize=Pango.EllipsizeMode.END, max_width_chars=30))
    bar.append(texts)
    bar.append(label("2:58", "t2", "small"))
    position = Gtk.Scale(adjustment=Gtk.Adjustment(value=38, upper=100), hexpand=True, valign=Gtk.Align.CENTER)
    position.add_css_class("sd")
    bar.append(position)
    bar.append(label("7:41", "t2", "small"))
    bar.append(icon("speaker-2", 16, "t0"))
    volume = Gtk.Scale(adjustment=Gtk.Adjustment(value=70, upper=100), valign=Gtk.Align.CENTER)
    volume.set_size_request(76, -1)
    volume.add_css_class("sd")
    bar.append(volume)
    for name in ("open", "dismiss"):
        widget = Gtk.Button(child=icon(name, 16, "t0"), valign=Gtk.Align.CENTER)
        widget.add_css_class("iconbtn")
        bar.append(widget)
    return bar


def statusbar():
    bar = Gtk.Box(spacing=6)
    bar.add_css_class("statusbar")
    dot = Gtk.Box(valign=Gtk.Align.CENTER)
    dot.add_css_class("okdot")
    bar.append(dot)
    bar.append(label("Connectat", "t0"))
    bar.append(label("Comparteixes 4.212 fitxers (38 amb candau) · mínim per baixar-te: 10 fitxers", "t2",
                     margin_start=10))
    bar.append(Gtk.Box(hexpand=True))
    bar.append(icon("arrow-download", 12, "t2"))
    bar.append(label("1,2 MB/s", "t2", margin_end=16))
    bar.append(icon("arrow-upload", 12, "t2"))
    bar.append(label("310 kB/s", "t2"))
    return bar


def main():
    light = "--clar" in sys.argv
    if light:
        ACCENT[0] = "#228175"
    Adw.init()
    Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.FORCE_LIGHT if light else Adw.ColorScheme.FORCE_DARK)

    display = Gdk.Display.get_default()
    Gtk.IconTheme.get_for_display(display).add_search_path(os.path.join(HERE, "icons"))

    provider = Gtk.CssProvider()
    with open(CSS_THEME, encoding="utf-8") as file_handle:
        provider.load_from_string(file_handle.read() + CSS)
    provider.props.prefers_color_scheme = Gtk.InterfaceColorScheme.LIGHT if light else Gtk.InterfaceColorScheme.DARK
    Gtk.StyleContext.add_provider_for_display(display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

    window = Gtk.Window(title="Souldigger", default_width=1100, default_height=660, decorated=False)
    window.add_css_class("sd")
    root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
    root.append(titlebar())
    root.append(tabs())
    root.append(subheader())

    card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, margin_start=13, margin_end=13, margin_bottom=12,
                   overflow=Gtk.Overflow.HIDDEN)
    card.add_css_class("card")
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
