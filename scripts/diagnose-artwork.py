#!/usr/bin/env python3
"""Read-only diagnostic report for embedded artwork in a music folder."""
from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path
from io import BytesIO

from PIL import Image

# Make the repository root importable when invoked as scripts/diagnose-artwork.py.
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import main


def _tag_text(tags, keys) -> str:
    if not tags:
        return ""
    for key in keys:
        value = tags.get(key) if hasattr(tags, "get") else None
        if value is None:
            continue
        if hasattr(value, "text"):
            value = value.text
        if isinstance(value, (list, tuple)):
            value = value[0] if value else ""
        text = str(value or "").strip()
        if text:
            return text
    return ""


def _read_artist_album_tags(path: Path) -> tuple[str, str, str]:
    """Read track artist, album artist and album name without modifying files."""
    try:
        audio = main.MutagenFile(str(path), easy=False)
        tags = getattr(audio, "tags", None) if audio is not None else None
        if not tags:
            return "", "", ""
        ext = path.suffix.casefold()
        if ext == ".mp3":
            artist = _tag_text(tags, ("TPE1",))
            album_artist = _tag_text(tags, ("TPE2", "TP2"))
            album = _tag_text(tags, ("TALB",))
        elif ext in {".m4a", ".mp4"}:
            artist = _tag_text(tags, ("©ART",))
            album_artist = _tag_text(tags, ("aART",))
            album = _tag_text(tags, ("©alb",))
        else:
            artist = _tag_text(tags, ("artist", "ARTIST", "TPE1"))
            album_artist = _tag_text(
                tags, ("albumartist", "album_artist", "album artist", "ALBUMARTIST", "TPE2")
            )
            album = _tag_text(tags, ("album", "ALBUM", "TALB"))
        return artist, album_artist, album
    except Exception:
        return "", "", ""


def main_cli() -> int:
    parser = argparse.ArgumentParser(description="Diagnose embedded album/track artwork.")
    parser.add_argument("music_folder", type=Path, help="Root folder containing audio files")
    args = parser.parse_args()
    root = args.music_folder.expanduser().resolve()
    if not root.is_dir():
        parser.error(f"Music folder is not a directory: {root}")

    files = [
        path for path in root.rglob("*")
        if path.is_file() and path.suffix.casefold() in main.AUDIO_EXTENSIONS
    ]
    total = len(files)
    formats = Counter(path.suffix.casefold() for path in files)
    embedded = 0
    invalid = 0
    no_cover: list[str] = []
    errors: list[str] = []
    artist_tag_samples: list[tuple[str, str, str, str, bool]] = []
    album_artist_tag_count = 0
    compilation_groups: dict[tuple[str, str], set[str]] = {}

    print(f"Library: {root}")
    print(f"Audio files: {total}")
    print("Formats: " + ", ".join(f"{ext or '(no extension)'}={count}" for ext, count in sorted(formats.items())))
    print("Checking embedded artwork (read-only; no files are modified)…")

    for index, path in enumerate(files, 1):
        try:
            payload = main.extract_embedded_cover(str(path))
            track_artist, album_artist, album_name = _read_artist_album_tags(path)
            if album_artist:
                album_artist_tag_count += 1
            if album_artist and album_name and track_artist:
                group_key = (album_artist.casefold(), album_name.casefold())
                compilation_groups.setdefault(group_key, set()).add(track_artist.casefold())
            has_cover = bool(payload)
            if track_artist or album_artist or album_name:
                artist_tag_samples.append((str(path), track_artist, album_artist, album_name, has_cover))
            if payload:
                try:
                    with Image.open(BytesIO(payload)) as image:
                        image.verify()
                    embedded += 1
                except Exception as exc:
                    invalid += 1
                    errors.append(f"Invalid image: {path} ({type(exc).__name__}: {exc})")
            else:
                no_cover.append(str(path))
        except Exception as exc:
            errors.append(f"Extractor error: {path} ({type(exc).__name__}: {exc})")

        if index % 250 == 0 or index == total:
            print(f"Progress: {index}/{total} files")

    print("\n=== RESULTS ===")
    print(f"Embedded image found and valid: {embedded}")
    print(f"Embedded image found but invalid: {invalid}")
    print(f"No embedded image detected: {len(no_cover)}")
    print(f"Other errors: {len(errors)}")
    print(f"Files with album-artist tag: {album_artist_tag_count}")
    multi_artist_groups = [key for key, artists in compilation_groups.items() if len(artists) > 1]
    print(f"Album-artist/album groups containing multiple track artists: {len(multi_artist_groups)}")
    if multi_artist_groups:
        print("\\nSample multi-artist album metadata (up to 20 files):")
        shown = 0
        for path_text, track_artist, album_artist, album_name, has_cover in artist_tag_samples:
            if album_artist and album_name and (album_artist.casefold(), album_name.casefold()) in multi_artist_groups:
                print(f"  album={album_name!r} | album_artist={album_artist!r} | track_artist={track_artist!r} | embedded_cover={has_cover} | file={path_text}")
                shown += 1
                if shown >= 20:
                    break
    if no_cover:
        print("\nSample files without embedded artwork:")
        for sample in no_cover[:20]:
            print("  " + sample)
    if errors:
        print("\nErrors:")
        for error in errors[:20]:
            print("  " + error)
    print(f"Application diagnostic log: {main.APP_DIR / 'artwork.log'}")
    return 0 if invalid == 0 and not errors else 2


if __name__ == "__main__":
    raise SystemExit(main_cli())
