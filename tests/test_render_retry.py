import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from sceneit_fc import app, run


class RenderRetryTest(unittest.TestCase):
    def test_progress_distinguishes_running_work_from_saved_stage(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(run, "WORK", Path(tmp)), \
                mock.patch.object(app.threading, "Thread"), mock.patch.dict(app.JOBS, {}, clear=True):
            for fn, saved, active in [(app.job_cut, "cut", "cut"), (app.job_subs, "cut", "subs"),
                                      (app.job_render, "subs", "render"), (app.job_proxy, "subs", None)]:
                with self.subTest(fn=fn.__name__):
                    name = fn.__name__
                    run.save({"name": name, "stage": saved, "videos": []})
                    app.start(name, fn)
                    state = app.state(name)
                    self.assertTrue(state["busy"])
                    self.assertEqual(state["stage"], saved)
                    self.assertEqual(state["active_step"], active)

    def test_confirm_retries_render_without_rebuilding_the_project(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(run, "WORK", Path(tmp)):
            cfg = {"name": "retry", "stage": "subs", "videos": []}
            run.save(cfg)
            project = run.project_file(cfg)
            project.write_bytes(b"saved timeline with manual edits")
            subtitles = project.with_name("subs.json")
            subtitles.write_text('{"subs": []}')
            final = project.with_name("final.mp4")
            final.write_bytes(b"previous complete export")

            def render(saved_project, output):
                self.assertEqual(saved_project, project)
                if output.exists():
                    self.fail("rendering must start with a fresh output path")
                if render_mock.call_count == 1:
                    output.write_bytes(b"partial export")
                    raise RuntimeError("encoder stopped")
                output.write_bytes(b"new complete export")

            with mock.patch.object(run.fc, "export_video", side_effect=render) as render_mock, \
                    mock.patch.object(run.ai, "ask") as ask, \
                    mock.patch.object(app.threading, "Thread", side_effect=lambda *, target, daemon: SimpleNamespace(start=target)), \
                    mock.patch.object(app.traceback, "print_exc"):
                failed = app.confirm("retry")
                self.assertEqual(failed["stage"], "subs")
                self.assertIsNone(failed["active_step"])
                self.assertEqual(failed["chat"][-1]["kind"], "render_failed")
                self.assertEqual(final.read_bytes(), b"previous complete export")
                self.assertEqual(list(project.parent.glob(".render-*")), [])

                done = app.confirm("retry")
                self.assertEqual(done["stage"], "done")
                self.assertEqual(done["chat"][-1]["kind"], "done")
                self.assertEqual(final.read_bytes(), b"new complete export")
                self.assertEqual(render_mock.call_count, 2)
                ask.assert_not_called()

            self.assertEqual(project.read_bytes(), b"saved timeline with manual edits")
            self.assertEqual(subtitles.read_text(), '{"subs": []}')
