# SPDX-FileCopyrightText: 2026 Nicotine+ Contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Souldigger: a list built on Gtk.ColumnView with the same interface as TreeView (D-211).

GtkTreeView can't do the selection pill, the 1 + 3 px progress, rows with buttons
inside or screen readers, and it's deprecated since GTK 4.10. This class keeps
TreeView's methods (add_row, get_row_value, set_row_values, iterators, select_row,
expand_row…), so that Transfers and Search can switch to it without rewriting them.

- An «iterator» is a Row object. Rows keep their values in a list, in column order.
- Trees: each row has a Gio.ListStore of children, shown with Gtk.TreeListModel.
- Sorting: Gtk.SortListModel with the column's sorter, then the default sort column.
"""

import time

from gi.repository import Gdk
from gi.repository import Gio
from gi.repository import GLib
from gi.repository import GObject
from gi.repository import Gtk
from gi.repository import Pango

from pynicotine.config import config
from pynicotine.gtkgui.widgets import clipboard
from pynicotine.gtkgui.widgets.accelerator import Accelerator
from pynicotine.gtkgui.widgets.theme import add_css_class
from pynicotine.gtkgui.widgets.theme import get_ui_scale
from pynicotine.gtkgui.widgets.treeview import TreeView
from pynicotine.utils import get_decimal_separator


class Row(GObject.Object):
    """One row of the list. Works as TreeView's «iterator»."""

    def __init__(self, values, parent=None):

        super().__init__()

        self.values = values
        self.parent = parent
        self.children = None
        self.cells = set()

    def __hash__(self):
        return id(self)

    def __eq__(self, other):
        return self is other


class _Cell:
    """The widgets of one cell while it's bound to a row."""

    __slots__ = ("view", "column_id", "column_data", "widget", "label", "expander", "row", "list_item", "end_image",
                 "tag_label", "button_image", "button_label")

    def __init__(self, view, column_id, column_data):

        self.view = view
        self.column_id = column_id
        self.column_data = column_data
        self.widget = None
        self.label = None
        self.expander = None
        self.row = None
        self.list_item = None
        self.end_image = None
        self.tag_label = None
        self.button_image = None
        self.button_label = None

    def update(self):

        row = self.row

        if row is None:
            return

        view = self.view
        column_data = self.column_data
        column_type = column_data["column_type"]
        target = self.label

        if column_type == "button":
            # Virtual column: the callback says what the button of this row is ("" = none)
            label, css_class, *icon_name = column_data["label_callback"](view, row)
            target.set_visible(bool(label or icon_name and icon_name[0]))

            if self.button_label.get_label() != label:
                self.button_label.set_label(label)

            self.button_label.set_visible(bool(label))

            # Optional icon before the text, e.g. the magnifier of «Find Missing»
            icon_name = icon_name[0] if icon_name else None
            self.button_image.set_visible(bool(icon_name))
            self.button_image.set_from_icon_name(icon_name)

            for other_class in column_data.get("css_classes", ()):
                if other_class != css_class:
                    target.remove_css_class(other_class)

            if css_class:
                target.add_css_class(css_class)

            value = None
        else:
            value = row.values[view.column_index[self.column_id]]

        if column_type in {"text", "number"}:
            text_callback = column_data.get("text_callback")

            if text_callback is not None:
                # Text made from several values of the row (the stored value stays as it is)
                value = text_callback(view, row)

            text = "" if value is None else str(value)

            if column_data.get("use_markup"):
                if target.get_label() != text:
                    target.set_markup(text)

            elif target.get_text() != text:
                target.set_text(text)

            underline_column = column_data.get("text_underline_column")
            weight_column = column_data.get("text_weight_column")

            if underline_column or weight_column:
                attributes = Pango.AttrList()

                if underline_column:
                    underline = row.values[view.column_index[underline_column]]

                    if underline:
                        attributes.insert(Pango.attr_underline_new(underline))

                if weight_column:
                    weight = row.values[view.column_index[weight_column]]

                    if weight:
                        attributes.insert(Pango.attr_weight_new(weight))

                target.set_attributes(attributes)

            if self.end_image is not None:
                # Small icon after the text, e.g. the lock of a locked folder
                end_icon_name = row.values[view.column_index[column_data["end_icon_column"]]]
                self.end_image.set_visible(bool(end_icon_name))
                self.end_image.set_from_icon_name(end_icon_name or None)

            if self.tag_label is not None:
                # Bordered pill after the text, e.g. «you have it» in search results
                tag_text, tag_class = column_data["tag_callback"](view, row)
                self.tag_label.set_visible(bool(tag_text))

                if tag_text and self.tag_label.get_label() != tag_text:
                    self.tag_label.set_label(tag_text)

                for other_class in column_data.get("tag_classes", ()):
                    if other_class != tag_class:
                        self.tag_label.remove_css_class(other_class)

                if tag_class:
                    self.tag_label.add_css_class(tag_class)

        elif column_type == "progress":
            fraction = max(min((value or 0) / 100, 1), 0)

            if target.get_fraction() != fraction:
                target.set_fraction(fraction)

        elif column_type == "icon":
            target.set_from_icon_name(value or None)

        elif column_type == "toggle":
            if target.get_active() != bool(value):
                target.set_active(bool(value))

        sensitive_column = column_data.get("sensitive_column")

        if sensitive_column:
            sensitive = row.values[view.column_index[sensitive_column]]
            self.widget.set_sensitive(True if sensitive is None else bool(sensitive))

        children = row.children
        is_group = view.has_tree and children is not None and children.get_n_items() > 0

        if self.expander is not None:
            self.expander.set_hide_expander(not is_group)

        if view.group_row_class:
            self._set_row_class(view.group_row_class, is_group)

    def _set_row_class(self, css_class, active):
        """Mark the cells of a whole row (e.g. an album row). Changing the row widget
        itself from a cell makes GTK crash, so the cells carry the style."""

        cell_widget = (self.expander or self.widget).get_parent()

        if cell_widget is None:
            return

        if active:
            cell_widget.add_css_class(css_class)
        else:
            cell_widget.remove_css_class(css_class)


def add_unselect_on_empty_click(scrolled_window, selection):
    """Click on the empty part of a list (below the rows, or beside them) to clear the selection,
    as in Windows lists. Ctrl or Shift + click keeps it, to add more rows."""

    def on_pressed(gesture, _num_press, pos_x, pos_y):

        state = gesture.get_current_event_state()

        if state & (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.SHIFT_MASK):
            return

        widget = scrolled_window.pick(pos_x, pos_y, Gtk.PickFlags.DEFAULT)

        while widget is not None and widget is not scrolled_window:
            if widget.get_css_name() in {"row", "header", "scrollbar", "button", "check"}:
                return

            widget = widget.get_parent()

        selection.unselect_all()

    gesture = Gtk.GestureClick(button=Gdk.BUTTON_PRIMARY)
    gesture.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
    gesture.connect("pressed", on_pressed)
    scrolled_window.add_controller(gesture)


class ColumnTreeView:

    RESORT_DELAY = 1

    def __init__(self, window, parent, columns, has_tree=False, multi_select=False,
                 persistent_sort=False, persistent_widths=True, name=None, secondary_name=None,
                 activate_row_callback=None, focus_in_callback=None, select_row_callback=None,
                 delete_accelerator_callback=None, search_entry=None, column_overrides=None):

        if column_overrides:
            columns = {column_id: {**column_data, **column_overrides.get(column_id, {})}
                       for column_id, column_data in columns.items()}

            # Extra columns that only show something (e.g. a button) and store no value
            for column_id, column_data in column_overrides.items():
                if column_data.get("virtual"):
                    columns[column_id] = column_data

        self.window = window
        self.multi_select = multi_select
        self.iterators = {}
        self.has_tree = has_tree
        self.column_index = {}
        self._columns = columns
        # Own key: columns saved by Nicotine+ (or imported from it) would bring back its
        # widths and hidden columns, e.g. the file type icons (PC test)
        self._widget_name = f"sd_{name}" if name else name
        self._secondary_name = secondary_name
        self._persistent_sort = persistent_sort
        self._persistent_widths = persistent_widths
        self._iterator_key_column = 0
        self._default_sort_column = None
        self._default_sort_descending = False
        self._view_columns = {}
        self._expander_column_id = None
        self._frozen = False
        self._resort_timer_id = None
        self._last_resort_time = 0
        self._activate_row_callback = activate_row_callback
        self._select_row_callback = select_row_callback
        self.group_row_class = None
        self.default_sort_callback = None
        self._search_entry = search_entry  # type-to-search is not supported yet
        self._column_menu = None
        self._column_popover = None

        for index, (column_id, column_data) in enumerate(columns.items()):
            if column_data.get("virtual"):
                continue

            self.column_index[column_id] = index

            if column_data.get("iterator_key"):
                self._iterator_key_column = index

            default_sort_type = column_data.get("default_sort_type")

            if default_sort_type:
                self._default_sort_column = index
                self._default_sort_descending = (default_sort_type == "descending")

        self.root_store = Gio.ListStore(item_type=Row)
        self.tree_model = Gtk.TreeListModel.new(
            self.root_store, passthrough=False, autoexpand=False, create_func=self._create_child_model)

        self.widget = Gtk.ColumnView(
            show_row_separators=False, show_column_separators=False, reorderable=True, hexpand=True, vexpand=True)
        self.widget.x_pos = None
        add_css_class(self.widget, "sd-columnview")

        self._create_columns()

        self._default_sorter = Gtk.CustomSorter.new(self._compare_default_rows)
        self._sorter = Gtk.MultiSorter()
        self._sorter.append(self.widget.get_sorter())
        self._sorter.append(self._default_sorter)
        self._row_sorter = Gtk.TreeListRowSorter.new(self._sorter)
        self.sort_model = Gtk.SortListModel(model=self.tree_model, sorter=self._row_sorter)

        # Optional filter on root rows (e.g. «Show: Incomplete Albums»); children follow their root row
        self._root_filter_callback = None
        self.hidden_rows = set()
        self._filter = Gtk.CustomFilter.new(self._filter_tree_row)
        self.view_model = Gtk.FilterListModel(model=self.sort_model, filter=self._filter)

        if multi_select:
            self.selection = Gtk.MultiSelection(model=self.view_model)

            # Drag the mouse over the rows to select several, as in SoulseekQt (Víctor, 12-12)
            self.widget.set_enable_rubberband(True)
        else:
            self.selection = Gtk.SingleSelection(model=self.view_model, autoselect=False, can_unselect=True)

        self.widget.set_model(self.selection)
        parent.set_child(self.widget)
        add_css_class(parent, "sd-list-card")

        # GTK keeps the view anchored to a row, so rows sorted in above it push the
        # list down. When the list was at the top, keep it there while rows arrive.
        self._keep_top_timer_id = None
        self._vadjustment = parent.get_vadjustment()
        self._vadjustment.connect("value-changed", self.on_vadjustment_changed)
        self.view_model.connect("items-changed", self.on_items_changed)

        # On Windows the list could stay empty after rows arrived, or after coming back to a tab,
        # until it was scrolled (PC test, 0.1.0b1). Anchor it again to the first row in those cases
        self._scroll_top_idle_id = None
        self.widget.connect("map", self.on_map)

        self.widget.connect("activate", self.on_activate)

        if select_row_callback:
            self.selection.connect("selection-changed", self.on_selection_changed)

        if focus_in_callback:
            focus_controller = Gtk.EventControllerFocus()
            focus_controller.connect("enter", self.on_focus_in, focus_in_callback)
            self.widget.add_controller(focus_controller)

        # Right click selects the row under the pointer, before the context menu opens
        click_controller = Gtk.GestureClick(button=Gdk.BUTTON_SECONDARY)
        click_controller.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        click_controller.connect("pressed", self.on_secondary_click)
        self.widget.add_controller(click_controller)
        self.widget.sd_select_row_at = self.select_row_at

        # A click on the empty space under the rows clears the selection, as in Windows (Víctor, 12-12)
        add_unselect_on_empty_click(parent, self.selection)

        Accelerator("<Primary>c", self.widget, self.on_copy_cell_data_accelerator)
        Accelerator("Left", self.widget, self.on_collapse_row_accelerator)
        Accelerator("Right", self.widget, self.on_expand_row_accelerator)

        if delete_accelerator_callback:
            Accelerator("Delete", self.widget, lambda *_args: delete_accelerator_callback(self))

        self._restore_sort()

    def destroy(self):

        if self._resort_timer_id is not None:
            GLib.source_remove(self._resort_timer_id)
            self._resort_timer_id = None

        if self._keep_top_timer_id is not None:
            GLib.source_remove(self._keep_top_timer_id)
            self._keep_top_timer_id = None

        if self._scroll_top_idle_id is not None:
            GLib.source_remove(self._scroll_top_idle_id)
            self._scroll_top_idle_id = None

        self.widget.set_model(None)
        if self._column_popover is not None:
            self._column_popover.unparent()
            self._column_popover = None

        self.iterators.clear()

    # Columns #

    def _create_columns(self):

        column_config = {}

        if self._widget_name:
            try:
                column_config = config.sections["columns"][self._widget_name][self._secondary_name]
            except KeyError:
                column_config = config.sections["columns"].get(self._widget_name, {})

        columns = {}

        for column_id, column_data in self._columns.items():
            title = column_data.get("title")

            if title is None:
                continue

            column_type = column_data["column_type"]

            if column_data.get("expander_column"):
                self._expander_column_id = column_id

            elif self._expander_column_id is None and column_type != "icon":
                self._expander_column_id = column_id

            factory = Gtk.SignalListItemFactory()
            factory.connect("setup", self.on_setup_cell, column_id, column_data)
            factory.connect("bind", self.on_bind_cell)
            factory.connect("unbind", self.on_unbind_cell)

            column = Gtk.ColumnViewColumn(title="" if column_data.get("hide_header") else title, factory=factory)
            properties = column_config.get(column_id, {}) if isinstance(column_config, dict) else {}
            width = column_data.get("width")

            if isinstance(width, int) and width > 0:
                # Amplades de la maqueta, a l'escala de Windows (D-295). Les desades ja hi són
                width = round(width * get_ui_scale())

            if self._persistent_widths and column_type != "icon":
                width = properties.get("width", width)

            if isinstance(width, int) and width > 0:
                column.set_fixed_width(width)

            column.set_resizable(column_type != "icon")
            column.set_expand(bool(column_data.get("expand_column")))
            column.set_visible(bool(properties.get("visible", column_data.get("default_visible", True))))
            column.set_id(column_id)

            if not column_data.get("virtual"):
                sort_index = self.column_index[column_data.get("sort_column", column_id)]
                column.set_sorter(Gtk.CustomSorter.new(self._compare_rows, sort_index))

            columns[column_id] = column

        # Restore the column order of the last session
        default_order = sorted(columns, key=lambda column_id: self._columns[column_id].get("position", 1000))

        for column_id in list(column_config) + default_order:
            column = columns.pop(column_id, None)

            if column is not None:
                self.widget.append_column(column)
                self._view_columns[column_id] = column

        self._create_column_menu()

        if any(column_data.get("header_info") for column_data in self._columns.values()):
            self.widget.connect("map", self._on_map_add_header_infos)

    def _on_map_add_header_infos(self, *_args):
        GLib.idle_add(self._add_header_infos)

    def _add_header_infos(self):
        """«Quality ⓘ» (W-Cerca): an info icon after the title, with its explanation on hover. GTK has no API for
        widgets in a column title, so it goes inside the title GTK makes; without it, the title stays as is."""

        header = self.widget.get_first_child()

        while header is not None and header.get_css_name() != "header":
            header = header.get_next_sibling()

        if header is None:
            return False

        visible_columns = [column for column in self.widget.get_columns() if column.get_visible()]
        title_widget = header.get_first_child()

        for column in visible_columns:
            if title_widget is None:
                break

            text = self._columns.get(column.get_id(), {}).get("header_info")
            title_box = title_widget.get_first_child()

            if text and title_box is not None and not getattr(title_widget, "sd_has_info", False):
                info_icon = Gtk.Image(icon_name="sd-info-symbolic", margin_start=4)
                add_css_class(info_icon, "sd-header-info")

                if isinstance(title_box, Gtk.Box):
                    title_label = title_box.get_first_child()
                    title_box.insert_child_after(info_icon, title_label)
                    title_widget.set_tooltip_text(text)
                    title_widget.sd_has_info = True

            title_widget = title_widget.get_next_sibling()

        return False

    def _show_column_menu(self, pos_x, pos_y):

        rectangle = Gdk.Rectangle()
        rectangle.x = int(pos_x)
        rectangle.y = int(pos_y)
        rectangle.width = rectangle.height = 1

        # Only parent the popover while it is shown: an extra child inside the
        # ColumnView makes GTK abort when the list grabs focus
        popover = Gtk.PopoverMenu(menu_model=self._column_menu, has_arrow=False, halign=Gtk.Align.START)
        popover.set_parent(self.widget)
        popover.set_pointing_to(rectangle)
        popover.connect("closed", self._on_column_menu_closed)
        self._column_popover = popover
        popover.popup()

    def _on_column_menu_closed(self, popover):
        GLib.idle_add(self._unparent_column_menu, popover)

    def _unparent_column_menu(self, popover):

        popover.unparent()

        if self._column_popover is popover:
            self._column_popover = None

        return False

    def _create_column_menu(self):

        action_group = Gio.SimpleActionGroup()
        menu = Gio.Menu()

        for column_id, column in self._view_columns.items():
            title = self._columns[column_id].get("title")

            if not title:
                continue

            action = Gio.SimpleAction.new_stateful(
                f"toggle-{column_id}", None, GLib.Variant.new_boolean(column.get_visible()))
            action.connect("change-state", self.on_toggle_column, column)
            action_group.add_action(action)
            menu.append(title, f"columns.toggle-{column_id}")

        self.widget.insert_action_group("columns", action_group)

        self._column_menu = menu
        self._column_popover = None

    def on_toggle_column(self, action, state, column):

        visible_columns = [i_column for i_column in self._view_columns.values() if i_column.get_visible()]

        if not state.get_boolean() and len(visible_columns) <= 1:
            # Keep at least one column
            return

        action.set_state(state)
        column.set_visible(state.get_boolean())

    def on_setup_cell(self, _factory, list_item, column_id, column_data):

        column_type = column_data["column_type"]
        cell = _Cell(self, column_id, column_data)

        if column_type in {"text", "number"}:
            label = Gtk.Label(
                xalign=1 if column_type == "number" else 0, ellipsize=Pango.EllipsizeMode.END,
                single_line_mode=True)

            if column_type == "number" or column_data.get("tabular"):
                add_css_class(label, "numeric")

            cell.label = cell.widget = label

            if column_data.get("start_icon") or column_data.get("end_icon_column") or column_data.get("tag_callback"):
                # «🗀 Name 🔒», as in the folder trees of the mockups
                box = Gtk.Box(spacing=8)

                if column_data.get("start_icon"):
                    start_image = Gtk.Image(icon_name=column_data["start_icon"])
                    add_css_class(start_image, "sd-cell-start-icon")
                    box.append(start_image)

                label.set_hexpand(False)
                box.append(label)

                if column_data.get("end_icon_column"):
                    cell.end_image = Gtk.Image(visible=False)
                    add_css_class(cell.end_image, "sd-cell-end-icon")
                    box.append(cell.end_image)

                if column_data.get("tag_callback"):
                    cell.tag_label = Gtk.Label(visible=False, valign=Gtk.Align.CENTER)
                    add_css_class(cell.tag_label, "sd-cell-tag")
                    box.append(cell.tag_label)

                cell.widget = box

        elif column_type == "progress":
            progress_bar = Gtk.ProgressBar(valign=Gtk.Align.CENTER, hexpand=True)
            cell.label = cell.widget = progress_bar

        elif column_type == "icon":
            cell.label = cell.widget = Gtk.Image()

        elif column_type == "button":
            button = Gtk.Button(halign=Gtk.Align.END, valign=Gtk.Align.CENTER)
            add_css_class(button, "sd-row-button")

            for css_class in column_data.get("css_classes", ()):
                add_css_class(button, css_class)

            button_box = Gtk.Box(spacing=6)
            cell.button_image = Gtk.Image(visible=False)
            cell.button_label = Gtk.Label()
            button_box.append(cell.button_image)
            button_box.append(cell.button_label)
            button.set_child(button_box)

            button.connect("clicked", self.on_cell_button_clicked, cell, column_data["click_callback"])
            cell.label = cell.widget = button

        elif column_type == "toggle":
            check_button = Gtk.CheckButton(halign=Gtk.Align.CENTER)
            check_button.connect("toggled", self.on_toggle_cell, cell, column_data["toggle_callback"])
            cell.label = cell.widget = check_button

        if self.has_tree and column_id == self._expander_column_id:
            cell.expander = Gtk.TreeExpander(child=cell.widget)
            list_item.set_child(cell.expander)
        else:
            list_item.set_child(cell.widget)

        if column_data.get("tooltip_callback") or column_type in {"text", "icon"}:
            cell.widget.set_has_tooltip(True)
            cell.widget.connect("query-tooltip", self.on_cell_tooltip, cell)

        cell.list_item = list_item
        list_item.sd_cell = cell
        cell.widget.sd_cell_ref = cell

        if cell.expander is not None:
            cell.expander.sd_cell_ref = cell

    def on_bind_cell(self, _factory, list_item):

        cell = list_item.sd_cell
        tree_row = list_item.get_item()
        row = tree_row.get_item()

        if cell.expander is not None:
            cell.expander.set_list_row(tree_row)

        cell.row = row
        row.cells.add(cell)
        cell.update()

    def on_unbind_cell(self, _factory, list_item):

        cell = list_item.sd_cell
        row = cell.row

        if row is not None:
            row.cells.discard(cell)

        cell.row = None

        if cell.expander is not None:
            cell.expander.set_list_row(None)

    def on_cell_button_clicked(self, _button, cell, callback):

        if cell.row is None:
            return

        if cell.column_data.get("pass_widget"):
            # E.g. «···», which opens the row's menu next to the button
            callback(self, cell.row, _button)
            return

        callback(self, cell.row)

    def on_toggle_cell(self, _check_button, cell, callback):

        if cell.row is not None:
            callback(self, cell.row)

    def on_cell_tooltip(self, _widget, _pos_x, _pos_y, _keyboard_mode, tooltip, cell):

        row = cell.row

        if row is None:
            return False

        tooltip_callback = cell.column_data.get("tooltip_callback")

        if tooltip_callback:
            value = tooltip_callback(self, row)
        else:
            value = row.values[self.column_index[cell.column_id]]

            if cell.column_data["column_type"] == "text" and isinstance(cell.label, Gtk.Label):
                # Only when the text doesn't fit
                if not cell.label.get_layout().is_ellipsized():
                    return False

        if not value or not isinstance(value, str):
            return False

        if cell.column_data["column_type"] == "icon":
            value = TreeView.get_icon_label(_ColumnInfo(cell.column_id), value)

        tooltip.set_text(value)
        return True

    # Sorting #

    @staticmethod
    def _compare_values(value_a, value_b):

        if value_a == value_b:
            return Gtk.Ordering.EQUAL

        if value_a is None:
            return Gtk.Ordering.SMALLER

        if value_b is None:
            return Gtk.Ordering.LARGER

        try:
            if isinstance(value_a, str) and isinstance(value_b, str):
                value_a = value_a.casefold()
                value_b = value_b.casefold()

            return Gtk.Ordering.SMALLER if value_a < value_b else Gtk.Ordering.LARGER

        except TypeError:
            return Gtk.Ordering.EQUAL

    def _compare_rows(self, row_a, row_b, column_index):
        return self._compare_values(row_a.values[column_index], row_b.values[column_index])

    def _compare_default_rows(self, row_a, row_b, *_args):

        if self.default_sort_callback is not None:
            # e.g. Search: who will download sooner first (D-065)
            result = self.default_sort_callback(row_a, row_b)

            if result:
                return Gtk.Ordering.SMALLER if result < 0 else Gtk.Ordering.LARGER

        if self._default_sort_column is None:
            return Gtk.Ordering.EQUAL

        result = self._compare_values(
            row_a.values[self._default_sort_column], row_b.values[self._default_sort_column])

        if self._default_sort_descending and result != Gtk.Ordering.EQUAL:
            return Gtk.Ordering.LARGER if result == Gtk.Ordering.SMALLER else Gtk.Ordering.SMALLER

        return result

    def _restore_sort(self):

        if not (self._widget_name and self._persistent_sort):
            return

        try:
            column_config = config.sections["columns"][self._widget_name][self._secondary_name]
        except KeyError:
            column_config = config.sections["columns"].get(self._widget_name, {})

        for column_id, properties in column_config.items():
            sort_type = properties.get("sort") if isinstance(properties, dict) else None
            column = self._view_columns.get(column_id)

            if sort_type and column is not None:
                direction = Gtk.SortType.DESCENDING if sort_type == "descending" else Gtk.SortType.ASCENDING
                self.widget.sort_by_column(column, direction)
                break

    def _queue_resort(self):
        """Values changed: sort again, at most once a second."""

        if self._frozen or self._resort_timer_id is not None:
            return

        delay = max(self.RESORT_DELAY - (time.monotonic() - self._last_resort_time), 0)
        self._resort_timer_id = GLib.timeout_add(int(delay * 1000), self._resort)

    def _resort(self):

        self._resort_timer_id = None
        self._last_resort_time = time.monotonic()
        self._sorter.changed(Gtk.SorterChange.DIFFERENT)
        return False

    def freeze(self):
        self._frozen = True
        self.sort_model.set_sorter(None)

    def unfreeze(self):
        self._frozen = False
        self.sort_model.set_sorter(self._row_sorter)

    def save_columns(self):

        if not self._widget_name:
            return

        saved_columns = {}
        sorter = self.widget.get_sorter()
        sort_column = sorter.get_primary_sort_column() if isinstance(sorter, Gtk.ColumnViewSorter) else None

        for index in range(self.widget.get_columns().get_n_items()):
            column = self.widget.get_columns().get_item(index)
            column_id = column.get_id()
            width = column.get_fixed_width()
            properties = saved_columns[column_id] = {"visible": column.get_visible()}

            if width > 0:
                properties["width"] = width

            if self._persistent_sort and column is sort_column:
                order = sorter.get_primary_sort_order()
                properties["sort"] = "descending" if order == Gtk.SortType.DESCENDING else "ascending"

        column_config = config.sections["columns"]

        if self._secondary_name is not None:
            column_config.setdefault(self._widget_name, {})[self._secondary_name] = saved_columns
        else:
            column_config[self._widget_name] = saved_columns

    # Model #

    def set_root_filter(self, callback):
        """Show only the root rows (and their children) for which callback(row) is true.
        None shows everything. Call refilter() when the answer may have changed."""

        self._root_filter_callback = callback
        self.refilter()

    def refilter(self):
        self._filter.changed(Gtk.FilterChange.DIFFERENT)

    def set_hidden_rows(self, rows):
        """Hide these rows and their children (e.g. while «Undo» can still bring them back)."""

        self.hidden_rows = set(rows)
        self.refilter()

    def _filter_tree_row(self, tree_row):

        row = tree_row.get_item()

        if self.hidden_rows:
            ancestor = row

            while ancestor is not None:
                if ancestor in self.hidden_rows:
                    return False

                ancestor = ancestor.parent

        if self._root_filter_callback is None:
            return True

        while row.parent is not None:
            row = row.parent

        return self._root_filter_callback(row)

    @staticmethod
    def _create_child_model(row):
        return row.children

    def create_model(self):

        self.clear()
        return self.root_store

    def redraw(self):
        # Only needed by GtkTreeView in GTK 3
        pass

    def set_show_expanders(self, show):
        # Expanders only show for rows with children
        self.has_tree = show

    def _get_row_tree_list_row(self, row):

        parent = row.parent

        if parent is None:
            found, position = self.root_store.find(row)
            return self.tree_model.get_child_row(position) if found else None

        parent_tree_row = self._get_row_tree_list_row(parent)

        if parent_tree_row is None or parent.children is None:
            return None

        found, position = parent.children.find(row)
        return parent_tree_row.get_child_row(position) if found else None

    def _get_row_position(self, row):
        """Position of a row in the sorted list, or None if it's not shown."""

        for position in range(self.view_model.get_n_items()):
            if self.view_model.get_item(position).get_item() is row:
                return position

        return None

    def add_row(self, values, select_row=True, parent_iterator=None):

        key = values[self._iterator_key_column]

        if key in self.iterators:
            return None

        row = Row(list(values), parent=parent_iterator)

        if self.has_tree:
            # Gtk.TreeListModel asks once if a row can have children, when it's added:
            # every row gets a list, and the expander only shows when it isn't empty
            row.children = Gio.ListStore(item_type=Row)

        if parent_iterator is not None and self.has_tree:
            children = parent_iterator.children

            if children is None:
                children = parent_iterator.children = Gio.ListStore(item_type=Row)

            children.append(row)

            if children.get_n_items() == 1:
                # The expander appears now that there are children
                for cell in parent_iterator.cells:
                    cell.update()

        else:
            row.parent = None
            self.root_store.append(row)

        self.iterators[key] = row

        if select_row:
            self.select_row(row)

        return row

    def get_row_value(self, iterator, column_id):
        return iterator.values[self.column_index[column_id]]

    def set_row_value(self, iterator, column_id, value):
        return self.set_row_values(iterator, (column_id,), (value,))

    def set_row_values(self, iterator, column_ids, values):

        row_values = iterator.values
        column_index = self.column_index
        changed = False

        for column_id, value in zip(column_ids, values):
            index = column_index[column_id]

            if row_values[index] != value:
                row_values[index] = value
                changed = True

        if not changed:
            return

        for cell in iterator.cells:
            cell.update()

        self._queue_resort()

    def remove_row(self, iterator):

        def forget(row):
            self.iterators.pop(row.values[self._iterator_key_column], None)
            self.hidden_rows.discard(row)

            if row.children is not None:
                for index in range(row.children.get_n_items()):
                    forget(row.children.get_item(index))

        forget(iterator)
        parent = iterator.parent
        store = parent.children if parent is not None else self.root_store

        if store is None:
            return

        found, position = store.find(iterator)

        if found:
            store.remove(position)

        if parent is not None and store.get_n_items() <= 0:
            for cell in parent.cells:
                cell.update()

    def clear(self):
        self.root_store.remove_all()
        self.iterators.clear()
        self.hidden_rows.clear()

    # Selection #

    def get_selected_rows(self):

        bitset = self.selection.get_selection()
        valid, iterator, position = Gtk.BitsetIter.init_first(bitset)

        while valid:
            tree_row = self.view_model.get_item(position)

            if tree_row is not None:
                yield tree_row.get_item()

            valid, position = iterator.next()

    def get_num_selected_rows(self):
        return self.selection.get_selection().get_size()

    def get_focused_row(self):
        return next(self.get_selected_rows(), None)

    def select_row(self, iterator=None, expand_rows=True, should_scroll=True):

        if iterator is None:
            position = 0 if self.view_model.get_n_items() else None
        else:
            if expand_rows:
                parent = iterator.parent

                while parent is not None:
                    self.expand_row(parent)
                    parent = parent.parent

            position = self._get_row_position(iterator)

        if position is None:
            return

        if should_scroll:
            self.widget.scroll_to(position, None, Gtk.ListScrollFlags.FOCUS | Gtk.ListScrollFlags.SELECT, None)
            return

        self.selection.select_item(position, False)

    def select_all_rows(self):
        self.selection.select_all()

    def unselect_all_rows(self):
        self.selection.unselect_all()

    def is_selection_empty(self):
        return self.get_num_selected_rows() <= 0

    def is_row_selected(self, iterator):

        position = self._get_row_position(iterator)
        return position is not None and self.selection.is_selected(position)

    # Expanding #

    def expand_row(self, iterator):

        if iterator.children is None or iterator.children.get_n_items() <= 0:
            return False

        tree_row = self._get_row_tree_list_row(iterator)

        if tree_row is None or not tree_row.is_expandable() or tree_row.get_expanded():
            return False

        tree_row.set_expanded(True)
        return True

    def collapse_row(self, iterator):

        tree_row = self._get_row_tree_list_row(iterator)

        if tree_row is None or not tree_row.get_expanded():
            return False

        tree_row.set_expanded(False)
        return True

    def _set_all_expanded(self, expanded, max_depth=None):

        def visit(store, tree_rows, depth):
            for index in range(store.get_n_items()):
                row = store.get_item(index)
                tree_row = tree_rows(index)

                if tree_row is None or row.children is None or row.children.get_n_items() <= 0:
                    continue

                if max_depth is None or depth < max_depth:
                    tree_row.set_expanded(expanded)

                if tree_row.get_expanded() or not expanded:
                    visit(row.children, tree_row.get_child_row, depth + 1)

        visit(self.root_store, self.tree_model.get_child_row, 0)

    def expand_all_rows(self):
        self._set_all_expanded(True)

    def collapse_all_rows(self):
        self._set_all_expanded(False)

    def expand_root_rows(self):
        self._set_all_expanded(True, max_depth=1)

    def is_row_expanded(self, iterator):
        tree_row = self._get_row_tree_list_row(iterator)
        return tree_row is not None and tree_row.get_expanded()

    # Other #

    def get_focused_column(self):
        return next(self.get_visible_columns(), None)

    def get_visible_columns(self):

        for index in range(self.widget.get_columns().get_n_items()):
            column = self.widget.get_columns().get_item(index)

            if column.get_visible():
                yield column.get_id()

    def is_empty(self):
        return not self.iterators

    def has_focus(self):
        return self.widget.has_focus()

    def grab_focus(self):
        self.widget.grab_focus()

    # Events #

    def on_items_changed(self, *_args):

        if self._keep_top_timer_id is None and self._vadjustment.get_value() > 0:
            return

        if self._keep_top_timer_id is not None:
            GLib.source_remove(self._keep_top_timer_id)

        self._keep_top_timer_id = GLib.timeout_add(500, self._stop_keeping_top)

    def _stop_keeping_top(self):
        self._keep_top_timer_id = None
        self._queue_scroll_top()
        return False

    def _queue_scroll_top(self):

        if self._scroll_top_idle_id is None:
            self._scroll_top_idle_id = GLib.idle_add(self._scroll_top)

    def _scroll_top(self):

        self._scroll_top_idle_id = None

        if self._vadjustment.get_value() > 0 or not self.view_model.get_n_items():
            return False

        # scroll_to() lays the rows out again from the first one; setting the value alone doesn't
        self.widget.scroll_to(0, None, Gtk.ListScrollFlags.NONE, None)
        self.widget.queue_resize()
        return False

    def on_map(self, *_args):
        self._queue_scroll_top()

    def on_vadjustment_changed(self, adjustment):

        if self._keep_top_timer_id is not None and adjustment.get_value() > 0:
            adjustment.set_value(0)
            self._queue_scroll_top()

    def on_focus_in(self, _controller, callback):
        # The callback can rebuild the rows. Doing that while GTK is still moving
        # the focus makes it abort (crossing invariants), so wait until it is done.
        GLib.idle_add(self._focus_in_idle, callback)

    def _focus_in_idle(self, callback):
        callback(self)
        return False

    def on_activate(self, _column_view, position):

        if self._activate_row_callback is None:
            return

        tree_row = self.view_model.get_item(position)

        if tree_row is not None:
            self._activate_row_callback(self, tree_row.get_item(), None)

    def on_selection_changed(self, *_args):
        self._select_row_callback(self, self.get_focused_row())

    def on_secondary_click(self, controller, _num_p, pos_x, pos_y):

        widget = self.widget.pick(pos_x, pos_y, Gtk.PickFlags.DEFAULT)

        # On the column titles: the menu to show and hide columns, not the row menu
        header_widget = widget

        while header_widget is not None and header_widget is not self.widget:
            if header_widget.get_css_name() == "header" and header_widget.get_parent() is self.widget:
                controller.set_state(Gtk.EventSequenceState.CLAIMED)
                self._show_column_menu(pos_x, pos_y)
                return

            header_widget = header_widget.get_parent()

        self.select_row_at(pos_x, pos_y)

    def select_row_at(self, pos_x, pos_y):
        """Selects the row under the pointer, keeping the selection if the row is already in it.
        The context menu calls it too: its click can arrive before ours (PC test, D-295)."""

        widget = self.widget.pick(pos_x, pos_y, Gtk.PickFlags.DEFAULT)
        cell = None

        while widget is not None and widget is not self.widget:
            first_child = widget.get_first_child()
            cell = getattr(widget, "sd_cell_ref", None) or getattr(first_child, "sd_cell_ref", None)

            if cell is not None:
                break

            widget = widget.get_parent()

        if cell is None or cell.list_item is None:
            return

        position = cell.list_item.get_position()

        if position == Gtk.INVALID_LIST_POSITION:
            return

        if not self.selection.is_selected(position):
            self.selection.select_item(position, True)

    def on_copy_cell_data_accelerator(self, *_args):

        row = self.get_focused_row()
        column_id = self.get_focused_column()

        if row is None or column_id is None:
            return False

        if column_id not in self.column_index:
            return False

        value = row.values[self.column_index[column_id]]

        if value:
            clipboard.copy_text(str(value))

        return True

    def on_collapse_row_accelerator(self, *_args):

        row = self.get_focused_row()
        return row is not None and self.collapse_row(row)

    def on_expand_row_accelerator(self, *_args):

        row = self.get_focused_row()
        return row is not None and self.expand_row(row)


class _ColumnInfo:
    """Enough of a GtkTreeViewColumn for TreeView.get_icon_label()."""

    __slots__ = ("id",)

    def __init__(self, column_id):
        self.id = column_id


def format_quality(basename, attributes, markup=False):
    """Format and quality, as in the mockup: "FLAC 24 bits · 96 kHz", "MP3 320 kbps" (D-186).

    With markup, "24 bits" (and more) goes in the accent colour. If the other client
    sends no quality, only the format ("FLAC", "JPG"), or "—" without one (PC review of 2f251d1, R7:
    it said «FLAC · —»)."""

    _name, dot, extension = basename.rpartition(".")
    file_format = extension.upper() if dot and len(extension) <= 5 else ""
    quality = ""
    high_resolution = False

    if attributes is not None:
        if attributes.bit_depth and attributes.sample_rate:
            high_resolution = attributes.bit_depth >= 24
            quality = _("%(bits)s bits · %(rate)s kHz") % {
                "bits": attributes.bit_depth,
                "rate": f"{attributes.sample_rate / 1000:g}".replace(".", get_decimal_separator())}

        elif attributes.bitrate:
            if attributes.vbr:
                quality = _("~%(bitrate)s kbps · VBR") % {"bitrate": attributes.bitrate}
            else:
                quality = _("%(bitrate)s kbps") % {"bitrate": attributes.bitrate}

    if not quality:
        return file_format or "—"

    if not markup:
        return f"{file_format} {quality}".strip()

    from pynicotine.gtkgui.widgets.theme import get_souldigger_accent_text_color
    from html import escape as escape_markup

    file_format = escape_markup(file_format, quote=False)
    quality = escape_markup(quality, quote=False)

    if high_resolution:
        # "FLAC 24 bits" in the accent colour, as in the mockup
        bits, separator, rest = quality.partition(" · ")
        highlighted = f"{file_format} {bits}".strip()
        return f"<span foreground='{get_souldigger_accent_text_color()}'>{highlighted}</span>{separator}{rest}"

    return f"{file_format} {quality}".strip()


def get_list_view_class():
    """ColumnTreeView with Souldigger's theme in GTK 4, otherwise Nicotine+'s TreeView.
    SOULDIGGER_COLUMNVIEW=0 goes back to TreeView, to compare."""

    import os

    from pynicotine.gtkgui.application import GTK_API_VERSION
    from pynicotine.gtkgui.widgets.theme import SOULDIGGER_THEME_ENABLED

    if GTK_API_VERSION >= 4 and SOULDIGGER_THEME_ENABLED and os.environ.get("SOULDIGGER_COLUMNVIEW", "1") == "1":
        return ColumnTreeView

    return TreeView
