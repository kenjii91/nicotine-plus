# SPDX-FileCopyrightText: 2026 Souldigger Contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""The text others read in your profile (D-341). Soulseek only sends a text and a picture, so
«My Rules» and the sections go after «About Me», in plain text that any program shows. Each
block says who sees it: everyone, the people you follow, or nobody. The text is put together
for each person who asks for it."""

from pynicotine.config import config
from pynicotine.core import core
from pynicotine.utils import unescape

VISIBILITY = ("everyone", "following", "nobody")


def _is_followed(username):

    if not username:
        return False

    database = core.souldigger.db if core.souldigger is not None else None
    person = database.get_person(username) if database is not None else None

    if person is not None and person["following"]:
        return True

    return core.buddies is not None and username in core.buddies.users


def can_see(visibility, requesting_username, followed=None):
    """None as the person means «as you see it yourself»: everything."""

    if requesting_username is None:
        return True

    if visibility == "nobody":
        return False

    if visibility == "following":
        return _is_followed(requesting_username) if followed is None else followed

    return True


def get_rules():
    return [rule.strip() for rule in config.sections["souldigger"]["profile_rules"] if rule.strip()]


def get_sections():
    """Each section is [title, text]."""

    return [(title.strip(), text.strip()) for title, text in config.sections["souldigger"]["profile_sections"]
            if title.strip() or text.strip()]


def build_profile_text(requesting_username=None, followed=None):
    """«About Me», then the rules and the sections this person may see."""

    options = config.sections["souldigger"]
    blocks = []
    about = unescape(config.sections["userinfo"]["descr"] or "").strip()

    if about:
        blocks.append(about)

    rules = get_rules()

    if rules and can_see(options["profile_rules_visible"], requesting_username, followed):
        blocks.append("\n".join([_("My Rules") + ":"] + [f"· {rule}" for rule in rules]))

    sections = get_sections()

    if sections and can_see(options["profile_sections_visible"], requesting_username, followed):
        blocks.append("\n".join(f"{title}: {text}" if title and text else (title or text)
                                for title, text in sections))

    return "\n\n".join(blocks)
