# SPDX-FileCopyrightText: 2026 Nicotine+ Contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Souldigger: the frame of the main window, as in the mockup (B-Win11, fase 4).

- Title bar: logo, «Souldigger», «BETA» and the window buttons.
- A row of top tabs that group Nicotine+'s pages (D-154):
  Search · Transfers (Downloads + Uploads) · Chat (Private + Rooms) · Browse ·
  Users (Following + Profiles) · My Shares. Interests is Discover, which is for v2.
- At the end of the row: light/dark, Settings and ··· (Help, About, Quit) (D-131, D-156).
- Each page keeps its own toolbar under the row; pages that share a tab get a
  switcher at the start of it («Downloads 7 | Uploads 6»).

Nicotine+'s notebook stays underneath, without its own tabs, so that everything that
changes pages (notifications, shortcuts, links) keeps working.
"""

from gi.repository import Gio
from gi.repository import GLib
from gi.repository import Gtk

from pynicotine.config import config
from pynicotine.core import core
from pynicotine.transfers import TransferStatus
from pynicotine.gtkgui.widgets.theme import add_css_class
from pynicotine.gtkgui.widgets.theme import remove_css_class
from pynicotine.gtkgui.widgets.theme import set_dark_mode
from pynicotine.utils import humanize
from pynicotine.utils import open_folder_path


class SouldiggerChrome:

    GROUPS = (
        # group id, label, icon, page ids, sub-labels
        ("search", _("Search"), "sd-search-symbolic", ("search",), ()),
        ("transfers", _("Transfers"), "sd-transfers-symbolic", ("downloads", "uploads"),
         (_("Downloads"), _("Uploads"))),
        ("chat", _("Chat"), "sd-chat-symbolic", ("private", "chatrooms"), (_("Messages"), _("Rooms"))),
        ("browse", _("Browse"), "sd-browse-symbolic", ("userbrowse",), ()),
        ("users", _("Users"), "sd-users-symbolic", ("userlist",), ()),
        ("myshares", _("My Shares"), "sd-shared-folder-symbolic", ("myshares",), ())
    )
    HIDDEN_PAGES = ("interests", "userinfo")  # Discover: v2 (D-218). Profiles: in Users (W-Usuaris, D-303)

    def __init__(self, window):

        self.window = window
        self.snap_layouts = None
        self.group_buttons = {}
        self.group_badges = {}
        self.group_of_page = {}
        self.last_page_of_group = {}
        self.sub_buttons = {}   # page_id: {page_id: (button, count label)}
        self.current_page_id = None
        self._updating = False

        for group_id, _label, _icon, page_ids, _sub_labels in self.GROUPS:
            self.last_page_of_group[group_id] = page_ids[0]

            for page_id in page_ids:
                self.group_of_page[page_id] = group_id

        # The Chat opens on the side you looked at last (D-317)
        if config.sections["souldigger"].get("chat_side") in {"private", "chatrooms"}:
            self.last_page_of_group["chat"] = config.sections["souldigger"]["chat_side"]

        self._create_header_bar()
        self._create_tab_row()
        self._align_toolbars()
        self._create_sub_switchers()
        self._arrange_status_bar()
        self._arrange_empty_states()

        from pynicotine.gtkgui.sdchat import ChatSidebar
        self.chat_sidebar = ChatSidebar(window)

        # Users: following list and the person's card, instead of Nicotine+'s buddy list and profiles
        from pynicotine.gtkgui.sdusers import UsersView
        window.sd_users = UsersView(window)
        window.sd_users.install(window.userlist_page)

        window.notebook.widget.set_show_tabs(False)

        # 12 px in the whole main window, as in the mockups. Without it, buttons, fields, drop-downs and
        # trees took the 14 px of the dialogs (about 15 px on the PC at 125 %; PC test M1)
        add_css_class(window.widget, "sd-main")

        for page_id in self.HIDDEN_PAGES:
            tab = window.tabs.get(page_id)

            if tab is not None:
                tab.page.set_visible(False)

        # Followed people are a page of their own here (Users › Following)
        config.sections["ui"]["buddylistinchatrooms"] = "tab"

        self._timer_id = GLib.timeout_add_seconds(1, self.update_counts)

    def destroy(self):

        if self._timer_id is not None:
            GLib.source_remove(self._timer_id)
            self._timer_id = None

    # Title bar #

    def _create_header_bar(self):

        self.header_bar = Gtk.HeaderBar(show_title_buttons=True)
        self.header_bar.set_title_widget(Gtk.Box())
        add_css_class(self.header_bar, "sd-titlebar")

        brand = Gtk.Box(spacing=12, valign=Gtk.Align.CENTER)
        logo = Gtk.Image(icon_name="sd-logo-symbolic")
        add_css_class(logo, "sd-logo")
        name_label = Gtk.Label(label="Souldigger")
        add_css_class(name_label, "sd-brand")
        beta_label = Gtk.Label(label="BETA", valign=Gtk.Align.CENTER)
        add_css_class(beta_label, "sd-beta")

        for widget in (logo, name_label, beta_label):
            brand.append(widget)

        # ← back from Settings, as Windows 11 apps do when Settings is inside the window
        self.back_button = Gtk.Button(icon_name="sd-arrow-left-symbolic", valign=Gtk.Align.CENTER,
                                      tooltip_text=_("Back"), visible=False)
        add_css_class(self.back_button, "sd-titlebar-back")
        self.back_button.connect("clicked", lambda *_args: self.hide_settings())
        self.header_bar.pack_start(self.back_button)
        self.header_bar.pack_start(brand)
        self.content_stack = None

    # Settings in the main window (B-Config) #

    def show_settings(self, settings_widget):

        if self.content_stack is None:
            main_content = self._get_content()
            self._set_content(None)

            self.content_stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE,
                                           transition_duration=83)
            self.content_stack.add_named(main_content, "main")
            self.content_stack.add_named(settings_widget, "settings")
            self._set_content(self.content_stack)

        self.content_stack.set_visible_child_name("settings")
        self.back_button.set_visible(True)
        settings_widget.child_focus(Gtk.DirectionType.TAB_FORWARD)

    def hide_settings(self):

        if self.content_stack is None:
            return

        self.content_stack.set_visible_child_name("main")
        self.back_button.set_visible(False)

    def show_header_bar(self):

        window = self.window.widget

        if window.get_titlebar() is not self.header_bar:
            window.set_titlebar(self.header_bar)
            # GTK names the window buttons in the language of Windows («Cerrar»): ours instead (PC review E10)
            window.connect("notify::maximized", lambda *_args: GLib.idle_add(self._translate_window_buttons))
            self.header_bar.connect("map", lambda *_args: GLib.idle_add(self._translate_window_buttons))

            # Snap Layouts when you hover the maximize button, as in Windows 11 (R6)
            from pynicotine.gtkgui.sdsnap import SnapLayouts
            self.snap_layouts = SnapLayouts(window, self.header_bar)

        window.set_show_menubar(False)

    @staticmethod
    def on_open_downloads_folder(*_args):
        open_folder_path(core.downloads.get_default_download_folder(), create_folder=True)

    def _translate_window_buttons(self):

        tooltips = {
            "minimize": _("Minimize"),
            "maximize": _("Restore") if self.window.widget.is_maximized() else _("Maximize"),
            "close": _("Close")
        }

        def walk(widget):
            child = widget.get_first_child()

            while child is not None:
                if isinstance(child, Gtk.Button):
                    for css_class, text in tooltips.items():
                        if child.has_css_class(css_class):
                            child.set_tooltip_text(text)
                else:
                    walk(child)

                child = child.get_next_sibling()

        walk(self.header_bar)
        return False

    # Top tabs #

    def get_ordered_groups(self):
        """D-324: the classic order of SoulseekQt by default, changed in Settings › Appearance."""

        order = config.sections["souldigger"].get("tab_order") or []
        position = {group_id: index for index, group_id in enumerate(order)}
        return sorted(self.GROUPS, key=lambda group: position.get(group[0], len(position)))

    def update_tab_order(self):

        child = self.tabs_box.get_first_child()

        while child is not None:
            next_child = child.get_next_sibling()
            self.tabs_box.remove(child)
            child = next_child

        for index, (group_id, *_rest) in enumerate(self.get_ordered_groups()):
            if index:
                separator = Gtk.Separator(orientation=Gtk.Orientation.VERTICAL)
                add_css_class(separator, "sd-tab-sep")
                self.tabs_box.append(separator)

            self.tabs_box.append(self.group_buttons[group_id])

    def _create_tab_row(self):

        self.tab_row = Gtk.Box()
        add_css_class(self.tab_row, "sd-tabrow")
        self.tabs_box = Gtk.Box()
        self.tab_row.append(self.tabs_box)

        for group_id, label, icon_name, _page_ids, _sub_labels in self.GROUPS:
            content = Gtk.Box(spacing=8)
            content.append(Gtk.Image(icon_name=icon_name))
            content.append(Gtk.Label(label=label))

            badge = Gtk.Label(visible=False, valign=Gtk.Align.CENTER)
            add_css_class(badge, "sd-badge")
            content.append(badge)

            button = Gtk.ToggleButton(child=content)
            add_css_class(button, "sd-maintab")
            button.connect("toggled", self.on_group_toggled, group_id)

            self.group_buttons[group_id] = button
            self.group_badges[group_id] = badge

        self.update_tab_order()

        end_box = Gtk.Box(spacing=2, hexpand=True, halign=Gtk.Align.END, valign=Gtk.Align.CENTER)
        add_css_class(end_box, "sd-tabrow-end")

        self.theme_button = Gtk.Button(icon_name="sd-theme-dark-symbolic")
        self.theme_button.connect("clicked", self.on_toggle_theme)

        self.settings_button = settings_button = Gtk.Button(icon_name="sd-settings-symbolic",
                                                            tooltip_text=_("Settings"))
        settings_button.set_action_name("app.preferences")

        menu = Gio.Menu()
        menu.append(_("Help and Shortcuts"), "app.keyboard-shortcuts")
        menu.append(_("Guided Tour"), "app.guided-tour")
        menu.append(_("About Souldigger"), "app.about")
        menu.append(_("Quit Souldigger"), "app.quit")
        self.more_button = more_button = Gtk.MenuButton(icon_name="sd-more-symbolic", tooltip_text=_("More"),
                                                        menu_model=menu)

        # The downloads folder in one click, as in SoulseekQt (D-311)
        self.downloads_folder_button = Gtk.Button(icon_name="sd-folder-open-symbolic",
                                                  tooltip_text=_("Open the downloads folder"))
        self.downloads_folder_button.connect("clicked", self.on_open_downloads_folder)
        add_css_class(self.downloads_folder_button, "sd-icon-button")
        end_box.append(self.downloads_folder_button)

        # The bell (D-150)
        from pynicotine.gtkgui.sdbell import ActivityBell
        self.bell = ActivityBell(self.window)
        end_box.append(self.bell.button)

        for button in (self.theme_button, settings_button):
            add_css_class(button, "sd-icon-button")
            end_box.append(button)

        # You, at the top right (D-357): your initial and a status dot. Its menu takes you to your profile,
        # history and statistics, and changes your status. «My Profile» leaves the ··· menu.
        end_box.append(self._create_me_button())

        add_css_class(more_button, "sd-icon-button")
        end_box.append(more_button)

        self.tab_row.append(end_box)
        self.window.content.prepend(self.tab_row)
        self.update_theme_button()

        from pynicotine.gtkgui.application import LIBADWAITA_API_VERSION

        if LIBADWAITA_API_VERSION:
            from gi.repository import Adw  # pylint: disable=no-name-in-module
            Adw.StyleManager.get_default().connect("notify::dark", self.update_theme_button)

    def _create_me_button(self):

        application = self.window.application

        for page_id in ("profile", "history", "stats"):
            action = Gio.SimpleAction(name="sd-my-" + page_id)
            action.connect("activate", self.on_show_own_page, page_id)
            application.add_action(action)

        # The name line of the menu, greyed out (app.disabled has a shortcut of its own)
        application.add_action(Gio.SimpleAction(name="sd-me-header", enabled=False))

        self.me_menu = Gio.Menu()
        self.me_button = Gtk.MenuButton(menu_model=self.me_menu, valign=Gtk.Align.CENTER,
                                        tooltip_text=_("My Profile"))
        add_css_class(self.me_button, "sd-icon-button")
        add_css_class(self.me_button, "sd-me-button")

        overlay = Gtk.Overlay()
        self.me_initial = Gtk.Label(xalign=0.5, valign=Gtk.Align.CENTER, halign=Gtk.Align.CENTER)
        add_css_class(self.me_initial, "sd-me-initial")
        overlay.set_child(self.me_initial)

        self.me_dot = Gtk.Box(halign=Gtk.Align.END, valign=Gtk.Align.END)
        add_css_class(self.me_dot, "sd-me-dot")
        overlay.add_overlay(self.me_dot)
        self.me_button.set_child(overlay)

        from pynicotine.events import events

        for event_name in ("server-login", "server-disconnect", "user-status"):
            events.connect(event_name, self.update_me_button)

        self.update_me_button()
        return self.me_button

    def update_me_button(self, *_args):

        from pynicotine.slskmessages import UserStatus

        status = core.users.login_status if core.users is not None else UserStatus.OFFLINE
        username = (core.users.login_username if core.users is not None else None) or \
            config.sections["server"]["login"] or ""

        self.me_initial.set_text(username[:1].upper() or "?")

        for css_class in ("sd-online", "sd-absent", "sd-offline"):
            remove_css_class(self.me_dot, css_class)

        add_css_class(self.me_dot, {UserStatus.ONLINE: "sd-online", UserStatus.AWAY: "sd-absent"}.get(
            status, "sd-offline"))

        status_text = {UserStatus.ONLINE: _("Connected"), UserStatus.AWAY: _("Away")}.get(status, _("Disconnected"))
        self.me_button.set_tooltip_text(f"{username} · {status_text}" if username else _("My Profile"))

        # Your name and status on top, then your pages, then the status you can change to
        self.me_menu.remove_all()
        header = Gio.Menu()
        header.append(f"{username} · {status_text}" if username else status_text, "app.sd-me-header")
        self.me_menu.append_section(None, header)

        pages = Gio.Menu()
        pages.append(_("My Profile"), "app.sd-my-profile")
        pages.append(_("History"), "app.sd-my-history")
        pages.append(_("Statistics"), "app.sd-my-stats")
        self.me_menu.append_section(None, pages)

        status_section = Gio.Menu()

        if status == UserStatus.OFFLINE:
            status_section.append(_("Connect"), "app.connect")
        else:
            status_section.append(_("Set as Connected") if status == UserStatus.AWAY else _("Set as Away"),
                                  "app.away")
            status_section.append(_("Disconnect"), "app.disconnect")

        self.me_menu.append_section(None, status_section)

    def on_show_own_page(self, _action, _parameter, page_id):

        users_view = getattr(self.window, "sd_users", None)

        if users_view is not None:
            self.window.change_main_page(self.window.userlist_page)
            users_view.show_own_profile(page_id)

    def on_group_toggled(self, button, group_id):

        if self._updating:
            return

        if not button.get_active():
            # A tab can't be unselected by clicking it again
            self._set_active_group(self.group_of_page.get(self.current_page_id))
            return

        page_id = self.last_page_of_group[group_id]
        tab = self.window.tabs.get(page_id)

        if tab is not None:
            self.window.change_main_page(tab.page)

    def select_group_num(self, num):
        """Ctrl+1…6: the main tabs, in order."""

        groups = self.get_ordered_groups()

        if num > len(groups):
            return False

        group_id = groups[num - 1][0]
        button = self.group_buttons[group_id]

        if not button.get_visible():
            return True

        if button.get_active():
            self.on_group_toggled(button, group_id)
        else:
            button.set_active(True)

        return True

    def _set_active_group(self, active_group_id):

        self._updating = True

        for group_id, button in self.group_buttons.items():
            button.set_active(group_id == active_group_id)

        self._updating = False

    def on_toggle_theme(self, *_args):

        from pynicotine.gtkgui.application import LIBADWAITA_API_VERSION

        if LIBADWAITA_API_VERSION:
            from gi.repository import Adw  # pylint: disable=no-name-in-module
            is_dark = Adw.StyleManager.get_default().get_dark()
        else:
            is_dark = config.sections["ui"]["dark_mode"]

        config.sections["ui"]["dark_mode"] = not is_dark
        config.sections["ui"]["sd_theme"] = "light" if is_dark else "dark"
        set_dark_mode(not is_dark)
        self.update_theme_button()

    # Light and dark change at once, as in Windows 11 and its apps (D-339: no fade) #

    def _get_content(self):
        return self.window.widget.get_child()

    def _set_content(self, widget):
        self.window.widget.set_child(widget)

    def update_theme_button(self, *_args):

        from pynicotine.gtkgui.application import LIBADWAITA_API_VERSION

        is_dark = config.sections["ui"]["dark_mode"]

        if LIBADWAITA_API_VERSION:
            # «System» can be dark too
            from gi.repository import Adw  # pylint: disable=no-name-in-module
            is_dark = Adw.StyleManager.get_default().get_dark()

        self.theme_button.set_visible(config.sections["ui"].get("sd_theme_button", True))
        self.theme_button.set_icon_name("sd-theme-dark-symbolic" if is_dark else "sd-theme-light-symbolic")
        self.theme_button.set_tooltip_text(_("Light Mode") if is_dark else _("Dark Mode"))

    def _align_toolbars(self):
        """The fields and buttons of each page's top bar start where the card under them starts
        (12 px from the window edge), as in the mockup."""

        for tab in self.window.tabs.values():
            toolbar_content = next(iter(tab.toolbar), None)

            if toolbar_content is not None:
                toolbar_content.set_margin_start(12)
                toolbar_content.set_margin_end(12)

    # Pages that share a tab #

    def _create_sub_switchers(self):

        for _group_id, _label, _icon, page_ids, sub_labels in self.GROUPS:
            if len(page_ids) < 2:
                continue

            for page_id in page_ids:
                tab = self.window.tabs.get(page_id)

                if tab is None:
                    continue

                # Text 24 px from the window edge, as in the mockup (PC review M7)
                switcher = Gtk.Box(valign=Gtk.Align.CENTER)
                add_css_class(switcher, "sd-subtabs")
                buttons = {}

                for sub_page_id, sub_label in zip(page_ids, sub_labels):
                    content = Gtk.Box(spacing=4)
                    content.append(Gtk.Label(label=sub_label))
                    count_label = Gtk.Label(visible=False)
                    add_css_class(count_label, "sd-subtab-count")
                    content.append(count_label)

                    button = Gtk.ToggleButton(child=content, active=(sub_page_id == page_id))
                    add_css_class(button, "sd-view-tab")
                    button.connect("clicked", self.on_sub_tab_clicked, sub_page_id, page_id)
                    switcher.append(button)
                    buttons[sub_page_id] = (button, count_label)

                toolbar_content = next(iter(tab.toolbar))
                toolbar_content.prepend(switcher)
                self.sub_buttons[page_id] = buttons

    def on_sub_tab_clicked(self, button, sub_page_id, page_id):

        # Each page has its own switcher: the button of the page itself stays on
        button.set_active(sub_page_id == page_id)

        if sub_page_id != page_id:
            self.window.change_main_page(self.window.tabs[sub_page_id].page)

    # Status bar: «● Connected · You share 4,212 files (38 locked) · minimum…» … ↓ ↑ #

    def _arrange_status_bar(self):

        window = self.window
        status_button = window.user_status_button
        self.status_bar = window.status_label.get_parent().get_parent()
        add_css_class(self.status_bar, "sd-statusbar")

        status_button.get_parent().remove(status_button)
        self.status_bar.prepend(status_button)
        add_css_class(status_button, "sd-status-button")

        self.shares_summary_label = Gtk.Label(xalign=0, ellipsize=3)  # Pango.EllipsizeMode.END
        add_css_class(self.shares_summary_label, "sd-shares-summary")
        self.status_bar.insert_child_after(self.shares_summary_label, status_button)

        # What the current page sums up, e.g. «9 albums» in Transfers (D-334)
        self.page_summary_label = Gtk.Label(xalign=1, visible=False, margin_end=12)
        add_css_class(self.page_summary_label, "sd-shares-summary")
        self.status_bar.insert_child_after(self.page_summary_label, self.shares_summary_label)

        connections_button = window.download_status_button.get_parent().get_first_child()

        if connections_button is not window.download_status_button:
            # Not in the mockup; still in the transfer statistics
            connections_button.set_visible(False)

        # B-Win11 status bar (D-298): status · what you share · ↓ speed ↑ speed. No log lines
        # («Rescan complete…», privileges), and no button for the log pane.
        window.status_label.get_parent().set_visible(False)
        window.user_status_label.set_text(_("Disconnected"))
        self.shares_summary_label.set_hexpand(True)
        self._hide_log_pane_button(self.status_bar)

        for button, icon_name in ((window.download_status_button, "sd-arrow-download-symbolic"),
                                  (window.upload_status_button, "sd-arrow-upload-symbolic")):
            icon = button.get_child()

            while icon is not None and not isinstance(icon, Gtk.Image):
                icon = icon.get_first_child()

            if icon is not None:
                icon.set_from_icon_name(icon_name)

    empty_text_labels = {}

    def _arrange_empty_states(self):
        """W-Buides (D-299): Nicotine+'s empty pages (128 px grey icon and a big title) become
        the mockup's: 44 px icon in --t3, 14 px title and a short explanation."""

        empty_states = {
            "downloads": (
                "sd-arrow-download-symbolic", _("You haven't downloaded anything yet"),
                _("Search for an artist or a record. What you download will show up here, grouped by album, "
                  "and will move to your downloads folder when it's complete.")),
            "uploads": (
                "sd-arrow-upload-symbolic", _("Nobody has downloaded anything from you yet"),
                _("Your files are already visible on the network. When someone downloads something from you, "
                  "you'll see who, what and when here.")),
            "userinfo": (
                "sd-users-symbolic", _("No profile is open"),
                _("Open someone's profile from a search result, the chat or the people you follow.")),
            "private": (
                "sd-chat-symbolic", _("No private conversations"),
                _("Start one from a search result, someone's profile or the people you follow.")),
            "userlist": (
                "sd-users-symbolic", _("You don't follow anyone yet"),
                _("You can follow someone from the chat, from search results or from their profile.")),
            "chatrooms": (
                "sd-chat-symbolic", _("You're not in any room"),
                _("Join one from «All Rooms» on the left, or create a private room."))
        }

        for page_id, (icon_name, title, text) in empty_states.items():
            tab = self.window.tabs.get(page_id)

            if tab is None:
                continue

            image = self._find_empty_state_image(tab.page)

            if image is None:
                continue

            image.set_from_icon_name(icon_name)
            image.set_pixel_size(-1)  # 36 px from the CSS, which follows the Windows scale
            image.remove_css_class("dim-label")
            add_css_class(image, "sd-empty-icon")

            outer_box = image.get_parent()
            outer_box.set_spacing(8)
            add_css_class(outer_box, "sd-empty-state")
            text_box = image.get_next_sibling()

            if text_box is None:
                continue

            text_box.set_spacing(8)
            text_box.set_halign(Gtk.Align.CENTER)
            title_label = text_box.get_first_child()
            text_label = title_label.get_next_sibling() if title_label is not None else None

            if title_label is not None:
                title_label.remove_css_class("title-1")
                add_css_class(title_label, "sd-empty-title")
                title_label.set_text(title)

            if text_label is not None:
                text_label.set_text(text)
                text_label.set_max_width_chars(66)
                add_css_class(text_label, "sd-empty-text")
                self.empty_text_labels[page_id] = text_label

            # As in W-Buides: inside a card, with the main action under the text
            card = outer_box.get_parent()

            if isinstance(card, Gtk.Box):
                add_css_class(card, "sd-empty-card")

            buttons = self._get_empty_state_buttons(page_id)

            if buttons is not None:
                text_box.append(buttons)

        self.update_empty_texts()

    def _get_empty_state_buttons(self, page_id):

        window = self.window
        actions = {
            "downloads": (_("Search for the First Time"), "sd-search-symbolic",
                          lambda *_args: window.change_main_page(window.search_page)),
            # No button: no need to push people to lock things (Víctor, 12-12)
            "uploads": None,
            "chatrooms": (_("All Rooms"), "sd-globe-symbolic",
                          lambda *_args: window.application.lookup_action("room-list").activate()),
            "userbrowse": None,
            "private": None
        }
        action = actions.get(page_id)

        if action is None:
            return None

        label, icon_name, callback = action
        content = Gtk.Box(spacing=8)
        content.append(Gtk.Image(icon_name=icon_name))
        content.append(Gtk.Label(label=label))
        button = Gtk.Button(child=content, halign=Gtk.Align.CENTER, margin_top=8)
        add_css_class(button, "suggested-action")
        add_css_class(button, "sd-empty-button")
        button.connect("clicked", callback)
        return button

    def update_empty_texts(self):
        """Texts with real data, as in W-Buides: your downloads folder, how many files you share."""

        text_label = self.empty_text_labels.get("downloads")

        if text_label is not None and core.downloads is not None:
            text_label.set_text(
                _("Search for an artist or a record. What you download will show up here, grouped by album, "
                  "and will move to %s when it's complete.") % core.downloads.get_default_download_folder())

        text_label = self.empty_text_labels.get("uploads")

        if text_label is not None and core.shares is not None:
            text_label.set_text(
                _("Your %s files are already visible on the network. When someone downloads something from you, "
                  "you'll see who, what and when here.") % humanize(core.shares.get_num_shared_files()))

    def _find_empty_state_image(self, widget):

        child = widget.get_first_child()

        while child is not None:
            # 128 px in the .ui file, or more at 125 % (the .ui sizes follow the Windows scale)
            if isinstance(child, Gtk.Image) and child.get_pixel_size() >= 128:
                return child

            found = self._find_empty_state_image(child)

            if found is not None:
                return found

            child = child.get_next_sibling()

        return None

    def _hide_log_pane_button(self, widget):

        child = widget.get_first_child()

        while child is not None:
            if isinstance(child, Gtk.Actionable) and child.get_action_name() == "win.show-log-pane":
                child.set_visible(False)
                return

            self._hide_log_pane_button(child)
            child = child.get_next_sibling()

    def update_shares_summary(self):

        shares = core.shares

        if shares is None:
            return

        num_locked = len(shares.share_dbs.get("buddy_files", {}))
        text = _("You share %(num)s files") % {"num": humanize(shares.get_num_shared_files())}

        if num_locked:
            text = _("You share %(num)s files (%(locked)s locked)") % {
                "num": humanize(shares.get_num_shared_files()), "locked": humanize(num_locked)}

        minimum = core.leechrules.get_minimum() if core.leechrules is not None else 0

        if minimum > 0:
            text += " · " + _("minimum to download from you: %s files") % humanize(minimum)

        if self.shares_summary_label.get_text() != text:
            self.shares_summary_label.set_text(text)

    def set_page_summary(self, text):

        if self.page_summary_label.get_text() != text:
            self.page_summary_label.set_text(text)

        self.page_summary_label.set_visible(bool(text))

    # State #

    def set_active_page(self, page_id):
        """Called when the main notebook changes page: shows its toolbar under the tabs."""

        window = self.window
        previous_page_id = self.current_page_id

        if previous_page_id and previous_page_id != page_id:
            window.tabs[previous_page_id].toolbar.set_visible(False)
            self.set_page_summary("")

        for widget in window.tabs[page_id].toolbar_end_content:
            if isinstance(widget, Gtk.Button):
                add_css_class(widget, "flat")

        window.tabs[page_id].toolbar.set_visible(True)
        self.current_page_id = page_id
        self.chat_sidebar.set_active_page(page_id)

        group_id = self.group_of_page.get(page_id)

        if group_id is not None:
            self.last_page_of_group[group_id] = page_id

        self._set_active_group(group_id)
        self.update_counts()

        if page_id in {"downloads", "uploads"}:
            self.update_empty_texts()

    def update_counts(self):

        window = self.window
        unread_main_pages = window.notebook.unread_pages

        # Chat: number of private conversations with new messages, as in the mockup
        num_unread_chats = len(getattr(window.privatechat, "unread_pages", ()))

        num_downloading = 0

        if config.sections["souldigger"]["transfers_tab_count"]:
            num_downloading = sum(
                1 for transfer in core.downloads.transfers.values() if transfer.status == TransferStatus.TRANSFERRING)

        for group_id, _label, _icon, page_ids, _sub_labels in self.GROUPS:
            badge = self.group_badges[group_id]
            button = self.group_buttons[group_id]
            has_news = any(window.tabs[page_id].page in unread_main_pages for page_id in page_ids)

            if group_id == "chat" and num_unread_chats:
                badge.set_text(str(num_unread_chats))
                badge.set_visible(True)

            elif group_id == "transfers" and num_downloading:
                # Only the files downloading right now (Víctor, 12-12; it can be turned off)
                badge.set_text(str(num_downloading))
                badge.set_visible(True)
            else:
                badge.set_visible(False)

            if has_news:
                add_css_class(button, "sd-has-news")
            else:
                remove_css_class(button, "sd-has-news")

        self.update_shares_summary()

        # Downloads 7 | Uploads 6
        counts = {
            "downloads": len(window.downloads.transfer_list),
            "uploads": len(window.uploads.transfer_list)
        }

        for buttons in self.sub_buttons.values():
            for sub_page_id, (_button, count_label) in buttons.items():
                count = counts.get(sub_page_id)

                if count:
                    count_label.set_text(str(count))
                    count_label.set_visible(True)
                else:
                    count_label.set_visible(False)

        return True
