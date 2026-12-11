# SPDX-FileCopyrightText: 2026 Souldigger
# SPDX-License-Identifier: GPL-3.0-or-later

"""PROVA: què es pot fer amb GTK 4.24 + libadwaita de l'aspecte «B amb toc Windows 11».

No forma part del programa. Mostra, en una sola finestra:
- Configuració: barra lateral de 240 px amb icones animades per peces (Gtk.Svg, GTK 4.22+),
  targetes d'opcions amb interruptors WinUI.
- Baixades: llista moderna (Gtk.ColumnView) amb capçaleres d'àlbum de 28 px, files de 24 px,
  píndola d'accent a la fila seleccionada i barra de progrés WinUI (fil d'1 px + indicador de 3 px).

Execució: python3 proves/gtk-win11/demo.py [--clar] [--hover-candau] [--hover-campana]
"""

import os
import sys

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gdk, Gio, GLib, GObject, Gtk  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
CSS_THEME = os.path.join(HERE, "..", "..", "pynicotine", "gtkgui", "css", "style_souldigger.css")

DEMO_CSS = """
.sd-sidebar { background: var(--sd-win); padding: 8px; }
.sd-sidebar row { min-height: 36px; border-radius: 4px; padding: 0 12px; color: var(--sd-t0); background: none; }
.sd-sidebar row:hover { background-color: var(--sd-hover); }
.sd-sidebar row:selected {
    background-color: var(--sd-hover);
    background-image: linear-gradient(var(--sd-accent), var(--sd-accent));
    background-size: 3px 16px; background-position: left center; background-repeat: no-repeat;
    color: var(--sd-t00);
}
.sd-content { background: var(--sd-win); }
.sd-title { font-size: 20px; font-weight: 600; color: var(--sd-t00); }
.sd-subtitle { font-size: 14px; font-weight: 600; color: var(--sd-t00); }
.sd-card { background: var(--sd-card); border: 1px solid var(--sd-l2); border-radius: 4px; padding: 12px 16px; min-height: 44px; }
.sd-desc { font-size: 12px; color: var(--sd-t2); }

/* Llista moderna: cada fila és un giny de veritat */
columnview { background: var(--sd-card); font-size: 12px; }
columnview > header > button { min-height: 24px; padding: 0 8px; font-size: 12px; font-weight: normal; color: var(--sd-t3); background: none; box-shadow: inset 0 -1px var(--sd-l2); border-radius: 0; }
columnview > listview > row { min-height: 24px; padding: 0; border-radius: 4px; margin: 0 4px; }
columnview > listview > row > cell { padding: 0 8px; }
columnview > listview > row:hover { background-color: var(--sd-hover); }
columnview > listview > row:selected {
    background-color: var(--sd-hover);
    background-image: linear-gradient(var(--sd-accent), var(--sd-accent));
    background-size: 3px 16px; background-position: left center; background-repeat: no-repeat;
    color: var(--sd-t00);
}
.sd-album { min-height: 28px; color: var(--sd-t00); }
.sd-file { color: var(--sd-t0); }
.sd-dim { color: var(--sd-t2); }
.sd-hi { color: var(--sd-accent); }
.sd-warn { color: var(--sd-warn); }

/* Barra de progrés WinUI: fil d'1 px i indicador de 3 px, cantonades de 2 px */
progressbar.sd-progress > trough {
    min-height: 3px; min-width: 80px; border: none; box-shadow: none; background-color: transparent;
    background-image: linear-gradient(var(--sd-l4), var(--sd-l4)); background-size: 100% 1px;
    background-position: center; background-repeat: no-repeat;
}
progressbar.sd-progress > trough > progress { min-height: 3px; background-color: var(--sd-accent); border-radius: 2px; border: none; }
"""

ROWS = [
    ("album", "Can — Tago Mago", "vinylhunter · FLAC · 24 bits · 96 kHz", "", "2 de 5 · 41 %", 0.41),
    ("file", "01 - Paperhouse.flac", "41,8 MB", "FLAC 24 bits · 96 kHz", "Fet · FLAC comprovat", 1.0),
    ("file", "02 - Mushroom.flac", "38,2 MB", "FLAC 24 bits · 96 kHz", "Baixant", 0.64),
    ("file", "03 - Oh Yeah.flac", "52,7 MB", "FLAC 24 bits · 96 kHz", "A la cua · posició 2", 0.0),
    ("album", "Lee Perry — Super Ape", "dub_archive · MP3 · 320 kbps", "", "9 de 10 · en falta 1", 0.9),
    ("file", "01 - Zion's Blood.mp3", "9,8 MB", "MP3 320 kbps", "Fet", 1.0),
    ("file", "02 - Croaking Lizard.mp3", "10,1 MB", "MP3 320 kbps", "Fa 6 h que esperes", 0.0),
    ("album", "Pau Riba — Dioptria", "marta_bcn · FLAC · 16 bits · 44,1 kHz", "", "0 de 12 · 0 %", 0.0),
    ("file", "01 - Noia de porcellana.flac", "27,9 MB", "FLAC 16 bits · 44,1 kHz", "Desconnectat", 0.0),
]


class Row(GObject.Object):
    def __init__(self, kind, name, size, quality, status, progress):
        super().__init__()
        self.kind, self.name, self.size, self.quality, self.status, self.progress = (
            kind, name, size, quality, status, progress)


def load_svg_icon(filename, widget):
    with open(os.path.join(HERE, filename), "rb") as file_handle:
        svg = Gtk.Svg.new_from_bytes(GLib.Bytes.new(file_handle.read()))

    def on_realize(*_args):
        svg.set_frame_clock(widget.get_frame_clock())
        svg.play()

    widget.connect("realize", on_realize)
    widget.set_from_paintable(svg)

    # Només en passar el ratolí (D-208/D-209); la icona torna sola en sortir
    motion = Gtk.EventControllerMotion()
    motion.connect("enter", lambda *_a: svg.set_state(1))
    motion.connect("leave", lambda *_a: svg.set_state(0))
    return svg, motion


def build_sidebar(window):
    listbox = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
    listbox.add_css_class("sd-sidebar")
    listbox.set_size_request(240, -1)
    window.svgs = {}

    for key, icon_file, label in (
        ("general", None, "General"),
        ("candau", "cadenat.svg", "Comparticions i candaus"),
        ("campana", "campana.svg", "Notificacions"),
        ("baixades", None, "Baixades"),
    ):
        box = Gtk.Box(spacing=12)

        if icon_file:
            picture = Gtk.Image(pixel_size=16)
            svg, motion = load_svg_icon(icon_file, picture)
            window.svgs[key] = svg
            box.append(picture)
        else:
            image = Gtk.Image(icon_name="emblem-system-symbolic" if key == "general" else "folder-download-symbolic",
                              pixel_size=16)
            box.append(image)
            motion = None

        box.append(Gtk.Label(label=label, xalign=0))
        row = Gtk.ListBoxRow(child=box)

        if motion:
            row.add_controller(motion)

        listbox.append(row)

    listbox.select_row(listbox.get_row_at_index(1))
    return listbox


def setting_card(title, desc, active):
    box = Gtk.Box(spacing=12)
    box.add_css_class("sd-card")
    texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True, valign=Gtk.Align.CENTER)
    texts.append(Gtk.Label(label=title, xalign=0))
    label = Gtk.Label(label=desc, xalign=0, wrap=True)
    label.add_css_class("sd-desc")
    texts.append(label)
    box.append(texts)
    box.append(Gtk.Switch(active=active, valign=Gtk.Align.CENTER))
    return box


def build_list():
    store = Gio.ListStore(item_type=Row)
    for data in ROWS:
        store.append(Row(*data))

    selection = Gtk.SingleSelection(model=store, selected=2)
    view = Gtk.ColumnView(model=selection, show_row_separators=False, show_column_separators=False)

    def add_text_column(title, attr, expand=False, width=None):
        factory = Gtk.SignalListItemFactory()

        def setup(_f, item):
            item.set_child(Gtk.Label(xalign=0, ellipsize=3))

        def bind(_f, item):
            row = item.get_item()
            label = item.get_child()
            label.set_label(getattr(row, attr))
            for css_class in ("sd-album", "sd-file", "sd-dim", "sd-hi", "sd-warn"):
                label.remove_css_class(css_class)
            label.add_css_class("sd-album" if row.kind == "album" else "sd-file")
            if attr == "quality" and "24 bits" in row.quality:
                label.add_css_class("sd-hi")
            elif attr in ("size", "quality") or (attr == "status" and row.kind == "album"):
                label.add_css_class("sd-dim")
            if attr == "status" and "esperes" in row.status:
                label.add_css_class("sd-warn")

        factory.connect("setup", setup)
        factory.connect("bind", bind)
        column = Gtk.ColumnViewColumn(title=title, factory=factory, expand=expand, resizable=True)
        if width:
            column.set_fixed_width(width)
        view.append_column(column)

    add_text_column("Fitxer", "name", expand=True)
    add_text_column("Mida", "size", width=80)
    add_text_column("Qualitat", "quality", width=170)
    add_text_column("Estat", "status", width=170)

    factory = Gtk.SignalListItemFactory()
    factory.connect("setup", lambda _f, item: item.set_child(
        Gtk.ProgressBar(css_classes=["sd-progress"], valign=Gtk.Align.CENTER)))
    factory.connect("bind", lambda _f, item: item.get_child().set_fraction(item.get_item().progress))
    view.append_column(Gtk.ColumnViewColumn(title="Progrés", factory=factory, fixed_width=120))

    frame = Gtk.ScrolledWindow(child=view, vexpand=True)
    frame.add_css_class("sd-list-card")
    return frame


def main():
    light = "--clar" in sys.argv
    Adw.init()
    style_manager = Adw.StyleManager.get_default()
    style_manager.set_color_scheme(Adw.ColorScheme.FORCE_LIGHT if light else Adw.ColorScheme.FORCE_DARK)

    provider = Gtk.CssProvider()
    with open(CSS_THEME, encoding="utf-8") as file_handle:
        provider.load_from_string(file_handle.read() + DEMO_CSS)
    provider.props.prefers_color_scheme = (
        Gtk.InterfaceColorScheme.LIGHT if light else Gtk.InterfaceColorScheme.DARK)
    Gtk.StyleContext.add_provider_for_display(
        Gdk.Display.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

    window = Gtk.Window(title="Souldigger · prova GTK", default_width=1100, default_height=640)
    root = Gtk.Box()
    root.append(build_sidebar(window))

    content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, hexpand=True)
    content.add_css_class("sd-content")
    content.set_margin_top(16)
    content.set_margin_end(16)

    title = Gtk.Label(label="Comparticions i candaus", xalign=0)
    title.add_css_class("sd-title")
    content.append(title)
    content.append(setting_card("Comparteix amb candau per defecte",
                                "Les carpetes noves es comparteixen tancades fins que hi donis accés.", True))
    content.append(setting_card("Avisa'm quan algú demani accés",
                                "Surt a la campana i, si vols, com a avís de Windows.", False))

    buttons = Gtk.Box(spacing=8, margin_top=8)
    primary = Gtk.Button(label="Desa")
    primary.add_css_class("suggested-action")
    buttons.append(primary)
    buttons.append(Gtk.Button(label="Cancel·la"))
    disabled = Gtk.Button(label="Desactivat", sensitive=False)
    buttons.append(disabled)
    entry = Gtk.SearchEntry(placeholder_text="Cerca a les baixades", hexpand=True)
    buttons.append(entry)
    content.append(buttons)

    subtitle = Gtk.Label(label="Baixades (llista moderna, Gtk.ColumnView)", xalign=0, margin_top=12)
    subtitle.add_css_class("sd-subtitle")
    content.append(subtitle)
    list_frame = build_list()
    list_frame.set_margin_start(0)
    content.append(list_frame)

    root.append(content)
    window.set_child(root)
    window.present()

    loop = GLib.MainLoop()
    window.connect("close-request", lambda *_a: loop.quit())
    loop.run()


if __name__ == "__main__":
    main()
