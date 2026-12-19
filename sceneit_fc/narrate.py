"""내레이션. 영어도 한국어도 기본은 일레븐랩스로 읽힌다. 한국어는 타입캐스트 목소리(예: 필재)를 고르면 타입캐스트로 읽힌다.

영어: 자막 대본(subs.json의 "script")을 통째로 읽히고, 단어 카드를 말하는 시각에 맞춘다.
한국어: 본문 자막을 한 줄씩 읽혀 그 자막이 뜨는 자리에 놓는다.
키: 환경변수 ELEVENLABS_API_KEY, TYPECAST_API_KEY.


조사한 조회수 높은 영어 로블록스 릴스는 내레이션을 한두 단어씩 자막으로 띄운다(10초당 22~29장).
일레븐랩스 with-timestamps API가 글자마다 시각을 돌려주므로 받아쓰기를 따로 돌릴 필요가 없다.
키: 환경변수 ELEVENLABS_API_KEY.
"""
import base64
import json
import os
import re
import ssl
import time
import urllib.request
from pathlib import Path

from .ai import urlopen  # 인증 헤더를 다른 주소로 전달하는 리디렉션을 막는다.

API = "https://api.elevenlabs.io/v1/text-to-speech/{voice}/with-timestamps?output_format=mp3_44100_128"
VOICES = {"adam": "pNInz6obpgDQGcFmaJgB", "liam": "TX3LPaxmHKxFdv7VOQHJ", "brian": "nPczCjzI2devNBz1zQrb", "jessica": "cgSgspJ2msm6clMCkdW9", "laura": "FGY2WhTYpPnrIDTdsKH5"}
MODEL = "eleven_multilingual_v2"


def _ssl_context():
    """macOS의 python.org 파이썬은 인증서 묶음이 없어 /etc/ssl/cert.pem을 직접 준다. 다른 OS는 기본값을 쓴다."""
    ca = "/etc/ssl/cert.pem"
    return ssl.create_default_context(cafile=ca if os.path.exists(ca) else None)


def synth(text, out, voice="adam", speed=1.0, *, api_key=None):
    """text를 읽은 mp3를 out에 쓰고 [(시작, 끝, 단어)]를 돌려준다."""
    key = api_key or os.environ.get("ELEVENLABS_API_KEY")
    if not key:
        raise RuntimeError("ELEVENLABS_API_KEY가 없어요")
    body = {"text": text, "model_id": MODEL, "voice_settings": {"stability": 0.45, "similarity_boost": 0.8, "style": 0.35, "speed": max(0.7, min(1.2, speed))}}
    req = urllib.request.Request(API.format(voice=VOICES.get(voice, voice)), method="POST", data=json.dumps(body).encode(),
                                 headers={"xi-api-key": key, "Content-Type": "application/json"})
    try:
        with urlopen(req, timeout=180, context=_ssl_context()) as r:
            data = json.load(r)
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"일레븐랩스 {e.code}") from None
    Path(out).write_bytes(base64.b64decode(data["audio_base64"]))
    al = data.get("normalized_alignment") or data["alignment"]
    words, cur, t0, t1 = [], "", None, None
    for ch, a, b in zip(al["characters"], al["character_start_times_seconds"], al["character_end_times_seconds"]):
        if ch.isspace():
            if cur:
                words.append((t0, t1, cur))
            cur, t0 = "", None
        else:
            cur += ch
            t0 = a if t0 is None else t0
            t1 = b
    if cur:
        words.append((t0, t1, cur))
    return words


def plain(w):
    return re.sub(r"[^a-z0-9']", "", w.lower())


def retime(subs, words, duration, roles=("body",)):
    """대본 카드(subs 중 roles)를 단어 시각에 맞춘다. 카드의 단어를 순서대로 words와 짝짓는다. 맞춘 카드 수를 돌려준다."""
    spoken = [(a, b, plain(w)) for a, b, w in words if plain(w)]
    cards = [s for s in subs if (s.get("role") or "body") in roles]
    i, starts, ends = 0, [], []
    for s in cards:
        toks = [plain(x) for x in str(s["text"]).split() if plain(x)]
        j = i
        for tok in toks:  # 숫자 읽기 등으로 낱말 수가 어긋나도 다음 카드에서 다시 맞도록 앞쪽 몇 개 안에서 찾는다
            k = next((k for k in range(j, min(j + 4, len(spoken))) if spoken[k][2] == tok), None)
            j = (k if k is not None else min(j, len(spoken) - 1)) + 1
        if i >= len(spoken):
            break
        starts.append(spoken[i][0])
        ends.append(spoken[min(j, len(spoken)) - 1][1])
        i = j
    for n, s in enumerate(cards[: len(starts)]):
        nxt = starts[n + 1] if n + 1 < len(starts) else ends[n] + 0.4
        s["t0"] = round(min(starts[n], duration - 0.2), 2)
        s["t1"] = round(max(s["t0"] + 0.15, min(nxt, ends[n] + 0.35, duration)), 2)
    for s in cards[len(starts):]:  # 내레이션이 끝난 뒤 남은 카드는 뺀다
        s["text"] = ""
    return len(starts)


TYPECAST = "https://api.typecast.ai/v1/text-to-speech"
KO_VOICES = {"필재": "tc_68257f68bc6e3c161ab5078d"}
KO_MODEL = "ssfm-v31"
KO_WAITS = (10, 20, 30, 40, 60)  # 429를 받았을 때 다시 부르기 전에 기다리는 초


def speakable(text):
    """읽을 글자가 있는 자막인지. "ㅋㅋㅋ", "..." 같은 것은 읽히지 않는다."""
    return bool(re.search(r"[가-힣A-Za-z0-9]", str(text)))


def trim_silence(path, floor=-45.0, keep=0.03):
    """WAV 앞뒤의 무음만 잘라 내고 길이(초)를 돌려준다. 말 사이의 쉼은 건드리지 않는다."""
    import wave

    import numpy as np

    with wave.open(str(path), "rb") as w:
        params, raw = w.getparams(), w.readframes(w.getnframes())
    if params.sampwidth != 2:
        return params.nframes / params.framerate
    x = np.frombuffer(raw, dtype="<i2").reshape(-1, params.nchannels)
    step = max(1, params.framerate // 100)
    mono = x.astype(np.float32).mean(axis=1) / 32768.0
    n = len(mono) // step
    db = 20 * np.log10(np.sqrt((mono[: n * step].reshape(n, step) ** 2).mean(axis=1)) + 1e-6)
    loud = np.nonzero(db > floor)[0]
    if len(loud):
        pad = round(keep * params.framerate)
        x = x[max(0, loud[0] * step - pad): min(len(x), (loud[-1] + 1) * step + pad)]
    with wave.open(str(path), "wb") as w:
        w.setparams(params)
        w.writeframes(x.tobytes())
    return len(x) / params.framerate


def synth_ko(text, out, voice="필재", emotion="toneup", *, api_key=None):
    """text를 타입캐스트 목소리로 읽은 WAV를 out에 쓰고 길이(초)를 돌려준다. 무료 요금제는 동시 요청이 막히니 하나씩 부른다."""
    key = api_key or os.environ.get("TYPECAST_API_KEY")
    if not key:
        raise RuntimeError("TYPECAST_API_KEY가 없어요")
    body = {"voice_id": KO_VOICES.get(voice, voice), "text": text, "model": KO_MODEL, "language": "kor",
            "prompt": {"emotion_type": "preset", "emotion_preset": emotion, "emotion_intensity": 1.0},
            "output": {"volume": 100, "audio_pitch": 0, "audio_tempo": 1.0, "audio_format": "wav"}}
    req = urllib.request.Request(TYPECAST, method="POST", data=json.dumps(body).encode(), headers={"X-API-KEY": key, "Content-Type": "application/json"})
    # 웹은 사용자가 확인한 횟수만 호출한다. CLI는 기존 429 대기 정책을 유지한다.
    for wait in ((None,) if api_key else (*KO_WAITS, None)):
        try:
            with urlopen(req, timeout=180, context=_ssl_context()) as r:
                Path(out).write_bytes(r.read())
            break
        except urllib.error.HTTPError as e:
            if e.code != 429 or wait is None:
                raise RuntimeError(f"타입캐스트 {e.code}") from None
            time.sleep(float(e.headers.get("Retry-After") or wait))
    return trim_silence(out)


def lay_out(lines, lengths, duration, gap=0.2):
    """읽을 자막(lines)과 음성 길이로 놓을 자리를 정한다. 자막이 뜨는 시각에 시작하되 앞 음성과 겹치면 뒤로 민다.
    [(자막, 시작 시각)]을 돌려주고, 자막은 말이 시작할 때 떠서 말이 끝날 때까지는 떠 있게 한다. 영상 끝을 넘는 줄은 뺀다(시작 시각 None)."""
    placed, free = [], 0.0
    for s, length in zip(lines, lengths):
        t = max(float(s["t0"]), free)
        if t + length > duration:
            placed.append((s, None))
            continue
        # 자막은 원래 떠 있던 끝까지 둔다(말이 먼저 끝나도 화면이 비지 않게). 말이 더 길면 말이 끝날 때까지.
        s["t0"], s["t1"] = round(t, 2), round(min(duration, max(float(s["t1"]), t + length + gap)), 2)
        free = t + length + gap
        placed.append((s, round(t, 2)))
    return placed


def synth_line(text, stem, voice, *, api_key=None):
    """자막 한 줄을 읽힌 파일과 길이(초). voice가 타입캐스트 목소리면 타입캐스트(WAV), 아니면 일레븐랩스(MP3)."""
    if voice in KO_VOICES:
        out = Path(f"{stem}.wav")
        return out, synth_ko(text, out, voice, api_key=api_key)
    out = Path(f"{stem}.mp3")
    words = synth(text, out, voice, api_key=api_key)
    return out, (words[-1][1] if words else 0.0)
