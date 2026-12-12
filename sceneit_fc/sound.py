"""원본의 소리를 읽어 컷과 자막이 소리를 고려하게 한다.

AI는 화면 시트만 보고 소리는 못 듣는다. 그래서 컷이 효과음이나 말 한가운데에서 끊기고, 들리는 말을 자막에 쓰지도 못한다.
여기서 세 가지를 만든다.
- 큰 소리 구간: 음량이 주변보다 갑자기 커지는 구간. 무슨 소리인지는 모른다. 항상 잰다(numpy만 쓴다).
- 말소리와 이름 붙은 소리: ELEVENLABS_API_KEY가 있으면 일레븐랩스 Scribe(단어 시각 + [웃음] 같은 소리 이름),
  없고 OPENAI_API_KEY가 있으면 OpenAI Whisper(단어 시각만)로 받아쓴다. 이때 원본의 소리가 그 서비스로 올라간다. 둘 다 없으면 건너뛴다.
- 컷 경계 옮기기: 경계가 말이나 짧은 소리 한가운데에 있으면 가까운 끝으로 옮긴다(snap_cuts).
"""
import json
import os
import uuid
import urllib.request
import wave
from pathlib import Path

import numpy as np

from . import fc

HOP = 0.01  # 음량을 재는 간격(초)
BURST_OVER = 10.0  # 바닥 음량보다 이만큼(dB) 크면 큰 소리
BURST_MAX = 2.5  # 이보다 긴 큰 소리는 배경음으로 보고 컷 경계를 옮기지 않는다
EVENT_MAX = 3.0  # 이름 붙은 소리도 마찬가지
EVENT_MIN, EVENT_KEEP = 0.15, 8.0  # 이 범위를 벗어난 이름 붙은 소리는 받아쓰기가 지어낸 것으로 보고 버린다
PHRASE_GAP = 0.6  # 단어 사이가 이만큼 벌어지면 다른 말로 나눈다
REACH = 0.7  # 컷 경계를 옮기는 최대 거리(초)
STT = "https://api.elevenlabs.io/v1/speech-to-text"
OPENAI_STT = "https://api.openai.com/v1/audio/transcriptions"


def export_audio(video, out, fmt="wav"):
    """원본 하나의 소리를 파일로. 소리가 없으면 None."""
    if not fc.probe(video)["audio"]:
        return None
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".fcproj")
    fc.run([("file.newProject", {"name": "sound"}), ("file.import", {"paths": [str(video)]}), ("file.newSequenceFromClip", {"items": [1]})], save_as=tmp)
    try:
        fc.run([("file.exportMedia", {"path": str(out), "format": fmt, "wait": True})], project=tmp)
    finally:
        tmp.unlink(missing_ok=True)
        (tmp.parent / f".{tmp.name}.lock").unlink(missing_ok=True)
    return out if out.exists() else None


def levels(path):
    """WAV(16비트)의 음량을 HOP 간격 dB 배열로."""
    with wave.open(str(path), "rb") as w:
        rate, channels, width, n = w.getframerate(), w.getnchannels(), w.getsampwidth(), w.getnframes()
        if width != 2:
            raise RuntimeError(f"16비트 WAV만 읽어요: {Path(path).name}")
        x = np.frombuffer(w.readframes(n), dtype="<i2").astype(np.float32) / 32768.0
    if channels > 1:
        x = x[: len(x) // channels * channels].reshape(-1, channels).mean(axis=1)
    step = max(1, round(rate * HOP))
    x = x[: len(x) // step * step].reshape(-1, step)
    return 20 * np.log10(np.sqrt((x * x).mean(axis=1)) + 1e-6)


def bursts(db):
    """음량이 주변보다 갑자기 큰 구간 [{"t0","t1","db"}]. 내내 시끄러운 소리(배경음악)는 잡지 않는다."""
    if len(db) < 20:
        return []
    floor = max(float(np.percentile(db, 20)), -70.0)
    line = max(floor + BURST_OVER, float(np.median(db)) + 6.0, -50.0)
    loud = db > line
    spans, start = [], None
    for i, on in enumerate(np.append(loud, False)):
        if on and start is None:
            start = i
        elif not on and start is not None:
            spans.append([start, i])
            start = None
    merged = []
    for a, b in spans:
        if merged and a - merged[-1][1] < 0.15 / HOP:
            merged[-1][1] = b
        else:
            merged.append([a, b])
    return [{"t0": round(a * HOP, 2), "t1": round(b * HOP, 2), "db": round(float(db[a:b].max()), 1)} for a, b in merged if (b - a) * HOP >= 0.05]


def _ssl_context():
    import ssl
    ca = "/etc/ssl/cert.pem"  # macOS의 python.org 파이썬은 인증서 묶음이 없다
    return ssl.create_default_context(cafile=ca if os.path.exists(ca) else None)


def _post_file(url, headers, fields, audio):
    """파일 하나와 글자 필드들을 multipart로 올리고 JSON 응답을 돌려준다. fields는 (이름, 값) 목록."""
    mark = uuid.uuid4().hex
    body = b"".join(f'--{mark}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode() for k, v in fields)
    body += f'--{mark}\r\nContent-Disposition: form-data; name="file"; filename="{Path(audio).name}"\r\nContent-Type: application/octet-stream\r\n\r\n'.encode()
    body += Path(audio).read_bytes() + f"\r\n--{mark}--\r\n".encode()
    req = urllib.request.Request(url, method="POST", data=body, headers={**headers, "Content-Type": f"multipart/form-data; boundary={mark}"})
    try:
        with urllib.request.urlopen(req, timeout=600, context=_ssl_context()) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"받아쓰기 {e.code}: {e.read()[:300]!r}")


def _scribe(audio, key):
    """일레븐랩스 Scribe. 단어 시각과 [웃음] 같은 소리 이름을 준다."""
    data = _post_file(STT, {"xi-api-key": key}, [("model_id", "scribe_v1"), ("tag_audio_events", "true"), ("timestamps_granularity", "word")], audio)
    return [{"type": w["type"], "t0": round(float(w["start"]), 2), "t1": round(float(w["end"]), 2), "text": w["text"].strip()}
            for w in data.get("words", []) if w.get("type") in ("word", "audio_event") and w.get("text", "").strip()]


def _whisper(audio, key):
    """OpenAI Whisper. 단어 시각만 준다(소리 이름 없음). 말이 없는 구간에서 지어낸 문장은 구간의 신뢰도로 걸러 낸다."""
    data = _post_file(OPENAI_STT, {"Authorization": f"Bearer {key}"}, [("model", "whisper-1"), ("response_format", "verbose_json"),
                      ("timestamp_granularities[]", "word"), ("timestamp_granularities[]", "segment")], audio)
    bad = [(g["start"], g["end"]) for g in data.get("segments", []) if g.get("no_speech_prob", 0) > 0.6 or g.get("avg_logprob", 0) < -1.0]
    words = []
    for w in data.get("words", []):
        t0, t1, text = float(w["start"]), float(w["end"]), str(w.get("word", "")).strip()
        if text and not any(a <= (t0 + t1) / 2 <= b for a, b in bad):
            words.append({"type": "word", "t0": round(t0, 2), "t1": round(t1, 2), "text": text})
    return words


def listener():
    """쓸 수 있는 받아쓰기 (이름, 함수, 키). 일레븐랩스 키가 있으면 그것을, 없으면 OpenAI 키를 쓴다. 둘 다 없으면 None."""
    for name, fn, env in (("일레븐랩스", _scribe, "ELEVENLABS_API_KEY"), ("OpenAI", _whisper, "OPENAI_API_KEY")):
        if os.environ.get(env):
            return name, fn, os.environ[env]
    return None


def transcribe(audio):
    """받아쓴 단어 목록 [{"type": "word"|"audio_event", "t0", "t1", "text"}]. 쓸 키가 없으면 None."""
    found = listener()
    return found[1](audio, found[2]) if found else None


def phrases(words):
    """단어를 이어서 말 한 덩이씩 [{"t0","t1","text"}]. 문장 부호로 끝나거나 사이가 벌어지면 나눈다."""
    out = []
    for w in words:
        if w["type"] != "word":
            continue
        last = out[-1] if out else None
        if last and w["t0"] - last["t1"] < PHRASE_GAP and not last["text"].endswith((".", "?", "!", "…")):
            last["t1"], last["text"] = w["t1"], last["text"] + " " + w["text"]
        else:
            out.append({"t0": w["t0"], "t1": w["t1"], "text": w["text"]})
    return out


def analyze(video, work):
    """원본 하나의 소리 정보 {"speech": [...], "events": [...], "bursts": [...], "heard": bool}. 소리가 없으면 None."""
    work = Path(work)
    wav = export_audio(video, work / "_sound.wav")
    if not wav:
        return None
    try:
        info = {"bursts": bursts(levels(wav)), "speech": [], "events": [], "heard": False}
    finally:
        wav.unlink(missing_ok=True)
    if listener():
        mp3 = export_audio(video, work / "_sound.mp3", "mp3")
        try:
            words = transcribe(mp3) or []
        finally:
            mp3.unlink(missing_ok=True)
        info["speech"] = phrases(words)
        # 말이 없는 게임 소리에서는 받아쓰기가 몇 분짜리나 0초짜리 소리 이름을 지어낸다. 길이가 말이 되는 것만 남기고,
        # 말이 하나도 없는 원본에서는 짧은 것만 믿는다.
        info["events"] = [{"t0": w["t0"], "t1": w["t1"], "text": w["text"]} for w in words
                          if w["type"] == "audio_event" and EVENT_MIN <= w["t1"] - w["t0"] <= (EVENT_KEEP if info["speech"] else EVENT_MAX)]
        info["heard"] = True
    return info


def _overlaps(x, spans):
    return any(x["t0"] < b and a < x["t1"] for a, b in spans)


def other_bursts(info):
    """말이나 이름 붙은 소리와 겹치지 않는 큰 소리만. 말소리는 그 자체로 음량이 커서 큰 소리로도 잡힌다."""
    known = [(x["t0"], x["t1"]) for x in info.get("speech", []) + info.get("events", [])]
    return [b for b in info.get("bursts", []) if not _overlaps(b, known)]


def blocks(info):
    """컷 경계가 들어가면 안 되는 구간: 말 한 덩이, 짧은 이름 붙은 소리, 그 밖의 짧은 큰 소리. 겹치는 구간은 합친다."""
    spans = [(s["t0"], s["t1"]) for s in info.get("speech", [])]
    spans += [(e["t0"], e["t1"]) for e in info.get("events", []) if e["t1"] - e["t0"] <= EVENT_MAX]
    spans += [(b["t0"], b["t1"]) for b in other_bursts(info) if b["t1"] - b["t0"] <= BURST_MAX]
    merged = []
    for a, b in sorted(spans):
        if merged and a <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))
    return merged


def _move(t, spans, lo, hi):
    """t가 어떤 구간 안에 있으면 가까운 끝으로 옮긴 시각. 옮길 곳이 [lo, hi]를 벗어나거나 REACH보다 멀면 그대로."""
    for _ in range(4):  # 옮긴 자리가 이웃한 다른 구간 안일 수 있다
        hit = next(((a, b) for a, b in spans if a + 0.02 < t < b - 0.02), None)
        if not hit:
            break
        options = [x for x in (hit[0], hit[1]) if lo <= x <= hi]
        if not options:
            break
        t = min(options, key=lambda x: abs(x - t))
    return t


def snap_cuts(cuts, sounds, durations):
    """컷 경계가 말이나 짧은 소리 한가운데에 있으면 가까운 끝으로 옮긴다. (새 컷 목록, 옮긴 경계 수)를 돌려준다."""
    out, moved = [], 0
    for i, c in enumerate(cuts):
        info = sounds.get(str(c["src"])) or sounds.get(c["src"])
        if not info:
            out.append(c)
            continue
        spans = blocks(info)
        t0, t1 = float(c["t0"]), float(c["t1"])
        prev = out[-1] if out and out[-1]["src"] == c["src"] and out[-1]["t1"] <= t0 + 0.01 else None
        n0 = _move(t0, spans, max(0.0, t0 - REACH, prev["t1"] if prev else 0.0), min(t0 + REACH, t1 - 0.5))
        nxt = cuts[i + 1] if i + 1 < len(cuts) and cuts[i + 1]["src"] == c["src"] and float(cuts[i + 1]["t0"]) >= t1 - 0.01 else None
        n1 = _move(t1, spans, max(t1 - REACH, n0 + 0.5), min(durations[c["src"]], t1 + REACH, float(nxt["t0"]) if nxt else 1e9))
        moved += (abs(n0 - t0) > 0.005) + (abs(n1 - t1) > 0.005)
        out.append({**c, "t0": round(n0, 2), "t1": round(n1, 2)})
    return out, moved


def on_timeline(cuts, sounds):
    """원본 시각의 소리 정보를 완성본 시각으로 옮긴다. 컷 밖은 버리고 컷에 걸친 것은 잘라 낸다."""
    out = {"speech": [], "events": [], "bursts": [], "heard": False}
    at = 0.0
    for c in cuts:
        info = sounds.get(str(c["src"])) or sounds.get(c["src"])
        t0, t1 = float(c["t0"]), float(c["t1"])
        if info:
            out["heard"] = out["heard"] or bool(info.get("heard"))
            for kind in ("speech", "events", "bursts"):
                for x in info.get(kind, []):
                    a, b = max(x["t0"], t0), min(x["t1"], t1)
                    if b - a < 0.05:
                        continue
                    item = {**x, "t0": round(at + a - t0, 2), "t1": round(at + b - t0, 2)}
                    if kind == "speech" and (a > x["t0"] + 0.05 or b < x["t1"] - 0.05):
                        item["cut"] = True  # 말이 컷에 잘렸다
                    out[kind].append(item)
        at += t1 - t0
    return out


def _lines(info):
    lines = []
    if info.get("heard"):
        lines.append("  말소리:" + ("" if info["speech"] else " 없음"))
        lines += [f'   {s["t0"]:.1f}~{s["t1"]:.1f}  "{s["text"]}"' + ("  (컷에 잘림)" if s.get("cut") else "") for s in info["speech"]]
        if info["events"]:
            lines.append("  이름 붙은 소리:")
            lines += [f'   {e["t0"]:.1f}~{e["t1"]:.1f}  {e["text"]}' for e in info["events"]]
    loud = other_bursts(info)
    lines.append(f"  {'그 밖의 ' if info.get('heard') else ''}큰 소리 구간(무슨 소리인지는 모름): {len(loud)}개")
    shown = sorted(loud, key=lambda b: -b["db"])[:60]
    lines += ["   " + ", ".join(f'{b["t0"]:.1f}~{b["t1"]:.1f}' for b in sorted(shown, key=lambda b: b["t0"])[i:i + 8]) for i in range(0, len(shown), 8)]
    return lines


def describe_sources(sounds):
    """1단계(컷 고르기)에 줄 sound.txt."""
    lines = ["원본의 소리입니다. 당신은 소리를 들을 수 없으니 이 기록을 들은 것으로 삼으세요. 시각은 원본 시각(초)입니다."]
    for i, info in sorted(sounds.items(), key=lambda kv: int(kv[0])):
        lines.append(f"- v{i}:" + (" 소리 없음" if not info else ""))
        if info:
            lines += _lines(info)
    return "\n".join(lines) + "\n"


def describe_timeline(info):
    """2단계(자막 쓰기)에 줄 sound.txt."""
    return "\n".join(["완성본에 들리는 소리입니다. 당신은 소리를 들을 수 없으니 이 기록을 들은 것으로 삼으세요. 시각은 완성본 시각(초)입니다."] + _lines(info)) + "\n"


PLAN_RULE = """[소리] sound.txt 를 읽으세요. 원본에서 들리는 말과 소리의 시각입니다.
   - 컷의 시작과 끝을 말 한 덩이나 짧은 소리 한가운데에 두지 않는다. 말이 시작하기 전이나 끝난 뒤, 소리가 울리고 난 뒤에서 자른다.
   - 말소리가 있으면 그 말이 장면의 뜻을 알려 준다. 스크립트를 짤 때 들은 말로 삼는다. 말이 핵심인 장면은 그 말이 끝까지 들어가게 구간을 고른다.
   - 큰 소리 구간은 화면에서 무슨 일인지 확인한 뒤에만 근거로 쓴다(소리만으로 무슨 일인지 지어내지 않는다)."""

SUBS_RULE = """[소리] sound.txt 를 읽으세요. 완성본에서 들리는 말과 소리의 시각입니다.
 - 말소리: 들은 것으로 쳐도 됩니다(규칙 파일의 "소리로만 알 수 있는 것은 쓰지 않는다"보다 이 기록이 우선). 장면을 이해하는 데 쓰고, 그 말이 장면의 핵심이면 자막으로 옮기거나 받아쳐도 됩니다. 옮길 때는 말이 들리는 시각에 맞추고, 같은 뜻의 자막을 말과 겹쳐 두 번 말하지 마세요. "(컷에 잘림)" 표시가 있는 말은 끝까지 들리지 않으니 받아 적지 마세요.
 - 효과음과 큰 소리: 소리가 났다는 이유만으로 자막을 달지 않습니다. "쾅", "띠링" 같은 소리 흉내나 "(효과음)" 같은 표기는 쓰지 않습니다. 그 소리가 장면의 반전이거나 웃음 포인트라서 자막이 없으면 뜻이 안 통할 때만, 화면에서 무슨 일인지 확인하고 그 일에 대해 씁니다.
 - 큰 소리 구간의 시각은 자막을 놓을 자리로 써도 됩니다(일이 터지는 순간에 반응 자막을 맞추기)."""
