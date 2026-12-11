import unittest
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import HTTPException

from sceneit_fc import connections


class ConnectionsTest(unittest.TestCase):
    def test_api_key_is_never_echoed(self):
        with patch.object(connections.ai, "set_api_key") as save, patch.object(connections.ai, "has_api_key", return_value=True):
            self.assertEqual(connections.set_key({"vendor": "openai", "key": "test-only"}),
                             {"ready": True, "installed": True, "vendor": "openai"})
            save.assert_called_once_with("test-only", "openai")
            self.assertEqual(connections.set_key({"vendor": "anthropic", "key": "test-only-other"}),
                             {"ready": True, "installed": True, "vendor": "anthropic"})
            save.assert_called_with("test-only-other", "anthropic")
            for body in ({"key": "invalid\nvalue"}, {"vendor": "untrusted", "key": "test-only"}):
                with self.assertRaises(HTTPException):
                    connections.set_key(body)
            self.assertEqual(save.call_count, 2)

    def test_key_prefix_detects_vendor_and_rejects_implicit_or_conflicting_routes(self):
        examples = (("sk-proj-example", "openai"), ("sk-svcacct-example", "openai"),
                    ("sk-ant-api03-example", "anthropic"), ("sk-or-v1-example", "openrouter"))
        with patch.object(connections.ai, "set_api_key") as save, patch.object(connections.ai, "has_api_key", return_value=True):
            for key, vendor in examples:
                with self.subTest(vendor=vendor):
                    self.assertEqual(connections.set_key({"key": key})["vendor"], vendor)
                    save.assert_called_with(key, vendor)
                    with self.assertRaises(HTTPException):
                        connections.set_key({"vendor": "deepseek", "key": key})
            with self.assertRaises(HTTPException):
                connections.set_key({"key": "sk-ambiguous"})
            self.assertEqual(save.call_count, len(examples))

    def test_gpt_connection_requires_chatgpt_login(self):
        with patch.object(connections.ai, "cli_path", return_value="/test/codex"), patch.object(connections.subprocess, "run") as call:
            for output, ready in (("Logged in using ChatGPT", True), ("Logged in using an API key", False)):
                call.return_value = SimpleNamespace(returncode=0, stdout="", stderr=output)
                self.assertEqual(connections.status("codex")["ready"], ready)
                self.assertEqual(call.call_args.args[0], ["/test/codex", "login", "status"])


class SelectionTest(unittest.TestCase):
    def test_provider_defaults_and_unsupported_effort(self):
        self.assertEqual(connections.model_value(connections.selection({"provider":"claude"})), "")
        self.assertEqual(connections.model_value(connections.selection({"provider":"codex"})), "codex:")
        self.assertEqual(connections.model_value(connections.selection({"provider":"api"})), "openai:gpt-6-luna")
        self.assertEqual(connections.selection({"provider":"codex","model":"gpt-6.2-sol","effort":"high"})["effort"], "high")
        for body in ({"provider":"api","effort":"high"}, {"provider":"claude","model":"imaginary"}, {"provider":""}):
            with self.assertRaises(HTTPException):
                connections.selection(body)

    def test_default_survives_reload_without_credentials(self):
        import json
        import tempfile
        from pathlib import Path
        from sceneit_fc import run
        with tempfile.TemporaryDirectory() as folder, patch.object(run, "WORK", Path(folder)):
            self.assertEqual(connections.get_default()["provider"], "")
            chosen = {"provider":"codex","model":"gpt-6.1-sol","effort":"medium"}
            connections.set_default({**chosen,"key":"must-not-save"})
            self.assertEqual(connections.get_default(), chosen)
            self.assertEqual(json.loads((Path(folder)/'.connection.json').read_text()), chosen)

    def test_switch_clears_only_sessions_and_busy_switch_preserves_project(self):
        import json
        import tempfile
        from pathlib import Path
        from sceneit_fc import app, run
        with tempfile.TemporaryDirectory() as folder, patch.object(run, "WORK", Path(folder)):
            cfg={"name":"existing","model":"claude-opus-5-5","stage":"subs","session":{"plan":"old","subs":"old2"},"cost":{"plan":{"cost":1.2}},"spent":1.2,"videos":[],"manual":True}
            run.save(cfg)
            d=Path(folder)/'existing'
            (d/'subs.json').write_text('{"subs":[{"text":"user edit"}]}')
            before=(d/'subs.json').read_bytes()
            result=app.change_connection('existing',{"provider":"codex","model":"gpt-6.2-sol","effort":"high"})
            self.assertEqual(result['provider'],'codex')
            self.assertEqual(result['model'],'gpt-6.2-sol')
            new=run.load('existing')
            self.assertEqual(new['session'],{})
            self.assertEqual(new['cost'],cfg['cost'])
            self.assertEqual(new['spent'],cfg['spent'])
            self.assertEqual((d/'subs.json').read_bytes(),before)
            with patch.dict(app.JOBS,{'existing':{'progress':'running'}}):
                with self.assertRaises(HTTPException) as caught:
                    app.change_connection('existing',{'provider':'claude'})
                self.assertEqual(caught.exception.status_code,409)
            self.assertEqual(run.load('existing'),new)

    def test_neutral_sample_is_blocked_before_ai_job(self):
        import tempfile
        from pathlib import Path
        from sceneit_fc import app, run
        with tempfile.TemporaryDirectory() as folder, patch.object(run,"WORK",Path(folder)):
            cfg={"name":"sample","stage":"subs","model":"","connection_selected":False}
            run.save(cfg)
            with patch.object(app,"start") as start:
                with self.assertRaises(HTTPException):
                    app.message('sample',{'text':'shorter'})
                start.assert_not_called()
            self.assertFalse((Path(folder)/'sample/chat.json').exists())


    def test_legacy_sample_is_neutral_but_regular_project_keeps_existing_model(self):
        cfg = {"name":"샘플 편집-old", "model":"claude-opus-5-5", "cost":{}, "session":{},
               "situation":"로블록스 왁뿌에서 젤리와 뽁뽁이를 차례로 밟아 봤어.", "videos":["/private/work/src/wakppu.mp4"]}
        self.assertEqual(connections.project_selection(cfg)["provider"], "")
        self.assertFalse(connections.project_selection(cfg)["connection_selected"])
        self.assertEqual(connections.project_selection(cfg)["model"], "")
        with self.assertRaises(HTTPException):
            connections.require_ready(cfg)
        regular = {**cfg,"name":"my-video"}
        self.assertEqual(connections.project_selection(regular)["provider"], "claude")
        selected = {**cfg,"connection_selected":True}
        self.assertEqual(connections.project_selection(selected)["provider"], "claude")


class ApiVendorTest(unittest.TestCase):
    def test_vendor_models_are_preserved_in_settings_and_project_prefix(self):
        for item in connections.VENDORS:
            chosen = connections.selection({"provider": "api", "vendor": item["id"], "model": item["model_hint"]})
            self.assertEqual(chosen["vendor"], item["id"])
            self.assertEqual(connections.selection({"provider":"api", "vendor":item["id"]})["model"], item["model_hint"])
            value = connections.model_value(chosen)
            cfg = {"model": value, "connection_selected": True}
            selected = connections.project_selection(cfg)
            self.assertEqual(selected["model"], item["model_hint"])
            self.assertEqual(selected["vendor"], item["id"])
            self.assertEqual(selected["provider"], "api")
            self.assertNotIn("vendor", connections.project_selection({"model": "codex:"}))

    def test_bad_model_ids_and_known_text_only_models_fail_before_status(self):
        for model in ("", "gpt model", "gpt;test", "한글", "model\n", "a" * 201):
            body = {"provider": "api", "vendor": "moonshot", "model": model}
            with self.assertRaises(HTTPException):
                connections.selection(body)
        with self.assertRaises(HTTPException):
            connections.selection({"provider": "api", "vendor": "deepseek", "model": "deepseek-chat"})
        with self.assertRaises(HTTPException):
            connections.selection({"provider": "api", "vendor": "typo", "model": "gpt-4.1-mini"})

    def test_ready_uses_only_the_selected_vendor_and_legacy_openai_still_works(self):
        with patch.object(connections.ai, "has_api_key", side_effect=lambda vendor: vendor == "openai") as has:
            connections.require_ready({"model": "openai:gpt-4.1-mini"})
            with self.assertRaises(HTTPException) as caught:
                connections.require_ready({"model": "anthropic:claude-sonnet-5-5"})
            self.assertEqual(caught.exception.status_code, 409)
            self.assertEqual([call.args[0] for call in has.call_args_list], ["openai", "anthropic"])
            with self.assertRaises(HTTPException):
                connections.status("api", "unknown")
            self.assertEqual(has.call_count, 2)

    def test_api_default_persists_vendor_but_not_key_and_reads_legacy_default(self):
        import json
        import tempfile
        from pathlib import Path
        from sceneit_fc import run
        with tempfile.TemporaryDirectory() as folder, patch.object(run, "WORK", Path(folder)):
            chosen = {"provider": "api", "vendor": "moonshot", "model": "kimi-k3.1-pro", "effort": ""}
            connections.set_default({**chosen, "key": "must-not-save"})
            self.assertEqual(connections.get_default(), chosen)
            path = Path(folder) / ".connection.json"
            self.assertNotIn("must-not-save", path.read_text())
            path.write_text(json.dumps({"provider": "api", "model": "gpt-4.1-mini", "effort": ""}))
            self.assertEqual(connections.get_default()["vendor"], "openai")


    def test_switch_api_vendor_clears_old_sessions_and_exposes_vendor_in_state(self):
        import tempfile
        from pathlib import Path
        from sceneit_fc import app, run
        with tempfile.TemporaryDirectory() as folder, patch.object(run, "WORK", Path(folder)):
            cfg = {"name": "existing", "model": "openai:gpt-4.1-mini", "effort": "", "stage": "subs",
                   "session": {"plan": "old"}, "cost": {}, "videos": []}
            run.save(cfg)
            result = app.change_connection("existing", {"provider": "api", "vendor": "moonshot"})
            self.assertEqual((result["provider"], result["vendor"], result["model"]), ("api", "moonshot", "kimi-k3.1-pro"))
            self.assertEqual(run.load("existing")["session"], {})

    def test_legacy_api_creation_checks_its_vendor_key_before_any_job(self):
        import tempfile
        from pathlib import Path
        from sceneit_fc import app, run
        with tempfile.TemporaryDirectory() as folder, patch.object(run, "WORK", Path(folder)):
            source = Path(folder) / "new" / "src" / "clip.mp4"
            source.parent.mkdir(parents=True)
            source.write_bytes(b"local fixture")
            with patch.object(connections.ai, "has_api_key", return_value=False) as has, patch.object(app, "start") as start:
                with self.assertRaises(HTTPException) as caught:
                    app.create({"name": "new", "files": ["clip.mp4"], "situation": "test", "model": "moonshot:kimi-k3.1-pro"})
                self.assertEqual(caught.exception.status_code, 409)
                has.assert_called_once_with("moonshot")
                start.assert_not_called()
                self.assertFalse((source.parent.parent / "project.json").exists())
