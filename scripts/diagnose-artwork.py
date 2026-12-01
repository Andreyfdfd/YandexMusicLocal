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

    print(f"Library: {root}")
    print(f"Audio files: {total}")
    print("Formats: " + ", ".join(f"{ext or '(no extension)'}={count}" for ext, count in sorted(formats.items())))
    print("Checking embedded artwork (read-only; no files are modified)…")

    for index, path in enumerate(files, 1):
        try:
            payload = main.extract_embedded_cover(str(path))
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
