# SPDX-FileCopyrightText: 2026 Nicotine+ Contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Souldigger: «Frena les pujades» (D-051, D-053, D-054, D-179).

Three cases in which uploads go slower. Downloads are never touched.

- With a schedule: every day, between two hours (9:00 to 18:00 by default).
- With a fullscreen app (a game, a video). Windows only.
- On battery (Windows and Linux).

All three are off by default. Each one has its own limit in kB/s; 0 means
«Pausa les pujades» (no new uploads start, and the ones running crawl at
1 kB/s so that the other side doesn't give up). When more than one case is
active, the lowest limit wins.
"""

import os
import sys
import time

from pynicotine.config import config
from pynicotine.core import core
from pynicotine.events import events
from pynicotine.logfacility import log


class UploadSlowdown:

    __slots__ = ("_timer_id", "_active_reasons", "_limit")

    CHECK_INTERVAL = 30
    PAUSED_SPEED = 1

    def __init__(self):

        self._timer_id = None
        self._active_reasons = ()
        self._limit = None

        for event_name, callback in (
            ("quit", self._quit),
            ("start", self._start)
        ):
            events.connect(event_name, callback)

    def _start(self):
        self.check()
        self._timer_id = events.schedule(delay=self.CHECK_INTERVAL, callback=self.check, repeat=True)

    def _quit(self):

        if self._timer_id is not None:
            events.cancel_scheduled(self._timer_id)
            self._timer_id = None

        self._active_reasons = ()
        self._limit = None

    # State #

    def get_limit(self):
        """None if uploads aren't slowed down, otherwise the limit in kB/s (0 = paused)."""
        return self._limit

    def is_paused(self):
        return self._limit == 0

    def get_active_reasons(self):
        """The cases that are slowing down uploads right now: "schedule", "fullscreen", "battery"."""
        return self._active_reasons

    def check(self):

        options = config.sections["souldigger"]
        limits = {}

        if options["slowdown_schedule"] and self.is_in_schedule(
                options["slowdown_schedule_from"], options["slowdown_schedule_to"]):
            limits["schedule"] = options["slowdown_schedule_speed"]

        if options["slowdown_fullscreen"] and self.is_fullscreen_app_running():
            limits["fullscreen"] = options["slowdown_fullscreen_speed"]

        if options["slowdown_battery"] and self.is_on_battery():
            limits["battery"] = options["slowdown_battery_speed"]

        active_reasons = tuple(limits)
        limit = max(min(int(speed or 0) for speed in limits.values()), 0) if limits else None

        if active_reasons == self._active_reasons and limit == self._limit:
            return

        self._active_reasons = active_reasons
        self._limit = limit

        if limit is None:
            log.add_transfer(_("Uploads are no longer slowed down"))
        else:
            reason_names = {
                "schedule": _("schedule"),
                "fullscreen": _("full screen app"),
                "battery": _("on battery")
            }
            log.add_transfer(_("Uploads slowed down to %(speed)s kB/s (%(reasons)s)"), {
                "speed": limit, "reasons": ", ".join(reason_names.get(reason, reason) for reason in active_reasons)})

        if core.uploads is not None:
            core.uploads.update_transfer_limits()

    # Checks #

    @staticmethod
    def _parse_time(value):

        try:
            hours, _sep, minutes = str(value).partition(":")
            return (int(hours) % 24) * 60 + int(minutes or 0)

        except ValueError:
            return None

    @classmethod
    def is_in_schedule(cls, start, end, now=None):
        """Every day from start to end ("HH:MM"). It can cross midnight ("18:00" to "0:00")."""

        start_minutes = cls._parse_time(start)
        end_minutes = cls._parse_time(end)

        if start_minutes is None or end_minutes is None or start_minutes == end_minutes:
            return False

        local_time = time.localtime(now)
        current_minutes = local_time.tm_hour * 60 + local_time.tm_min

        if start_minutes < end_minutes:
            return start_minutes <= current_minutes < end_minutes

        return current_minutes >= start_minutes or current_minutes < end_minutes

    @staticmethod
    def is_fullscreen_app_running():
        """Windows tells us when a game, a video or a presentation is in fullscreen."""

        if sys.platform != "win32":
            return False

        try:
            import ctypes

            state = ctypes.c_int()

            if ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(state)) != 0:
                return False

            # QUNS_BUSY, QUNS_RUNNING_D3D_FULL_SCREEN, QUNS_PRESENTATION_MODE
            return state.value in {2, 3, 4}

        except Exception as error:
            log.add_debug("Can't check for fullscreen apps: %s", error)
            return False

    @staticmethod
    def is_on_battery():

        if sys.platform == "win32":
            try:
                import ctypes

                class SystemPowerStatus(ctypes.Structure):
                    _fields_ = [
                        ("ACLineStatus", ctypes.c_ubyte),
                        ("BatteryFlag", ctypes.c_ubyte),
                        ("BatteryLifePercent", ctypes.c_ubyte),
                        ("SystemStatusFlag", ctypes.c_ubyte),
                        ("BatteryLifeTime", ctypes.c_ulong),
                        ("BatteryFullLifeTime", ctypes.c_ulong)
                    ]

                status = SystemPowerStatus()

                if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(status)):
                    return False

                has_battery = status.BatteryFlag != 128
                return has_battery and status.ACLineStatus == 0

            except Exception as error:
                log.add_debug("Can't check the power status: %s", error)
                return False

        power_supply_path = "/sys/class/power_supply"

        if not os.path.isdir(power_supply_path):
            return False

        has_battery = False
        is_plugged_in = False

        try:
            for name in os.listdir(power_supply_path):
                folder_path = os.path.join(power_supply_path, name)

                with open(os.path.join(folder_path, "type"), encoding="utf-8") as file_handle:
                    supply_type = file_handle.read().strip()

                if supply_type == "Battery":
                    # Batteries of a mouse or headphones don't count
                    scope_path = os.path.join(folder_path, "scope")

                    if os.path.exists(scope_path):
                        with open(scope_path, encoding="utf-8") as file_handle:
                            if file_handle.read().strip() == "Device":
                                continue

                    has_battery = True

                elif supply_type == "Mains":
                    with open(os.path.join(folder_path, "online"), encoding="utf-8") as file_handle:
                        is_plugged_in = is_plugged_in or file_handle.read().strip() == "1"

        except OSError:
            return False

        return has_battery and not is_plugged_in
