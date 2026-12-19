import unittest

from sceneit_fc.timeline import srt


def sub(t0, t1, text):
    return {"t0": t0, "t1": t1, "text": text}


class Srt(unittest.TestCase):
    def test_single_block_format(self):
        self.assertEqual(srt([sub(1.5, 3.25, "안녕")]), "1\n00:00:01,500 --> 00:00:03,250\n안녕\n")

    def test_hours_and_minutes(self):
        out = srt([sub(3723.042, 3724, "long")])
        self.assertIn("01:02:03,042 --> 01:02:04,000", out)

    def test_negative_time_is_zero(self):
        self.assertIn("00:00:00,000 --> 00:00:01,000", srt([sub(-0.5, 1, "a")]))

    def test_removes_highlight_marks(self):
        self.assertIn("\n이건 진짜 대박\n", srt([sub(0, 1, "이건 [[진짜]] 대박")]))

    def test_skips_empty_and_reversed_and_keeps_numbering(self):
        out = srt([sub(0, 1, "첫째"), sub(1, 2, "   "), sub(3, 2, "거꾸로"), sub(4, 5, "둘째")])
        blocks = out.split("\n\n")
        self.assertEqual(len(blocks), 2)
        self.assertTrue(blocks[0].startswith("1\n"))
        self.assertTrue(blocks[1].startswith("2\n00:00:04,000"))
        self.assertNotIn("거꾸로", out)

    def test_empty_list(self):
        self.assertEqual(srt([]), "")


if __name__ == "__main__":
    unittest.main()
