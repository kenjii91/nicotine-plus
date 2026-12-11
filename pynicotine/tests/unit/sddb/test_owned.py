# SPDX-FileCopyrightText: 2026 Nicotine+ Contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""«You already have it» and «better quality» in search results (D-061)."""

from unittest import TestCase

from pynicotine.sdowned import BETTER
from pynicotine.sdowned import OWNED
from pynicotine.sdowned import OwnedFiles
from pynicotine.sdowned import get_quality_rank
from pynicotine.sdowned import normalize_title
from pynicotine.slskmessages import FileAttributes


class OwnedFilesTest(TestCase):

    def setUp(self):

        self.owned = OwnedFiles()
        self.owned._dirty = False  # pylint: disable=protected-access
        self.owned._titles = {  # pylint: disable=protected-access
            "brakhage": [(5_000_000, 290, get_quality_rank("Brakhage.mp3", bitrate=320))],
            "miss modular": [(29_000_000, None, get_quality_rank("Miss Modular.flac", bit_depth=16))]
        }

    def test_normalize_title(self):

        self.assertEqual(normalize_title("03 - The Flower Called Nowhere.flac"), "the flower called nowhere")
        self.assertEqual(normalize_title("1-02. Miss_Modular.mp3"), "miss modular")
        self.assertEqual(normalize_title("Brakhage.flac"), "brakhage")

    def test_same_song_same_quality_is_owned(self):

        attributes = FileAttributes(bitrate=320, length=291)
        self.assertEqual(self.owned.check("01 - Brakhage.mp3", 5_100_000, attributes), OWNED)

    def test_flac_of_an_mp3_you_have_is_better(self):

        attributes = FileAttributes(length=289, sample_rate=44100, bit_depth=16)
        self.assertEqual(self.owned.check("01 - Brakhage.flac", 38_000_000, attributes), BETTER)

    def test_other_length_is_another_song(self):
        self.assertIsNone(self.owned.check("Brakhage.mp3", 5_000_000, FileAttributes(bitrate=320, length=400)))

    def test_without_lengths_the_size_decides(self):

        self.assertEqual(self.owned.check("02 Miss Modular.flac", 29_000_000, None), OWNED)
        self.assertIsNone(self.owned.check("02 Miss Modular.flac", 31_000_000, None))

    def test_unknown_title(self):
        self.assertIsNone(self.owned.check("Percolator.flac", 1, None))
