import tempfile
import unittest
import wave
from pathlib import Path

import numpy as np

from sceneit_fc import narrate, timeline


class LayOutTest(unittest.TestCase):
    def test_starts_at_caption_time_and_pushes_back_on_overlap(self):
        lines = [{"t0": 1.0, "t1": 2.0}, {"t0": 2.5, "t1": 4.0}, {"t0": 9.0, "t1": 10.0}]
        placed = narrate.lay_out(lines, [2.0, 1.0, 0.5], 12.0)
        self.assertEqual([t for _, t in placed], [1.0, 3.2, 9.0])
        self.assertEqual([(s["t0"], s["t1"]) for s in lines], [(1.0, 3.2), (3.2, 4.4), (9.0, 10.0)])

    def test_line_past_the_end_is_dropped_and_keeps_its_time(self):
        lines = [{"t0": 1.0, "t1": 2.0}, {"t0": 9.0, "t1": 10.0}]
        placed = narrate.lay_out(lines, [1.0, 3.0], 10.0)
        self.assertEqual([t for _, t in placed], [1.0, None])
        self.assertEqual((lines[1]["t0"], lines[1]["t1"]), (9.0, 10.0))


class SpeakableTest(unittest.TestCase):
    def test_only_text_with_letters_or_digits_is_read(self):
        self.assertTrue(narrate.speakable("진짜 떨어졌다"))
        self.assertTrue(narrate.speakable("300"))
        self.assertFalse(narrate.speakable("ㅋㅋㅋ"))
        self.assertFalse(narrate.speakable("...?!"))


class TrimTest(unittest.TestCase):
    def test_cuts_leading_and_trailing_silence_only(self):
        rate = 16000
        tone = (np.sin(np.arange(rate) * 0.3) * 12000).astype("<i2")
        quiet = np.zeros(rate // 2, dtype="<i2")
        data = np.concatenate([quiet, tone[: rate // 2], quiet, tone[: rate // 2], quiet])
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "a.wav"
            with wave.open(str(path), "wb") as w:
                w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate); w.writeframes(data.tobytes())
            seconds = narrate.trim_silence(path)
        self.assertAlmostEqual(seconds, 1.5, delta=0.1)  # 말 0.5 + 가운데 쉼 0.5 + 말 0.5


class BoxTest(unittest.TestCase):
    def test_landscape_fills_box_height_and_sits_at_box_centre(self):
        scale, y = timeline.box_scale({"width": 1920, "height": 1080}, {"height": 0.54, "top": 0.25})
        self.assertAlmostEqual(scale, 96.0, places=1)  # 1080 * 0.96 = 1036.8 = 0.54 * 1920
        self.assertAlmostEqual(y, 998.4, places=1)

    def test_narrow_source_is_not_shrunk_below_frame_width(self):
        scale, _ = timeline.box_scale({"width": 1080, "height": 1080}, {"height": 0.3})
        self.assertAlmostEqual(scale, 100.0, places=1)


if __name__ == "__main__":
    unittest.main()
