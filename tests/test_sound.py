import unittest

import numpy as np

from sceneit_fc import sound


def info(speech=(), events=(), bursts=(), heard=True):
    return {"speech": [{"t0": a, "t1": b, "text": t} for a, b, t in speech],
            "events": [{"t0": a, "t1": b, "text": t} for a, b, t in events],
            "bursts": [{"t0": a, "t1": b, "db": -10.0} for a, b in bursts], "heard": heard}


class BurstTest(unittest.TestCase):
    def test_finds_short_loud_span_over_quiet_floor(self):
        db = np.full(1000, -60.0)
        db[300:340] = -15.0
        self.assertEqual([(b["t0"], b["t1"]) for b in sound.bursts(db)], [(3.0, 3.4)])

    def test_constant_loud_audio_has_no_bursts(self):
        self.assertEqual(sound.bursts(np.full(1000, -18.0) + np.random.default_rng(0).normal(0, 1.0, 1000)), [])


class PhraseTest(unittest.TestCase):
    def test_splits_on_gap_and_sentence_end_and_skips_events(self):
        words = [{"type": "word", "t0": 0.0, "t1": 0.3, "text": "야,"}, {"type": "word", "t0": 0.4, "t1": 0.8, "text": "봐봐."},
                 {"type": "audio_event", "t0": 0.9, "t1": 2.0, "text": "[웃음]"},
                 {"type": "word", "t0": 2.1, "t1": 2.4, "text": "이거"}, {"type": "word", "t0": 3.4, "t1": 3.8, "text": "뭐야"}]
        self.assertEqual([p["text"] for p in sound.phrases(words)], ["야, 봐봐.", "이거", "뭐야"])


class SnapTest(unittest.TestCase):
    def test_edges_inside_speech_move_to_nearest_end(self):
        sounds = {"0": info(speech=[(9.8, 11.6, "말 하나"), (14.2, 15.3, "말 둘")])}
        cuts, moved = sound.snap_cuts([{"src": 0, "t0": 10.0, "t1": 15.0}], sounds, [60.0])
        self.assertEqual((cuts[0]["t0"], cuts[0]["t1"], moved), (9.8, 15.3, 2))

    def test_edge_too_deep_inside_long_speech_stays(self):
        sounds = {"0": info(speech=[(5.0, 12.0, "긴 말")])}
        cuts, moved = sound.snap_cuts([{"src": 0, "t0": 2.0, "t1": 8.0}], sounds, [60.0])
        self.assertEqual((cuts[0]["t1"], moved), (8.0, 0))

    def test_burst_overlapping_speech_does_not_block_and_free_burst_does(self):
        sounds = {"0": info(speech=[(1.0, 2.0, "말")], bursts=[(0.9, 2.6), (7.8, 8.3)])}
        self.assertEqual(sound.blocks(sounds["0"]), [(1.0, 2.0), (7.8, 8.3)])
        cuts, _ = sound.snap_cuts([{"src": 0, "t0": 3.0, "t1": 8.0}], sounds, [60.0])
        self.assertEqual(cuts[0]["t1"], 7.8)

    def test_adjacent_cuts_of_same_source_do_not_overlap(self):
        sounds = {"0": info(speech=[(4.7, 5.3, "말")])}
        cuts, _ = sound.snap_cuts([{"src": 0, "t0": 1.0, "t1": 5.0}, {"src": 0, "t0": 5.0, "t1": 9.0}], sounds, [60.0])
        self.assertLessEqual(cuts[0]["t1"], cuts[1]["t0"])

    def test_source_without_sound_is_untouched(self):
        cuts, moved = sound.snap_cuts([{"src": 0, "t0": 1.0, "t1": 5.0}], {"0": None}, [60.0])
        self.assertEqual((cuts, moved), ([{"src": 0, "t0": 1.0, "t1": 5.0}], 0))


class TimelineTest(unittest.TestCase):
    def test_maps_source_times_to_output_and_marks_cut_speech(self):
        sounds = {"0": info(speech=[(10.0, 11.0, "온전한 말"), (14.5, 16.0, "잘린 말"), (30.0, 31.0, "버린 말")], events=[(21.0, 22.0, "[웃음]")])}
        heard = sound.on_timeline([{"src": 0, "t0": 9.0, "t1": 15.0}, {"src": 0, "t0": 20.0, "t1": 24.0}], sounds)
        self.assertEqual([(s["t0"], s["t1"], s.get("cut", False)) for s in heard["speech"]], [(1.0, 2.0, False), (5.5, 6.0, True)])
        self.assertEqual([(e["t0"], e["t1"]) for e in heard["events"]], [(7.0, 8.0)])
        text = sound.describe_timeline(heard)
        self.assertIn("(컷에 잘림)", text)
        self.assertNotIn("버린 말", text)


if __name__ == "__main__":
    unittest.main()
