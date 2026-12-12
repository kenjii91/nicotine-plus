# SPDX-FileCopyrightText: 2026 Nicotine+ Contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Souldigger (D-294, PC review R6): Snap Layouts on Windows 11.

Our title bar is drawn by GTK, so Windows doesn't know where the maximize button is and doesn't
show the Snap Layouts menu when you hover it. As Microsoft explains for apps with their own title
bar, the window answers WM_NCHITTEST with HTMAXBUTTON over the button. From then on the button gets
non-client messages instead of GTK's, so here we also draw its hover and pressed states and
maximize or restore on click.

Anything that fails leaves the window as it was: the button keeps working as a normal GTK button.
"""

import sys

from gi.repository import GLib

from pynicotine.gtkgui.widgets.theme import add_css_class
from pynicotine.gtkgui.widgets.theme import remove_css_class

WM_NCHITTEST = 0x0084
WM_NCMOUSEMOVE = 0x00A0
WM_NCLBUTTONDOWN = 0x00A1
WM_NCLBUTTONUP = 0x00A2
WM_NCLBUTTONDBLCLK = 0x00A3
WM_NCMOUSELEAVE = 0x02A2
WM_MOUSEMOVE = 0x0200
HTMAXBUTTON = 9
GWLP_WNDPROC = -4


class SnapLayouts:

    def __init__(self, window, header_bar):

        self.window = window
        self.header_bar = header_bar
        self.hwnd = None
        self.old_proc = None
        self.new_proc = None
        self.button = None
        self.is_hovered = False
        self.is_pressed = False
        self.user32 = None

        if sys.platform != "win32":
            return

        if window.get_realized():
            self._install()
        else:
            window.connect("realize", lambda *_args: self._install())

    def _find_maximize_button(self, widget):

        child = widget.get_first_child()

        while child is not None:
            if child.has_css_class("maximize"):
                return child

            found = self._find_maximize_button(child)

            if found is not None:
                return found

            child = child.get_next_sibling()

        return None

    def _install(self):

        try:
            import ctypes  # pylint: disable=import-outside-toplevel
            from ctypes import wintypes  # pylint: disable=import-outside-toplevel
            import gi  # pylint: disable=import-outside-toplevel

            gi.require_version("GdkWin32", "4.0")
            from gi.repository import GdkWin32  # pylint: disable=import-outside-toplevel

            surface = self.window.get_surface()
            self.hwnd = GdkWin32.Win32Surface.get_handle(surface)

            lresult = ctypes.c_ssize_t
            self.wndproc_type = ctypes.WINFUNCTYPE(
                lresult, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

            user32 = self.user32 = ctypes.WinDLL("user32", use_last_error=True)
            user32.SetWindowLongPtrW.restype = ctypes.c_void_p
            user32.SetWindowLongPtrW.argtypes = (wintypes.HWND, ctypes.c_int, ctypes.c_void_p)
            user32.CallWindowProcW.restype = lresult
            user32.CallWindowProcW.argtypes = (
                ctypes.c_void_p, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
            user32.ScreenToClient.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.POINT))
            user32.GetClientRect.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.RECT))
            self.point_type = wintypes.POINT
            self.rect_type = wintypes.RECT

            self.new_proc = self.wndproc_type(self._window_proc)
            self.old_proc = user32.SetWindowLongPtrW(
                self.hwnd, GWLP_WNDPROC, ctypes.cast(self.new_proc, ctypes.c_void_p).value)

            if not self.old_proc:
                self.new_proc = None

        except Exception as error:  # pylint: disable=broad-except
            from pynicotine.logfacility import log  # pylint: disable=import-outside-toplevel
            log.add_debug("Snap Layouts not available: %s", error)
            self.new_proc = self.old_proc = None

    def _is_over_button(self, lparam):

        if self.button is None or self.button.get_root() is not self.window:
            self.button = self._find_maximize_button(self.header_bar)

        if self.button is None or not self.button.get_mapped():
            return False

        # Screen coordinates in physical pixels, packed as two signed 16-bit numbers
        x_pos = lparam & 0xFFFF
        y_pos = (lparam >> 16) & 0xFFFF
        x_pos = x_pos - 0x10000 if x_pos & 0x8000 else x_pos
        y_pos = y_pos - 0x10000 if y_pos & 0x8000 else y_pos

        point = self.point_type(x_pos, y_pos)
        self.user32.ScreenToClient(self.hwnd, point)

        success, bounds = self.button.compute_bounds(self.window)

        if not success:
            return False

        # From physical pixels of the client area to GTK's surface units, whatever scale each side uses
        # (PC review of 2f251d1, R1: the zone fell on the theme button at 125 %)
        surface = self.window.get_surface()
        rect = self.rect_type()
        self.user32.GetClientRect(self.hwnd, rect)
        client_width = rect.right - rect.left
        client_height = rect.bottom - rect.top
        surface_width = surface.get_width()
        surface_height = surface.get_height()

        if client_width <= 0 or surface_width <= 0 or surface_height <= 0:
            return False

        x_pos = point.x * surface_width / client_width
        y_pos = point.y * surface_height / max(client_height, 1)

        # The surface includes the window shadow: the window's own coordinates start inside it
        surface_x, surface_y = self.window.get_surface_transform()
        x_pos -= surface_x
        y_pos -= surface_y

        return (bounds.get_x() <= x_pos < bounds.get_x() + bounds.get_width()
                and bounds.get_y() <= y_pos < bounds.get_y() + bounds.get_height())

    def _set_state(self, hovered, pressed=False):

        if (hovered, pressed) == (self.is_hovered, self.is_pressed) or self.button is None:
            return

        self.is_hovered = hovered
        self.is_pressed = pressed

        for css_class, active in (("sd-snap-hover", hovered), ("sd-snap-pressed", pressed)):
            if active:
                add_css_class(self.button, css_class)
            else:
                remove_css_class(self.button, css_class)

    def _toggle_maximized(self):

        if self.window.is_maximized():
            self.window.unmaximize()
        else:
            self.window.maximize()

        return False

    def _window_proc(self, hwnd, msg, wparam, lparam):

        try:
            if msg == WM_NCHITTEST and self._is_over_button(lparam):
                GLib.idle_add(self._set_state, True, self.is_pressed)
                return HTMAXBUTTON

            if msg in (WM_NCMOUSEMOVE, WM_NCLBUTTONDOWN, WM_NCLBUTTONUP, WM_NCLBUTTONDBLCLK) \
                    and wparam == HTMAXBUTTON:
                if msg == WM_NCLBUTTONDOWN:
                    GLib.idle_add(self._set_state, True, True)

                elif msg == WM_NCLBUTTONUP:
                    if self.is_pressed:
                        GLib.idle_add(self._toggle_maximized)

                    GLib.idle_add(self._set_state, True, False)

                # Handled here: Windows would draw its old-style button otherwise
                return 0

            if msg in (WM_NCMOUSELEAVE, WM_MOUSEMOVE) or (msg == WM_NCMOUSEMOVE and wparam != HTMAXBUTTON):
                if self.is_hovered:
                    GLib.idle_add(self._set_state, False, False)

        except Exception:  # pylint: disable=broad-except
            pass

        return self.user32.CallWindowProcW(self.old_proc, hwnd, msg, wparam, lparam)
