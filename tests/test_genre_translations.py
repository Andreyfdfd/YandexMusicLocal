import unittest

import main


class GenreDisplayTests(unittest.TestCase):
    def test_common_genres_are_displayed_in_russian(self):
        cases = {
            "Rock": "Рок",
            "ALTERNATIVE ROCK": "Альтернативный рок",
            "Drum & Bass": "Драм-н-бейс",
            "Hip-Hop": "Хип-хоп",
            "Classical": "Классическая музыка",
        }
        for source, expected in cases.items():
            with self.subTest(source=source):
                self.assertEqual(main.genre_display_name(source), expected)

    def test_unknown_custom_genre_is_preserved(self):
        self.assertEqual(
            main.genre_display_name("Мой авторский жанр"),
            "Мой авторский жанр",
        )
        self.assertEqual(
            main.genre_display_name("Future Garage X"),
            "Future Garage X",
        )

    def test_aliases_share_one_visible_filter_option(self):
        options = main.genre_display_options(
            ["Rock", "rock", "Drum and Bass", "Drum & Bass", "Future Garage X"]
        )
        by_label = dict(options)

        self.assertEqual(set(by_label["Рок"]), {"Rock", "rock"})
        self.assertEqual(
            set(by_label["Драм-н-бейс"]),
            {"Drum & Bass", "Drum and Bass"},
        )
        self.assertEqual(
            by_label["Future Garage X"],
            ("Future Garage X",),
        )


if __name__ == "__main__":
    unittest.main()
