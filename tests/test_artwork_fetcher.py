import unittest

from artwork_fetcher import match_score, normalize_name


class ArtworkMatchingTests(unittest.TestCase):
    def test_normalization_ignores_case_and_punctuation(self):
        self.assertEqual(normalize_name("AC/DC"), normalize_name("ac dc"))
        self.assertEqual(normalize_name("  Beyoncé  "), normalize_name("Beyoncé"))

    def test_exact_album_and_artist_score_high(self):
        self.assertEqual(
            match_score("Daft Punk", "Discovery", "Daft Punk", "Discovery"),
            1.0,
        )

    def test_unrelated_album_is_rejected_by_score(self):
        score = match_score("Daft Punk", "Discovery", "Daft Punk", "Random Access Memories")
        self.assertLess(score, 0.91)

    def test_artist_mismatch_is_penalized(self):
        score = match_score("Daft Punk", "Discovery", "Various Artists", "Discovery")
        self.assertLess(score, 0.91)


if __name__ == "__main__":
    unittest.main()
