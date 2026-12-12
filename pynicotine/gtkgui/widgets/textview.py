# SPDX-FileCopyrightText: 2020-2025 Nicotine+ Contributors
# SPDX-License-Identifier: GPL-3.0-or-later

import re
import time

from gi.repository import Gdk
from gi.repository import GLib
from gi.repository import Gtk
from gi.repository import Pango

from pynicotine.core import core
from pynicotine.gtkgui.application import GTK_API_VERSION
from pynicotine.gtkgui.widgets import clipboard
from pynicotine.gtkgui.widgets.accelerator import Accelerator
from pynicotine.gtkgui.widgets.theme import update_tag_visuals
from pynicotine.gtkgui.widgets.theme import USER_STATUS_COLORS
from pynicotine.slskmessages import MessageType, UserStatus
from pynicotine.utils import find_whole_word
from pynicotine.utils import open_uri


AUTOMATIC_MESSAGE_PREFIX = "[Automatic Message] "


class TextView:

    try:
        if GTK_API_VERSION >= 4:
            DEFAULT_CURSOR = Gdk.Cursor(name="default")
            POINTER_CURSOR = Gdk.Cursor(name="pointer")
            TEXT_CURSOR = Gdk.Cursor(name="text")
        else:
            DEFAULT_CURSOR = Gdk.Cursor.new_from_name(Gdk.Display.get_default(), "default")
            POINTER_CURSOR = Gdk.Cursor.new_from_name(Gdk.Display.get_default(), "pointer")
            TEXT_CURSOR = Gdk.Cursor.new_from_name(Gdk.Display.get_default(), "text")

    except TypeError:
        # Broken cursor theme, but what can we do...
        DEFAULT_CURSOR = POINTER_CURSOR = TEXT_CURSOR = None

    MAX_NUM_LINES = 50000
    URL_REGEX = re.compile("(\\w+\\://[^\\s]+)|(www\\.\\w+\\.[^\\s]+)|(mailto\\:[^\\s]+)")

    def __init__(self, parent, auto_scroll=False, parse_urls=True, editable=True,
                 horizontal_margin=12, vertical_margin=8, pixels_above_lines=1, pixels_below_lines=1,
                 message_entry=None):

        self.widget = Gtk.TextView(
            accepts_tab=False, editable=editable,
            left_margin=horizontal_margin, right_margin=horizontal_margin,
            top_margin=vertical_margin, bottom_margin=vertical_margin,
            pixels_above_lines=pixels_above_lines, pixels_below_lines=pixels_below_lines,
            visible=True,

            # Faster line wrap mode (WORD instead of WORD_CHAR) to prevent freezing when
            # long lines are added (e.g. log or user description views).
            wrap_mode=Gtk.WrapMode.WORD
        )

        if GTK_API_VERSION >= 4:
            parent.set_child(self.widget)  # pylint: disable=no-member
        else:
            parent.add(self.widget)        # pylint: disable=no-member

        self.textbuffer = self.widget.get_buffer()
        self.scrollable = self.widget.get_ancestor(Gtk.ScrolledWindow)
        scrollable_container = self.scrollable.get_ancestor(Gtk.Box)

        self.adjustment = self.scrollable.get_vadjustment()
        self.auto_scroll = auto_scroll
        self.adjustment_bottom = self.adjustment_value = 0
        self.notify_upper_handler = self.adjustment.connect("notify::upper", self.on_adjustment_upper_changed)
        self.notify_value_handler = self.adjustment.connect("notify::value", self.on_adjustment_value_changed)

        self.pressed_x = self.pressed_y = 0
        self.parse_urls = parse_urls
        self.message_entry = message_entry

        if GTK_API_VERSION >= 4:
            self.textbuffer.set_enable_undo(editable)

            self.gesture_click_primary = Gtk.GestureClick()
            scrollable_container.add_controller(self.gesture_click_primary)

            self.gesture_click_secondary = Gtk.GestureClick()
            scrollable_container.add_controller(self.gesture_click_secondary)

            self.cursor_window = self.widget

            self.motion_controller = Gtk.EventControllerMotion()
            self.motion_controller.connect("motion", self.on_move_cursor)
            self.widget.add_controller(self.motion_controller)     # pylint: disable=no-member
        else:
            self.gesture_click_primary = Gtk.GestureMultiPress(widget=scrollable_container)
            self.gesture_click_secondary = Gtk.GestureMultiPress(widget=scrollable_container)

            self.cursor_window = None

            self.widget.connect("motion-notify-event", self.on_move_cursor_event)

        self.gesture_click_primary.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        self.gesture_click_primary.connect("released", self.on_released_primary)

        self.gesture_click_secondary.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        self.gesture_click_secondary.set_button(Gdk.BUTTON_SECONDARY)
        self.gesture_click_secondary.connect("pressed", self.on_pressed_secondary)

        if self.message_entry is not None:
            Accelerator("Down", self.widget, self.on_page_down_accelerator)
            Accelerator("Page_Down", self.widget, self.on_page_down_accelerator)

    def destroy(self):

        # Prevent updates while destroying widget
        self.adjustment.disconnect(self.notify_upper_handler)
        self.adjustment.disconnect(self.notify_value_handler)

        self.__dict__.clear()

    def scroll_bottom(self):
        self.adjustment_value = (self.adjustment.get_upper() - self.adjustment.get_page_size())
        self.adjustment.set_value(self.adjustment_value)

    def _generate_hypertext(self, text, tag=None):

        if self.parse_urls and ("://" in text or "www." in text or "mailto:" in text):
            # Match first url
            match = self.URL_REGEX.search(text)

            while match:
                yield (text[:match.start()], tag)

                url = match.group()
                yield (url, self.create_tag("urlcolor", url=url))

                # Match remaining url
                text = text[match.end():]
                match = self.URL_REGEX.search(text)

        yield (text, tag)

    def _insert_line(self, text_line, prepend=False):

        line_number = 0 if prepend else self.textbuffer.get_line_count()
        iterator = self.get_iter_at_line(line_number)
        offset = iterator.get_offset()
        second_iterator = None

        # None tag on line breaks to prevent wrong color glitch on next line
        if prepend and self.textbuffer.get_char_count() > 0:
            text_line.append(("\n", None))

        elif line_number > 1 or self.textbuffer.get_char_count() > 0:
            text_line.insert(0, ("\n", None))

        self.textbuffer.insert(iterator, "".join(text for text, _tag in text_line))

        paragraph_tag = getattr(self, "sd_paragraph_tag", None)

        if paragraph_tag is not None:
            start_iter = self.textbuffer.get_iter_at_offset(offset)
            end_iter = self.textbuffer.get_iter_at_offset(offset + sum(len(text) for text, _tag in text_line))
            self.textbuffer.apply_tag(paragraph_tag, start_iter, end_iter)

        for text, tag in text_line:
            if tag is None:
                offset += len(text)
                continue

            if second_iterator is None:
                second_iterator = iterator.copy()

            iterator.set_offset(offset)
            offset += len(text)
            second_iterator.set_offset(offset)

            self.textbuffer.apply_tag(tag, iterator, second_iterator)

        self._remove_old_lines(line_number)

    def _remove_old_lines(self, num_lines):

        if num_lines < self.MAX_NUM_LINES:
            return

        # Optimization: remove lines in batches
        start_iter = self.textbuffer.get_start_iter()
        end_line = (num_lines - (self.MAX_NUM_LINES - 1000))
        end_iter = self.get_iter_at_line(end_line)

        self.textbuffer.delete(start_iter, end_iter)
        self.add_line("--- overflow ---", prepend=True)

    def add_line(self, message, prepend=False, timestamp_format=None):
        """Append or prepend a new line of unformatted text."""

        line = []

        if timestamp_format:
            # Create new timestamped string (use current localtime)
            line.append((time.strftime(timestamp_format, time.localtime()), None))
            line.append((" ", None))

        # Highlight urls, if found and tag them
        line.extend(self._generate_hypertext(message))

        self._insert_line(line, prepend=prepend)

    def get_iter_at_line(self, line_number):

        iterator = self.textbuffer.get_iter_at_line(line_number)

        if GTK_API_VERSION >= 4:
            _position_found, iterator = iterator

        return iterator

    def get_has_selection(self):
        return self.textbuffer.get_has_selection()

    def get_text(self):

        start_iter = self.textbuffer.get_start_iter()
        end_iter = self.textbuffer.get_end_iter()

        return self.textbuffer.get_text(start_iter, end_iter, include_hidden_chars=True)

    def get_tags_for_pos(self, pos_x, pos_y):

        buf_x, buf_y = self.widget.window_to_buffer_coords(Gtk.TextWindowType.WIDGET, pos_x, pos_y)
        over_text, iterator, _trailing = self.widget.get_iter_at_position(buf_x, buf_y)

        if not over_text:
            # Iterators are returned for whitespace after the last character, avoid accidental URL clicks
            return []

        return iterator.get_tags()

    def get_url_for_current_pos(self):

        for tag in self.get_tags_for_pos(self.pressed_x, self.pressed_y):
            if tag.url:
                return tag.url

        return ""

    def grab_focus(self):
        self.widget.grab_focus()

    def place_cursor_at_line(self, line_number):
        iterator = self.get_iter_at_line(line_number)
        self.textbuffer.place_cursor(iterator)

    def set_text(self, text):
        """Sets text without any additional processing, and clears the undo stack."""

        self.textbuffer.set_text(text)

    def update_cursor(self, pos_x, pos_y):

        cursor = self.TEXT_CURSOR

        if self.cursor_window is None:
            self.cursor_window = self.widget.get_window(Gtk.TextWindowType.TEXT)  # pylint: disable=no-member

        for tag in self.get_tags_for_pos(pos_x, pos_y):
            if tag.secondary_callback:
                cursor = self.DEFAULT_CURSOR
                break

            if tag.primary_callback or tag.url:
                cursor = self.POINTER_CURSOR
                break

        if cursor != self.cursor_window.get_cursor():
            self.cursor_window.set_cursor(cursor)

    def clear(self):
        self.set_text("")

    # Text Tags (Room names, Usernames, URLs)

    def create_tag(self, color_id=None, primary_callback=None, secondary_callback=None, callback_arg=None, url=None):

        tag = self.textbuffer.create_tag()
        tag.primary_callback = primary_callback
        tag.secondary_callback = secondary_callback
        tag.callback_arg = callback_arg
        tag.url = url
        tag.color_id = None

        if color_id:
            self.set_tag_color(tag, color_id)

        return tag

    def set_tag_color(self, tag, color_id):
        tag.color_id = color_id
        update_tag_visuals(tag)

    def update_tags(self):
        self.textbuffer.get_tag_table().foreach(update_tag_visuals)

    # Events #

    def on_released_primary(self, _controller, _num_p, pressed_x, pressed_y):

        self.pressed_x = pressed_x
        self.pressed_y = pressed_y

        if self.textbuffer.get_has_selection():
            return False

        for tag in self.get_tags_for_pos(pressed_x, pressed_y):
            if tag.primary_callback:
                tag.primary_callback(pressed_x, pressed_y, tag.callback_arg)
                return True

            if tag.url:
                return open_uri(tag.url)

        return False

    def on_pressed_secondary(self, _controller, _num_p, pressed_x, pressed_y):

        self.pressed_x = pressed_x
        self.pressed_y = pressed_y

        if self.textbuffer.get_has_selection():
            return False

        for tag in self.get_tags_for_pos(pressed_x, pressed_y):
            if tag.secondary_callback:
                tag.secondary_callback(pressed_x, pressed_y, tag.callback_arg)
                return True

        return False

    def on_move_cursor(self, _controller, pos_x, pos_y):
        self.update_cursor(pos_x, pos_y)

    def on_move_cursor_event(self, _widget, event):
        self.update_cursor(event.x, event.y)

    def on_copy_text(self, *_args):
        self.widget.emit("copy-clipboard")

    def on_copy_link(self, *_args):
        clipboard.copy_text(self.get_url_for_current_pos())

    def on_copy_all_text(self, *_args):
        clipboard.copy_text(self.get_text())

    def on_clear_all_text(self, *_args):
        self.clear()

    def on_adjustment_upper_changed(self, *_args):

        new_adjustment_bottom = (self.adjustment.get_upper() - self.adjustment.get_page_size())

        if self.auto_scroll and self.adjustment_value >= self.adjustment_bottom:
            # Scroll to bottom if we were at the bottom previously
            self.scroll_bottom()

        self.adjustment_bottom = new_adjustment_bottom

    def on_adjustment_value_changed(self, *_args):

        new_value = self.adjustment.get_value()

        if new_value.is_integer() and (0 < new_value < self.adjustment_bottom):
            # The textview scrolls up on its own sometimes. Ignore these garbage values.
            return

        self.adjustment_value = new_value

    def on_page_down_accelerator(self, *_args):
        """Page_Down, Down: Give focus to text entry if already scrolled at the
        bottom."""

        if self.textbuffer.props.cursor_position >= self.textbuffer.get_char_count():
            # Give focus to text entry upon scrolling down to the bottom
            self.message_entry.grab_focus_without_selecting()


class ChatView(TextView):

    def __init__(self, *args, status_users=None, room_name_event=None, username_event=None, **kwargs):

        super().__init__(*args, **kwargs)

        self.user_tags = self.status_users = {}
        self.room_name_event = room_name_event
        self.username_event = username_event
        self.sd_columns = False

        from pynicotine.gtkgui.widgets.theme import SOULDIGGER_THEME_ENABLED

        if SOULDIGGER_THEME_ENABLED:
            self._set_up_columns()

        if status_users is not None:
            # In chatrooms, we only want to set the online status for users that are
            # currently in the room, even though we might know their global status
            self.status_users = status_users

        self.sd_time_tag = self.create_tag("chatremote")
        self.sd_time_tag.props.foreground = "#959595"

        self.type_tags = {
            "remote": self.create_tag("chatremote"),
            "local": self.create_tag("chatlocal"),
            "command": self.create_tag("chatcommand"),
            "action": self.create_tag("chatme"),
            "hilite": self.create_tag("chathilite")
        }

        # Prevent long lines from adding a horizontal scroll bar. WORD_CHAR wrapping
        # is slower than WORD, but it's good enough for our chat views.
        self.widget.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)

    def _set_up_columns(self):
        """Messages grouped by person, as in Teams and the other Windows 11 chats (D-354): the name and the hour
        on top, then what they wrote; the messages that follow from the same person within a few minutes go
        below without the name again. A line with the day between days, and a reading width."""

        from pynicotine.gtkgui.widgets.theme import get_ui_scale

        scale = get_ui_scale()
        self.sd_scale = scale

        # The name and hour of each group, with air above it
        self.sd_header_tag = self.textbuffer.create_tag(pixels_above_lines=round(14 * scale))
        self.sd_time_tag = self.textbuffer.create_tag(scale=0.86)
        self.sd_own_tag = self.textbuffer.create_tag(weight=600)

        # «Today», «Yesterday», «Tuesday»… in the middle, between days
        self.sd_day_tag = self.textbuffer.create_tag(
            justification=Gtk.Justification.CENTER, pixels_above_lines=round(18 * scale),
            pixels_below_lines=round(2 * scale), scale=0.86, weight=600)
        self.sd_away_tag = self.textbuffer.create_tag(
            justification=Gtk.Justification.CENTER, pixels_above_lines=round(18 * scale),
            pixels_below_lines=round(2 * scale), scale=0.86, weight=600)

        # D-107: a message that mentions you, on a band of the accent colour; watched words in the accent
        # colour; D-108: the quoted part of a reply («> name: text») in grey; automatic messages say so
        self.sd_mention_tag = self.textbuffer.create_tag()
        self.sd_keyword_tag = self.textbuffer.create_tag(weight=600)
        self.sd_quote_tag = self.textbuffer.create_tag(style=Pango.Style.ITALIC)
        self.sd_auto_tag = self.textbuffer.create_tag(style=Pango.Style.ITALIC, scale=0.86)

        # Hovering or clicking text checks these on every tag (PC crash, AttributeError)
        for sd_tag in (self.sd_header_tag, self.sd_time_tag, self.sd_own_tag, self.sd_day_tag, self.sd_away_tag,
                       self.sd_mention_tag, self.sd_keyword_tag, self.sd_quote_tag, self.sd_auto_tag):
            sd_tag.primary_callback = sd_tag.secondary_callback = None
            sd_tag.callback_arg = sd_tag.url = None

        # Who wrote last, when, and the last message (for the list of conversations)
        self.sd_group = None
        self.sd_last_message = None

        # Reading width: lines no longer go from one side of the window to the other
        self.sd_width_idle_id = None
        self.scrollable.get_hadjustment().connect("notify::page-size", self._on_sd_width_changed)

        self.sd_columns = True
        self._update_sd_tag_colors()

    def _on_sd_width_changed(self, adjustment, *_args):

        # Not while GTK lays out the text view: changing a margin then aborts the program
        # (gtk_text_view_validate_onscreen)
        if not self.sd_width_idle_id:
            self.sd_width_idle_id = GLib.idle_add(self._sd_update_width, adjustment)

    def _sd_update_width(self, adjustment):

        self.sd_width_idle_id = None
        width = adjustment.get_page_size()
        margin = max(12, round(width - (760 * self.sd_scale)))

        if abs(self.widget.get_right_margin() - margin) > 1:
            self.widget.set_right_margin(margin)

        return False

    def _update_sd_tag_colors(self):

        from pynicotine.gtkgui.widgets.theme import get_souldigger_accent_text_color

        accent = Gdk.RGBA()
        accent.parse(get_souldigger_accent_text_color())
        self.sd_keyword_tag.props.foreground_rgba = accent

        band = accent.copy()
        band.alpha = 0.14
        self.sd_mention_tag.props.paragraph_background_rgba = band

        grey = Gdk.RGBA()
        grey.parse("#959595")

        for grey_tag in (self.sd_quote_tag, self.sd_time_tag, self.sd_day_tag, self.sd_auto_tag):
            grey_tag.props.foreground_rgba = grey

        self.sd_own_tag.props.foreground_rgba = accent
        self.sd_away_tag.props.foreground_rgba = accent

    def add_line(self, message, prepend=False, timestamp_format=None, message_type=None,
                 timestamp=None, timestamp_string=None, room_name=None, username=None):
        """Append or prepend a new chat message line with name tags and links."""

        if self.sd_columns:
            self._sd_add_message(message, prepend, message_type, timestamp, timestamp_string, room_name, username)
            return

        line = list(self._generate_chat_line(
            message,
            message_type=message_type,
            timestamp_string=timestamp_string,
            timestamp=timestamp,
            timestamp_format=timestamp_format,
            room_name=room_name,
            username=username
        ))
        self._insert_line(line, prepend=prepend)

    def _sd_add_message(self, message, prepend, message_type, timestamp, timestamp_string, room_name, username):

        moment = self._sd_get_time(timestamp, timestamp_string)
        line = list(self._sd_generate_group_line(message, message_type, moment, room_name, username))

        if prepend:
            # Only used for a single line; the logs go through prepend_log_lines
            self.sd_group = None

        self._sd_insert(line, message_type, message, prepend)
        self.sd_last_message = (moment, username, message, message_type)

    def _sd_insert(self, line, message_type, message, prepend=False):

        self._insert_line(line, prepend=prepend)

        if message_type == MessageType.HILITE and self._sd_mentions_you(message):
            num_lines = "".join(text for text, _tag in line).strip("\n").count("\n")
            line_number = num_lines if prepend else self.textbuffer.get_line_count() - 1
            start_iter = self.get_iter_at_line(line_number)
            end_iter = start_iter.copy()

            if not end_iter.ends_line():
                end_iter.forward_to_line_end()

            self.textbuffer.apply_tag(self.sd_mention_tag, start_iter, end_iter)

    @staticmethod
    def _sd_get_time(timestamp, timestamp_string):
        """The moment of a message: now, its timestamp, or the date and hour written in the log."""

        if timestamp_string is None:
            return timestamp or time.time()

        match = re.search(r"(\d{4})-(\d{1,2})-(\d{1,2})\D+(\d{1,2}):(\d{2})(?::(\d{2}))?", timestamp_string)

        if match is None:
            return None

        year, month, day, hour, minute, second = (int(value or 0) for value in match.groups())

        try:
            return time.mktime((year, month, day, hour, minute, second, 0, 0, -1))

        except (OverflowError, ValueError):
            return None

    @staticmethod
    def sd_day_text(moment, now=None):
        """«Today», «Yesterday», the day of the week in the last week, or the date."""

        now = time.time() if now is None else now
        day = time.localtime(moment)
        today = time.localtime(now)
        days_ago = round((time.mktime((today.tm_year, today.tm_mon, today.tm_mday, 12, 0, 0, 0, 0, -1))
                          - time.mktime((day.tm_year, day.tm_mon, day.tm_mday, 12, 0, 0, 0, 0, -1))) / 86400)

        if days_ago == 0:
            return _("Today")

        if days_ago == 1:
            return _("Yesterday")

        if 1 < days_ago < 7:
            return (_("Monday"), _("Tuesday"), _("Wednesday"), _("Thursday"), _("Friday"), _("Saturday"),
                    _("Sunday"))[day.tm_wday]

        return f"{day.tm_mday}/{day.tm_mon}/{day.tm_year}"

    def _sd_generate_group_line(self, message, message_type, moment, room_name, username):
        """[(text, tag)] of one message: the day if it changes, the name and hour if the person changes or a
        few minutes went by, then the message."""

        tag = self.type_tags["remote"] if message_type == MessageType.HILITE else self.type_tags.get(message_type)
        day = time.localtime(moment)[:3] if moment is not None else None
        group = self.sd_group
        lines = []

        if day is not None and (group is None or group[2] != day):
            lines.append([(self.sd_day_text(moment), self.sd_day_tag)])
            group = None

        is_action = (message_type == MessageType.ACTION)
        author = (room_name, username)

        if is_action or not username:
            # «* name does something» and the messages of the program: a line of their own
            text = f"* {username} {message.removeprefix('* ')}" if is_action and username else message
            lines.append([(text, self.sd_auto_tag if not is_action else self.sd_quote_tag)])
            self.sd_group = None if day is None else (None, 0, day)

        else:
            is_same_group = (group is not None and group[0] == author and moment is not None
                             and moment - group[1] < 300)

            if not is_same_group:
                # An invisible character carries the air above the header (paragraph properties come from
                # the start of the line), and marks the line as the header of a group
                header = [("\u200b", self.sd_header_tag)]

                if room_name:
                    header.append((room_name, self.get_room_tag(room_name)))
                    header.append((" · ", self.sd_time_tag))

                is_own = (username == core.users.login_username) if core.users is not None else False
                header.append((username, self.sd_own_tag if is_own else self.get_user_tag(username)))

                if moment is not None:
                    header.append(("   " + time.strftime("%H:%M", time.localtime(moment)), self.sd_time_tag))

                lines.append(header)

            lines.append(list(self._sd_generate_message(message, tag, message_type)))
            self.sd_group = (author, moment or 0, day)

        first = True

        for line in lines:
            if not first:
                yield ("\n", None)

            first = False
            yield from line

    def add_divider(self, text):
        """«While you were away» in the middle, in the accent colour (D-109)."""

        self._insert_line([(text, self.sd_away_tag)])
        self.sd_group = None

    def get_message_for_current_pos(self):
        """(name, message) of the line under the pointer of the last right click, for «Reply» (D-108)."""

        if not self.sd_columns:
            return None, None

        buf_x, buf_y = self.widget.window_to_buffer_coords(
            Gtk.TextWindowType.WIDGET, self.pressed_x, self.pressed_y)
        over_text, iterator, _trailing = self.widget.get_iter_at_position(buf_x, buf_y)

        if not over_text:
            return None, None

        start_iter = iterator.copy()
        start_iter.set_line_offset(0)
        end_iter = start_iter.copy()

        if not end_iter.ends_line():
            end_iter.forward_to_line_end()

        if start_iter.has_tag(self.sd_day_tag) or start_iter.has_tag(self.sd_away_tag):
            return None, None

        if start_iter.has_tag(self.sd_header_tag):
            # On the name: the first message below it
            if not end_iter.forward_line():
                return None, None

            start_iter = end_iter.copy()

            if not end_iter.ends_line():
                end_iter.forward_to_line_end()

        message = self.textbuffer.get_text(start_iter, end_iter, True)
        header_iter = start_iter.copy()

        # The name is on the header of the group, above
        while not header_iter.has_tag(self.sd_header_tag):
            if not header_iter.backward_line() or header_iter.has_tag(self.sd_day_tag):
                return None, None

        header_end = header_iter.copy()
        header_end.forward_to_line_end()
        header = self.textbuffer.get_text(header_iter, header_end, True)
        username = header.replace("\u200b", "").rpartition(" · ")[2].split("   ")[0].strip()
        return username, message

    @staticmethod
    def _sd_mentions_you(message):

        login_username = core.users.login_username if core.users is not None else None
        return bool(login_username) and find_whole_word(login_username.lower(), message.lower()) > -1

    @staticmethod
    def _sd_get_keywords():

        from pynicotine.config import config

        if not config.sections["words"]["watch_keywords"]:
            return []

        return [word.strip() for word in config.sections["words"]["keywords"] if word.strip()]

    def _sd_generate_message(self, message, tag, message_type):
        """The message, with the quote of a reply in grey (D-108) and watched words in the accent colour
        (D-107)."""

        if message.startswith("> ") and "\n" in message:
            quote, _newline, message = message.partition("\n")
            yield (quote, self.sd_quote_tag)

            # The answer under the quote
            yield ("\n", tag)

        if message.startswith(AUTOMATIC_MESSAGE_PREFIX):
            # «[Automatic Message] Hey!…»: said in grey, in your language, before the text that was sent
            message = message[len(AUTOMATIC_MESSAGE_PREFIX):]
            yield (_("Automatic message") + " · ", self.sd_auto_tag)

        keywords = self._sd_get_keywords() if message_type == MessageType.HILITE else []

        if not keywords:
            yield from self._generate_hypertext(message, tag=tag)
            return

        pattern = re.compile(
            r"(?<!\w)(" + "|".join(re.escape(word) for word in sorted(keywords, key=len, reverse=True)) + r")(?!\w)",
            re.IGNORECASE)
        position = 0

        for match in pattern.finditer(message):
            yield from self._generate_hypertext(message[position:match.start()], tag=tag)
            yield (match.group(), self.sd_keyword_tag)
            position = match.end()

        yield from self._generate_hypertext(message[position:], tag=tag)

    def _generate_chat_line(self, message, timestamp_format=None, message_type=None,
                            timestamp=None, timestamp_string=None, room_name=None, username=None):
        """Make a list of tuples [(text, tag),] for each element in line."""

        tag = self.type_tags.get(message_type)

        if timestamp_format:
            # Create timestamped string (use current localtime if timestamp is None)
            yield (time.strftime(timestamp_format, time.localtime(timestamp)), tag)
            yield (" ", tag)

        elif timestamp_string:
            # Use original timestamp string from log file (plus room name for global feed)
            yield (timestamp_string, tag)
            yield (" ", tag)

        # Tag room name, only used in global room feed
        if room_name:
            yield (room_name, self.get_room_tag(room_name))
            yield (" | ", tag)

        # Tag username with popup menu and away/online/offline colors
        if username:
            opener, closer = ("* ", " ") if message_type == MessageType.ACTION else ("[", "] ")

            yield (opener, tag)
            yield (username, self.get_user_tag(username))
            yield (closer, tag)

        # Highlight urls, if found and tag them
        yield from self._generate_hypertext(message, tag=tag)

    def prepend_log_lines(self, log_lines, login_username=None):
        """Insert batch of previously gathered log lines from file"""

        if self.sd_columns:
            self._sd_prepend_log_lines(log_lines, login_username)
            return

        self.add_line(_("--- old messages above ---"), prepend=True, message_type=MessageType.HILITE)

        for decoded_line in self.decode_log_lines(reversed(log_lines), login_username=login_username):
            timestamp_string, username, message, message_type = decoded_line

            self.add_line(
                message, prepend=True, message_type=message_type, timestamp_string=timestamp_string, username=username)

    def _sd_prepend_log_lines(self, log_lines, login_username):
        """The old messages, grouped in the order they were written, then put above what's already there."""

        is_empty = self.textbuffer.get_char_count() == 0
        live_group = self.sd_group
        self.sd_group = None
        generated = []
        last_message = None

        for timestamp_string, username, message, message_type in self.decode_log_lines(
                log_lines, login_username=login_username):
            moment = self._sd_get_time(None, timestamp_string)
            line = list(self._sd_generate_group_line(message, message_type, moment, None, username))
            generated.append((line, message_type, message))
            last_message = (moment, username, message, message_type)

        for line, message_type, message in reversed(generated):
            self._sd_insert(line, message_type, message, prepend=True)

        if is_empty:
            if last_message is not None:
                self.sd_last_message = last_message
        else:
            self.sd_group = live_group

    @staticmethod
    def decode_log_lines(log_lines, login_username=None):
        """Split encoded text bytestream into individual elements
        as required when reading raw chat log lines from disk."""

        login_username_lower = login_username.lower() if login_username else None

        for log_line in log_lines:
            try:
                line = log_line.decode("utf-8")

            except UnicodeDecodeError:
                line = log_line.decode("latin-1")

            timestamp_string = username = message = message_type = None

            if " [" in line and "] " in line:
                start = line.find(" [") + 2
                end = line.find("] ", start)

                if end > start:
                    timestamp_string = line[:start - 2]
                    username = line[start:end]
                    message = line[end + 2:]

                    if username == login_username:
                        message_type = MessageType.LOCAL

                    elif login_username_lower and find_whole_word(login_username_lower, message.lower()) > -1:
                        message_type = MessageType.HILITE

                    else:
                        message_type = MessageType.REMOTE

            elif " * " in line:
                start = line.find(" * ")

                timestamp_string = line[:start]
                username = None  # indeterminate
                message = line[start + 1:]
                message_type = MessageType.ACTION

            yield timestamp_string, username, message or line, message_type

    def clear(self):
        super().clear()
        self.user_tags.clear()

    def get_room_tag(self, room_name):
        return self.create_tag("urlcolor", primary_callback=self.room_name_event, callback_arg=room_name)

    def get_user_tag(self, username):

        if username not in self.user_tags:
            self.user_tags[username] = self.create_tag(
                primary_callback=self.username_event, secondary_callback=self.username_event, callback_arg=username
            )
            self.update_user_tag(username)

        return self.user_tags[username]

    def update_user_tag(self, username):

        if username not in self.user_tags:
            return

        status = UserStatus.OFFLINE

        if username in self.status_users:
            status = core.users.statuses.get(username, UserStatus.OFFLINE)

        color = USER_STATUS_COLORS.get(status)

        if self.sd_columns:
            # As in the mockup W-Xat: names in the text colour and semibold, yours in the accent colour
            tag = self.user_tags[username]
            self.set_tag_color(tag, None)
            tag.props.weight = 600

            if username == core.users.login_username:
                from pynicotine.gtkgui.widgets.theme import get_souldigger_accent_text_color

                rgba = Gdk.RGBA()
                rgba.parse(get_souldigger_accent_text_color())
                tag.props.foreground_rgba = rgba
            return

        self.set_tag_color(self.user_tags[username], color)

    def update_user_tags(self):
        for username in self.user_tags:
            self.update_user_tag(username)

    def update_tags(self):

        super().update_tags()

        if self.sd_columns:
            # The general refresh would bring back Nicotine+'s bold names
            self.update_user_tags()
            self._update_sd_tag_colors()
