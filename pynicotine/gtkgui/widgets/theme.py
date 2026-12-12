# SPDX-FileCopyrightText: 2020-2026 Nicotine+ Contributors
# SPDX-License-Identifier: GPL-3.0-or-later

import os
import random
import re
import shutil
import sys

from gi.repository import Gdk
from gi.repository import Gio
from gi.repository import GLib
from gi.repository import Gtk
from gi.repository import Pango

import pynicotine
from pynicotine.config import config
from pynicotine.gtkgui.application import GTK_API_VERSION
from pynicotine.gtkgui.application import GTK_GUI_FOLDER_PATH
from pynicotine.gtkgui.application import GTK_MINOR_VERSION
from pynicotine.gtkgui.application import LIBADWAITA_API_VERSION
from pynicotine.logfacility import log
from pynicotine.shares import FileTypes
from pynicotine.slskmessages import UserStatus
from pynicotine.utils import encode_path


# Global Style #


CUSTOM_CSS_PROVIDER = Gtk.CssProvider()
GTK_SETTINGS = Gtk.Settings.get_default()
use_color_scheme_portal = (  # pylint: disable=invalid-name
    sys.platform not in {"win32", "darwin"} and not LIBADWAITA_API_VERSION
)

if use_color_scheme_portal:
    # GNOME 42+ system-wide dark mode for GTK without libadwaita
    settings_portal = None  # pylint: disable=invalid-name

    class ColorScheme:
        NO_PREFERENCE = 0
        PREFER_DARK = 1
        PREFER_LIGHT = 2

    def read_color_scheme():

        color_scheme = None

        try:
            result = settings_portal.call_sync(
                method_name="Read",
                parameters=GLib.Variant.new_tuple(
                    GLib.Variant.new_string("org.freedesktop.appearance"),
                    GLib.Variant.new_string("color-scheme")
                ),
                flags=0,
                timeout_msec=1000,
                cancellable=None
            )
            color_scheme, = result.unpack()

        except Exception as error:
            log.add_debug("Cannot read color scheme, falling back to GTK theme preference: %s", error)

        return color_scheme

    def on_color_scheme_changed(_proxy, _sender_name, signal_name, parameters):

        if signal_name != "SettingChanged":
            return

        namespace, name, color_scheme, *_unused = parameters.unpack()

        if (config.sections["ui"]["dark_mode"]
                or namespace != "org.freedesktop.appearance" or name != "color-scheme"):
            return

        set_dark_mode(color_scheme == ColorScheme.PREFER_DARK)

    try:
        settings_portal = Gio.DBusProxy.new_for_bus_sync(
            bus_type=Gio.BusType.SESSION,
            flags=0,
            info=None,
            name="org.freedesktop.portal.Desktop",
            object_path="/org/freedesktop/portal/desktop",
            interface_name="org.freedesktop.portal.Settings",
            cancellable=None
        )
        settings_portal.connect("g-signal", on_color_scheme_changed)

    except Exception as portal_error:
        log.add_debug("Cannot start color scheme settings portal, falling back to GTK theme preference: %s",
                      portal_error)
        use_color_scheme_portal = False  # pylint: disable=invalid-name
else:
    def read_color_scheme():
        return None

SOULDIGGER_CSS_PROVIDERS = []
SOULDIGGER_THEME_ENABLED = (
    (GTK_API_VERSION, GTK_MINOR_VERSION) >= (4, 20) and os.environ.get("SOULDIGGER_THEME", "1") == "1")
SOULDIGGER_ACCENT_PROVIDER = Gtk.CssProvider()
SOULDIGGER_CSS_PROVIDERS.append(SOULDIGGER_ACCENT_PROVIDER)
_windows_accent_state = {"color": None, "timer_id": None}
_ui_scale_state = {"scale": None}


def get_ui_scale():
    """Factor per a les mides en px del tema (D-295).

    GTK a Windows només fa servir escales senceres: amb l'escala del 125 % dibuixa a 100 % i les mides en px
    del tema queden petites. Aquí es calcula la part que GTK no aplica (PPP del sistema / escala de GTK).
    SOULDIGGER_UI_SCALE mana, per a les proves."""

    if _ui_scale_state["scale"] is not None:
        return _ui_scale_state["scale"]

    scale = 1.0

    try:
        scale = float(os.environ["SOULDIGGER_UI_SCALE"])

    except (KeyError, ValueError):
        if sys.platform == "win32":
            try:
                import ctypes
                system_dpi = ctypes.windll.user32.GetDpiForSystem()
                gdk_scale = 1.0
                display = Gdk.Display.get_default()
                monitors = display.get_monitors() if display is not None else None

                if monitors is not None and monitors.get_n_items():
                    monitor = monitors.get_item(0)
                    gdk_scale = monitor.get_scale() if hasattr(monitor, "get_scale") else monitor.get_scale_factor()

                if system_dpi and gdk_scale:
                    scale = (system_dpi / 96) / gdk_scale

            except Exception as error:  # pylint: disable=broad-except
                log.add_debug("Could not read the Windows display scale: %s", error)

    scale = min(max(scale, 1.0), 3.0)

    if scale < 1.01:
        scale = 1.0

    _ui_scale_state["scale"] = scale
    return scale


SCALED_PROPERTIES = {
    "margin_start", "margin_end", "margin_top", "margin_bottom", "spacing", "row_spacing", "column_spacing",
    "width_request", "height_request", "pixel_size"
}
_px_scaling_state = {"installed": False, "set_size_request": None}


def _scale_px(value, scale):
    """Sizes of more than 1 px follow the Windows scale; -1, 0 and 1 stay as they are."""

    if isinstance(value, bool) or not isinstance(value, int) or value <= 1:
        return value

    return round(value * scale)


def install_px_scaling():
    """The sizes in px given in code and in .ui files follow the Windows scale too (PC test of 64c4f7a).

    GTK on Windows only uses whole scales: at 125 % it draws at 100 %. The theme CSS was already
    multiplied (scale_css_px), but margins, spacing, width_request and pixel_size set in code were not,
    so the settings sidebar was 202 px instead of 258, and the icons of empty pages 30 px instead of 45."""

    scale = get_ui_scale()

    if scale == 1.0 or _px_scaling_state["installed"] or GTK_API_VERSION < 4:
        return

    _px_scaling_state["installed"] = True
    original_init = Gtk.Widget.__init__

    def init(self, *args, **kwargs):
        for name in SCALED_PROPERTIES.intersection(kwargs):
            kwargs[name] = _scale_px(kwargs[name], scale)

        original_init(self, *args, **kwargs)

    Gtk.Widget.__init__ = init

    def wrap(cls, method_name):
        original = getattr(cls, method_name)

        def method(self, *args, **kwargs):
            args = [_scale_px(value, scale) for value in args]
            kwargs = {key: _scale_px(value, scale) for key, value in kwargs.items()}
            return original(self, *args, **kwargs)

        setattr(cls, method_name, method)
        return original

    for method_name in ("set_margin_start", "set_margin_end", "set_margin_top", "set_margin_bottom"):
        wrap(Gtk.Widget, method_name)

    _px_scaling_state["set_size_request"] = wrap(Gtk.Widget, "set_size_request")
    wrap(Gtk.Box, "set_spacing")
    wrap(Gtk.Image, "set_pixel_size")
    wrap(Gtk.Grid, "set_row_spacing")
    wrap(Gtk.Grid, "set_column_spacing")


def set_size_request_unscaled(widget, width, height):
    """For sizes measured on screen, which are already at the right scale."""

    original = _px_scaling_state["set_size_request"]

    if original is not None:
        original(widget, width, height)
    else:
        widget.set_size_request(width, height)


def scale_ui_xml(ui_content):
    """The same for .ui files: margins, spacing and sizes in px."""

    scale = get_ui_scale()

    if scale == 1.0:
        return ui_content

    names = "|".join(name.replace("_", "-") for name in SCALED_PROPERTIES)

    def replace(match):
        return f'{match.group(1)}{_scale_px(int(match.group(2)), scale)}{match.group(3)}'

    return re.sub(rf'(<property name="(?:{names})">)(\d+)(</property>)', replace, ui_content)


def scale_css_px(css, scale=None):
    """Multiplica les mides en px (les de més d'1 px: les línies d'1 px es queden fines)."""

    if scale is None:
        scale = get_ui_scale()

    if scale == 1.0:
        return css

    def replace(match):
        value = float(match.group(1))

        if abs(value) <= 1:
            return match.group(0)

        new_value = round(value * scale, 1)
        return f"{new_value:g}px"

    return re.sub(r"(?<![\w.#-])(-?\d+(?:\.\d+)?)px", replace, css)


def update_souldigger_css():
    """Accent (D-125, D-133) i mida de lletra (D-199). Les variables d'entorn manen, per a les proves."""

    from pynicotine.gtkgui.widgets import sdtheme

    accent = os.environ.get("SOULDIGGER_ACCENT", config.sections["ui"]["sd_accent"] or sdtheme.DEFAULT_ACCENT)
    font_size = os.environ.get(
        "SOULDIGGER_FONT_SIZE", config.sections["ui"]["sd_font_size"] or sdtheme.DEFAULT_FONT_SIZE)

    load_css(SOULDIGGER_ACCENT_PROVIDER, scale_css_px(sdtheme.get_css(accent=accent, font_size=font_size)).encode())

    # «El de Windows»: canvia quan el canvies a Windows (es mira cada 5 segons)
    timer_id = _windows_accent_state["timer_id"]

    if accent == sdtheme.WINDOWS_ACCENT and sys.platform == "win32":
        _windows_accent_state["color"] = sdtheme.get_windows_accent()

        if timer_id is None:
            _windows_accent_state["timer_id"] = GLib.timeout_add_seconds(5, _check_windows_accent)

    elif timer_id is not None:
        GLib.source_remove(timer_id)
        _windows_accent_state["timer_id"] = None


# The same values as --sd-ok, --sd-warn and --sd-red in style_souldigger.css
SOULDIGGER_LIGHT_COLORS = {"ok": "#0f7b0f", "warn": "#9d5d00", "red": "#c42b1c"}
SOULDIGGER_DARK_COLORS = {"ok": "#6ccb5f", "warn": "#fce100", "red": "#ff8a80"}


def _is_dark():

    if LIBADWAITA_API_VERSION:
        from gi.repository import Adw as Adwaita  # pylint: disable=no-name-in-module
        return Adwaita.StyleManager.get_default().get_dark()

    return bool(GTK_SETTINGS.props.gtk_application_prefer_dark_theme)


def get_souldigger_semantic_color(name):
    """--sd-ok, --sd-warn or --sd-red for the current mode, for Pango markup."""

    return (SOULDIGGER_DARK_COLORS if _is_dark() else SOULDIGGER_LIGHT_COLORS)[name]


def get_souldigger_accent_text_color():
    """The accent as text colour (#rrggbb) for the current mode, for Pango markup (D-186)."""

    from pynicotine.gtkgui.widgets import sdtheme

    accent = os.environ.get("SOULDIGGER_ACCENT", config.sections["ui"]["sd_accent"] or sdtheme.DEFAULT_ACCENT)

    return sdtheme.adjust_accent(sdtheme.resolve_accent(accent), dark=_is_dark())


def _check_windows_accent():

    from pynicotine.gtkgui.widgets import sdtheme

    if sdtheme.get_windows_accent() != _windows_accent_state["color"]:
        update_souldigger_css()

    return True


if LIBADWAITA_API_VERSION:
    from gi.repository import Adw  # pylint: disable=no-name-in-module,ungrouped-imports

    if sys.platform == "win32":
        def on_dark_mode_win32(style_manager, *_args):

            from ctypes import windll

            default = 0
            force_dark = 2

            windll.uxtheme.SetPreferredAppMode = windll.uxtheme[135]
            windll.uxtheme.FlushMenuThemes = windll.uxtheme[136]

            # Make tray icon and window titlebar menus follow dark mode
            windll.uxtheme.SetPreferredAppMode(force_dark if style_manager.get_dark() else default)
            windll.uxtheme.FlushMenuThemes()

        Adw.StyleManager.get_default().connect("notify::dark", on_dark_mode_win32)

    if (GTK_API_VERSION, GTK_MINOR_VERSION) >= (4, 20):
        def on_dark_mode_media_query(style_manager, *_args):
            # PROVA Souldigger: fa que «@media (prefers-color-scheme: dark)» del nostre CSS
            # segueixi el mode fosc de libadwaita (el triat a Aspecte o el del sistema)
            color_scheme = (
                Gtk.InterfaceColorScheme.DARK if style_manager.get_dark() else Gtk.InterfaceColorScheme.LIGHT
            )
            Gtk.Settings.get_default().props.gtk_interface_color_scheme = color_scheme

            # Cada proveïdor de CSS té la seva pròpia propietat (GTK 4.20+)
            for css_provider in SOULDIGGER_CSS_PROVIDERS:
                css_provider.props.prefers_color_scheme = color_scheme

        Adw.StyleManager.get_default().connect("notify::dark", on_dark_mode_media_query)


_windows_dark_state = {"dark": None, "timer_id": None}


def _check_windows_dark_mode():

    from pynicotine.gtkgui.widgets import sdtheme

    if config.sections["ui"]["dark_mode"] or config.sections["ui"].get("sd_theme") == "light":
        _windows_dark_state["timer_id"] = None
        return False

    if sdtheme.get_windows_dark_mode() != _windows_dark_state["dark"]:
        set_dark_mode(False)

    return True


def set_dark_mode(enabled):

    # Souldigger: «Light» stays light even if Windows is dark
    force_light = not enabled and config.sections["ui"].get("sd_theme") == "light"

    if not enabled and not force_light:
        # «System»: what Windows says, read by us (R2) and checked again every few seconds
        from pynicotine.gtkgui.widgets import sdtheme

        windows_dark = sdtheme.get_windows_dark_mode()
        _windows_dark_state["dark"] = windows_dark

        if windows_dark is not None:
            enabled = windows_dark
            force_light = not windows_dark

            if _windows_dark_state["timer_id"] is None:
                _windows_dark_state["timer_id"] = GLib.timeout_add_seconds(3, _check_windows_dark_mode)

    if LIBADWAITA_API_VERSION:
        color_scheme = Adw.ColorScheme.FORCE_DARK if enabled else Adw.ColorScheme.DEFAULT

        if force_light:
            color_scheme = Adw.ColorScheme.FORCE_LIGHT

        style_manager = Adw.StyleManager.get_default()
        style_manager.set_color_scheme(color_scheme)

        if (GTK_API_VERSION, GTK_MINOR_VERSION) >= (4, 20):
            on_dark_mode_media_query(style_manager)
        return

    if use_color_scheme_portal and not enabled:
        color_scheme = read_color_scheme()

        if color_scheme is not None:
            enabled = (color_scheme == ColorScheme.PREFER_DARK)

    if (GTK_API_VERSION, GTK_MINOR_VERSION) >= (4, 20):
        if enabled:
            GTK_SETTINGS.props.gtk_interface_color_scheme = Gtk.InterfaceColorScheme.DARK
        elif force_light:
            GTK_SETTINGS.props.gtk_interface_color_scheme = Gtk.InterfaceColorScheme.LIGHT
        else:
            GTK_SETTINGS.reset_property("gtk_interface_color_scheme")
        return

    GTK_SETTINGS.props.gtk_application_prefer_dark_theme = enabled


def set_use_header_bar(enabled):
    GTK_SETTINGS.props.gtk_dialogs_use_header = enabled


def set_default_font():

    if sys.platform == "win32":
        # Using larger font size than the default to match modern Windows apps
        GTK_SETTINGS.props.gtk_font_name = "Segoe UI 10"

    elif sys.platform == "darwin":
        # Using Helvetica Neue instead of the default font due to rendering
        # issues with the latter
        GTK_SETTINGS.props.gtk_font_name = "Helvetica Neue 13"

    else:
        return

    if GTK_API_VERSION == 3:
        return

    # Enable OS-specific font tweaks
    try:
        GTK_SETTINGS.props.gtk_font_rendering = Gtk.FontRendering.MANUAL  # pylint: disable=no-member
    except AttributeError:
        # GTK <4.16
        pass


def set_visual_settings(isolated_mode=False):

    if isolated_mode:
        # Hide minimize/maximize buttons in isolated mode (e.g. Broadway backend)
        GTK_SETTINGS.props.gtk_decoration_layout = ":close"
        GTK_SETTINGS.props.gtk_titlebar_right_click = "none"

    elif sys.platform == "darwin":
        # Left align window controls on macOS
        GTK_SETTINGS.props.gtk_decoration_layout = "close,minimize,maximize:"

    if os.environ.get("GDK_BACKEND") == "broadway":
        # Animations use a lot of CPU in Broadway, disable them
        GTK_SETTINGS.props.gtk_enable_animations = False

        if GTK_API_VERSION >= 4:
            GTK_SETTINGS.props.gtk_cursor_blink = False

    set_default_font()
    set_dark_mode(config.sections["ui"]["dark_mode"])
    set_use_header_bar(config.sections["ui"]["header_bar"])


def set_global_css():

    global_css_provider = Gtk.CssProvider()
    SOULDIGGER_CSS_PROVIDERS.append(global_css_provider)
    css_folder_path = os.path.join(GTK_GUI_FOLDER_PATH, "css")
    css = bytearray()

    with open(encode_path(os.path.join(css_folder_path, "style.css")), "rb") as file_handle:
        css += file_handle.read()

    if GTK_API_VERSION >= 4:
        add_provider_func = Gtk.StyleContext.add_provider_for_display  # pylint: disable=no-member
        display = Gdk.Display.get_default()

        with open(encode_path(os.path.join(css_folder_path, "style_gtk4.css")), "rb") as file_handle:
            css += file_handle.read()

        if sys.platform == "win32":
            with open(encode_path(os.path.join(css_folder_path, "style_gtk4_win32.css")), "rb") as file_handle:
                css += file_handle.read()

        elif sys.platform == "darwin":
            with open(encode_path(os.path.join(css_folder_path, "style_gtk4_darwin.css")), "rb") as file_handle:
                css += file_handle.read()

        elif os.environ.get("GDK_BACKEND") == "broadway":
            with open(encode_path(os.path.join(css_folder_path, "style_gtk4_broadway.css")), "rb") as file_handle:
                css += file_handle.read()

        if LIBADWAITA_API_VERSION:
            with open(encode_path(os.path.join(css_folder_path, "style_libadwaita.css")), "rb") as file_handle:
                css += file_handle.read()

        if SOULDIGGER_THEME_ENABLED:
            install_px_scaling()

            # Tema de Souldigger (necessita variables CSS i @media, GTK 4.20+).
            # L'accent i la mida de lletra van en un proveïdor a part (update_souldigger_css)
            with open(encode_path(os.path.join(css_folder_path, "style_souldigger.css")), "rb") as file_handle:
                css += scale_css_px(file_handle.read().decode()).encode()

        load_css(global_css_provider, css)

    else:
        add_provider_func = Gtk.StyleContext.add_provider_for_screen  # pylint: disable=no-member
        display = Gdk.Screen.get_default()

        with open(encode_path(os.path.join(css_folder_path, "style_gtk3.css")), "rb") as file_handle:
            css += file_handle.read()

        load_css(global_css_provider, css)

    add_provider_func(display, global_css_provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

    if SOULDIGGER_THEME_ENABLED and GTK_API_VERSION >= 4:
        add_provider_func(display, SOULDIGGER_ACCENT_PROVIDER, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        update_souldigger_css()

    if LIBADWAITA_API_VERSION and (GTK_API_VERSION, GTK_MINOR_VERSION) >= (4, 20):
        # El proveïdor es crea després de triar el mode fosc: li apliquem ara
        on_dark_mode_media_query(Adw.StyleManager.get_default())
    add_provider_func(display, CUSTOM_CSS_PROVIDER, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)


def set_global_style(isolated_mode=False):
    set_visual_settings(isolated_mode)
    set_global_css()
    update_custom_css()


# Icons #


if GTK_API_VERSION >= 4:
    ICON_THEME = Gtk.IconTheme.get_for_display(Gdk.Display.get_default())  # pylint: disable=no-member
else:
    ICON_THEME = Gtk.IconTheme.get_default()  # pylint: disable=no-member

CUSTOM_ICON_THEME_NAME = ".nicotine-icon-theme"
FILE_STATUS_ICON_LABELS = {
    "changes-prevent-symbolic": _("Private"),
    "folder-download-symbolic": _("Downloading")
}
FILE_TYPE_ICON_LABELS = {
    "application-x-executable-symbolic": _("Executable"),
    "folder-music-symbolic": _("Audio"),
    "folder-pictures-symbolic": _("Image"),
    "package-x-generic-symbolic": _("Archive"),
    "folder-documents-symbolic": _("Miscellaneous"),
    "folder-videos-symbolic": _("Video"),
    "x-office-document-symbolic": _("Document"),
    "emblem-documents-symbolic": _("Text")
}
SHARED_FOLDER_ICON_LABELS = {
    "dialog-warning-symbolic": _("Unreadable Folder")
}
USER_STATUS_ICON_LABELS = {
    "nplus-status-available": _("Online"),
    "nplus-status-away": _("Away"),
    "nplus-status-offline": _("Offline")
}
USER_STATUS_ICON_NAMES = {
    UserStatus.ONLINE: "nplus-status-available",
    UserStatus.AWAY: "nplus-status-away",
    UserStatus.OFFLINE: "nplus-status-offline"
}


def load_custom_icons(update=False):
    """Load custom icon theme if one is selected."""

    if update:
        GTK_SETTINGS.reset_property("gtk-icon-theme-name")

    icon_theme_path = os.path.join(config.data_folder_path, CUSTOM_ICON_THEME_NAME)
    icon_theme_path_encoded = encode_path(icon_theme_path)

    parent_icon_theme_name = GTK_SETTINGS.props.gtk_icon_theme_name

    if parent_icon_theme_name == CUSTOM_ICON_THEME_NAME:
        return

    try:
        # Create internal icon theme folder
        if os.path.exists(icon_theme_path_encoded):
            shutil.rmtree(icon_theme_path_encoded)

    except Exception as error:
        log.add_debug("Failed to remove custom icon theme folder %s: %s", (icon_theme_path, error))
        return

    user_icon_theme_path = config.sections["ui"]["icontheme"]

    if not user_icon_theme_path:
        return

    user_icon_theme_path = os.path.normpath(os.path.expandvars(user_icon_theme_path))
    log.add_debug("Loading custom icon theme from %s", user_icon_theme_path)

    theme_file_path = os.path.join(icon_theme_path, "index.theme")
    theme_file_contents = (
        "[Icon Theme]\n"
        "Name=Nicotine+ Icon Theme\n"
        "Inherits=" + parent_icon_theme_name + "\n"
        "Directories=.\n"
        "\n"
        "[.]\n"
        "Size=16\n"
        "MinSize=8\n"
        "MaxSize=512\n"
        "Type=Scalable"
    )

    try:
        # Create internal icon theme folder
        os.makedirs(icon_theme_path_encoded)

        # Create icon theme index file
        with open(encode_path(theme_file_path), "w", encoding="utf-8") as file_handle:
            file_handle.write(theme_file_contents)

    except Exception as error:
        log.add_debug("Failed to enable custom icon theme %s: %s", (user_icon_theme_path, error))
        return

    icon_names = (
        ("away", USER_STATUS_ICON_NAMES[UserStatus.AWAY]),
        ("online", USER_STATUS_ICON_NAMES[UserStatus.ONLINE]),
        ("offline", USER_STATUS_ICON_NAMES[UserStatus.OFFLINE]),
        ("hilite", "nplus-tab-highlight"),
        ("hilite3", "nplus-tab-changed"),
        ("trayicon_away", "nplus-tray-away"),
        ("trayicon_away", f"{pynicotine.__application_id__}-away"),
        ("trayicon_connect", "nplus-tray-connect"),
        ("trayicon_connect", f"{pynicotine.__application_id__}-connect"),
        ("trayicon_disconnect", "nplus-tray-disconnect"),
        ("trayicon_disconnect", f"{pynicotine.__application_id__}-disconnect"),
        ("trayicon_msg", "nplus-tray-msg"),
        ("trayicon_msg", f"{pynicotine.__application_id__}-msg"),
        ("n", pynicotine.__application_id__),
        ("n", f"{pynicotine.__application_id__}-symbolic")
    )
    extensions = (".png", ".svg", ".jpg", ".jpeg", ".bmp")

    # Move custom icons to internal icon theme location
    for original_name, replacement_name in icon_names:
        for extension in extensions:
            file_path = os.path.join(user_icon_theme_path, original_name + extension)
            file_path_encoded = encode_path(file_path)

            if not os.path.isfile(file_path_encoded):
                continue

            try:
                shutil.copyfile(
                    file_path_encoded,
                    encode_path(os.path.join(icon_theme_path, replacement_name + extension))
                )
                break

            except OSError as error:
                log.add(_("Error loading custom icon %(path)s: %(error)s"), {
                    "path": file_path,
                    "error": error
                })

    # Enable custom icon theme
    GTK_SETTINGS.props.gtk_icon_theme_name = CUSTOM_ICON_THEME_NAME


def load_icons():
    """Load custom icons necessary for the application to function."""

    paths = (
        config.data_folder_path,  # Custom internal icon theme
        os.path.join(GTK_GUI_FOLDER_PATH, "icons"),  # Support running from folder, as well as macOS and Windows
        os.path.join(sys.prefix, "share", "icons")  # Support Python venv
    )

    for path in paths:
        if GTK_API_VERSION >= 4:
            ICON_THEME.add_search_path(path)
        else:
            ICON_THEME.append_search_path(path)

    load_custom_icons()


def get_flag_icon_name(country_code):

    if not country_code:
        country_code = "xx"

    return f"nplus-flag-{country_code.lower()}"


def get_file_type_icon_name(basename):

    _basename_no_extension, separator, extension = basename.rpartition(".")

    if separator:
        extension = extension.lower()

        if extension in FileTypes.AUDIO:
            return "folder-music-symbolic"

        if extension in FileTypes.IMAGE:
            return "folder-pictures-symbolic"

        if extension in FileTypes.VIDEO:
            return "folder-videos-symbolic"

        if extension in FileTypes.ARCHIVE:
            return "package-x-generic-symbolic"

        if extension in FileTypes.DOCUMENT:
            return "x-office-document-symbolic"

        if extension in FileTypes.TEXT:
            return "emblem-documents-symbolic"

        if extension in FileTypes.EXECUTABLE:
            return "application-x-executable-symbolic"

    return "folder-documents-symbolic"


def on_icon_theme_changed(*_args):
    load_custom_icons()


ICON_THEME.connect("changed", on_icon_theme_changed)


# Fonts and Colors #


PANGO_STYLES = {
    Pango.Style.NORMAL: "normal",
    Pango.Style.ITALIC: "italic"
}
PANGO_WEIGHTS = {
    Pango.Weight.THIN: 100,
    Pango.Weight.ULTRALIGHT: 200,
    Pango.Weight.LIGHT: 300,
    Pango.Weight.SEMILIGHT: 350,
    Pango.Weight.BOOK: 380,
    Pango.Weight.NORMAL: 400,
    Pango.Weight.MEDIUM: 500,
    Pango.Weight.SEMIBOLD: 600,
    Pango.Weight.BOLD: 700,
    Pango.Weight.ULTRABOLD: 800,
    Pango.Weight.HEAVY: 900,
    Pango.Weight.ULTRAHEAVY: 1000
}
USER_STATUS_COLORS = {
    UserStatus.ONLINE: "useronline",
    UserStatus.AWAY: "useraway",
    UserStatus.OFFLINE: "useroffline"
}


# Rounded boxes: what's inside must not paint over their corners (D-305)
SD_ROUNDED_CLASSES = {"sd-card", "sd-list-card", "sd-chat-card", "sd-chat-sidebar", "sd-empty-card", "sd-wish-card"}


def add_css_class(widget, css_class):

    if GTK_API_VERSION >= 4:
        widget.add_css_class(css_class)              # pylint: disable=no-member

        if css_class in SD_ROUNDED_CLASSES:
            widget.set_overflow(Gtk.Overflow.HIDDEN)  # pylint: disable=no-member
        return

    widget.get_style_context().add_class(css_class)  # pylint: disable=no-member


def remove_css_class(widget, css_class):

    if GTK_API_VERSION >= 4:
        widget.remove_css_class(css_class)              # pylint: disable=no-member
        return

    widget.get_style_context().remove_class(css_class)  # pylint: disable=no-member


def load_css(css_provider, data):

    try:
        css_provider.load_from_string(data.decode())

    except AttributeError:
        try:
            css_provider.load_from_data(data.decode(), length=-1)

        except TypeError:
            css_provider.load_from_data(data)


def _get_custom_font_css():

    css = bytearray()

    for css_selector, font in (
        ("window, popover", config.sections["ui"]["globalfont"]),
        ("treeview", config.sections["ui"]["listfont"]),
        ("textview", config.sections["ui"]["textviewfont"]),
        (".chat-view textview", config.sections["ui"]["chatfont"]),
        (".search-view treeview", config.sections["ui"]["searchfont"]),
        (".transfers-view treeview", config.sections["ui"]["transfersfont"]),
        (".userbrowse-view treeview", config.sections["ui"]["browserfont"])
    ):
        font_description = Pango.FontDescription.from_string(font)

        if font_description.get_set_fields() & (Pango.FontMask.FAMILY | Pango.FontMask.SIZE):
            css += (
                f"""
                {css_selector} {{
                    font-family: '{font_description.get_family()}';
                    font-size: {font_description.get_size() // 1024}pt;
                    font-style: {PANGO_STYLES.get(font_description.get_style(), "normal")};
                    font-weight: {PANGO_WEIGHTS.get(font_description.get_weight(), "normal")};
                }}
                """.encode()
            )

    return css


def _is_color_valid(color_hex):
    return color_hex and Gdk.RGBA().parse(color_hex)


def _get_custom_color_css():

    css = bytearray()

    # User status colors
    online_color = config.sections["ui"]["useronline"]
    away_color = config.sections["ui"]["useraway"]
    offline_color = config.sections["ui"]["useroffline"]

    if _is_color_valid(online_color) and _is_color_valid(away_color) and _is_color_valid(offline_color):
        css += (
            f"""
            .user-status {{
                -gtk-icon-palette: success {online_color}, warning {away_color}, error {offline_color};
            }}
            """.encode()
        )

    # Text colors
    treeview_text_color = config.sections["ui"]["search"]

    # Souldigger: tabs with news use the accent (S-020). The old blue default of
    # Nicotine+ is still saved in existing configs, so it counts as no color.
    old_tab_color = "#497EC2"
    tab_changed_color = config.sections["ui"]["tab_changed"]
    tab_highlight_color = config.sections["ui"]["tab_hilite"]

    if str(tab_changed_color).upper() == old_tab_color:
        tab_changed_color = ""

    if str(tab_highlight_color).upper() == old_tab_color:
        tab_highlight_color = ""

    for css_selector, color in (
        (".notebook-tab", config.sections["ui"]["tab_default"]),
        (".notebook-tab-changed", tab_changed_color),
        (".notebook-tab-highlight", tab_highlight_color),
        ("entry", config.sections["ui"]["inputcolor"]),
        ("treeview .cell:not(:disabled):not(:selected):not(.progressbar)", treeview_text_color)
    ):
        if _is_color_valid(color):
            css += (
                f"""
                {css_selector} {{
                    color: {color};
                }}
                """.encode()
            )

    # Background colors
    for css_selector, color in (
        ("entry", config.sections["ui"]["textbg"]),
    ):
        if _is_color_valid(color):
            css += (
                f"""
                {css_selector} {{
                    background: {color};
                }}
                """.encode()
            )

    # Reset treeview column header colors
    if treeview_text_color:
        css += (
            b"""
            treeview header {
                color: initial;
            }
            """
        )

    # Workaround for GTK bug where tree view colors don't update until moving the
    # cursor over the widget. Changing the color of the text caret to a random one
    # forces the tree view to re-render with new icon/text colors (text carets are
    # never visible in our tree views, so usability is unaffected).
    css += (
        f"""
        treeview {{
            caret-color: #{random.randint(0, 0xFFFFFF):06x};
        }}

        treeview popover {{
            caret-color: initial;
        }}
        """.encode()
    )

    return css


def update_custom_css():

    using_custom_icon_theme = (GTK_SETTINGS.props.gtk_icon_theme_name == CUSTOM_ICON_THEME_NAME)
    css = bytearray(
        f"""
        .colored-icon {{
            -gtk-icon-style: {"regular" if using_custom_icon_theme else "symbolic"};
        }}
        """.encode()
    )
    css += _get_custom_font_css()
    css += _get_custom_color_css()

    load_css(CUSTOM_CSS_PROVIDER, css)


def update_tag_visuals(tag):

    color_hex = config.sections["ui"].get(tag.color_id)
    tag_props = tag.props

    if tag.secondary_callback and not config.sections["ui"]["usernamehotspots"]:
        color_hex = None

    if not color_hex:
        if tag_props.foreground_rgba:
            tag_props.foreground_rgba = None
    else:
        current_rgba = tag_props.foreground_rgba
        new_rgba = Gdk.RGBA()
        new_rgba.parse(color_hex)

        if current_rgba is None or not new_rgba.equal(current_rgba):
            tag_props.foreground_rgba = new_rgba

    # URLs
    if tag.url and tag_props.underline != Pango.Underline.SINGLE:
        tag_props.underline = Pango.Underline.SINGLE

    # Hotspots
    if not tag.callback_arg:
        return

    username_style = config.sections["ui"]["usernamestyle"]

    weight_style = Pango.Weight.BOLD if username_style == "bold" else Pango.Weight.NORMAL
    if tag_props.weight != weight_style:
        tag_props.weight = weight_style

    italic_style = Pango.Style.ITALIC if username_style == "italic" else Pango.Style.NORMAL
    if tag_props.style != italic_style:
        tag_props.style = italic_style

    underline_style = Pango.Underline.SINGLE if username_style == "underline" else Pango.Underline.NONE
    if tag_props.underline != underline_style:
        tag_props.underline = underline_style
