# Prova: aspecte Windows 11 amb GTK (Souldigger)

Branca de proves. No és per fusionar tal com està.

- `pynicotine/gtkgui/css/style_souldigger.css`: el design system passat a CSS de GTK
  (colors, lletres, pestanyes, botons, interruptors, llistes, menús, diàlegs).
  Es carrega sol amb GTK 4.16 o més nou. Per desactivar-lo: `SOULDIGGER_THEME=0`.
- `pynicotine/gtkgui/widgets/theme.py`: fa que el CSS sàpiga si el programa està en mode fosc
  (`@media (prefers-color-scheme: dark)`, GTK 4.20+).
- `pynicotine/gtkgui/widgets/treeview.py`: marca el contenidor de cada llista (GTK no admet `:has()`)
  i treu el text de dins de la barra de progrés.
- `proves/gtk-win11/demo.py`: finestra de prova amb Configuració (icones animades per peces amb
  `Gtk.Svg`, interruptors) i una llista moderna (`Gtk.ColumnView`).
- `cadenat.svg`, `campana.svg`: icones animades (estat 0 = repòs, estat 1 = ratolí a sobre).

Provat amb GTK 4.24.1 i libadwaita 1.10 (Linux, Xvfb). La compilació de Windows del fork fa servir
GTK 4 i libadwaita de MSYS2 (4.24.x el desembre de 2026).

## Transferències copiada de la maqueta

`transferencies.py` reprodueix la pantalla de Transferències del tauler B-Win11 amb GTK de veritat:
barra de títol, pestanyes, barra d'ordres, filtres, llista amb capçaleres d'àlbum (Gtk.ColumnView amb
seccions), fila d'explicació, reproductor i barra d'estat. Dades inventades. `--clar` per al mode clar.
Icones: Fluent UI System Icons (MIT, Microsoft), a `icons/`.

## Tema complet

- `pynicotine/gtkgui/css/style_souldigger.css`: tot el design system en CSS de GTK (fitxes de color en clar
  i fosc, lletres, botons, pestanyes, categories, menús, llistes, xips, interruptors, desplegables, camps,
  progrés, lliscadors, flyouts, diàlegs, avisos, franges i moviment), amb els 6 estats de la fitxa W-Components.
- `pynicotine/gtkgui/widgets/sdtheme.py`: genera l'accent (12 colors ajustats sols a 4,5:1) i la mida de lletra.
  Per provar-ho: `SOULDIGGER_ACCENT=cirera SOULDIGGER_FONT_SIZE=gran`.
- `mostrari.py`: la fitxa d'estats (15 peces × 6 estats) i la resta de peces, pintades pel tema.
