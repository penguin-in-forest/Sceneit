"""웹 내레이션. 저장한 편집본을 복사해 음성을 붙이고 성공한 경우에만 교체한다."""
import json
import math
import os
import re
import tempfile
import uuid
from pathlib import Path

from . import fc, narrate, preview, run, timeline

UNREADABLE = "저장된 편집 내용을 확인할 수 없어요."
NO_SCRIPT = "영어 게임 소개나 1인칭 이야기 대본이 필요해요."
CARDS_CHANGED = "영어 단어 카드가 바뀌었어요. 자막을 다시 만든 뒤 시도해 주세요."
LOCKED = "자막 트랙의 잠금을 풀고 다시 시도해 주세요."
OCCUPIED = "두 번째 오디오 트랙을 비우거나 잠금을 풀어 주세요."
STALE = "편집 내용이 바뀌었어요. 내레이션을 다시 열어 주세요."
TOO_LONG = "음성이 영상보다 길어요. 본문 자막이나 대본을 줄여 주세요."
SYNTH_ERROR = "내레이션을 만들지 못했어요. 키와 사용 한도를 확인해 주세요."
SAVE_ERROR = "내레이션을 저장하지 못했어요. 편집을 확인한 뒤 다시 시도해 주세요."


class VoiceError(ValueError):
    """외부 응답, 경로, 키를 포함하지 않는 안내만 사용자에게 전한다."""


def _assets(cfg):
    folder = run.wdir(cfg) / "voiceover"
    if not folder.is_dir() or folder.is_symlink():
        return []
    return sorted(p for p in folder.iterdir() if re.fullmatch(r"[0-9a-f]{32}-[0-9]+\.(mp3|wav)", p.name)
                  and not p.is_symlink() and p.is_file())


def _media_path(item):
    return item.get("kind", {}).get("Media", {}).get("media", {}).get("File", {}).get("path")


def files(cfg):
    """현재 프로젝트에 등록된 합성 파일만 웹 편집기에 전달한다."""
    assets = _assets(cfg)
    if not assets:
        return []
    try:
        doc = json.loads(run.project_file(cfg).read_text(encoding="utf-8"))
        used = {_media_path(item) for item in doc["project"]["items"].values()}
    except (OSError, ValueError, KeyError, AttributeError, TypeError):
        return []
    return [p for p in assets if str(p) in used]


def _key_name(voice):
    return "TYPECAST_API_KEY" if voice in narrate.KO_VOICES else "ELEVENLABS_API_KEY"


def _voice_list(lang):
    choices = list(narrate.VOICES)
    if lang == "ko":
        choices.extend(narrate.KO_VOICES)
    return [{"id": v, "label": v.title(), "provider": "Typecast" if v in narrate.KO_VOICES else "ElevenLabs",
             "configured": bool(os.environ.get(_key_name(v)))} for v in choices]


def _clean(text):
    return " ".join(str(text).replace("[[", "").replace("]]", "").split())


def _line(item, text):
    return {"item": item, "text": _clean(text), "t0": item["start"] / fc.TICKS,
            "t1": (item["start"] + item["duration"]) / fc.TICKS}


def _korean(seq, data):
    lines = []
    for track in seq["caption_tracks"]:
        if not track["enabled"] or track["name"] != timeline.ROLES["body"]["name"]:
            continue
        if track.get("locked"):
            raise VoiceError(LOCKED)
        lines.extend(_line(c, c["text"]) for c in track["captions"] if narrate.speakable(c["text"]))
    # 드래그한 자막은 그래픽으로 바뀐다. 본문이라고 확인한 글자만 읽는다.
    body = {_clean(s["text"]) for s in data.get("subs", []) if (s.get("role") or "body") == "body"}
    for track in seq["video_tracks"]:
        if not track["enabled"] or track.get("muted"):
            continue
        for clip, params in timeline.positioned_captions({"video_tracks": [track]}):
            text = _clean(params["text"]["value"]["Text"])
            if clip["enabled"] and text in body and narrate.speakable(text):
                if track.get("locked"):
                    raise VoiceError(LOCKED)
                lines.append(_line(clip, text))
    if not lines:
        raise VoiceError("읽을 본문 자막이 없어요.")
    lines.sort(key=lambda x: x["t0"])
    return lines, "\n".join(row["text"] for row in lines)


def _english(cfg, seq, data):
    text = _clean(data.get("script") or "")
    if not text or data.get("format", cfg.get("editing_format")) not in (None, "intro", "story"):
        raise VoiceError(NO_SCRIPT)
    ids = run.read_json(cfg, "edit.cards.json") or []
    cards = []
    for track in seq["video_tracks"]:
        for clip in track["items"]:
            if clip["id"] not in ids:
                continue
            if track.get("locked"):
                raise VoiceError(LOCKED)
            if not track["enabled"] or track.get("muted") or not clip["enabled"]:
                raise VoiceError(CARDS_CHANGED)
            params = next((e["params"] for e in clip["effects"] if e["effect"] == "graphic_text"), None)
            if not params:
                raise VoiceError(CARDS_CHANGED)
            cards.append(_line(clip, params["text"]["value"]["Text"]))
    cards.sort(key=lambda x: x["t0"])
    original = [_clean(s["text"]) for s in data.get("subs", []) if (s.get("role") or "body") == "body"]
    if not cards or [c["text"] for c in cards] != original:
        raise VoiceError(CARDS_CHANGED)
    return cards, text


def _existing(cfg, doc, seq):
    # A2의 다른 오디오나 컷을 다시 만든 후 재사용된 클립 ID를 덮어쓰지 않는다.
    meta = run.read_json(cfg, "edit.narr.json") or {}
    owned = set()
    for track in seq["audio_tracks"][1:2]:
        for clip in track["items"]:
            if clip["id"] not in meta.get("clips", []):
                continue
            source = doc["project"]["items"].get(str(clip["item"]), {})
            if _media_path(source) in meta.get("files", []) and not clip.get("link") and not clip.get("group"):
                owned.add(clip["id"])
    return owned


def _prepare(cfg):
    project = run.project_file(cfg)
    doc = json.loads(project.read_text(encoding="utf-8"))
    seq = timeline.active_sequence(doc)
    for track in seq["audio_tracks"][1:2]:
        if (track.get("locked") or track.get("muted") or not track["enabled"]
                or {it["id"] for it in track["items"]} != _existing(cfg, doc, seq)):
            raise VoiceError(OCCUPIED)
    data = run.read_json(cfg, "subs.json") or {}
    if cfg.get("lang") == "en":
        lines, text = _english(cfg, seq, data)
    else:
        lines, text = _korean(seq, data)
    return doc, seq, lines, text


def options(cfg):
    lang = "en" if cfg.get("lang") == "en" else "ko"
    result = dict(available=False, reason="", lang=lang, voices=_voice_list(lang),
                  default_voice="adam" if lang == "en" else "jessica", requests=0, text="",
                  version=preview.revision(cfg))
    try:
        _, _, lines, text = _prepare(cfg)
        result.update(available=True, requests=1 if lang == "en" else len(lines), text=text)
    except VoiceError as e:
        result["reason"] = str(e)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        result["reason"] = UNREADABLE
    return result


def _set_times(lines):
    for row in lines:
        item = row["item"]
        start, end = round(row["t0"] * fc.TICKS), round(row["t1"] * fc.TICKS)
        item.update(start=start, duration=max(1, end - start))


def _speak_en(seq, lines, text, voice, key, audio, duration):
    words = narrate.synth(text, audio, voice, api_key=key)
    if not words or not math.isfinite(words[-1][1]) or words[-1][1] <= 0:
        raise VoiceError(SYNTH_ERROR)
    # 추가 유료 합성 없이 프로젝트에서만 속도를 살짝 보정한다.
    speed = max(1.0, words[-1][1] / max(0.1, duration - 0.15))
    if speed > 1.12:
        raise VoiceError(TOO_LONG)
    words = [(a / speed, b / speed, w) for a, b, w in words]
    if narrate.retime(lines, words, duration) != len(lines):
        raise VoiceError(CARDS_CHANGED)
    for row, other in zip(lines, lines[1:]):
        row["t1"] = min(row["t1"], other["t0"])
        if row["t1"] <= row["t0"]:
            raise VoiceError(CARDS_CHANGED)
    _set_times(lines)
    # 팀의 영어 소개 형식에서 마지막 단어 카드에 맞춰 게임 이름을 공개한다.
    for track in seq["caption_tracks"]:
        titles = track["captions"]
        if (track.get("locked") or track["name"] != timeline.ROLES["title"]["name"] or len(titles) != 2
                or not all(c["text"].upper().startswith("GAME NAME:") for c in titles)):
            continue
        split = lines[-1]["item"]["start"]
        end = titles[1]["start"] + titles[1]["duration"]
        if titles[0]["start"] < split < end:
            titles[0]["duration"] = split - titles[0]["start"]
            titles[1].update(start=split, duration=end - split)
    return [(audio, 0.0)], speed, words[-1][1]


def _speak_ko(lines, voice, key, stem, duration):
    made = [narrate.synth_line(row["text"], f"{stem}-{i}", voice, api_key=key)
            for i, row in enumerate(lines)]
    lengths = [length for _, length in made]
    if any(not math.isfinite(t) or t <= 0 for t in lengths):
        raise VoiceError(SYNTH_ERROR)
    placed = narrate.lay_out(lines, lengths, duration)
    clips = [(path, t) for (path, _), (_, t) in zip(made, placed) if t is not None]
    if not clips:
        raise VoiceError(TOO_LONG)
    _set_times(lines)
    return clips, 1.0, sum(length for length, (_, t) in zip(lengths, placed) if t is not None)


def _discard_old_media(doc, old_files):
    # 시간이 지나도 편집기를 열 때마다 이전 음성을 전부 불러오지 않게 한다.
    # 다른 시퀀스에서 쓰이거나 이름을 바꿨거나 별도 폴더로 옮긴 미디어는 건드리지 않는다.
    items = doc["project"]["items"]
    root = doc["project"].get("root", {}).get("children", [])
    used = {clip["item"] for item in items.values()
            for kind in ("audio_tracks", "video_tracks")
            for track in item["kind"].get("Sequence", {}).get(kind, [])
            for clip in track["items"] if "item" in clip}
    for node in root.copy():
        item_id = node.get("Item")
        item = items.get(str(item_id), {})
        path = _media_path(item)
        if item_id not in used and path in old_files and item.get("name") == Path(path).name:
            root.remove(node)
            del items[str(item_id)]


def _publish(cfg, doc, clips, speed, version):
    project = run.project_file(cfg)
    side = project.with_suffix(".narr.json")
    old = side.read_bytes() if side.is_file() else None
    with tempfile.TemporaryDirectory(dir=project.parent) as tmp:
        draft = Path(tmp) / project.name
        draft_side = draft.with_suffix(".narr.json")
        draft.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
        if old:
            # 삭제할 클립은 현재 A2의 소유권이 확인된 ID로 제한한다.
            ids = _existing(cfg, doc, timeline.active_sequence(doc))
            if ids:
                draft_side.write_text(json.dumps({"clips": sorted(ids)}))
        if not timeline.set_narration(draft, clips, speed):
            raise VoiceError(SAVE_ERROR)
        if old:
            previous = json.loads(old).get("files", [])
            updated = json.loads(draft.read_text(encoding="utf-8"))
            _discard_old_media(updated, {str(p) for p in _assets(cfg) if str(p) in previous})
            draft.write_text(json.dumps(updated, ensure_ascii=False), encoding="utf-8")
        if preview.revision(cfg) != version:
            raise VoiceError(STALE)
        draft_side.replace(side)
        try:
            draft.replace(project)
        except OSError:
            if old is not None:
                side.write_bytes(old)
            else:
                side.unlink(missing_ok=True)
            raise


def apply(cfg, voice, api_key=None, version=None):
    """호출자에게는 공개 가능한 정보만 반환한다. 키는 메모리에서 이번 합성에만 사용한다."""
    current = preview.revision(cfg)
    if not current or (version is not None and version != current):
        raise VoiceError(STALE)
    if voice not in {v["id"] for v in _voice_list(cfg.get("lang", "ko"))}:
        raise VoiceError("목소리를 다시 선택해 주세요.")
    key = api_key or os.environ.get(_key_name(voice))
    if not isinstance(key, str) or not re.fullmatch(r"[!-~]{1,4096}", key):
        raise VoiceError("음성 서비스의 API 키를 확인해 주세요.")
    folder = run.wdir(cfg) / "voiceover"
    token = uuid.uuid4().hex
    published = False
    try:
        doc, seq, lines, text = _prepare(cfg)
        folder.mkdir(exist_ok=True)
        if folder.is_symlink():
            raise VoiceError(SAVE_ERROR)
        duration = timeline.duration(run.project_file(cfg))
        if preview.revision(cfg) != current:
            raise VoiceError(STALE)
        en = cfg.get("lang") == "en"
        try:
            if en:
                clips, speed, seconds = _speak_en(seq, lines, text, voice, key, folder / f"{token}-0.mp3", duration)
            else:
                clips, speed, seconds = _speak_ko(lines, voice, key, folder / token, duration)
        except VoiceError:
            raise
        except Exception:
            raise VoiceError(SYNTH_ERROR) from None
        _publish(cfg, doc, clips, speed, current)
        published = True
        return {"voice": voice, "lines": len(clips), "seconds": round(seconds, 2),
                "dropped": 0 if en else len(lines) - len(clips)}
    except VoiceError:
        raise
    except Exception:
        raise VoiceError(SAVE_ERROR) from None
    finally:
        keep = {p for p, _ in clips} if published else set()
        for path in _assets(cfg):
            if path.name.startswith(token + "-") and path not in keep:
                path.unlink(missing_ok=True)


def clear(cfg):
    """자막을 새로 만들면 이전에 자동으로 넣은 음성만 제거한다."""
    project = run.project_file(cfg)
    side = project.with_suffix(".narr.json")
    if not side.exists():
        return
    doc = json.loads(project.read_text(encoding="utf-8"))
    seq = timeline.active_sequence(doc)
    ids = _existing(cfg, doc, seq)
    if ids:
        track = seq["audio_tracks"][1]
        track["items"] = [item for item in track["items"] if item["id"] not in ids]
        previous = json.loads(side.read_text(encoding="utf-8")).get("files", [])
        _discard_old_media(doc, {str(p) for p in _assets(cfg) if str(p) in previous})
        with tempfile.TemporaryDirectory(dir=project.parent) as tmp:
            draft = Path(tmp) / project.name
            draft.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
            draft.replace(project)
    side.unlink(missing_ok=True)
