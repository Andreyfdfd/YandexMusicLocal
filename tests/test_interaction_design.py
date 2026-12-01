import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pathlib import Path
from unittest.mock import patch

from PyQt6.QtWidgets import QApplication, QWidget
from PyQt6.QtCore import Qt, QEvent
from PyQt6.QtGui import QKeyEvent

import main


class InteractionDesignTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_player_controls_are_keyboard_focusable(self):
        controls = [
            main.IconButton("★"),
            main.TransportButton("previous", "Предыдущий трек"),
            main.PlayerModeButton("shuffle"),
            main.PlayerPlayButton(),
            main.PlayerFavoriteButton(),
            main.SeekSlider(),
            main.ClickableElidedLabel("Исполнитель"),
            main.TrackRow(
                0,
                {
                    "id": 1,
                    "track_name": "Тестовый трек",
                    "artist": "Исполнитель",
                    "album": "Альбом",
                    "duration_ms": 0,
                    "favorite": False,
                },
                Path.cwd(),
            ),
        ]
        for control in controls:
            with self.subTest(control=type(control).__name__):
                self.assertEqual(control.focusPolicy(), Qt.FocusPolicy.StrongFocus)

    def test_album_artist_caption_aligns_with_title(self):
        card = main.AlbumCard(
            {
                "id": 7,
                "album": "Тестовый альбом",
                "artist": "Тестовый исполнитель",
                "year": 2024,
                "track_count": 12,
            }
        )
        expected_alignment = (
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )

        self.assertTrue(card.subtitle._compact)
        self.assertEqual(card.title.height(), 20)
        self.assertEqual(card.subtitle.height(), 20)
        self.assertEqual(card.title.alignment(), expected_alignment)
        self.assertEqual(card.subtitle.alignment(), expected_alignment)
        self.assertIn("padding: 0px", card.subtitle.styleSheet())
        self.assertIn("border: none", card.subtitle.styleSheet())

    def test_library_page_shows_empty_state_when_no_tracks_match(self):
        page = main.LibraryPage(Path.cwd())

        with patch("main.search_tracks", return_value=[]):
            page.refresh("не найдено")

        self.assertEqual(page.count.text(), "0 треков")
        self.assertFalse(page.empty.isHidden())
        self.assertTrue(page.scroll.isHidden())
        self.assertIn("Треки не найдены", page.empty.text())

    def test_library_page_keeps_cached_tracks_when_query_fails(self):
        page = main.LibraryPage(Path.cwd())
        cached_track = {
            "id": 1,
            "track_name": "Тестовый трек",
            "artist": "Исполнитель",
            "track_artist": "Исполнитель",
            "album": "Альбом",
            "duration_ms": 90000,
            "favorite": False,
            "file_path": str(Path.cwd() / "test-track.mp3"),
            "cover_path": "",
        }

        with patch("main.search_tracks", return_value=[cached_track]):
            page.refresh()
        cached_row = page.track_list.rows[0]

        with patch("main.search_tracks", side_effect=RuntimeError("database unavailable")):
            page.refresh()

        self.assertEqual(len(page.results), 1)
        self.assertIs(page.track_list.rows[0], cached_row)
        self.assertFalse(page.scroll.isHidden())
        self.assertTrue(page.empty.isHidden())
        self.assertEqual(page.count.text(), "Не удалось загрузить треки")
        self.assertEqual(page.count.toolTip(), "database unavailable")

    def test_home_page_shows_helpful_empty_album_state(self):
        page = main.HomePage()

        page._albums_loaded(page._query_generation, [], "")

        self.assertEqual(page.count.text(), "0 альбомов")
        self.assertFalse(page.empty.isHidden())
        self.assertTrue(page.scroll.isHidden())
        self.assertIn("Альбомов пока нет", page.empty.text())

    def test_home_page_shows_visible_error_when_album_query_fails(self):
        page = main.HomePage()

        page._albums_loaded(page._query_generation, [], "database is locked")

        self.assertEqual(page.count.text(), "Не удалось загрузить библиотеку")
        self.assertFalse(page.empty.isHidden())
        self.assertTrue(page.scroll.isHidden())
        self.assertIn("Не удалось загрузить альбомы", page.empty.text())
        self.assertEqual(page.count.toolTip(), "database is locked")

    def test_home_page_keeps_cached_albums_when_refresh_fails(self):
        page = main.HomePage()
        page._render_albums(
            [
                {
                    "id": 7,
                    "album": "Тестовый альбом",
                    "artist": "Тестовый исполнитель",
                    "year": 2024,
                    "track_count": 12,
                }
            ]
        )
        cached_card = page.cards[0]

        page._albums_loaded(page._query_generation, [], "temporary database error")

        self.assertEqual(len(page.cards), 1)
        self.assertIs(page.cards[0], cached_card)
        self.assertFalse(page.scroll.isHidden())
        self.assertTrue(page.empty.isHidden())
        self.assertIn("предыдущая версия", page.count.text())
        self.assertEqual(page.count.toolTip(), "temporary database error")

    def test_clickable_text_activates_with_enter(self):
        label = main.ClickableElidedLabel("Исполнитель")
        calls = []
        label.clicked.connect(lambda: calls.append(True))
        event = QKeyEvent(
            QEvent.Type.KeyPress,
            Qt.Key.Key_Return,
            Qt.KeyboardModifier.NoModifier,
        )

        label.keyPressEvent(event)

        self.assertEqual(len(calls), 1)
        self.assertTrue(event.isAccepted())

    def test_track_row_activates_with_space(self):
        row = main.TrackRow(
            0,
            {
                "id": 1,
                "track_name": "Тестовый трек",
                "artist": "Исполнитель",
                "album": "Альбом",
                "duration_ms": 0,
                "favorite": False,
            },
            Path.cwd(),
        )
        calls = []
        row.clicked.connect(lambda index: calls.append(index))
        event = QKeyEvent(
            QEvent.Type.KeyPress,
            Qt.Key.Key_Space,
            Qt.KeyboardModifier.NoModifier,
        )

        row.keyPressEvent(event)

        self.assertEqual(calls, [0])
        self.assertTrue(event.isAccepted())

    def test_page_stack_starts_a_short_fade_and_cleans_up(self):
        stack = main.AnimatedStackedWidget()
        first_page = QWidget()
        second_page = QWidget()
        stack.addWidget(first_page)
        stack.addWidget(second_page)

        stack.setCurrentWidget(second_page)

        self.assertIs(stack.currentWidget(), second_page)
        self.assertIsNotNone(stack._transition_animation)
        self.assertEqual(
            stack._transition_animation.duration(),
            main.AnimatedStackedWidget.FADE_DURATION_MS,
        )
        self.assertGreater(
            stack._transition_effect.opacity(),
            0.0,
        )

        stack._finish_transition()
        self.assertIsNone(stack._transition_animation)
        self.assertIsNone(stack._transition_effect)
        self.assertIsNone(second_page.graphicsEffect())

    def test_rapid_page_switch_replaces_previous_transition(self):
        stack = main.AnimatedStackedWidget()
        first_page = QWidget()
        second_page = QWidget()
        third_page = QWidget()
        for page in (first_page, second_page, third_page):
            stack.addWidget(page)

        stack.setCurrentWidget(second_page)
        first_animation = stack._transition_animation
        stack.setCurrentWidget(third_page)

        self.assertIs(stack.currentWidget(), third_page)
        self.assertIsNot(stack._transition_animation, first_animation)
        self.assertIsNone(second_page.graphicsEffect())

        stack._finish_transition()
        self.assertIsNone(third_page.graphicsEffect())


if __name__ == "__main__":
    unittest.main()
