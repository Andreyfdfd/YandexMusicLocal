import importlib.util
import unittest
from pathlib import Path
from unittest import mock

import main


SCRIPT_PATH = Path(__file__).resolve().parents[1] / "scripts" / "diagnose-artwork.py"
SPEC = importlib.util.spec_from_file_location("diagnose_artwork", SCRIPT_PATH)
diagnose_artwork = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(diagnose_artwork)


class Frame:
    def __init__(self, text):
        self.text = [text]


class Audio:
    def __init__(self, tags):
        self.tags = tags


class ArtworkDiagnosticTagTests(unittest.TestCase):
    def test_mp3_album_artist_and_album_tags_are_reported(self):
        tags = {
            "TPE1": Frame("Track Artist"),
            "TPE2": Frame("Various Artists"),
            "TALB": Frame("Compilation"),
        }
        with mock.patch.object(main, "MutagenFile", return_value=Audio(tags)):
            values = diagnose_artwork._read_artist_album_tags(Path("song.mp3"))
        self.assertEqual(values, ("Track Artist", "Various Artists", "Compilation"))

    def test_mp4_album_artist_atom_is_reported(self):
        tags = {
            "©ART": ["Track Artist"],
            "aART": ["Various Artists"],
            "©alb": ["Compilation"],
        }
        with mock.patch.object(main, "MutagenFile", return_value=Audio(tags)):
            values = diagnose_artwork._read_artist_album_tags(Path("song.m4a"))
        self.assertEqual(values, ("Track Artist", "Various Artists", "Compilation"))


if __name__ == "__main__":
    unittest.main()
