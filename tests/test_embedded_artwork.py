import base64
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest import mock

from PIL import Image

import main


def image_bytes(color=(230, 20, 40), fmt="PNG"):
    stream = BytesIO()
    Image.new("RGB", (32, 32), color).save(stream, format=fmt)
    return stream.getvalue()


class FakeAPIC:
    def __init__(self, data, picture_type=0):
        self.data = data
        self.type = picture_type


class FakeTags(dict):
    def getall(self, key):
        return self.get(key, [])


class FakeAudio:
    def __init__(self, tags=None, pictures=None):
        self.tags = tags
        self.pictures = pictures or []


class EmbeddedArtworkTests(unittest.TestCase):
    def test_mp3_prefers_front_cover_apic(self):
        other = image_bytes((10, 10, 10))
        front = image_bytes((200, 30, 30))
        audio = FakeAudio(tags=FakeTags({"APIC": [FakeAPIC(other, 0), FakeAPIC(front, 3)]}))
        with mock.patch.object(main, "MP3", return_value=audio):
            result = main.extract_embedded_cover("song.mp3")
        self.assertEqual(result, front)

    def test_mp4_covr_is_read(self):
        cover = image_bytes((30, 200, 30))
        audio = FakeAudio(tags={"covr": [cover]})
        with mock.patch.object(main, "MP4", return_value=audio):
            self.assertEqual(main.extract_embedded_cover("song.m4a"), cover)

    def test_corrupt_apic_frame_is_skipped(self):
        valid = image_bytes((40, 120, 200))
        audio = FakeAudio(tags=FakeTags({"APIC": [FakeAPIC(b"not an image", 3), FakeAPIC(valid, 3)]}))
        with mock.patch.object(main, "MP3", return_value=audio):
            self.assertEqual(main.extract_embedded_cover("song.mp3"), valid)

    def test_mutagen_pictures_property_is_read(self):
        cover = image_bytes((30, 30, 200))
        picture = FakeAPIC(cover, 3)
        audio = FakeAudio(pictures=[picture])
        with mock.patch.object(main, "MutagenFile", return_value=audio):
            self.assertEqual(main.extract_embedded_cover("song.flac"), cover)

    def test_vorbis_coverart_base64_is_read(self):
        cover = image_bytes((180, 90, 20))
        tags = {"COVERART": [base64.b64encode(cover).decode("ascii")]}
        audio = FakeAudio(tags=tags)
        with mock.patch.object(main, "MutagenFile", return_value=audio):
            self.assertEqual(main.extract_embedded_cover("song.ogg"), cover)

    def test_vorbis_raw_coverart_is_read(self):
        cover = image_bytes((80, 60, 200))
        audio = FakeAudio(tags={"coverart": [cover]})
        with mock.patch.object(main, "MutagenFile", return_value=audio):
            self.assertEqual(main.extract_embedded_cover("song.ogg"), cover)

    def test_save_cover_normalizes_to_valid_jpeg(self):
        original_cache = main.COVER_CACHE_DIR
        with tempfile.TemporaryDirectory() as temp:
            main.COVER_CACHE_DIR = Path(temp)
            original = image_bytes()
            saved = main.save_cover_bytes(original)
            self.assertTrue(saved)
            with Image.open(saved) as decoded:
                self.assertEqual(decoded.format, "JPEG")
                self.assertEqual(decoded.size, (32, 32))
            Path(saved).write_bytes(b"corrupted cached image")
            repaired = main.save_cover_bytes(original)
            self.assertEqual(repaired, saved)
            with Image.open(repaired) as decoded:
                self.assertEqual(decoded.format, "JPEG")
        main.COVER_CACHE_DIR = original_cache

    def test_track_resolver_reads_embedded_art_and_caches_reference(self):
        original_cache = main.COVER_CACHE_DIR
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            main.COVER_CACHE_DIR = root / "covers"
            main.COVER_CACHE_DIR.mkdir()
            audio_path = root / "song.mp3"
            audio_path.write_bytes(b"fixture audio")
            cover = image_bytes()
            with mock.patch.object(main, "extract_embedded_cover", return_value=cover):
                first = main.resolve_track_cover_path(str(audio_path))
                second = main.resolve_track_cover_path(str(audio_path))
            self.assertTrue(first and Path(first).is_file())
            self.assertEqual(first, second)
            self.assertTrue(list((main.COVER_CACHE_DIR / "track-art").glob("*.ref")))
        main.COVER_CACHE_DIR = original_cache


if __name__ == "__main__":
    unittest.main()
