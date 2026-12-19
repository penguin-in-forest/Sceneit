"""빠른 편집은 컷과 자막을 한 번에 검증한 뒤에만 저장해야 한다."""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from sceneit_fc import ai, looks, presets, run, single_pass


def result():
    return dict(
        reply="바닥이 사라지는 구간을 골랐어요.", situation="걸어가다가 바닥이 사라진다.",
        material=[dict(src=0, t=15, what="바닥이 사라짐", why_watch="뜻밖의 변화", use=True)],
        script=[dict(scene="발판", what="추락", tempo="보통", sub="잠깐!")],
        cuts=[dict(src=0, t0=0, t1=10, scene="길", why="도입"),
              dict(src=0, t0=15, t1=25, scene="추락", why="반전")],
        dropped=[dict(src=0, t0=10, t1=15, why="반복")],
        look=looks.names()[0], look_why="짧은 반응",
        title="로블록스 길이 왜 이래?", title_check=dict(대상="길", 상황="추락", 이유="반전"),
        showcase=True, counterpart=None, caption="길이 어디로 갔지",
        subs=[dict(t0=10, t1=12, role="reaction", text="어 잠깐", why="반응")],
    )


class QuickEdit(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for patch in (mock.patch.object(run, "WORK", Path(tmp.name)),
                      mock.patch.object(run.fc, "probe", return_value={"duration": 30})):
            patch.start()
            self.addCleanup(patch.stop)
        self.cfg = dict(presets.load("roblox_ko"), name="quick", videos=["input.mp4"], preset="roblox_ko",
                        situation="쇼츠 만들어줘", cost={}, model="codex:test", effort="high", look_auto=True)
        run.save(self.cfg)
        self.w = run.wdir(self.cfg)
        self.d = self.w / "plan"
        self.d.mkdir()
        self.index = [dict(file="frame.jpg", video=0, t_from=0, t_to=29.5)]
        (self.d / "index.json").write_text(json.dumps(self.index))
        (self.d / "frame.jpg").write_bytes(b"mock frame")

    def test_one_request_keeps_original_material_selection_and_preset(self):
        original = run.fill("plan.txt", situation=self.cfg["situation"], sheets=run.describe(self.index),
                            length=self.cfg["length"], cut_rule=run.CUT_RULES["rhythm"],
                            look_rule=looks.prompt_rule(), sound_rule="")

        def reply(cmd, **kw):
            schema = json.loads(Path(cmd[cmd.index("--output-schema") + 1]).read_text())
            self.assertEqual(set(result()), set(schema["required"]))
            self.assertIn("why_watch", schema["properties"]["material"]["items"]["required"])
            self.assertEqual(cmd.count("--image"), 1)
            self.assertIn('model_reasoning_effort="high"', cmd)
            self.assertTrue(kw["input"].startswith(original))
            self.assertIn("[자막]", kw["input"])
            for key in ("rules", "style"):
                self.assertIn(Path(self.cfg[key]).read_text(), kw["input"])
            Path(cmd[cmd.index("--output-last-message") + 1]).write_text(json.dumps(result()))
            return SimpleNamespace(returncode=0)

        with mock.patch.object(ai, "cli_path", return_value="codex"), mock.patch.object(ai, "_run", side_effect=reply) as invoke:
            plan, subs = run.cmd_quick(self.cfg)
        invoke.assert_called_once()
        self.assertEqual(plan["checks"]["problems"], [])
        self.assertEqual(subs["checks"]["problems"], [])
        self.assertEqual(subs["subs"][0], dict(role="title", t0=0, t1=20, text=result()["title"]))
        for field in ("material", "script", "dropped", "situation", "reply", "cuts"):
            self.assertEqual(run.read_json(self.cfg, "plan.json")[field], result()[field])
        self.assertEqual(run.read_json(self.cfg, "subs.json"), subs)
        self.assertEqual((self.w / "caption.txt").read_text().strip(), result()["caption"])
        self.assertEqual(run.load("quick")["cost"]["edit"]["attempts"], 1)

    def test_rejects_invalid_pair_before_writing_or_retrying(self):
        sub = result()["subs"][0]
        for change in [dict(title=" "), dict(cuts=[dict(src=0, t0=0, t1=20)]),
                       dict(cuts=[dict(src=1, t0=0, t1=20)]), dict(cuts=[dict(src=0, t0=-1, t1=10)]),
                       dict(material=[dict(src=0, t=48, what="오류", use=True, why_watch="범위")]),
                       dict(subs=[sub, sub]), dict(subs=[dict(sub, t1=float("nan"))]), dict(subs=[dict(sub, t1=23)]),
                       dict(subs=[dict(sub, text="저는 괜찮습니다")]), dict(showcase=False), dict(title_check={})]:
            with self.subTest(change=change), mock.patch.object(ai, "ask", return_value=(dict(result(), **change), {})) as ask:
                with self.assertRaises(ValueError):
                    run.cmd_quick(self.cfg)
                ask.assert_called_once()
                for name in ("plan.json", "subs.json", "caption.txt"):
                    self.assertFalse((self.w / name).exists())
                self.assertEqual(run.load("quick"), self.cfg)

    def test_preserves_manual_style_and_title_only_showcase(self):
        self.cfg.update(look_auto=False, look=looks.names()[-1])
        data = dict(result(), subs=[])
        with mock.patch.object(ai, "ask", return_value=(data, dict(cost=0, session=None, seconds=1))):
            plan, subs = run.cmd_quick(self.cfg)
        self.assertEqual(plan["look"], looks.names()[-1])
        self.assertEqual([s["role"] for s in subs["subs"]], ["title"])

    def test_failed_config_replace_preserves_previous_complete_file(self):
        with mock.patch.object(Path, "replace", side_effect=OSError("disk full")), self.assertRaises(OSError):
            run.save(dict(self.cfg, stage="subs"))
        self.assertEqual(run.load("quick"), self.cfg)
        self.assertEqual(list(self.w.glob(".save-*")), [])

    def test_non_showcase_checks_original_scene_changes_and_body_coverage(self):
        body = [dict(t0=1, t1=5, text="뛰자", role="body"), dict(t0=5.3, t1=15, text="더 가?", role="body")]
        data = dict(result(), cuts=[dict(src=0, t0=0, t1=20)], showcase=False, subs=body)
        plan, subs = single_pass.validate(data, self.cfg, [30], {0: [10]}, {})
        self.assertEqual(plan["checks"]["metrics"]["transitions"], 1)
        self.assertEqual(subs["checks"]["metrics"]["coverage"], 0.7)
        self.assertEqual(body[0]["t1"], 5)

    def test_cut_through_speech_needs_standard_edit(self):
        sounds = {"0": dict(heard=True, speech=[dict(t0=9.8, t1=10.5, text="지금이야")], events=[], bursts=[])}
        (self.w / "sound.json").write_text(json.dumps(sounds))
        (self.d / "sound.txt").write_text(run.sound.describe_sources(sounds))
        with mock.patch.object(ai, "ask", return_value=(result(), {})) as ask:
            with self.assertRaisesRegex(ValueError, "컷 경계"):
                run.cmd_quick(self.cfg)
        self.assertIn("지금이야", ask.call_args.args[0])
        self.assertFalse((self.w / "plan.json").exists())

    def test_only_new_korean_codex_projects(self):
        with mock.patch.object(ai, "ask") as ask:
            for change in ({"preset": "roblox_en"}, {"model": "sonnet"}, {"preset": None},
                           {"model": "openai:test"}, {"connection_selected": False}):
                with self.subTest(change=change), self.assertRaises(RuntimeError):
                    run.cmd_quick(dict(self.cfg, **change))
            run.project_file(self.cfg).write_bytes(b"saved")
            with self.assertRaises(RuntimeError):
                run.cmd_quick(self.cfg)
        ask.assert_not_called()
        self.assertEqual(run.project_file(self.cfg).read_bytes(), b"saved")


if __name__ == "__main__":
    unittest.main()
