"""Exercise the same job and confirmation boundaries as the local editor."""
import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from fastapi import HTTPException

from sceneit_fc import app, run, voiceover


class WebWorkflow(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        for patch in (
            mock.patch.object(run, "WORK", Path(folder.name)),
            mock.patch.object(app, "proxies_missing", return_value=False),
            mock.patch.object(app.connections, "status", return_value={"ready": True}),
            mock.patch.object(app.threading, "Thread",
                              side_effect=lambda *, target, daemon: SimpleNamespace(start=target)),
            mock.patch.object(run.fc, "probe", return_value={"width": 800, "height": 600}),
            mock.patch.dict(app.JOBS, {}, clear=True),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        self.root = run.WORK / "test"
        (self.root / "src").mkdir(parents=True)
        (self.root / "src" / "in.mp4").write_bytes(b"input")
        self.body = dict(name="test", files=["in.mp4"], situation="one line", preset="roblox_ko",
                         provider="codex", model="gpt-6-luna", effort="high")
        self.project = self.root / "edit.fcproj"
        self.subs = {"subs": [dict(t0=0, t1=2, text="a", role="body")]}

    def quick(self, cfg):
        cfg["cost"]["edit"] = {"seconds": 1}
        run.save(cfg)
        for file, content in (("subs.json", self.subs), ("plan.json", {})):
            (self.root / file).write_text(json.dumps(content))
        return {}, self.subs

    def test_quick_success_reuses_caption_on_back_and_confirm(self):
        def build(cfg):
            self.project.write_bytes(b"subtitle project")
            run.save(dict(cfg, duration=4, subs_current=True))
        with mock.patch.object(run, "cmd_prep"), mock.patch.object(run, "cmd_plan") as plan, \
                mock.patch.object(run, "cmd_build", side_effect=build), \
                mock.patch.object(run, "cmd_quick", side_effect=self.quick) as quick, \
                mock.patch.object(run, "cmd_subs") as subs:
            state = app.create(dict(self.body, quick_edit=True))
            self.assertEqual(state["stage"], "subs")
            self.assertEqual(state["chat"][-1]["data"]["seconds"], 1)
            app.back("test")
            self.assertEqual(app.confirm("test")["stage"], "subs")
            quick.assert_called_once()
            plan.assert_not_called()
            subs.assert_not_called()

    def test_failed_build_returns_to_cut_then_caption_and_save(self):
        def failed(cfg):
            self.project.write_bytes(b"partial")
            (self.root / "caption.txt").write_text("partial")
            raise RuntimeError("test build failure")

        def plan(cfg):
            self.assertFalse(any((self.root / f).exists() for f in
                                 ("edit.fcproj", "subs.json", "plan.json", "caption.txt")))
            self.assertEqual(cfg["cost"], {})
            self.assertEqual(cfg["preset"], "roblox_ko")
            self.assertEqual(cfg["situation"], self.body["situation"])
            self.assertEqual(Path(cfg["videos"][0]).read_bytes(), b"input")
            return {"cuts": [dict(t0=0, t1=5)]}

        def cut(cfg):
            self.project.write_bytes(b"ordinary")
            run.save(dict(cfg, duration=5))
        with mock.patch.object(run, "cmd_prep") as prep, \
                mock.patch.object(run, "cmd_quick", side_effect=self.quick) as quick, \
                mock.patch.object(run, "cmd_build", side_effect=failed), \
                mock.patch.object(run, "cmd_plan", side_effect=plan) as normal, \
                mock.patch.object(run, "cmd_cut", side_effect=cut), \
                mock.patch.object(run, "cmd_subs", return_value=self.subs) as subs, \
                mock.patch.object(run, "cmd_render") as render:
            state = app.create(dict(self.body, quick_edit=True))
            self.assertEqual(state["stage"], "cut")
            self.assertEqual([m.get("kind") for m in state["chat"]], ["start", "quick_fallback", "cut"])
            self.assertFalse(state["ready"]["subs"])
            subs.assert_not_called()
            self.assertEqual(app.confirm("test")["stage"], "subs")
            self.assertEqual(app.confirm("test")["stage"], "done")
            for called in (prep, quick, normal, subs, render):
                called.assert_called_once()

    def test_failed_validation_does_not_loop(self):
        with mock.patch.object(run, "cmd_prep"), mock.patch.object(app.traceback, "print_exc"), \
                mock.patch.object(run, "cmd_quick", side_effect=ValueError("invalid")) as quick, \
                mock.patch.object(run, "cmd_plan", side_effect=RuntimeError("offline")) as normal:
            state = app.create(dict(self.body, quick_edit=True))
            quick.assert_called_once()
            normal.assert_called_once()
            self.assertFalse(state["busy"])
            self.assertEqual(state["chat"][-1]["role"], "error")
            self.assertFalse(state["ready"]["cut"])

    def test_opt_in_is_scoped_to_new_korean_codex_projects(self):
        with mock.patch.object(app, "start") as start:
            for fields in (dict(preset="roblox_en"), dict(provider="claude", model="sonnet", effort="")):
                with self.assertRaises(HTTPException):
                    app.create(dict(self.body, **fields, quick_edit=True))
            start.assert_not_called()
            app.create(self.body)
            start.assert_called_once_with("test", app.job_cut)

    def test_existing_edits_cannot_be_replaced_by_quick(self):
        run.save(dict(name="test", rev=1))
        self.project.write_bytes(b"manual")
        with mock.patch.object(run, "cmd_quick") as quick, self.assertRaises(RuntimeError):
            app.try_quick("test")
        quick.assert_not_called()
        self.assertEqual(self.project.read_bytes(), b"manual")

    def test_voice_request_checks_revision_and_does_not_expose_key(self):
        run.save(dict(name="test", stage="subs", videos=[]))
        self.project.write_bytes(b"original")
        version = app.preview_cache.revision(run.load("test"))
        opts = dict(available=True, version=version, voices=[dict(id="jessica", configured=False)])
        req = SimpleNamespace(body=mock.AsyncMock())
        secret = "fake-temporary-voice-key"
        def submit(**kwargs):
            req.body.return_value = json.dumps(kwargs).encode()
            return asyncio.run(app.add_narration("test", req))
        with mock.patch.object(voiceover, "options", return_value=opts), \
                mock.patch.object(voiceover, "apply", side_effect=RuntimeError(secret)) as generate:
            for v, key in (("old", secret), (version, []), (version, ""), (version, "bad\nkey")):
                with self.assertRaises(HTTPException):
                    submit(voice="jessica", api_key=key, version=v)
            generate.assert_not_called()
            state = submit(voice="jessica", api_key=secret, version=version)
            generate.assert_called_once()
            self.assertEqual(state["chat"][-1]["role"], "error")
            self.assertNotIn(secret, json.dumps(state))
            self.assertFalse(any(secret.encode() in f.read_bytes() for f in self.root.glob("*.json")))
            self.assertEqual(self.project.read_bytes(), b"original")
