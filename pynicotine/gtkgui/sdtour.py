# SPDX-FileCopyrightText: 2026 Souldigger Contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Souldigger: the guided tour of 8 stops (D-153, D-192, D-286; mockup W-Visita).

A small bubble per area of the screen, with «Skip the Tour», «Back» and
«Next». The area it talks about gets an outline in the accent color.
"""

from gi.repository import Gdk
from gi.repository import Gtk

from pynicotine.gtkgui.widgets.theme import add_css_class
from pynicotine.gtkgui.widgets.theme import remove_css_class


class GuidedTour:

    def __init__(self, window, chrome):

        self.window = window
        self.chrome = chrome
        self.index = 0
        self.targets = []
        self._moving = False

        self.stops = (
            (self._main_tabs, None, _("The Main Tabs"),
             _("Here are the sections of the program. Each tab remembers where you left it.")),
            (self._search_tab, "search", _("Search"),
             _("Search for music on the whole network. Your Wishes are inside too.")),
            (self._transfers_tab, "downloads", _("Your Downloads"),
             _("They download grouped by album. When an album is complete, we check that the files are fine: "
               "fake FLACs and cut files.")),
            (self._people_tabs, None, _("Chat, Browse and Users"),
             _("Talk to people in the rooms, look at the music someone shares and follow them. If you trust "
               "them, give them access to your locked things: only that person or a whole group.")),
            (self._myshares_tab, None, _("My Shares"),
             _("The most important one: here you lock your gems and see who has access to them.")),
            (self._bell, None, _("Activity"),
             _("Access requests, wishes found and finished albums. Everything stays here for 30 days.")),
            (self._settings, None, _("Settings"),
             _("Everything can be changed. The most technical options are at the end of each section, under "
               "«Advanced Options», so they don't get in your way.")),
            (self._status_bar, None, _("The Status Bar"),
             _("On the left, your status: click it to set yourself away. Next to it, how many files you share "
               "and the minimum you ask for. You can take this tour again from the menu ··· › Guided Tour."))
        )

        self._create_popover()

    def destroy(self):

        self._clear_targets()

        if self.popover.get_parent() is not None:
            self.popover.unparent()

    # Bubble #

    def _create_popover(self):

        self.popover = Gtk.Popover(autohide=False, has_arrow=True)
        add_css_class(self.popover, "sd-tour-popover")
        self.popover.connect("closed", self.on_closed)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, width_request=300)
        add_css_class(box, "sd-tour")

        header = Gtk.Box(spacing=8)
        self.counter_label = Gtk.Label(xalign=0, hexpand=True)
        add_css_class(self.counter_label, "dim-label")
        close_button = Gtk.Button(icon_name="window-close-symbolic", tooltip_text=_("Skip the Tour"))
        add_css_class(close_button, "flat")
        close_button.connect("clicked", self.on_skip)
        header.append(self.counter_label)
        header.append(close_button)

        self.title_label = Gtk.Label(xalign=0, wrap=True, max_width_chars=36)
        add_css_class(self.title_label, "sd-tour-title")
        self.text_label = Gtk.Label(xalign=0, wrap=True, max_width_chars=36, width_chars=36)

        self.dots_box = Gtk.Box(spacing=4, homogeneous=True)
        self.dots = []

        for _stop in self.stops:
            dot = Gtk.Box(hexpand=True)
            add_css_class(dot, "sd-tour-dot")
            self.dots_box.append(dot)
            self.dots.append(dot)

        footer = Gtk.Box(spacing=8)
        skip_button = Gtk.Button(label=_("Skip the Tour"))
        add_css_class(skip_button, "flat")
        skip_button.connect("clicked", self.on_skip)
        self.back_button = Gtk.Button(label=_("Back"))
        self.back_button.connect("clicked", self.on_back)
        self.next_button = Gtk.Button(label=_("Next"))
        add_css_class(self.next_button, "suggested-action")
        self.next_button.connect("clicked", self.on_next)
        footer.append(skip_button)
        footer.append(Gtk.Box(hexpand=True))
        footer.append(self.back_button)
        footer.append(self.next_button)

        for widget in (header, self.title_label, self.text_label, self.dots_box, footer):
            box.append(widget)

        self.popover.set_child(box)

    # Stops: which widgets each one points at #

    def _main_tabs(self):
        return list(self.chrome.group_buttons.values())

    def _search_tab(self):
        return [self.chrome.group_buttons["search"]]

    def _transfers_tab(self):
        return [self.chrome.group_buttons["transfers"]]

    def _people_tabs(self):
        return [self.chrome.group_buttons[group_id] for group_id in ("chat", "browse", "users")]

    def _myshares_tab(self):
        return [self.chrome.group_buttons["myshares"]]

    def _bell(self):
        return [self.chrome.bell.button]

    def _settings(self):
        return [self.chrome.settings_button]

    def _status_bar(self):
        return [self.chrome.status_bar]

    # Moving #

    def start(self):
        self.index = 0
        self.show_stop()

    def _clear_targets(self):

        for widget in self.targets:
            remove_css_class(widget, "sd-tour-target")

        self.targets = []

    def show_stop(self):

        get_targets, page_id, title, text = self.stops[self.index]

        if page_id is not None:
            page = getattr(self.window, f"{page_id}_page", None) or self.window.tabs[page_id].page
            self.window.change_main_page(page)

        self._clear_targets()
        self.targets = [widget for widget in get_targets() if widget.get_visible()]

        for widget in self.targets:
            add_css_class(widget, "sd-tour-target")

        num_stops = len(self.stops)
        self.counter_label.set_label(_("Guided tour · %(num)s of %(total)s") % {
            "num": self.index + 1, "total": num_stops})
        self.title_label.set_label(title)
        self.text_label.set_label(text)
        self.back_button.set_visible(self.index > 0)
        self.next_button.set_label(_("Done") if self.index == num_stops - 1 else _("Next"))

        for index, dot in enumerate(self.dots):
            if index <= self.index:
                add_css_class(dot, "sd-tour-dot-done")
            else:
                remove_css_class(dot, "sd-tour-dot-done")

        self._point_at(self.targets)

    def _point_at(self, targets):

        parent = self.window.content
        self._moving = True

        if self.popover.get_parent() is not parent:
            if self.popover.get_parent() is not None:
                self.popover.unparent()

            self.popover.set_parent(parent)

        left = top = right = bottom = None

        for widget in targets:
            success, bounds = widget.compute_bounds(parent)

            if not success:
                continue

            x, y = bounds.get_x(), bounds.get_y()
            width, height = bounds.get_width(), bounds.get_height()
            left = x if left is None else min(left, x)
            top = y if top is None else min(top, y)
            right = x + width if right is None else max(right, x + width)
            bottom = y + height if bottom is None else max(bottom, y + height)

        if left is None:
            left, top, right, bottom = 0, 0, parent.get_width(), 0

        rectangle = Gdk.Rectangle()
        rectangle.x, rectangle.y = int(left), int(top)
        rectangle.width, rectangle.height = max(1, int(right - left)), max(1, int(bottom - top))

        is_bottom = (top > parent.get_height() / 2)
        self.popover.set_position(Gtk.PositionType.TOP if is_bottom else Gtk.PositionType.BOTTOM)
        self.popover.set_pointing_to(rectangle)
        self.popover.popup()
        self.next_button.grab_focus()
        self._moving = False

    def finish(self):

        self._clear_targets()
        self._moving = True
        self.popover.popdown()
        self._moving = False

    # Events #

    def on_next(self, *_args):

        if self.index >= len(self.stops) - 1:
            self.finish()
            return

        self.index += 1
        self.show_stop()

    def on_back(self, *_args):

        if self.index > 0:
            self.index -= 1
            self.show_stop()

    def on_skip(self, *_args):
        self.finish()

    def on_closed(self, *_args):

        # Escape closes the bubble: that's skipping the tour
        if not self._moving:
            self._clear_targets()
