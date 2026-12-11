# SPDX-FileCopyrightText: 2026 Souldigger
# SPDX-License-Identifier: GPL-3.0-or-later

"""PROVA: mostrari del tema de Souldigger fet amb GTK 4 de veritat.

Part 1: la «Fitxa d'estats dels components» (W-Components): 15 peces × 6 estats.
        Els estats es forcen amb set_state_flags(), que és el mateix que fa GTK quan
        hi passes el ratolí, prems, tries o hi arribes amb el tabulador.
Part 2: la resta de peces: progrés, lliscador, insígnies, punts, franges, avís amb «Desfés»,
        diàleg, accents i mides de lletra.

Execució: python3 proves/gtk-win11/mostrari.py [--clar] [--part2] [--accent NOM] [--mida petita|normal|gran]
"""

import os
import sys

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gdk, GLib, Gtk  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..", "..")
sys.path.insert(0, ROOT)

from pynicotine.gtkgui.widgets import sdtheme  # noqa: E402

CSS_THEME = os.path.join(ROOT, "pynicotine", "gtkgui", "css", "style_souldigger.css")

CSS = """
window.mostrari { background-color: var(--sd-win); }
.panel { background-color: var(--sd-card); border: 1px solid var(--sd-l2); border-radius: 8px; padding: 16px 24px; }
.rowname { font-weight: 600; color: var(--sd-t00); }
.rowdesc { color: var(--sd-t2); font-size: var(--sd-fs-small); }
.colhead { color: var(--sd-t2); }
.rule { min-height: 1px; background-color: var(--sd-l1); }
.swatch { min-width: 22px; min-height: 22px; border-radius: 11px; }
.dialog-demo { min-width: 320px; }
"""

STATES = ("Repòs", "Ratolí a sobre", "Premut", "Seleccionat / actiu", "Focus (teclat)", "Desactivat")
HOVER, PRESSED, SELECTED, FOCUS, DISABLED = range(1, 6)


def icon(name, size=16):
    return Gtk.Image(icon_name=f"sd-{name}-symbolic", pixel_size=size)


def label(text, *css, **kwargs):
    widget = Gtk.Label(label=text, xalign=kwargs.pop("xalign", 0), **kwargs)
    for css_class in css:
        widget.add_css_class(css_class)
    return widget


def content(text=None, icon_name=None, accel=None, spacing=8):
    box = Gtk.Box(spacing=spacing)
    if icon_name:
        box.append(icon(icon_name))
    if text:
        box.append(Gtk.Label(label=text, hexpand=bool(accel), xalign=0))
    if accel:
        box.append(label(accel, "sd-accel"))
    return box


def apply_state(widget, state, target=None):
    """Força l'estat a la peça. «target» és el giny que rep l'estat, si no és el mateix."""

    target = target or widget
    if state == HOVER:
        target.set_state_flags(Gtk.StateFlags.PRELIGHT, False)
    elif state == PRESSED:
        target.set_state_flags(Gtk.StateFlags.PRELIGHT | Gtk.StateFlags.ACTIVE, False)
    elif state == FOCUS:
        target.set_state_flags(Gtk.StateFlags.FOCUSED | Gtk.StateFlags.FOCUS_VISIBLE | Gtk.StateFlags.FOCUS_WITHIN,
                               False)
    elif state == DISABLED:
        widget.set_sensitive(False)
    return widget


def not_applicable(text="no aplica"):
    return label(text, "sd-t3", "sd-small", xalign=0.5, halign=Gtk.Align.CENTER)


# Cada peça: (nom, descripció, funció que la crea per a un estat)

def make_button(state):
    if state == SELECTED:
        return not_applicable()
    return apply_state(Gtk.Button(label="Cancel·la", halign=Gtk.Align.CENTER), state)


def make_primary(state):
    if state == SELECTED:
        return not_applicable()
    widget = Gtk.Button(child=content("Baixa", "arrow-download"), halign=Gtk.Align.CENTER)
    widget.add_css_class("sd-primary")
    return apply_state(widget, state)


def make_icon_button(state):
    widget = Gtk.ToggleButton(child=icon("alert"), halign=Gtk.Align.CENTER, active=state == SELECTED)
    widget.add_css_class("sd-icon")
    return apply_state(widget, state)


def make_command(state):
    widget = Gtk.ToggleButton(child=content("Reprèn", "arrow-clockwise", spacing=6), halign=Gtk.Align.CENTER,
                              active=state == SELECTED)
    widget.add_css_class("sd-cmd")
    return apply_state(widget, state)


def make_tab(state):
    widget = Gtk.ToggleButton(child=content("Cerca", "search"), halign=Gtk.Align.CENTER, active=state == SELECTED)
    widget.add_css_class("sd-tab")
    return apply_state(widget, state)


def make_subtab(state):
    widget = Gtk.ToggleButton(label="Pujades", halign=Gtk.Align.CENTER, active=state == SELECTED)
    widget.add_css_class("sd-subtab")
    return apply_state(widget, state)


def make_category(state):
    listbox = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
    listbox.add_css_class("sd-nav")
    listbox.set_size_request(150, -1)
    row = Gtk.ListBoxRow(child=content("Pujades", "arrow-swap", spacing=12))
    listbox.append(row)
    if state == SELECTED:
        listbox.select_row(row)
    apply_state(listbox if state == DISABLED else row, state, row if state != DISABLED else None)
    return listbox


def make_menu_item(state):
    widget = Gtk.ToggleButton(child=content("Per nom", "folder", accel="Ctrl+1", spacing=12),
                              active=state == SELECTED)
    widget.add_css_class("sd-menuitem")
    widget.set_size_request(160, -1)
    return apply_state(widget, state)


def make_list_row(state):
    listbox = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
    listbox.add_css_class("sd-rows")
    listbox.set_size_request(150, -1)
    box = Gtk.Box(spacing=8)
    box.append(icon("music-note-2" if False else "play", 12))
    box.append(Gtk.Label(label="Aquarium", hexpand=True, xalign=0))
    box.append(label("FLAC", "sd-t2"))
    row = Gtk.ListBoxRow(child=box)
    listbox.append(row)
    if state == SELECTED:
        listbox.select_row(row)
    apply_state(listbox if state == DISABLED else row, state, row if state != DISABLED else None)
    return listbox


def make_chip(state):
    widget = Gtk.ToggleButton(label="MP3 320", halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER,
                              active=state == SELECTED)
    widget.add_css_class("sd-chip")
    return apply_state(widget, state)


def make_switch_off(state):
    if state == SELECTED:
        return not_applicable("= encès (fila de sota)")
    return apply_state(Gtk.Switch(halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER), state)


def make_switch_on(state):
    if state == SELECTED:
        return not_applicable("l'encès ja és l'estat")
    return apply_state(Gtk.Switch(active=True, halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER), state)


def make_dropdown(state):
    widget = Gtk.DropDown.new_from_strings(["Tothom", "Seguits", "Ningú"])
    widget.set_size_request(150, -1)
    widget.set_halign(Gtk.Align.CENTER)
    inner = widget.get_first_child()
    if state == SELECTED:
        inner.set_state_flags(Gtk.StateFlags.CHECKED, False)
    return apply_state(widget, state, inner if state not in (DISABLED,) else None)


def make_entry(state):
    if state == PRESSED:
        return not_applicable("en clicar, va a focus")
    if state == SELECTED:
        return not_applicable()
    widget = Gtk.SearchEntry(placeholder_text="Cerca…", halign=Gtk.Align.CENTER)
    widget.set_size_request(160, -1)
    if state == FOCUS:
        widget.set_text("Boards of")
    return apply_state(widget, state)


def make_link(state):
    if state == SELECTED:
        return not_applicable()
    widget = Gtk.Button(label="Canvia-ho", halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
    widget.add_css_class("sd-link")
    return apply_state(widget, state)


PIECES = (
    ("Botó", "Cancel·la, Obre la carpeta…", make_button),
    ("Botó principal", "un per pantalla com a molt", make_primary),
    ("Botó d'icona", "barra de dalt; actiu = obert", make_icon_button),
    ("Barra d'ordres", "icona + text, sense vora", make_command),
    ("Pestanya principal", "ratlleta d'accent", make_tab),
    ("Subpestanya", "Baixades / Pujades…", make_subtab),
    ("Categoria", "barra lateral de Config i Ajuda", make_category),
    ("Element de menú", "clic dret, …, flyouts", make_menu_item),
    ("Fila de llista", "llistes denses estil 2000", make_list_row),
    ("Xip de filtre", "filtres ràpids, Gènere…", make_chip),
    ("Interruptor apagat", "40×20 · dens: 32×16", make_switch_off),
    ("Interruptor encès", "", make_switch_on),
    ("Desplegable", "seleccionat = obert", make_dropdown),
    ("Camp de text", "focus = ratlla d'accent", make_entry),
    ("Enllaç", "dins d'un text o franja", make_link),
)


def part1(light):
    outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_top=24, margin_bottom=24,
                    margin_start=24, margin_end=24)
    outer.append(label("Fitxa d'estats dels components · GTK 4 de veritat", "sd-title"))
    outer.append(label("Les mateixes 15 peces i 6 estats que la fitxa de les maquetes, pintades pel tema "
                       "de Souldigger (style_souldigger.css).", "sd-t2"))

    panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
    panel.add_css_class("panel")
    title = Gtk.Box(spacing=12, margin_bottom=12)
    title.append(label("Mode clar" if light else "Mode fosc", "sd-subtitle"))
    title.append(label("fons #f3f3f3" if light else "fons #202020", "sd-t2", valign=Gtk.Align.CENTER))
    panel.append(title)

    grid = Gtk.Grid(column_spacing=12, row_spacing=0, column_homogeneous=False)
    grid.attach(Gtk.Box(width_request=200), 0, 0, 1, 1)
    for column, name in enumerate(STATES, start=1):
        head = label(name, "colhead", xalign=0.5, hexpand=True)
        head.set_size_request(150, 32)
        grid.attach(head, column, 0, 1, 1)

    for row, (name, description, factory) in enumerate(PIECES, start=1):
        names = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER, margin_top=6, margin_bottom=6)
        names.append(label(name, "rowname"))
        if description:
            names.append(label(description, "rowdesc"))
        grid.attach(names, 0, row * 2, 1, 1)
        for state in range(6):
            cell = Gtk.Box(halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
            cell.append(factory(state))
            grid.attach(cell, state + 1, row * 2, 1, 1)
        rule = Gtk.Box()
        rule.add_css_class("rule")
        grid.attach(rule, 0, row * 2 + 1, 7, 1)

    panel.append(grid)
    outer.append(panel)
    return outer


def part2(light, accent):
    outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16, margin_top=24, margin_bottom=24,
                    margin_start=24, margin_end=24)
    outer.append(label("La resta de peces del tema", "sd-title"))

    columns = Gtk.Box(spacing=16, homogeneous=True)
    left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
    left.add_css_class("panel")
    right = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
    right.add_css_class("panel")
    columns.append(left)
    columns.append(right)
    outer.append(columns)

    # Progrés, lliscador, insígnies, punts
    left.append(label("Progrés WinUI (fil d'1 px + indicador de 3 px)", "sd-strong"))
    for fraction, css in ((0.66, None), (0.35, "sd-paused"), (0.8, "sd-error"), (1.0, None)):
        bar = Gtk.ProgressBar(fraction=fraction)
        if css:
            bar.add_css_class(css)
        left.append(bar)
    left.append(label("Lliscador (reproductor i volum)", "sd-strong", margin_top=8))
    left.append(Gtk.Scale(adjustment=Gtk.Adjustment(value=38, upper=100)))
    left.append(label("Insígnies, tecles i punts d'estat", "sd-strong", margin_top=8))
    row = Gtk.Box(spacing=12)
    for text in ("BETA", "3", "12"):
        row.append(label(text, "sd-badge", xalign=0.5, valign=Gtk.Align.CENTER))
    row.append(label("Ctrl+F", "sd-kbd", valign=Gtk.Align.CENTER))
    for css, text in (("sd-online", "Connectat"), ("sd-absent", "Absent"), ("sd-offline", "Desconnectat")):
        dot = Gtk.Box(valign=Gtk.Align.CENTER)
        dot.add_css_class("sd-dot")
        dot.add_css_class(css)
        row.append(dot)
        row.append(label(text, "sd-small"))
    left.append(row)
    left.append(label("Interruptor dens (32×16) i pastilla d'àlbum", "sd-strong", margin_top=8))
    row = Gtk.Box(spacing=12)
    for active in (False, True):
        switch = Gtk.Switch(active=active, valign=Gtk.Align.CENTER)
        switch.add_css_class("sd-dense")
        row.append(switch)
    pill = Gtk.Button(child=content("Per escoltar", "headphones", spacing=6), valign=Gtk.Align.CENTER)
    pill.add_css_class("sd-pill")
    row.append(pill)
    left.append(row)

    # Franges, avís amb «Desfés», diàleg
    right.append(label("Franges d'estat", "sd-strong"))
    for css, icon_name, text in ((None, "info", "Sense connexió. Tornem a provar-ho d'aquí a 30 s."),
                                 ("sd-warning", "warning", "Queda poc espai al disc: 1,2 GB lliures.")):
        banner = Gtk.Box(spacing=8)
        banner.add_css_class("sd-banner")
        if css:
            banner.add_css_class(css)
        banner.append(icon(icon_name))
        banner.append(Gtk.Label(label=text, hexpand=True, xalign=0))
        link = Gtk.Button(label="Canvia-ho", valign=Gtk.Align.CENTER)
        link.add_css_class("sd-link")
        banner.append(link)
        right.append(banner)

    right.append(label("Avís temporal amb «Desfés» (uns 6 s)", "sd-strong", margin_top=8))
    toast = Gtk.Box(spacing=12, halign=Gtk.Align.START)
    toast.add_css_class("sd-toast")
    toast_text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER)
    toast_text.append(Gtk.Label(label="S'han tret 3 baixades acabades", xalign=0))
    timer = Gtk.ProgressBar(fraction=0.6)
    toast_text.append(timer)
    toast.append(toast_text)
    undo = Gtk.Button(label="Desfés", valign=Gtk.Align.CENTER)
    undo.add_css_class("sd-link")
    toast.append(undo)
    right.append(toast)

    right.append(label("Diàleg (opac, botó principal a l'esquerra)", "sd-strong", margin_top=8))
    dialog = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, halign=Gtk.Align.START)
    dialog.add_css_class("sd-dialog")
    dialog.add_css_class("dialog-demo")
    body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin_top=24, margin_start=24,
                   margin_end=24, margin_bottom=24)
    body.append(label("Vols vetar pere.k?", "sd-subtitle"))
    body.append(label("No podrà baixar res teu ni enviar-te missatges.", "sd-t2", wrap=True))
    dialog.append(body)
    footer = Gtk.Box(spacing=8, homogeneous=True)
    footer.add_css_class("sd-dialog-footer")
    veta = Gtk.Button(label="Veta")
    veta.add_css_class("sd-primary")
    footer.append(veta)
    footer.append(Gtk.Button(label="Cancel·la"))
    dialog.append(footer)
    right.append(dialog)

    # Accents i mides de lletra
    bottom = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
    bottom.add_css_class("panel")
    bottom.append(label("Els 12 accents, ajustats sols a 4,5:1 (" + ("clar" if light else "fosc") + ")", "sd-strong"))
    swatches = Gtk.Box(spacing=8)
    provider = Gtk.CssProvider()
    swatch_css = ""
    for name, color in sdtheme.ACCENTS.items():
        adjusted = sdtheme.adjust_accent(color, dark=not light)
        swatch_css += f".sw-{name} {{ background-color: {adjusted}; }}\n"
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        dot = Gtk.Box(halign=Gtk.Align.CENTER)
        dot.add_css_class("swatch")
        dot.add_css_class(f"sw-{name}")
        box.append(dot)
        text = name.replace("_", " ").replace("salvia", "sàlvia").capitalize()
        box.append(label(text, "sd-small", "sd-t2", xalign=0.5))
        box.append(label(adjusted, "sd-small", "sd-t3", xalign=0.5))
        box.set_size_request(78, -1)
        swatches.append(box)
    provider.load_from_string(swatch_css)
    Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), provider, 900)
    bottom.append(swatches)

    bottom.append(label("Escala de lletres (mida Normal)", "sd-strong", margin_top=8))
    scale = Gtk.Box(spacing=24)
    for css, text in (("sd-small", "Petit 12"), ("sd-list", "Llista 12"), ("sd-body", "Cos 14"),
                      ("sd-subtitle", "Subtítol 20"), ("sd-title", "Títol 28")):
        scale.append(label(text, css, valign=Gtk.Align.END))
    bottom.append(scale)
    outer.append(bottom)
    return outer


def main():
    light = "--clar" in sys.argv
    accent = sys.argv[sys.argv.index("--accent") + 1] if "--accent" in sys.argv else sdtheme.DEFAULT_ACCENT
    size = sys.argv[sys.argv.index("--mida") + 1] if "--mida" in sys.argv else sdtheme.DEFAULT_FONT_SIZE

    Adw.init()
    Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.FORCE_LIGHT if light else Adw.ColorScheme.FORCE_DARK)
    display = Gdk.Display.get_default()
    Gtk.IconTheme.get_for_display(display).add_search_path(os.path.join(HERE, "icons"))

    provider = Gtk.CssProvider()
    with open(CSS_THEME, encoding="utf-8") as file_handle:
        provider.load_from_string(file_handle.read() + sdtheme.get_css(accent, size) + CSS)
    provider.props.prefers_color_scheme = Gtk.InterfaceColorScheme.LIGHT if light else Gtk.InterfaceColorScheme.DARK
    Gtk.StyleContext.add_provider_for_display(display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

    window = Gtk.Window(title="Souldigger · mostrari", decorated=False)
    window.add_css_class("mostrari")
    window.set_child(part2(light, accent) if "--part2" in sys.argv else part1(light))
    window.present()

    loop = GLib.MainLoop()
    window.connect("close-request", lambda *_a: loop.quit())
    loop.run()


if __name__ == "__main__":
    main()
