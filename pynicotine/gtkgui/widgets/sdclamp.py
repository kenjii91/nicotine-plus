# SPDX-FileCopyrightText: 2026 Souldigger Contributors
# SPDX-License-Identifier: GPL-3.0-or-later

from gi.repository import Graphene
from gi.repository import Gsk
from gi.repository import Gtk


class Clamp(Gtk.Widget):
    """Content no wider than a readable column (D-338, D-345). Reading and form pages (Profile, History,
    Statistics, About) centre it; pages with a sidebar (Settings, Help) keep it next to the sidebar, as
    Windows 11 Settings does. Lists and tables use the whole width.
    Without it, on a big screen the controls ended up far away from their text."""

    __gtype_name__ = "SouldiggerClamp"

    def __init__(self, child, maximum, start=False):

        super().__init__(hexpand=True, vexpand=child.get_vexpand())
        self.child = child
        self.maximum = maximum
        self.start = start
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
        position.x = 0 if self.start else (width - child_width) // 2
        position.y = 0
        self.child.allocate(child_width, height, baseline, Gsk.Transform().translate(position))

    def do_dispose(self):

        if self.child is not None:
            self.child.unparent()
            self.child = None
