# SPDX-FileCopyrightText: 2026 Souldigger Contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Souldigger: the basic help, F1 (D-153, D-160, D-272; mockup W-Estats › Ajuda).

The v1 has the topics people new to Soulseek need first. The rest of the
mockup (formats, bitrate, fake FLACs, tags, supporting artists, glossary)
can come later.
"""

from gi.repository import Gtk

from pynicotine.core import core
from pynicotine.gtkgui.widgets.dialogs import Dialog
from pynicotine.gtkgui.widgets.theme import add_css_class
from pynicotine.utils import humanize
from pynicotine.utils import open_uri


def _label(text, css_class=None, wrap=True, **kwargs):

    label = Gtk.Label(label=text, xalign=0, wrap=wrap, max_width_chars=70, **kwargs)

    if css_class:
        add_css_class(label, css_class)

    return label


def _get_minimum():
    return core.leechrules.get_minimum() if core.leechrules is not None else 0


def get_topics():
    """(topic id, title, intro, [(heading or None, [(title, text)])])."""

    minimum = _get_minimum()
    minimum_text = (
        _("By default, Souldigger asks you to share at least %s files to download from you, and you can "
          "change it. It's the original idea of Soulseek: everyone puts something in.") % humanize(minimum)
        if minimum else
        _("Anyone can download from you, as in Soulseek. You can ask for a minimum of shared files in "
          "Settings. It's the original idea of Soulseek: everyone puts something in."))

    privacy_sections = [
        (_("To make Soulseek work"), [
            (_("To the Soulseek server"),
             _("Your username and password, your IP address, what you search for, private and room "
               "messages, whether you're connected or away, and how many files you share. It's the same "
               "any Soulseek program sends.")),
            (_("To other users"),
             _("Your IP address (the server gives it to whoever asks, so they can connect to you), the "
               "list of what you share (except what's invisible) and your profile. Searches also go "
               "through other users: that's how Soulseek shares the work.")),
            (_("Soulseek is not encrypted"),
             _("It's a system from 2001. Whoever controls the network you connect through (a public wifi, "
               "for example) could see what you send, also the password and the messages. Use a password "
               "you don't use anywhere else. If you want to hide your IP address, you can use a VPN "
               "(Settings › Connection)."))
        ]),
        (_("Only between Souldigger users"), [
            (_("The mark"),
             _("A hidden mark tells other Souldiggers that you use Souldigger, so a small icon shows next "
               "to your name. The mark never gives access to anything."))
        ]),
        (_("Other connections, few and in sight"), [
            (_("New versions"),
             _("Once a day we ask GitHub which is the latest version. GitHub sees your IP address and "
               "nothing else. You can turn it off in Settings › General.")),
            (_("Check the connection"),
             _("The Soulseek website (slsknet.org) checks if your port is open: in the first-run assistant "
               "and when you click the button. UPnP only talks to your router.")),
            (_("Links"),
             _("GitHub and slsknet.org open in the browser: nothing is sent from the program."))
        ]),
        (_("What never leaves"), [
            (_("It stays on this computer"),
             _("The database (groups, permissions, notes, bans, wishes and history), saved chats, logs "
               "and backups. We get each user's country from a list that comes with the program "
               "(IP2Location), without asking anyone. And an error is only sent if you send it, after "
               "reading it.")),
            (_("To delete it all from this computer"), _("Settings › Tools › Delete My Data."))
        ])
    ]

    return [
        ("soulseek", _("How Soulseek Works"), None, [(None, [
            (_("Soulseek is people, not a server"),
             _("You download directly from other users' computers, and they from yours. If someone "
               "disconnects, the download stops until they come back.")),
            (_("To download, you have to share"), minimum_text),
            (_("Queues are normal"),
             _("Each person has their own upload queue. People with Soulseek privileges go first. In "
               "Souldigger, the people in your groups go next and, at the end, everyone else. Within each "
               "level it goes in turns, one file from each person (you can change it in Settings).")),
            (_("Be kind"),
             _("If someone lets you download a lot, thank them. Don't empty anyone's collection at once "
               "without saying anything.")),
            (_("Locks and trades"),
             _("What has a lock can be seen but not downloaded. Ask for access with a message and, if you "
               "want, offer a trade."))
        ])]),
        ("manners", _("Good Manners on Soulseek"),
         _("Soulseek has worked since 2001 thanks to some unwritten rules. These are the most common:"), [(None, [
             (_("Share"), _("It's the basis of everything. Better tidy, well-tagged folders.")),
             (_("Don't empty anyone at once"),
              _("Choose what you want instead of queueing someone's whole collection. If you do, tell them.")),
             (_("Patience with queues"),
              _("If someone's slots are full, wait for your turn. Don't overwhelm them with messages.")),
             (_("Read the rules in the profile"),
              _("Many people explain what they ask for there: sharing a minimum, saying hello first, not "
                "downloading from some folders…")),
             (_("Say hello and thank you"),
              _("A short message when you download a lot from someone is always appreciated. It's often the "
                "start of a good trade.")),
             (_("Leave it open"),
              _("If you close the program, whoever was downloading from you is left halfway. That's why "
                "Souldigger stays in the tray."))
         ])]),
        ("locks", _("Locks and Trades"),
         _("With locks, you can share everything but keep your gems for whoever you choose."), [(None, [
             (_("What others see"),
              _("Locked files can be seen, but they can't be downloaded without permission. Next to them "
                "there's the «Request Access» button.")),
             (_("Two ways to lock"),
              _("«With permission»: you decide on each request. «A group»: whoever is in the group can "
                "download it. And «Invisible»: whoever has no access doesn't even see it in searches.")),
             (_("When someone asks you for access"),
              _("They can leave you a message. With one click you give them access for the same time as last "
                "time (7 days by default). With the little arrow you can change it: once, 7 days, 30 days or "
                "always.")),
             (_("Following, giving access and banning"),
              _("They are three different things. Following is to keep up to date and opens nothing. Giving "
                "access opens the locks to a person or a group. Banning makes someone see nothing of yours. "
                "Nobody knows who you follow.")),
             (_("Who has access"),
              _("In My Shares › Who Has Access you see all the permissions you've given and you can take "
                "them away whenever you want.")),
             (_("If you say no"),
              _("You can give access to only part of what they ask for. What you deny can't be asked for "
                "again for 7 days."))
         ])]),
        ("ports", _("Ports and Connection"),
         _("For others to be able to download from you, your computer has to accept incoming connections "
           "through a port, a kind of numbered door."), [(None, [
             (_("If the port is open"),
              _("Everything works: you can download from everyone and everyone can download from you.")),
             (_("If it's closed"),
              _("You can still download from people who have it open, but you can't connect with people who "
                "also have it closed. For the network, it's better to have it open.")),
             (_("UPnP: automatic"),
              _("Souldigger asks the router to open the port automatically. It works with most home routers "
                "and it's on by default.")),
             (_("If it doesn't work"),
              _("You have to open the port by hand in the router settings («port forwarding»). The number is "
                "in Settings › Connection. There you can also check if it's open."))
         ])]),  # noqa: E122
        ("privacy", _("Privacy and Data"),
         _("Souldigger doesn't collect anything about you: no usage statistics, no ads, no account with us. "
           "What leaves your computer is what Soulseek needs to work, or what you ask for."), privacy_sections),
        ("shortcuts", _("Keyboard Shortcuts"), None, [(None, [
            ("F1", _("This help")),
            ("Ctrl+,", _("Settings")),
            ("Ctrl+F", _("Search inside the list you have open")),
            ("Ctrl+Shift+W", _("Wishes")),
            ("Ctrl+W", _("Close the search or chat tab")),
            ("Delete", _("Remove what you've selected from the list (Transfers)")),
            ("Ctrl+Z", _("Undo what you just removed (Transfers)")),
            ("Ctrl+Shift+A", _("Set yourself away or back")),
            ("Ctrl+Shift+R", _("Rescan your shares now (it's usually done by itself)")),
            ("Ctrl+Q", _("Quit Souldigger"))
        ])])
    ]


class HelpDialog(Dialog):

    def __init__(self, application):

        self.pages = {}
        self.pending_topic = None

        content = Gtk.Box(vexpand=True)
        self.sidebar = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE, width_request=220)
        add_css_class(self.sidebar, "sd-settings-sidebar")
        add_css_class(self.sidebar, "navigation-sidebar")
        self.sidebar.connect("row-selected", self.on_topic_selected)

        sidebar_scrolled = Gtk.ScrolledWindow(child=self.sidebar, hscrollbar_policy=Gtk.PolicyType.NEVER)
        add_css_class(sidebar_scrolled, "sd-help-sidebar")
        self.stack = Gtk.Stack(hexpand=True, vexpand=True)

        content.append(sidebar_scrolled)
        content.append(self.stack)

        suggest_button = Gtk.Button(label=_("Suggest a Change"))
        add_css_class(suggest_button, "flat")
        suggest_button.connect("clicked", self.on_suggest)
        report_button = Gtk.Button(label=_("Report an Error"))
        add_css_class(report_button, "flat")
        report_button.connect("clicked", self.on_report_error)
        tour_button = Gtk.Button(label=_("Take the Guided Tour"))
        tour_button.connect("clicked", self.on_tour)

        super().__init__(
            application=application,
            content_box=content,
            buttons_start=(suggest_button, report_button),
            buttons_end=(tour_button,),
            show_callback=self.on_show,
            title=_("Help"),
            width=900,
            height=600
        )

    def _build(self):

        while (row := self.sidebar.get_row_at_index(0)) is not None:
            self.sidebar.remove(row)

        for page in list(self.pages.values()):
            self.stack.remove(page)

        self.pages.clear()

        for topic_id, title, intro, sections in get_topics():
            row = Gtk.ListBoxRow(child=_label(title, margin_top=8, margin_bottom=8, margin_start=12,
                                              margin_end=12))
            row.topic_id = topic_id
            self.sidebar.append(row)

            page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin_top=16, margin_bottom=16,
                           margin_start=24, margin_end=24)
            page.append(_label(title, "sd-wizard-title"))

            if intro:
                page.append(_label(intro))

            for heading, items in sections:
                if heading:
                    page.append(_label(heading, "sd-help-heading", margin_top=8))

                for item_title, item_text in items:
                    item = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
                    add_css_class(item, "sd-help-item")

                    if topic_id == "shortcuts":
                        item = Gtk.Box(spacing=12)
                        add_css_class(item, "sd-help-item")
                        key_label = _label(item_title, "sd-help-key", wrap=False)
                        key_label.set_size_request(120, -1)
                        item.append(key_label)
                        item.append(_label(item_text))
                    else:
                        item.append(_label(item_title, "sd-wizard-field-title"))
                        item.append(_label(item_text))

                    page.append(item)

            if topic_id == "soulseek":
                page.append(self._support_boxes())

            scrolled = Gtk.ScrolledWindow(child=page, hscrollbar_policy=Gtk.PolicyType.NEVER)
            self.stack.add_named(scrolled, topic_id)
            self.pages[topic_id] = scrolled

    def _support_box(self, title, text, button_label, callback):

        box = Gtk.Box(spacing=12, margin_top=8)
        add_css_class(box, "sd-wizard-note")
        text_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True)
        text_box.append(_label(title, "sd-wizard-field-title"))
        text_box.append(_label(text))
        button = Gtk.Button(label=button_label, valign=Gtk.Align.CENTER)
        button.connect("clicked", callback)
        box.append(text_box)
        box.append(button)
        return box

    def _support_boxes(self):

        from pynicotine.sdprivacy import DONATION_URL

        boxes = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0, margin_top=8)
        boxes.append(self._support_box(
            _("Support Soulseek"),
            _("Soulseek is free and lives on donations. If you make one, you get «privileges» for a while: you "
              "go first in everyone's queues. It's done on the official website and Souldigger gets nothing "
              "from it."),
            _("Open slsknet.org"),
            lambda *_args: core.users.request_check_privileges(should_open_url=True)))

        # D-264: only when there's a donation link
        if DONATION_URL:
            boxes.append(self._support_box(
                _("Support Souldigger"),
                _("Souldigger is free and open source. If it's useful to you, you can make a donation. It doesn't "
                  "put you ahead in any queue: it's just a way of saying thank you."),
                _("Open GitHub Sponsors"),
                lambda *_args: open_uri(DONATION_URL)))

        return boxes

    def show_topic(self, topic_id):

        index = 0

        while (row := self.sidebar.get_row_at_index(index)) is not None:
            if row.topic_id == topic_id:
                self.sidebar.select_row(row)
                return

            index += 1

    def on_show(self, *_args):

        selected = self.sidebar.get_selected_row()
        topic_id = self.pending_topic or (selected.topic_id if selected is not None else "soulseek")
        self.pending_topic = None
        self._build()
        self.show_topic(topic_id)

    def on_topic_selected(self, _list_box, row):

        if row is not None:
            self.stack.set_visible_child_name(row.topic_id)

    @staticmethod
    def on_suggest(*_args):

        from pynicotine.sdprivacy import DISCUSSIONS_URL
        open_uri(DISCUSSIONS_URL)

    def on_report_error(self, *_args):
        self.close()
        self.application.show_report_error()

    def on_tour(self, *_args):
        self.close()
        self.application.start_tour()
