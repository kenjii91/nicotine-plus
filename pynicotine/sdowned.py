# SPDX-FileCopyrightText: 2026 Nicotine+ Contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Souldigger: «you already have it» and «better quality» in search results (D-061).

What you have = your shares (all of them, also locked and invisible) and the
downloads that finished. A result is yours when a file with the same title has
the same length (2 seconds either way) or, without lengths, the same size.
If yours is worse (e.g. MP3 and the result is FLAC), it's «better quality».
"""

import os
import re

from pynicotine.core import core
from pynicotine.events import events
from pynicotine.transfers import TransferStatus

OWNED = "owned"
BETTER = "better"

LOSSLESS_EXTENSIONS = {"flac", "wav", "aif", "aiff", "ape", "wv", "alac", "dsf", "dff"}
TRACK_NUMBER_PATTERN = re.compile(r"^\s*(?:(?:cd|disc)?\s*\d{1,2}[\s.\-_]+)?\d{1,3}\s*[\s.\-_)]+\s*")
NOT_WORD_PATTERN = re.compile(r"[\W_]+")
MAX_LENGTH_DIFFERENCE = 2


def normalize_title(basename):
    """"03 - The Flower Called Nowhere.flac" → "the flower called nowhere"."""

    title, _dot, _extension = basename.rpartition(".")
    title = TRACK_NUMBER_PATTERN.sub("", title or basename)
    return NOT_WORD_PATTERN.sub(" ", title.lower()).strip()


def get_quality_rank(basename, bitrate=None, bit_depth=None, sample_rate=None):
    """Bigger is better: lossless over lossy, then bits and kHz, or kbps."""

    extension = basename.rpartition(".")[2].lower()

    if extension in LOSSLESS_EXTENSIONS:
        return 100000 + (bit_depth or 16) * 1000 + (sample_rate or 44100) // 1000

    return bitrate or 0


class OwnedFiles:
    __slots__ = ("_titles", "_dirty")

    def __init__(self):

        self._titles = {}
        self._dirty = True

        for event_name in ("shares-ready", "souldigger-download-finished"):
            events.connect(event_name, self._mark_dirty)

    def _mark_dirty(self, *_args):
        self._dirty = True

    def _add(self, basename, size, length, rank):

        title = normalize_title(basename)

        if title:
            self._titles.setdefault(title, []).append((size, length, rank))

    def _rebuild(self):

        self._titles = {}
        self._dirty = False

        if core.shares is not None:
            for destination in ("public_files", "buddy_files", "trusted_files"):
                share_db = core.shares.share_dbs.get(destination)

                if share_db is None:
                    continue

                for real_path in share_db:
                    size, quality, duration = (list(share_db[real_path]) + [None] * 4)[1:4]
                    bitrate = sample_rate = bit_depth = None

                    if quality:
                        bitrate, _vbr, sample_rate, bit_depth = quality

                    basename = os.path.basename(real_path)
                    self._add(basename, size, duration, get_quality_rank(basename, bitrate, bit_depth, sample_rate))

        if core.downloads is not None:
            for transfer in core.downloads.transfers.values():
                if transfer.status != TransferStatus.FINISHED:
                    continue

                basename = transfer.virtual_path.rpartition("\\")[2]
                attributes = transfer.file_attributes
                length = bitrate = sample_rate = bit_depth = None

                if attributes is not None:
                    length = attributes.length
                    bitrate = attributes.bitrate
                    sample_rate = attributes.sample_rate
                    bit_depth = attributes.bit_depth

                self._add(basename, transfer.size, length,
                          get_quality_rank(basename, bitrate, bit_depth, sample_rate))

    def check(self, basename, size, attributes=None):
        """OWNED, BETTER or None."""

        if self._dirty:
            self._rebuild()

        mine = self._titles.get(normalize_title(basename))

        if not mine:
            return None

        length = bitrate = sample_rate = bit_depth = None

        if attributes is not None:
            length = attributes.length
            bitrate = attributes.bitrate
            sample_rate = attributes.sample_rate
            bit_depth = attributes.bit_depth

        rank = get_quality_rank(basename, bitrate, bit_depth, sample_rate)
        best_rank = None

        for my_size, my_length, my_rank in mine:
            if length and my_length:
                same_song = abs(length - my_length) <= MAX_LENGTH_DIFFERENCE
            else:
                same_song = size == my_size

            if same_song and (best_rank is None or my_rank > best_rank):
                best_rank = my_rank

        if best_rank is None:
            return None

        return BETTER if rank > best_rank else OWNED
