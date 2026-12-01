import unittest

from playback_resume import find_saved_track_index, saved_resume_position_ms


class PlaybackResumeTests(unittest.TestCase):
    def test_saved_track_lookup_matches_relative_paths_case_insensitively(self):
        tracks = [
            {"relative_path": "Albums/One/track.mp3"},
            {"relative_path": "Albums/Two/other.mp3"},
        ]
        self.assertEqual(find_saved_track_index(tracks, "albums\\one\\TRACK.mp3"), 0)
        self.assertEqual(find_saved_track_index(tracks, "missing.mp3"), -1)
        self.assertEqual(find_saved_track_index(tracks, ""), -1)

    def test_resume_position_only_for_same_track(self):
        self.assertEqual(saved_resume_position_ms("a.mp3", "a.mp3", 135000, 240000), 135000)
        self.assertEqual(saved_resume_position_ms("a.mp3", "b.mp3", 135000, 240000), 0)
        self.assertEqual(saved_resume_position_ms("a.mp3", "a.mp3", "invalid", 240000), 0)

    def test_resume_position_clamps_before_track_end(self):
        self.assertEqual(saved_resume_position_ms("a.mp3", "a.mp3", 999999, 240000), 239000)
        self.assertEqual(saved_resume_position_ms("a.mp3", "a.mp3", -10, 240000), 0)
        self.assertEqual(saved_resume_position_ms("a.mp3", "a.mp3", 8000, 0), 8000)


if __name__ == "__main__":
    unittest.main()
