import unittest

from sceneit_fc.timeline import clamp


def cut(src, t0, t1, **extra):
    return {"src": src, "t0": t0, "t1": t1, **extra}


class Clamp(unittest.TestCase):
    def test_keeps_valid_cut(self):
        self.assertEqual(clamp([cut(0, 1, 4)], [10.0]), [cut(0, 1.0, 4.0)])

    def test_negative_start_becomes_zero(self):
        self.assertEqual(clamp([cut(0, -1, 3)], [10.0]), [cut(0, 0.0, 3.0)])

    def test_cut_past_end_slides_back_keeping_length(self):
        self.assertEqual(clamp([cut(0, 8, 12)], [10.0]), [cut(0, 6.0, 10.0)])

    def test_cut_longer_than_source_starts_at_zero(self):
        self.assertEqual(clamp([cut(0, 2, 30)], [10.0]), [cut(0, 0.0, 10.0)])

    def test_drops_too_short_or_reversed_cuts(self):
        self.assertEqual(clamp([cut(0, 1, 1.1), cut(0, 5, 2)], [10.0]), [])

    def test_drops_unknown_source(self):
        self.assertEqual(clamp([cut(1, 0, 3), cut(-1, 0, 3)], [10.0]), [])

    def test_keeps_extra_fields_and_rounds(self):
        out = clamp([cut("1", 0.123, 2.456, scene="jump")], [5.0, 5.0])
        self.assertEqual(out, [cut(1, 0.12, 2.46, scene="jump")])


if __name__ == "__main__":
    unittest.main()
