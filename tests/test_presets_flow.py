"""presets.after_plan / after_subs 흐름: 검사 → (걸리면) 같은 대화로 한 번 더 묻기 → 더 나은 쪽 선택. Claude 호출은 가짜로 바꾼다."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from sceneit_fc import presets


def cfg_for(preset, w):
    pre = presets.load(preset)
    return {"name": "t", "model": "m", "length": pre["length"], "cut": pre["cut"], "checks": pre["checks"], "cost": {}, "duration": 30.0, "_w": w}


def rhythm_cfg(w):
    cfg = cfg_for("roblox_ko", w)
    cfg["cut"] = "rhythm"
    cfg["checks"]["rhythm"] = {"min_transitions": 1}
    return cfg


class PlanFlow(unittest.TestCase):
    def setUp(self):
        self.w = Path(tempfile.mkdtemp())
        (self.w / "plan").mkdir()
        (self.w / "scenes.json").write_text(json.dumps({"0": []}))

    def test_one_take_is_retried_in_same_session(self):
        cfg = rhythm_cfg(self.w)
        bad = {"cuts": [{"src": 0, "t0": 0, "t1": 25}]}
        good = {"cuts": [{"src": 0, "t0": 0, "t1": 12}, {"src": 0, "t0": 40, "t1": 52}]}
        calls = []

        def fake(prompt, cwd, model, tries=3, resume=None):
            calls.append((prompt, resume))
            return json.loads(json.dumps(good)), {"cost": 1.5, "seconds": 3, "session": "s1"}

        with mock.patch.object(presets.ai, "ask", side_effect=fake):
            plan, meta = presets.after_plan(cfg, bad, {"cost": 1.0, "seconds": 9, "session": "s1"}, "PROMPT", self.w / "plan", [100.0])
        self.assertEqual(len(calls), 1)
        prompt, resume = calls[0]
        self.assertEqual(resume, "s1")  # 같은 대화를 이어 간다
        self.assertNotIn("PROMPT", prompt)  # 처음 프롬프트(시트 목록)를 다시 보내지 않는다
        self.assertIn("원테이크", prompt)
        self.assertEqual(len(plan["cuts"]), 2)
        self.assertEqual(plan["checks"]["problems"], [])
        self.assertTrue(plan["checks"]["retried"])
        self.assertEqual(meta["cost"], 1.5)  # 같은 대화면 claude -p가 준 누적 비용 그대로

    def test_new_session_adds_cost_and_keeps_better(self):
        cfg = rhythm_cfg(self.w)
        bad = {"cuts": [{"src": 0, "t0": 0, "t1": 25}]}
        worse = {"cuts": [{"src": 0, "t0": 0, "t1": 50}]}  # 길이까지 어김 → 처음 것을 유지

        def fake(prompt, cwd, model, tries=3, resume=None):
            self.assertIsNone(resume)
            self.assertIn("PROMPT", prompt)  # 대화 id가 없으면 처음 프롬프트에 붙여 새로 묻는다
            return worse, {"cost": 0.7, "seconds": 3, "session": "s2"}

        with mock.patch.object(presets.ai, "ask", side_effect=fake):
            plan, meta = presets.after_plan(cfg, bad, {"cost": 1.0, "seconds": 9}, "PROMPT", self.w / "plan", [100.0])
        self.assertEqual(plan["cuts"], bad["cuts"])
        self.assertEqual(meta["cost"], 1.7)

    def test_failed_retry_keeps_first(self):
        cfg = rhythm_cfg(self.w)
        bad = {"cuts": [{"src": 0, "t0": 0, "t1": 25}]}
        with mock.patch.object(presets.ai, "ask", side_effect=RuntimeError("boom")):
            plan, meta = presets.after_plan(cfg, bad, {"cost": 1.0, "session": "s1"}, "PROMPT", self.w / "plan", [100.0])
        self.assertEqual(plan["cuts"], bad["cuts"])
        self.assertEqual(meta["cost"], 1.0)

    def test_no_preset_no_checks(self):
        plan, meta = presets.after_plan({"checks": {}}, {"cuts": []}, {"cost": 1}, "P", self.w / "plan", [])
        self.assertNotIn("checks", plan)

    def test_manual_format_outranks_a_better_length_match(self):
        cfg = {**cfg_for("roblox_en", self.w), "preset": "roblox_en", "editing_format": "moment"}
        other = {"format": "intro", "cuts": [{"src": 0, "t0": 0, "t1": 23}]}
        chosen = {"format": "moment", "cuts": [{"src": 0, "t0": 0, "t1": 8}]}
        meta = {"cost": 1.0, "session": "s"}
        with mock.patch.object(presets, "retry_ask", return_value=(chosen, meta)) as retry:
            result, _ = presets.after_plan(cfg, other, meta, "P", self.w / "plan", [100.0])
        self.assertIn('"moment"', retry.call_args.args[1][-1])
        self.assertEqual(result["format"], "moment")

        with mock.patch.object(presets, "retry_ask", return_value=(other, meta)):
            result, _ = presets.after_plan(cfg, chosen, meta, "P", self.w / "plan", [100.0])
        self.assertEqual(result["format"], "moment")

    def test_korean_automatic_plan_uses_shared_format(self):
        cfg = {**cfg_for("roblox_ko", self.w), "preset": "roblox_ko"}
        old_format = {"format": "showcase", "cuts": [{"src": 0, "t0": 0, "t1": 23}]}
        repaired = {**old_format, "format": "moment"}
        meta = {"cost": 0, "session": "s"}
        with mock.patch.object(presets, "retry_ask", return_value=(repaired, meta)) as retry:
            result, _ = presets.after_plan(cfg, old_format, meta, "P", self.w / "plan", [100.0])
        retry.assert_called_once()
        self.assertEqual(result["format"], "moment")

class SubsFlow(unittest.TestCase):
    def setUp(self):
        self.w = Path(tempfile.mkdtemp())
        (self.w / "subs").mkdir()

    def test_low_coverage_retried_and_caption_saved(self):
        cfg = cfg_for("roblox_ko", self.w)
        tc = {"대상": "로블록스", "상황": "밟아봄", "이유": "공감"}
        thin = {"subs": [{"t0": 0, "t1": 30, "role": "title", "text": "제목"}, {"t0": 1, "t1": 3, "role": "body", "text": "a"}], "title_check": tc}
        full = {"subs": [{"t0": 0, "t1": 30, "role": "title", "text": "제목"}] + [{"t0": i * 3.0, "t1": i * 3.0 + 2.5, "role": "body", "text": "b"} for i in range(10)],
                "title_check": tc, "caption": "캡션\n#로블록스 #roblox"}

        with mock.patch.object(presets.ai, "ask", return_value=(full, {"cost": 0.9, "seconds": 2, "session": "s9"})):
            subs, meta = presets.after_subs(cfg, thin, {"cost": 0.5, "session": "s9"}, "PROMPT", self.w / "subs")
        self.assertEqual(len(subs["subs"]), 11)
        self.assertGreaterEqual(subs["checks"]["metrics"]["coverage"], 0.75)
        self.assertEqual(subs["checks"]["problems"], [])
        self.assertEqual((self.w / "caption.txt").read_text(), "캡션\n#로블록스 #roblox\n")
        self.assertEqual(meta["session"], "s9")

    def test_english_has_no_subtitle_checks(self):
        cfg = cfg_for("roblox_en", self.w)
        data = {"subs": [{"t0": 0, "t1": 30, "role": "title", "text": "pov"}]}
        with mock.patch.object(presets.ai, "ask", side_effect=AssertionError("should not be called")):
            subs, _ = presets.after_subs(cfg, data, {"cost": 0.5}, "PROMPT", self.w / "subs")
        self.assertNotIn("checks", subs)

    def test_korean_sparse_formats_preserve_intentional_gaps(self):
        cfg = {**cfg_for("roblox_ko", self.w), "preset": "roblox_ko"}
        for editing_format, captions in (
            ("moment", []),
            ("note", [{"t0": 0, "t1": 3, "text": "새 맵 열었어요", "role": "body"},
                      {"t0": 3.5, "t1": 6, "text": "같이 해봐요", "role": "body"}]),
        ):
            with self.subTest(editing_format=editing_format):
                data = {"format": editing_format, "subs": captions}
                with mock.patch.object(presets.ai, "ask") as ask:
                    result, _ = presets.after_subs(cfg, data, {"cost": 0}, "P", self.w / "subs")
                self.assertEqual(result, data)
                ask.assert_not_called()
        self.assertEqual(captions[0]["t1"], 3)


if __name__ == "__main__":
    unittest.main()
