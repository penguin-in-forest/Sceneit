"""Smoke tests for the embedded editor. No browser, model or voice requests."""
import re
import shutil
import subprocess
import unittest
from pathlib import Path


WEB = Path(__file__).resolve().parents[1] / "sceneit_fc" / "web"
PAGE = (WEB / "index.html").read_text(encoding="utf-8")


class EditorUITest(unittest.TestCase):
    def test_bundled_examples(self):
        for name in ("basic", "bubbles", "clean", "cute", "en", "jelly", "pad", "punch"):
            with self.subTest(name=name):
                self.assertTrue((WEB / "examples" / (name + ".jpg")).read_bytes().startswith(b"\xff\xd8"))

    @unittest.skipUnless(shutil.which("node"), "requires Node to exercise web controls")
    def test_quick_edit_and_narration(self):
        # Run the actual inline scripts. Startup requests are inert and the test
        # supplies its own responses for the editor actions below.
        script = r"""
const assert = require("node:assert/strict");
const location = {search:"?lang=ko"}, window = {addEventListener(){}};
const fetch = () => new Promise(() => {}), setInterval = () => {};
const elements = {};
const document = {
  documentElement: {}, addEventListener(){},
  getElementById(id) {
    return elements[id] ??= {
      value:"", checked:false, disabled:false, classList:{toggle(){}},
      querySelectorAll(){return [];}, pause(){}, replaceChildren(){},
      addEventListener(event, fn){this["on"+event]=fn;},
      showModal(){this.open=true;}, close(){this.open=false; this.onclose();},
    };
  },
};
const Option = class {constructor(label, value){this.value=value;}};
"""
        script += "\n".join(re.findall(r"<script>(.*?)</script>", PAGE, re.DOTALL))
        script += r"""
(async () => {
  const choice = {value:"roblox_ko"};
  $("form").elements = {namedItem: () => choice};
  for (const provider of ["", "api", "claude", "codex"]) {
    defaultChoice = {provider};
    updateChip();
    assert.equal($("quickOption").hidden, provider !== "codex");
    assert.equal($("quickEdit").checked, false);
  }
  $("quickEdit").checked = true;
  $("quickEdit").onchange();
  assert.equal($("go").textContent, "빠른 편집 시작");
  picked = [{name:"demo.mp4"}];
  $("fname").value = "demo";
  $("fsit").value = "jump";
  put = async () => {};
  const projects = [];
  api = async (path, opts) => {
    if (path !== "/api/projects") return {ready:true};
    projects.push(JSON.parse(opts.body));
    throw Error("stop before opening the project");
  };
  await $("form").onsubmit({preventDefault(){}});
  choice.value = "roblox_en";
  presetOptions();
  assert.equal($("quickEdit").checked, false);
  assert.equal($("quickEdit").disabled, true);
  await $("form").onsubmit({preventDefault(){}});
  assert.deepEqual(projects.map(p => [p.preset, p.quick_edit]), [["roblox_ko",true], ["roblox_en",false]]);

  cur = "demo";
  st = {stage:"subs", preview_version:"v1"};
  let calls = [];
  api = async (path, opts) => {
    assert.equal(path, "/api/projects/demo/narration");
    if (opts.method === "POST") { calls.push(JSON.parse(opts.body)); return {}; }
    return {available:true, text:"Hello!", lang:"en", default_voice:"adam", requests:1, version:"v1",
      voices:[{id:"adam", provider:"ElevenLabs", configured:false},
              {id:"other", provider:"Typecast", configured:true}]};
  };
  refresh = () => {};
  await openVoice();
  assert.equal($("voiceText").textContent, "Hello!");
  assert.equal($("voiceApply").disabled, true);
  $("voiceKey").value = "test-only";
  $("voiceKey").oninput();
  assert.equal($("voiceApply").disabled, false);
  $("voiceSelect").value = "other";
  $("voiceSelect").onchange();
  assert.equal($("voiceKey").value, "");
  assert.equal($("voiceKey").disabled, true);
  const submit = () => $("voiceForm").onsubmit({preventDefault(){}});
  st.preview_version = "v2";
  await submit();
  assert.equal(calls.length, 0);
  st.preview_version = "v1";
  await Promise.all([submit(), submit()]);
  assert.deepEqual(calls, [{version:"v1", voice:"other"}]);
  await openVoice();
  $("voiceKey").value = "test-only";
  $("voiceKey").oninput();
  await submit();
  assert.equal($("voiceKey").value, "");
  assert.deepEqual(calls[1], {version:"v1", voice:"adam", api_key:"test-only"});
})().catch(error => {console.error(error); process.exitCode = 1;});
"""
        result = subprocess.run(["node", "-"], input=script, text=True, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
