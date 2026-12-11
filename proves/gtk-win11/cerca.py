# SPDX-FileCopyrightText: 2026 Souldigger
# SPDX-License-Identifier: GPL-3.0-or-later

"""PROVA: la pantalla de Cerca de la maqueta (W-Cerca), copiada peça per peça amb GTK 4.

No forma part del programa: les dades són inventades i els botons no fan res.
Fa servir les mateixes peces que transferencies.py (barra de títol, pestanyes, barra d'estat) i el tema.

Execució: python3 proves/gtk-win11/cerca.py [--clar]
"""

import os
import sys

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gdk, Gio, GLib, GObject, Gtk, Pango  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", ".."))

import transferencies as tr  # noqa: E402
from pynicotine.gtkgui.widgets import sdtheme  # noqa: E402

# Amplades de la maqueta: 22 + 1fr | 70 | 160 | 160 | 110
COLUMNS = (("Fitxer", 528), ("Mida", 70), ("Qualitat", 160), ("Cua · velocitat", 160), ("", 110), ("", 20))
# L'última, buida, fa el marge de 12 px de la dreta de la maqueta

CSS = """
columnview > header > button:first-child { padding-left: 35px; }
.searchtab { min-height: 24px; padding: 0 12px; border-radius: 4px; box-shadow: inset 0 0 0 1px var(--sd-l1);
    background-color: transparent; color: var(--sd-t2); }
.searchtab.on { background-color: var(--sd-sel); color: var(--sd-t00); box-shadow: inset 0 0 0 1px var(--sd-l3); }
.searchtab.plain { color: var(--sd-t0); }
.vsep4 { min-width: 1px; min-height: 16px; margin: 0 4px; background-color: var(--sd-l4); }
.vsep3 { min-width: 1px; min-height: 16px; margin: 0 2px; background-color: var(--sd-l3); }
.scope { min-height: 32px; padding: 0 12px; background-color: var(--sd-card); box-shadow: inset 0 0 0 1px var(--sd-l2); }
.bigsearch { min-height: 32px; padding: 0 8px 0 12px; border-radius: 4px; background-color: var(--sd-card);
    box-shadow: inset 0 0 0 1px var(--sd-l2), inset 0 -2px var(--sd-accent); }
.bigsearch label { color: var(--sd-t0); }
.filtersbtn { min-height: 32px; padding: 0 12px; background-color: var(--sd-card); box-shadow: inset 0 0 0 1px var(--sd-l2); }
button.searchbtn { min-height: 32px; padding: 0 16px; font-weight: 600; }
button.wishbtn { min-height: 24px; padding: 0 12px; font-size: var(--sd-fs-small); background-color: transparent;
    box-shadow: inset 0 0 0 1px var(--sd-l3); }
.tag { padding: 0 7px; border-radius: 4px; box-shadow: inset 0 0 0 1px var(--sd-l3); color: var(--sd-t2); }
.tag.better { box-shadow: inset 0 0 0 1px var(--sd-accent); color: var(--sd-accent); }
button.askbtn { min-height: 18px; padding: 0 8px; font-size: var(--sd-fs-small); background-color: transparent;
    color: var(--sd-accent); box-shadow: inset 0 0 0 1px var(--sd-accent); }
button.dlbtn { min-height: 20px; padding: 0 8px; font-size: var(--sd-fs-small); background-color: var(--sd-row2);
    box-shadow: inset 0 0 0 1px var(--sd-l3); }
.newpill { min-height: 22px; padding: 0 12px; border-radius: 11px; background-color: var(--sd-accent);
    color: var(--sd-onA); box-shadow: var(--sd-e1); font-size: var(--sd-fs-small); }
.vetat { opacity: 0.6; }
.strong600 { font-weight: 600; }
columnview > header > button.nosep { background-image: none; }
"""


class Item(GObject.Object):
    group = GObject.Property(type=str)

    def __init__(self, group, **data):
        super().__init__(group=group)
        self.data = data


GROUPS = {
    "1": dict(user="vinil_bcn", cc="ES", sd=True, path="D:\\Música\\Stereolab\\1997 - Dots and Loops [FLAC]",
              shares="12.480 fitxers"),
    "2": dict(user="pere.k", cc="ES", path="E:\\Inèdits\\Stereolab - Dots and Loops (sessions)", shares="1.204 fitxers"),
    "3": dict(user="laia_m", cc="ES", sd=True, path="/Users/laia/Music/mp3/Stereolab/Dots and Loops",
              shares="512 fitxers"),
    "4": dict(user="dj_ghost77", cc="US", vet=True, path="C:\\Rips\\Stereolab - Dots And Loops", shares="214 fitxers"),
}

FILES = [
    Item("1", n="01 - Brakhage.flac", s="38 MB", q="FLAC 16 bits · 44,1 kHz", c="Lliure · 1,4 MB/s", have=True),
    Item("1", n="02 - Miss Modular.flac", s="29 MB", q="FLAC 16 bits · 44,1 kHz", c="Lliure · 1,4 MB/s", have=True),
    Item("1", n="03 - The Flower Called Nowhere.flac", s="31 MB", q="FLAC 16 bits · 44,1 kHz", c="Lliure · 1,4 MB/s",
         better=True, hover=True),
    Item("2", n="Brakhage (demo).flac", s="44 MB", q="FLAC 24 bits · 48 kHz", c="2 a la cua · 600 kB/s", locked=True),
    Item("2", n="Prisoner of Mars (alt).flac", s="36 MB", q="FLAC 24 bits · 48 kHz", c="2 a la cua · 600 kB/s",
         locked=True),
    Item("3", n="01 Brakhage.mp3", s="13 MB", q="MP3 320 kbps", c="5 a la cua · 220 kB/s"),
    Item("3", n="02 Miss Modular.mp3", s="10 MB", q="MP3 320 kbps", c="5 a la cua · 220 kB/s"),
    Item("4", n="01 - Brakhage.mp3", s="9 MB", q="MP3 256 kbps", c="Lliure · 90 kB/s", vet=True),
]

label, icon = tr.label, tr.icon


def boxed(*children, spacing=8, css=None, **kwargs):
    box = Gtk.Box(spacing=spacing, **kwargs)
    for child in children:
        box.append(child)
    if css:
        for css_class in css.split():
            box.add_css_class(css_class)
    return box


def sep(css):
    widget = Gtk.Box(valign=Gtk.Align.CENTER)
    widget.add_css_class(css)
    return widget


def search_tabs():
    bar = Gtk.Box(spacing=8)
    for name, text, count in (("star", "Desitjos", "2"), ("compass-northwest", "Descobreix", "3")):
        child = boxed(icon(name, 12, "sd-accent"), label(text),
                      label(count, "sd-badge", xalign=0.5, valign=Gtk.Align.CENTER))
        widget = Gtk.Button(child=child)
        widget.add_css_class("searchtab")
        widget.add_css_class("plain")
        bar.append(widget)
    bar.append(sep("vsep4"))
    for index, (text, count) in enumerate((("stereolab dots and loops", "214"), ("broadcast tender buttons", "96"),
                                           ("boards of canada", "1,2k"))):
        child = boxed(label(text), label(count, "sd-t3"), icon("dismiss", 12, "sd-t3"))
        widget = Gtk.Button(child=child)
        widget.add_css_class("searchtab")
        if index == 0:
            widget.add_css_class("on")
        bar.append(widget)
    plus = Gtk.Button(child=icon("add", 16, "sd-t2"))
    plus.add_css_class("sd-icon")
    plus.add_css_class("flat")
    bar.append(plus)
    return bar


def search_row():
    bar = Gtk.Box(spacing=8)
    scope = Gtk.Button(child=boxed(icon("globe", 16, "sd-t0"), label("Tothom"), icon("chevron-down", 12, "sd-t2")))
    scope.add_css_class("scope")
    bar.append(scope)
    entry = boxed(icon("search", 16, "sd-t2"), label("stereolab dots and loops", hexpand=True),
                  css="bigsearch", hexpand=True)
    info = Gtk.Button(child=icon("info", 16, "sd-t2"), valign=Gtk.Align.CENTER)
    info.add_css_class("sd-rowbtn")
    info.add_css_class("flat")
    entry.append(info)
    bar.append(entry)
    filters = Gtk.Button(child=boxed(icon("filter", 16), label("Filtres"),
                                     label("2", "sd-badge", xalign=0.5, valign=Gtk.Align.CENTER)))
    filters.add_css_class("filtersbtn")
    bar.append(filters)
    go = Gtk.Button(label="Cerca")
    go.add_css_class("sd-primary")
    go.add_css_class("searchbtn")
    bar.append(go)
    return bar


def chips_row():
    bar = Gtk.Box(spacing=8)
    for text in ("FLAC", "MP3 320", "Lloc lliure a la cua", "Amaga el que ja tinc", "FLAC 24 bits"):
        chip = Gtk.ToggleButton(label=text, valign=Gtk.Align.CENTER)
        chip.add_css_class("sd-chip")
        bar.append(chip)
    bar.append(Gtk.Box(hexpand=True))
    bar.append(label("214 resultats · 38 usuaris", "sd-t2", "sd-small"))
    bar.append(sep("vsep3"))
    wish = Gtk.Button(child=boxed(icon("star-add", 16), label("Desa com a desig")), valign=Gtk.Align.CENTER)
    wish.add_css_class("wishbtn")
    bar.append(wish)
    return bar


def group_header(group_id):
    group = GROUPS[group_id]
    box = Gtk.Box(spacing=8)
    box.append(icon("folder", 16, "sd-t0"))
    box.append(label(group["user"], "sd-t00", "strong600"))
    box.append(label(group["cc"], "sd-t3", margin_start=4))
    if group.get("sd"):
        box.append(Gtk.Image.new_from_paintable(tr.souldigger_mark(12)))
    if group.get("vet"):
        box.append(label("l'has vetat", "tag", "sd-small"))
    box.append(label(group["path"], "sd-t2", ellipsize=Pango.EllipsizeMode.END))
    box.append(Gtk.Box(hexpand=True))
    box.append(label("comparteix " + group["shares"], "sd-t2", margin_end=88))
    if group.get("vet"):
        box.add_css_class("vetat")
    return box


def make_cell(column_index):
    def setup(_f, cell):
        cell.set_child(Gtk.Box(spacing=8))

    def bind(_f, cell):
        item = cell.get_item()
        box = cell.get_child()
        while box.get_first_child():
            box.remove(box.get_first_child())
        data = item.data
        if data.get("vet"):
            box.add_css_class("vetat")
        if data.get("hover"):
            def on_map(widget):
                row = widget.get_parent().get_parent()
                row.set_state_flags(Gtk.StateFlags.PRELIGHT, False)
            box.connect("map", on_map)

        if column_index == 0:
            box.set_margin_start(6)
            box.append(icon("lock-closed", 12, "sd-accent") if data.get("locked") else Gtk.Box(width_request=12))
            box.append(label(data["n"], "sd-t2" if data.get("have") else "sd-t0", ellipsize=Pango.EllipsizeMode.END,
                             margin_start=2))
            if data.get("have"):
                box.append(label("ja el tens", "tag", "sd-small", valign=Gtk.Align.CENTER))
            if data.get("better"):
                box.append(boxed(icon("arrow-up", 12), label("millor qualitat"), spacing=4, css="tag better sd-small",
                                 valign=Gtk.Align.CENTER))
        elif column_index == 1:
            box.append(label(data["s"], "sd-t2"))
        elif column_index == 2:
            box.append(label(data["q"], "sd-t0"))
        elif column_index == 3:
            box.append(label(data["c"], "sd-t2"))
        elif column_index == 4:
            if data.get("locked"):
                ask = Gtk.Button(label="Demana accés", valign=Gtk.Align.CENTER)
                ask.add_css_class("askbtn")
                box.append(ask)
            elif data.get("hover"):
                dl = Gtk.Button(child=boxed(icon("arrow-download", 12), label("Baixa"), spacing=4),
                                valign=Gtk.Align.CENTER)
                dl.add_css_class("dlbtn")
                box.append(dl)

    factory = Gtk.SignalListItemFactory()
    factory.connect("setup", setup)
    factory.connect("bind", bind)
    return factory


def build_list():
    store = Gio.ListStore(item_type=Item)
    for item in FILES:
        store.append(item)
    sorter = Gtk.StringSorter(expression=Gtk.PropertyExpression.new(Item, None, "group"))
    model = Gtk.SortListModel(model=store, section_sorter=sorter)
    selection = Gtk.NoSelection(model=model)
    view = Gtk.ColumnView(model=selection, reorderable=False)

    for index, (title, width) in enumerate(COLUMNS):
        column = Gtk.ColumnViewColumn(title=title, factory=make_cell(index), resizable=True, expand=index == 0)
        column.set_fixed_width(width)
        view.append_column(column)

    def header_setup(_f, header):
        header.set_child(Gtk.Box())

    def header_bind(_f, header):
        holder = header.get_child()
        while holder.get_first_child():
            holder.remove(holder.get_first_child())
        content = group_header(header.get_item().group)
        content.set_hexpand(True)
        holder.append(content)

    header_factory = Gtk.SignalListItemFactory()
    header_factory.connect("setup", header_setup)
    header_factory.connect("bind", header_bind)
    view.set_header_factory(header_factory)

    # Capçaleres especials: «Qualitat ⓘ» i «Cua · velocitat ↓» (ordenada, en color normal)
    scrolled = Gtk.ScrolledWindow(child=view, vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
    overlay = Gtk.Overlay(child=scrolled)
    pill = boxed(icon("arrow-up", 12), label("Mostra 23 resultats nous"), spacing=8, css="newpill",
                 halign=Gtk.Align.START, valign=Gtk.Align.START, margin_start=359, margin_top=1)
    overlay.add_overlay(pill)
    return overlay, view


def decorate_headers(view):
    """Hi posa la ⓘ de Qualitat i la fletxa d'ordre a «Cua · velocitat», com la maqueta."""

    header = view.get_first_child()
    buttons = []
    child = header.get_first_child() if header else None
    while child:
        buttons.append(child)
        child = child.get_next_sibling()
    for button in buttons:
        box = button.get_first_child()
        title = box.get_first_child() if box else None
        text = title.get_label() if isinstance(title, Gtk.Label) else ""
        if not text:
            button.add_css_class("nosep")
        if text == "Qualitat":
            box.append(icon("info", 12, "sd-t3"))
        elif text == "Cua · velocitat":
            title.add_css_class("sd-t0")
            box.append(icon("arrow-down", 12, "sd-accent"))


def main():
    light = "--clar" in sys.argv
    tr.ACCENT[0] = sdtheme.adjust_accent(
        sdtheme.ACCENTS.get(os.environ.get("SOULDIGGER_ACCENT", "turquesa"), "#2a9d8f"), dark=not light)
    Adw.init()
    Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.FORCE_LIGHT if light else Adw.ColorScheme.FORCE_DARK)
    display = Gdk.Display.get_default()
    Gtk.IconTheme.get_for_display(display).add_search_path(os.path.join(HERE, "icons"))
    provider = Gtk.CssProvider()
    with open(tr.CSS_THEME, encoding="utf-8") as file_handle:
        provider.load_from_string(file_handle.read() + sdtheme.get_css(
            os.environ.get("SOULDIGGER_ACCENT", sdtheme.DEFAULT_ACCENT),
            os.environ.get("SOULDIGGER_FONT_SIZE", sdtheme.DEFAULT_FONT_SIZE)) + tr.CSS + CSS)
    provider.props.prefers_color_scheme = Gtk.InterfaceColorScheme.LIGHT if light else Gtk.InterfaceColorScheme.DARK
    Gtk.StyleContext.add_provider_for_display(display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

    window = Gtk.Window(title="Souldigger", default_width=1100, default_height=660, decorated=False)
    root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
    root.add_css_class("sd-main")
    root.append(tr.titlebar())
    root.append(tr.tabs("Cerca"))
    body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin_start=12, margin_end=12, margin_bottom=12,
                   margin_top=12, vexpand=True)
    body.append(search_tabs())
    body.append(search_row())
    body.append(chips_row())
    card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, overflow=Gtk.Overflow.HIDDEN, vexpand=True)
    card.add_css_class("sd-card")
    overlay, view = build_list()
    card.append(overlay)
    body.append(card)
    root.append(body)
    root.append(tr.statusbar())
    window.set_child(root)
    window.present()
    GLib.timeout_add(300, lambda: decorate_headers(view) and False)

    loop = GLib.MainLoop()
    window.connect("close-request", lambda *_a: loop.quit())
    loop.run()


if __name__ == "__main__":
    main()
