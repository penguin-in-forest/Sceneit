import json
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from sceneit_fc.sheets import LABEL, _assemble, describe


def frames(folder, n, size=(40, 30)):
    folder.mkdir(parents=True, exist_ok=True)
    paths = []
    for i in range(n):
        p = folder / f"{i:04d}.jpg"
        Image.new("RGB", size, (i * 20 % 255, 0, 0)).save(p)
        paths.append(p)
    return paths


class Assemble(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_groups_four_frames_per_sheet(self):
        index = _assemble([frames(self.dir / "f", 10)], self.dir)
        self.assertEqual([x["file"] for x in index], ["v0_000.jpg", "v0_001.jpg", "v0_002.jpg"])
        self.assertEqual([(x["t_from"], x["t_to"]) for x in index], [(0.0, 1.5), (2.0, 3.5), (4.0, 4.5)])

    def test_sheet_size_and_index_file(self):
        index = _assemble([frames(self.dir / "f", 4)], self.dir)
        with Image.open(self.dir / "v0_000.jpg") as im:
            self.assertEqual(im.size, (40 * 4, 30 + LABEL))
        self.assertEqual(json.loads((self.dir / "index.json").read_text()), index)

    def test_numbers_each_video(self):
        index = _assemble([frames(self.dir / "a", 2), frames(self.dir / "b", 5)], self.dir)
        self.assertEqual([(x["video"], x["file"]) for x in index], [(0, "v0_000.jpg"), (1, "v1_000.jpg"), (1, "v1_001.jpg")])


class Describe(unittest.TestCase):
    def test_lists_sheets_per_video(self):
        index = [
            {"file": "v0_000.jpg", "video": 0, "t_from": 0.0, "t_to": 1.5},
            {"file": "v0_001.jpg", "video": 0, "t_from": 2.0, "t_to": 3.0},
            {"file": "v1_000.jpg", "video": 1, "t_from": 0.0, "t_to": 0.5},
        ]
        self.assertEqual(
            describe(index),
            "- 영상 0: v0_000.jpg ~ v0_001.jpg (2장, 약 3.0초)\n- 영상 1: v1_000.jpg ~ v1_000.jpg (1장, 약 0.5초)",
        )


if __name__ == "__main__":
    unittest.main()
