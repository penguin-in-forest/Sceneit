import base64
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

from sceneit_fc import fc, narrate, run, timeline, voiceover


def cue(text, start=0, duration=1):
    return {"text": text, "start": round(start * fc.TICKS), "duration": round(duration * fc.TICKS)}


def graphic(idx, text, start, name=""):
    params = {"name": {"value": {"Text": name}}, "text": {"value": {"Text": text}},
              "position": {"value": {"Vec2": {"x": 170, "y": 400}}}}
    return {**cue(text, start), "id": idx, "enabled": True, "effects": [{"effect": "graphic_text", "params": params}]}


class WebNarrationTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cfg = {"name": "scene", "lang": "ko", "stage": "subs", "duration": 5}
        self.w = Path(tmp.name) / self.cfg["name"]
        self.w.mkdir()
        self.p = self.w / "edit.fcproj"
        self.side = self.p.with_suffix(".narr.json")
        for p in (patch.object(run, "WORK", self.w.parent), patch.object(timeline, "duration", return_value=5),
                  patch.dict(os.environ, {}, clear=True)):
            p.start()
            self.addCleanup(p.stop)
        self.seq = {
            "caption_tracks": [
                {"name": "제목", "enabled": True, "captions": [cue("제목")]},
                {"name": "본문", "enabled": True, "captions": [cue("직접 수정한 말"), cue("ㅋㅋㅋ", 2)]},
            ],
            "video_tracks": [{"enabled": True, "items": [
                graphic(4, "옮긴 본문", 3, timeline.POSITIONED_CAPTION),
                graphic(5, "추적 자막", 2),
            ]}],
            "audio_tracks": [{"items": [{"id": 2, "item": 3}]}],
        }
        self.doc = {"view": {"active_sequence": 1}, "project": {"items": {"1": {"kind": {"Sequence": self.seq}}}}}
        self.save({"subs": [{"text": "원래 말"}, {"text": "옮긴 본문", "role": "body"}]})

    def save(self, data):
        self.p.write_text(json.dumps(self.doc))
        (self.w / "subs.json").write_text(json.dumps(data))

    def mount(self, draft, clips, speed):
        doc = json.loads(draft.read_text())
        seq = timeline.active_sequence(doc)
        seq["audio_tracks"] = [seq["audio_tracks"][0], {"enabled": True, "items": []}]
        for i, (path, _) in enumerate(clips, 20):
            doc["project"]["items"][str(i)] = {"kind": {"Media": {"media": {"File": {"path": str(path)}}}}}
            seq["audio_tracks"][1]["items"].append({"id": i, "item": i})
        draft.with_suffix(".narr.json").write_text(json.dumps({
            "clips": [i["id"] for i in seq["audio_tracks"][1]["items"]], "files": [str(p) for p, _ in clips]}))
        draft.write_text(json.dumps(doc))
        return True

    @staticmethod
    def speak(text, stem, voice, *, api_key):
        out = Path(f"{stem}.wav")
        out.write_bytes(b"voice")
        return out, 0.5

    def test_korean_uses_saved_body_and_keeps_moved_and_follow_captions(self):
        with patch.dict(os.environ, {"TYPECAST_API_KEY": "env-key"}):
            info = voiceover.options(self.cfg)
            self.assertEqual(info["text"], "직접 수정한 말\n옮긴 본문")
            self.assertEqual(info["requests"], 2)
            self.assertNotIn("env-key", json.dumps(info))
            with patch.object(timeline, "set_narration", side_effect=self.mount), \
                    patch.object(narrate, "synth_line", side_effect=self.speak) as speak:
                result = voiceover.apply(self.cfg, "필재", "request-key", info["version"])
                self.assertEqual(result["lines"], 2)
                self.assertEqual([c.kwargs["api_key"] for c in speak.call_args_list], ["request-key"] * 2)
                self.assertEqual(os.environ["TYPECAST_API_KEY"], "env-key")
                voiceover.apply(self.cfg, "필재")
                self.assertEqual(speak.call_args.kwargs["api_key"], "env-key")
            self.assertNotIn("request-key", self.side.read_text() + self.p.read_text())
        seq = timeline.active_sequence(json.loads(self.p.read_text()))
        self.assertEqual(seq["video_tracks"], self.seq["video_tracks"])
        self.assertEqual(seq["audio_tracks"][0], self.seq["audio_tracks"][0])
        self.assertEqual(len(seq["audio_tracks"][1]["items"]), 2)
        seq["audio_tracks"][1]["items"].append({"id": 100, "item": 3})
        doc = json.loads(self.p.read_text())
        timeline.active_sequence(doc).update(seq)
        self.p.write_text(json.dumps(doc))
        voiceover.clear(self.cfg)
        self.assertEqual(timeline.active_sequence(json.loads(self.p.read_text()))["audio_tracks"][1]["items"],
                         [{"id": 100, "item": 3}])

    def test_guard_occupied_audio_track_and_reused_id(self):
        self.seq["audio_tracks"].append({"enabled": True, "items": [{"id": 22, "item": 3}]})
        self.p.write_text(json.dumps(self.doc))
        self.side.write_text(json.dumps({"clips": [22], "files": ["old.wav"]}))
        self.assertEqual(voiceover.options(self.cfg)["reason"], voiceover.OCCUPIED)
        with patch.object(narrate, "synth_line") as speak, self.assertRaises(voiceover.VoiceError):
            voiceover.apply(self.cfg, "필재", "test")
        speak.assert_not_called()

    def test_reject_stale_unknown_voice_and_bad_key_before_api(self):
        for args in (("필재", "key", "outdated"), ("custom-id", "key"), ("adam", ""), ("adam", "x\nother")):
            with self.subTest(args=args), patch.object(narrate, "synth_line") as speak, self.assertRaises(voiceover.VoiceError):
                voiceover.apply(self.cfg, *args)
            speak.assert_not_called()

    def test_no_body_or_script(self):
        self.seq["caption_tracks"] = []
        self.save({"subs": [{"text": "옮긴 본문", "role": "reaction"}]})
        self.assertFalse(voiceover.options(self.cfg)["available"])
        self.cfg["lang"] = "en"
        self.assertEqual(voiceover.options(self.cfg)["reason"], voiceover.NO_SCRIPT)

    def test_english_retimes_cards_without_replacing_manual_positions(self):
        self.cfg.update(lang="en")
        data = {"format": "intro", "script": "Ready? Jump!", "subs": [{"text": "Ready"}, {"text": "Jump"}]}
        self.seq["video_tracks"][0]["items"] = [graphic(6, "Ready", 0), graphic(7, "Jump", 1)]
        self.seq["caption_tracks"][0]["captions"] = [cue("GAME NAME:"), cue("GAME NAME: Jump", 1, 4)]
        self.save(data)
        self.p.with_suffix(".cards.json").write_text("[6, 7]")
        info = voiceover.options(self.cfg)
        self.assertEqual(info["requests"], 1)
        self.assertEqual(info["text"], data["script"])
        self.assertNotIn("필재", [v["id"] for v in info["voices"]])
        with patch.object(timeline, "set_narration", side_effect=self.mount), \
                patch.object(narrate, "synth", return_value=[(0, 0.6, "Ready"), (0.7, 1.3, "Jump!")]) as speak:
            voiceover.apply(self.cfg, "adam", "key")
            speak.assert_called_once()
            self.assertEqual(speak.call_args.args[0], data["script"])
        seq = timeline.active_sequence(json.loads(self.p.read_text()))
        jump = seq["video_tracks"][0]["items"][1]
        self.assertEqual(jump["start"], round(0.7 * fc.TICKS))
        titles = seq["caption_tracks"][0]["captions"]
        self.assertEqual((titles[0]["duration"], titles[1]["start"]), (jump["start"], jump["start"]))
        self.assertEqual(jump["effects"], self.seq["video_tracks"][0]["items"][1]["effects"])
        self.p.with_suffix(".cards.json").write_text("[7]")
        self.assertEqual(voiceover.options(self.cfg)["reason"], voiceover.CARDS_CHANGED)

    def test_partial_failure_keeps_original_and_removes_unpublished_files(self):
        before = self.p.read_bytes()
        with patch.object(timeline, "set_narration", side_effect=RuntimeError("private-data")), \
                patch.object(narrate, "synth_line", side_effect=self.speak), self.assertRaisesRegex(
                    voiceover.VoiceError, voiceover.SAVE_ERROR):
            voiceover.apply(self.cfg, "필재", "key")
        self.assertEqual(self.p.read_bytes(), before)
        self.assertEqual(voiceover.files(self.cfg), [])

    def test_provider_error_is_redacted_and_not_retried(self):
        err = HTTPError("https://example.invalid", 429, "bad", {}, io.BytesIO(b"private-data"))
        with patch.object(narrate, "urlopen", side_effect=err) as call, self.assertRaises(voiceover.VoiceError) as exc:
            voiceover.apply(self.cfg, "필재", "request-key")
        self.assertEqual(str(exc.exception), voiceover.SYNTH_ERROR)
        call.assert_called_once()
        self.assertEqual(call.call_args.args[0].get_header("X-api-key"), "request-key")

    def test_elevenlabs_explicit_key(self):
        out = self.w / "voice.mp3"
        payload = {"audio_base64": base64.b64encode(b"a").decode(), "alignment": {
            "characters": ["a"], "character_start_times_seconds": [0.1], "character_end_times_seconds": [0.2]}}
        with patch.object(narrate, "urlopen", return_value=io.BytesIO(json.dumps(payload).encode())) as call:
            self.assertEqual(narrate.synth("a", out, api_key="key"), [(0.1, 0.2, "a")])
        self.assertEqual(call.call_args.args[0].get_header("Xi-api-key"), "key")
        self.assertEqual(out.read_bytes(), b"a")


if __name__ == "__main__":
    unittest.main()
