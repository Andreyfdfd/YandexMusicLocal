"""Yearly listening recap queries.

Sessions are attributed to the local calendar year in which playback started.
The stored history records total actively listened milliseconds per session, but
does not retain pause/resume timestamps, so a session cannot be split accurately
across a New Year boundary after the fact.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime
from typing import Any


def _year_bounds(year: int) -> tuple[float, float]:
    year = int(year)
    if year < 1970 or year > 9998:
        raise ValueError("year must be between 1970 and 9998")
    return (
        datetime(year, 1, 1).timestamp(),
        datetime(year + 1, 1, 1).timestamp(),
    )


def fetch_available_years(conn: sqlite3.Connection) -> list[int]:
    """Return local calendar years that contain at least one listening session."""
    rows = conn.execute(
        """
        SELECT DISTINCT CAST(
            strftime('%Y', started_at, 'unixepoch', 'localtime') AS INTEGER
        )
        FROM listening_sessions
        WHERE started_at IS NOT NULL AND started_at > 0
        ORDER BY 1 DESC
        """
    ).fetchall()
    return [int(row[0]) for row in rows if row and row[0] is not None]


def fetch_yearly_recap(
    conn: sqlite3.Connection,
    year: int,
    *,
    top_limit: int = 10,
) -> dict[str, Any]:
    """Aggregate one year of listening data, ranked by actively listened time."""
    year = int(year)
    start_ts, end_ts = _year_bounds(year)
    top_limit = max(1, min(50, int(top_limit)))
    params = (start_ts, end_ts)

    summary_row = conn.execute(
        """
        SELECT
            COALESCE(SUM(MAX(0, listened_ms)), 0),
            COUNT(*),
            COUNT(DISTINCT lower(trim(track_key))),
            COUNT(DISTINCT lower(trim(artist))),
            COUNT(DISTINCT
                lower(trim(COALESCE(NULLIF(album_artist, ''), artist)))
                || char(31) || lower(trim(album))
            )
        FROM listening_sessions
        WHERE started_at >= ? AND started_at < ?
        """,
        params,
    ).fetchone() or (0, 0, 0, 0, 0)

    summary = {
        "listened_ms": int(summary_row[0] or 0),
        "sessions": int(summary_row[1] or 0),
        "tracks": int(summary_row[2] or 0),
        "artists": int(summary_row[3] or 0),
        "albums": int(summary_row[4] or 0),
    }

    artists_rows = conn.execute(
        """
        SELECT
            MAX(trim(artist)) AS artist,
            SUM(MAX(0, listened_ms)) AS listened_ms,
            COUNT(DISTINCT lower(trim(track_key))) AS tracks,
            COUNT(*) AS sessions
        FROM listening_sessions
        WHERE started_at >= ? AND started_at < ?
        GROUP BY lower(trim(artist))
        ORDER BY listened_ms DESC, tracks DESC, artist COLLATE NOCASE
        LIMIT 5
        """,
        params,
    ).fetchall()
    top_artists = [
        {
            "artist": str(row[0] or "Неизвестный исполнитель"),
            "listened_ms": int(row[1] or 0),
            "tracks": int(row[2] or 0),
            "sessions": int(row[3] or 0),
        }
        for row in artists_rows
    ]

    track_rows = conn.execute(
        """
        WITH yearly_tracks AS (
            SELECT
                lower(track_key) AS track_group,
                MAX(track_key) AS track_key,
                MAX(track_name) AS track_name,
                MAX(artist) AS artist,
                MAX(album_artist) AS album_artist,
                MAX(album) AS album,
                MAX(file_path) AS file_path,
                SUM(MAX(0, listened_ms)) AS listened_ms,
                COUNT(*) AS sessions
            FROM listening_sessions
            WHERE started_at >= ? AND started_at < ?
            GROUP BY lower(track_key)
            ORDER BY listened_ms DESC, sessions DESC,
                     track_name COLLATE NOCASE
            LIMIT ?
        )
        SELECT
            yt.track_key,
            yt.track_name,
            yt.artist,
            yt.album_artist,
            yt.album,
            yt.file_path,
            yt.listened_ms,
            yt.sessions,
            COALESCE(t.duration_ms, 0),
            COALESCE(t.track_artist, ''),
            COALESCE(t.genre, 'Разное'),
            COALESCE(a.cover_path, '')
        FROM yearly_tracks AS yt
        LEFT JOIN tracks AS t
            ON lower(t.file_path) = lower(yt.file_path)
        LEFT JOIN albums AS a
            ON a.id = t.album_id
        ORDER BY yt.listened_ms DESC, yt.sessions DESC,
                 yt.track_name COLLATE NOCASE
        """,
        (start_ts, end_ts, top_limit),
    ).fetchall()

    top_tracks = [
        {
            "track_key": str(row[0] or ""),
            "track_name": str(row[1] or "Неизвестный трек"),
            "artist": str(row[2] or "Неизвестный исполнитель"),
            "album_artist": str(row[3] or ""),
            "album": str(row[4] or "Без названия"),
            "file_path": str(row[5] or ""),
            "listened_ms": int(row[6] or 0),
            "sessions": int(row[7] or 0),
            "duration_ms": int(row[8] or 0),
            "track_artist": str(row[9] or row[2] or ""),
            "genre": str(row[10] or "Разное"),
            "cover_path": str(row[11] or ""),
        }
        for row in track_rows
    ]

    artist = top_artists[0] if top_artists else None
    top_track = top_tracks[0] if top_tracks else None

    album_row = conn.execute(
        """
        SELECT
            MAX(trim(album)),
            MAX(trim(COALESCE(NULLIF(album_artist, ''), artist))),
            SUM(MAX(0, listened_ms)),
            COUNT(DISTINCT lower(trim(track_key))),
            COUNT(*),
            MAX(file_path)
        FROM listening_sessions
        WHERE started_at >= ? AND started_at < ?
        GROUP BY
            lower(trim(COALESCE(NULLIF(album_artist, ''), artist))),
            lower(trim(album))
        ORDER BY SUM(MAX(0, listened_ms)) DESC,
                 COUNT(DISTINCT lower(trim(track_key))) DESC,
                 MAX(album) COLLATE NOCASE
        LIMIT 1
        """,
        params,
    ).fetchone()
    top_album = None
    if album_row:
        album_artist = str(album_row[1] or "Неизвестный исполнитель")
        album_name = str(album_row[0] or "Без названия")
        cover_row = conn.execute(
            """
            SELECT cover_path
            FROM albums
            WHERE lower(trim(artist)) = lower(trim(?))
              AND lower(trim(album_name)) = lower(trim(?))
            LIMIT 1
            """,
            (album_artist, album_name),
        ).fetchone()
        top_album = {
            "album": album_name,
            "artist": album_artist,
            "listened_ms": int(album_row[2] or 0),
            "tracks": int(album_row[3] or 0),
            "sessions": int(album_row[4] or 0),
            "file_path": str(album_row[5] or ""),
            "cover_path": str(cover_row[0] or "") if cover_row else "",
        }

    day_row = conn.execute(
        """
        SELECT date(started_at, 'unixepoch', 'localtime') AS listen_day,
               SUM(MAX(0, listened_ms)) AS listened_ms,
               COUNT(*) AS sessions
        FROM listening_sessions
        WHERE started_at >= ? AND started_at < ?
        GROUP BY listen_day
        ORDER BY listened_ms DESC, sessions DESC, listen_day
        LIMIT 1
        """,
        params,
    ).fetchone()
    top_day = None
    if day_row and day_row[0]:
        top_day = {
            "date": str(day_row[0]),
            "listened_ms": int(day_row[1] or 0),
            "sessions": int(day_row[2] or 0),
        }

    genre_rows = conn.execute(
        """
        SELECT
            COALESCE(NULLIF(trim(t.genre), ''), 'Разное') AS genre,
            SUM(MAX(0, s.listened_ms)) AS listened_ms,
            COUNT(DISTINCT lower(trim(s.track_key))) AS tracks
        FROM listening_sessions AS s
        LEFT JOIN tracks AS t
            ON lower(t.file_path) = lower(s.file_path)
        WHERE s.started_at >= ? AND s.started_at < ?
        GROUP BY lower(COALESCE(NULLIF(trim(t.genre), ''), 'Разное'))
        ORDER BY listened_ms DESC, tracks DESC, genre COLLATE NOCASE
        LIMIT 3
        """,
        params,
    ).fetchall()
    top_genres = [
        {
            "genre": str(row[0] or "Разное"),
            "listened_ms": int(row[1] or 0),
            "tracks": int(row[2] or 0),
        }
        for row in genre_rows
    ]

    return {
        "year": year,
        "has_data": summary["sessions"] > 0,
        "summary": summary,
        "top_artist": artist,
        "top_artists": top_artists,
        "top_track": top_track,
        "top_tracks": top_tracks,
        "top_album": top_album,
        "top_day": top_day,
        "top_genres": top_genres,
    }
