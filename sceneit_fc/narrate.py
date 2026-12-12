"""내레이션: 자막 대본(subs.json의 "script")을 일레븐랩스로 읽히고, 단어 카드를 말하는 시각에 맞춘다.

조사한 조회수 높은 영어 로블록스 릴스는 내레이션을 한두 단어씩 자막으로 띄운다(10초당 22~29장).
일레븐랩스 with-timestamps API가 글자마다 시각을 돌려주므로 받아쓰기를 따로 돌릴 필요가 없다.
키: 환경변수 ELEVENLABS_API_KEY.
"""
import base64
import json
import os
import re
import ssl
import urllib.request
from pathlib import Path

API = "https://api.elevenlabs.io/v1/text-to-speech/{voice}/with-timestamps?output_format=mp3_44100_128"
VOICES = {"adam": "pNInz6obpgDQGcFmaJgB", "liam": "TX3LPaxmHKxFdv7VOQHJ", "brian": "nPczCjzI2devNBz1zQrb", "jessica": "cgSgspJ2msm6clMCkdW9", "laura": "FGY2WhTYpPnrIDTdsKH5"}
MODEL = "eleven_multilingual_v2"


def _ssl_context():
    """macOS의 python.org 파이썬은 인증서 묶음이 없어 /etc/ssl/cert.pem을 직접 준다. 다른 OS는 기본값을 쓴다."""
    ca = "/etc/ssl/cert.pem"
    return ssl.create_default_context(cafile=ca if os.path.exists(ca) else None)


def synth(text, out, voice="adam", speed=1.0):
    """text를 읽은 mp3를 out에 쓰고 [(시작, 끝, 단어)]를 돌려준다."""
    key = os.environ.get("ELEVENLABS_API_KEY")
    if not key:
        raise RuntimeError("ELEVENLABS_API_KEY가 없어요")
    body = {"text": text, "model_id": MODEL, "voice_settings": {"stability": 0.45, "similarity_boost": 0.8, "style": 0.35, "speed": max(0.7, min(1.2, speed))}}
    req = urllib.request.Request(API.format(voice=VOICES.get(voice, voice)), method="POST", data=json.dumps(body).encode(),
                                 headers={"xi-api-key": key, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=180, context=_ssl_context()) as r:
            data = json.load(r)
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"일레븐랩스 {e.code}: {e.read()[:300]!r}")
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
