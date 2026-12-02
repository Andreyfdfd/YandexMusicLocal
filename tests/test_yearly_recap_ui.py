import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication

import main


class YearlyRecapPageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_builds_recap_slides_and_requests_background_tracks(self):
        page = main.YearlyRecapPage()
        requested = []
        page.playback_requested.connect(lambda data: requested.append(data))
        data = {
            "year": 2025,
            "has_data": True,
            "summary": {
                "listened_ms": 7_200_000,
                "sessions": 18,
                "tracks": 9,
                "artists": 4,
                "albums": 3,
            },
            "top_artist": {
                "artist": "Artist A",
                "listened_ms": 2_400_000,
                "tracks": 3,
                "sessions": 5,
            },
            "top_track": {
                "track_name": "Song A",
                "artist": "Artist A",
                "album": "Album A",
                "listened_ms": 1_500_000,
                "sessions": 4,
            },
            "top_album": {
                "album": "Album A",
                "artist": "Artist A",
                "listened_ms": 2_100_000,
                "tracks": 3,
            },
            "top_day": {
                "date": "2025-03-15",
                "listened_ms": 900_000,
                "sessions": 4,
            },
            "top_genres": [{"genre": "Rock", "listened_ms": 2_000_000, "tracks": 3}],
            "top_artists": [
                {"artist": "Artist A", "listened_ms": 2_400_000, "tracks": 3, "sessions": 5},
                {"artist": "Artist B", "listened_ms": 1_800_000, "tracks": 2, "sessions": 4},
            ],
            "top_tracks": [
                {
                    "track_name": "Song A",
                    "artist": "Artist A",
                    "listened_ms": 1_500_000,
                    "file_path": "C:/Music/song-a.mp3",
                }
            ],
        }

        page.set_data(data)

        self.assertGreaterEqual(len(page._slides), 8)
        self.assertEqual(page.slide_title.text(), "Это был твой год в музыке")
        self.assertEqual(page.progress_label.text(), "01 / 10")
        self.assertEqual(requested, [data])

        page.next_slide()
        self.assertEqual(page.slide_title.text(), "Музыка была рядом")
        page.next_slide()
        self.assertEqual(page.slide_title.text(), "Artist A")
        page.previous_slide()
        self.assertEqual(page.slide_title.text(), "Музыка была рядом")

    def test_no_history_shows_explanatory_slide_and_does_not_start_music(self):
        page = main.YearlyRecapPage()
        requested = []
        page.playback_requested.connect(lambda data: requested.append(data))

        page.set_data(
            {
                "year": 2024,
                "has_data": False,
                "summary": {"sessions": 0, "tracks": 0, "artists": 0, "albums": 0, "listened_ms": 0},
                "top_artist": None,
                "top_track": None,
                "top_album": None,
                "top_day": None,
                "top_artists": [],
                "top_tracks": [],
                "top_genres": [],
            }
        )

        self.assertIn("Пока нет итогов", page.slide_title.text())
        self.assertEqual(requested[0]["top_tracks"], [])

    def test_recap_reveals_shared_wave_through_translucent_card(self):
        page = main.YearlyRecapPage()
        background = main.WaveBackground()
        page.setParent(background)

        # The recap must not create its own wave/timer; it reveals its parent.
        self.assertFalse(page.testAttribute(main.Qt.WidgetAttribute.WA_StyledBackground))
        self.assertEqual(page.findChildren(main.WaveBackground), [])
        self.assertIn("background: rgba(17, 15, 10, 104)", page.styleSheet())
        self.assertNotIn("qlineargradient", page.styleSheet())

        background.set_ambient_enabled(True)
        background._advance_ambient()
        self.assertTrue(background._ambient_timer.isActive())
        self.assertAlmostEqual(background._ambient_phase, 0.006, places=6)
        background.set_ambient_enabled(False)

    def test_year_selector_emits_requested_year(self):
        page = main.YearlyRecapPage()
        selected = []
        page.year_selected.connect(selected.append)

        page.set_years([2025, 2024, 2023], 2025)
        page.year_combo.setCurrentText("2024")

        self.assertEqual(selected, [2024])

    def test_loading_and_error_states_are_visible(self):
        page = main.YearlyRecapPage()
        page.set_loading()
        self.assertIn("Собираем", page.slide_title.text())

        page.set_error("database unavailable")
        self.assertIn("История прослушиваний", page.slide_title.text())
        self.assertIn("database unavailable", page.slide_details.text())


if __name__ == "__main__":
    unittest.main()
