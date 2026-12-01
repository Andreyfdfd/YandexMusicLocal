"""Online album-art lookup using MusicBrainz and Cover Art Archive.

Network access is only invoked by the user-triggered artwork-repair action.
"""
from __future__ import annotations

import json
import re
import threading
import time
import unicodedata
from difflib import SequenceMatcher
from urllib.parse import quote
from urllib.request import Request, urlopen

USER_AGENT = "LocalMusic/1.1 (https://github.com/Andreyfdfd/YandexMusicLocal)"
_MB_LOCK = threading.Lock()
_LAST_MB_REQUEST = 0.0
_MIN_MB_INTERVAL = 1.1
MAX_IMAGE_BYTES = 8 * 1024 * 1024


def normalize_name(value: str) -> str:
    """Normalize album/artist text for conservative match comparisons."""
    value = unicodedata.normalize("NFKC", str(value or "")).casefold()
    value = value.replace("&", " and ")
    value = re.sub(r"[^\w]+", " ", value, flags=re.UNICODE)
    return " ".join(value.split())


def _artist_credit(result: dict) -> str:
    credits = result.get("artist-credit") or []
    parts = []
    for item in credits:
        if isinstance(item, dict):
            name = str(item.get("name") or (item.get("artist") or {}).get("name") or "")
            parts.append(name + str(item.get("joinphrase") or " "))
        elif isinstance(item, str):
            parts.append(item + " ")
    return "".join(parts).strip()


def match_score(expected_artist: str, expected_album: str, candidate_artist: str, candidate_album: str) -> float:
    artist_expected = normalize_name(expected_artist)
    album_expected = normalize_name(expected_album)
    artist_found = normalize_name(candidate_artist)
    album_found = normalize_name(candidate_album)
    if not artist_expected or not album_expected or not artist_found or not album_found:
        return 0.0
    artist_similarity = SequenceMatcher(None, artist_expected, artist_found).ratio()
    album_similarity = SequenceMatcher(None, album_expected, album_found).ratio()
    # Strongly prefer exact matches; do not attach covers for merely related albums.
    artist_score = 1.0 if artist_expected == artist_found else artist_similarity
    album_score = 1.0 if album_expected == album_found else album_similarity
    return (artist_score * 0.42) + (album_score * 0.58)


def _request(url: str, *, timeout: float = 10.0, max_bytes: int = MAX_IMAGE_BYTES) -> bytes:
    req = Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json,image/*"})
    with urlopen(req, timeout=timeout) as response:
        payload = response.read(max_bytes + 1)
    if len(payload) > max_bytes:
        raise ValueError("Artwork response exceeds size limit")
    return payload


def _lucene_phrase(value: str) -> str:
    escaped = str(value or "").replace("\\", "\\\\").replace('"', '\\"')
    return '"' + escaped + '"'


def _musicbrainz_search(artist: str, album: str) -> list[dict]:
    global _LAST_MB_REQUEST
    # MusicBrainz asks clients to keep requests to roughly one per second.
    with _MB_LOCK:
        wait = _MIN_MB_INTERVAL - (time.monotonic() - _LAST_MB_REQUEST)
        if wait > 0:
            time.sleep(wait)
        _LAST_MB_REQUEST = time.monotonic()
        query = f"releasegroup:{_lucene_phrase(album)} AND artist:{_lucene_phrase(artist)}"
        url = "https://musicbrainz.org/ws/2/release-group/?query=" + quote(query) + "&fmt=json&limit=8"
        data = _request(url, timeout=12, max_bytes=2 * 1024 * 1024)
    parsed = json.loads(data.decode("utf-8"))
    return parsed.get("release-groups") or []


def find_cover_bytes(artist: str, album: str) -> bytes | None:
    """Search MusicBrainz and return a validated front-cover image if confidently matched."""
    if not artist.strip() or not album.strip():
        return None
    try:
        candidates = _musicbrainz_search(artist, album)
    except Exception:
        return None

    ranked = []
    for candidate in candidates:
        title = str(candidate.get("title") or "")
        credited_artist = _artist_credit(candidate)
        score = match_score(artist, album, credited_artist, title)
        ranked.append((score, candidate))
    ranked.sort(key=lambda item: item[0], reverse=True)
    if not ranked:
        return None

    best_score, best = ranked[0]
    # Require strong title and artist agreement to prevent wrong album covers.
    if best_score < 0.91 or not best.get("id"):
        return None
    if normalize_name(best.get("title")) != normalize_name(album):
        return None
    if normalize_name(_artist_credit(best)) != normalize_name(artist):
        return None

    cover_url = f"https://coverartarchive.org/release-group/{best['id']}/front-500"
    try:
        image_data = _request(cover_url, timeout=15)
        if not image_data:
            return None
        # Reject HTML/JSON errors and malformed image payloads before handing it to Pillow.
        from io import BytesIO
        from PIL import Image
        with Image.open(BytesIO(image_data)) as image:
            image.verify()
        return image_data
    except Exception:
        return None
