import sqlite3
import unittest
from datetime import datetime

from yearly_recap import fetch_available_years, fetch_yearly_recap


class YearlyRecapTests(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.executescript(
            """
            CREATE TABLE albums (
                id INTEGER PRIMARY KEY,
                artist TEXT NOT NULL,
                album_name TEXT NOT NULL,
                cover_path TEXT
            );
            CREATE TABLE tracks (
                id INTEGER PRIMARY KEY,
                album_id INTEGER,
                track_name TEXT NOT NULL,
                genre TEXT,
                file_path TEXT NOT NULL,
                duration_ms INTEGER DEFAULT 0,
                track_artist TEXT
            );
            CREATE TABLE listening_sessions (
                id INTEGER PRIMARY KEY,
                track_key TEXT NOT NULL,
                track_name TEXT NOT NULL,
                artist TEXT NOT NULL,
                album_artist TEXT,
                album TEXT NOT NULL,
                file_path TEXT NOT NULL DEFAULT '',
                started_at REAL NOT NULL,
                ended_at REAL,
                listened_ms INTEGER NOT NULL DEFAULT 0,
                completed INTEGER NOT NULL DEFAULT 0
            );
            """
        )
        self.conn.execute(
            "INSERT INTO albums(id, artist, album_name, cover_path) VALUES (1, 'Artist A', 'Album A', 'cover-a.jpg')"
        )
        self.conn.execute(
            "INSERT INTO albums(id, artist, album_name, cover_path) VALUES (2, 'Artist B', 'Album B', 'cover-b.jpg')"
        )
        self.conn.execute(
            """
            INSERT INTO tracks(id, album_id, track_name, genre, file_path, duration_ms, track_artist)
            VALUES (1, 1, 'Song A', 'Rock', 'C:/Music/song-a.mp3', 240000, 'Artist A')
            """
        )
        self.conn.execute(
            """
            INSERT INTO tracks(id, album_id, track_name, genre, file_path, duration_ms, track_artist)
            VALUES (2, 2, 'Song B', 'Pop', 'C:/Music/song-b.mp3', 210000, 'Artist B')
            """
        )

        def ts(value):
            return datetime.fromisoformat(value).timestamp()

        # A has fewer sessions but more listening time than B.
        sessions = [
            ("C:/Music/song-a.mp3", "Song A", "Artist A", "Artist A", "Album A", "C:/Music/song-a.mp3", "2025-01-01T10:00:00", 900000),
            ("C:/Music/song-a.mp3", "Song A", "Artist A", "Artist A", "Album A", "C:/Music/song-a.mp3", "2025-02-01T10:00:00", 600000),
            ("C:/Music/song-b.mp3", "Song B", "Artist B", "Artist B", "Album B", "C:/Music/song-b.mp3", "2025-03-01T10:00:00", 400000),
            ("C:/Music/song-b.mp3", "Song B", "Artist B", "Artist B", "Album B", "C:/Music/song-b.mp3", "2025-03-02T10:00:00", 400000),
            ("C:/Music/song-b.mp3", "Song B", "Artist B", "Artist B", "Album B", "C:/Music/song-b.mp3", "2025-03-03T10:00:00", 400000),
            # Previous and next year must not leak into 2025.
            ("C:/Music/old.mp3", "Old Song", "Old Artist", "Old Artist", "Old Album", "C:/Music/old.mp3", "2024-12-31T23:59:59", 9900000),
            ("C:/Music/new.mp3", "New Song", "New Artist", "New Artist", "New Album", "C:/Music/new.mp3", "2026-01-01T00:00:00", 8800000),
        ]
        self.conn.executemany(
            """
            INSERT INTO listening_sessions
                (track_key, track_name, artist, album_artist, album, file_path, started_at, listened_ms)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (key, title, artist, album_artist, album, path, ts(started), duration)
                for key, title, artist, album_artist, album, path, started, duration in sessions
            ],
        )
        self.conn.commit()

    def tearDown(self):
        self.conn.close()

    def test_available_years_are_sorted_newest_first(self):
        self.assertEqual(fetch_available_years(self.conn), [2026, 2025, 2024])

    def test_recap_ranks_artist_and_track_by_listening_time(self):
        recap = fetch_yearly_recap(self.conn, 2025)

        self.assertTrue(recap["has_data"])
        self.assertEqual(recap["summary"]["sessions"], 5)
        self.assertEqual(recap["summary"]["tracks"], 2)
        self.assertEqual(recap["summary"]["artists"], 2)
        self.assertEqual(recap["top_artist"]["artist"], "Artist A")
        self.assertEqual(recap["top_track"]["track_name"], "Song A")
        self.assertEqual(recap["top_track"]["listened_ms"], 1_500_000)

    def test_album_track_metadata_and_genres_are_joined_from_library(self):
        recap = fetch_yearly_recap(self.conn, 2025)

        self.assertEqual(recap["top_album"]["album"], "Album A")
        self.assertEqual(recap["top_album"]["cover_path"], "cover-a.jpg")
        self.assertEqual(recap["top_track"]["cover_path"], "cover-a.jpg")
        self.assertEqual(recap["top_track"]["duration_ms"], 240000)
        self.assertEqual(recap["top_genres"][0]["genre"], "Rock")

    def test_year_boundaries_are_inclusive_start_exclusive_end(self):
        recap = fetch_yearly_recap(self.conn, 2025)

        self.assertEqual(recap["summary"]["listened_ms"], 2_700_000)
        self.assertNotIn("Old Artist", [item["artist"] for item in recap["top_artists"]])

    def test_empty_year_returns_empty_summary_without_errors(self):
        recap = fetch_yearly_recap(self.conn, 2023)

        self.assertFalse(recap["has_data"])
        self.assertEqual(recap["summary"]["sessions"], 0)
        self.assertIsNone(recap["top_artist"])
        self.assertIsNone(recap["top_track"])
        self.assertIsNone(recap["top_album"])
        self.assertIsNone(recap["top_day"])
        self.assertEqual(recap["top_tracks"], [])


if __name__ == "__main__":
    unittest.main()
