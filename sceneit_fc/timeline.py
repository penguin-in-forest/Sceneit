# plan.json(컷)과 subs.json(자막)으로 FilmCraft 프로젝트(.fcproj)를 만든다.
# 세로 1080x1920 30fps 시퀀스에 원본 구간을 바로 올리므로 따로 잘라 둔 영상이 없다.
#   cover: V1에 원본을 화면에 꽉 채움
#   fit  : V1에 같은 구간을 꽉 채우고 흐리게(배경), V2에 원본 전체가 보이게 맞춤
#          frame="black"이면 배경 없이 V1에 원본 전체가 보이게 맞춤(위아래 검은 여백)
# 자막은 역할(role)마다 자막 트랙 하나: 제목·본문·반응·라벨. 트랙마다 모양이 하나라 자막별 색·효과는 없다.
import json
from pathlib import Path

from . import fc, looks

W, H, FPS = 1080, 1920, 30
BLUR = 80

CAPTION = {
    "font": "NanumGothic",  # sceneit_fc/assets/fonts (웹 편집 화면에도 같은 폰트를 넣는다). 자막 스타일 묶음(looks)이 역할별로 바꾼다
    "fontStyle": "Bold",
    "size": 72,
    "color": "#ffffff",
    "background": False,
    "outline": 8,
    "outlineColor": "#000000",
    "align": "center",
    "anchor": "bottom",
    "margin": 0.2,  # 아래에서 20%: 쇼츠·릴스 버튼에 덜 가린다
}

# 역할별 자막 트랙 모양(본문 CAPTION 위에 덮어쓴다). 프리셋 preset.json의 "captions"로 바꿀 수 있다.
ROLES = {
    "title": {"name": "제목", "size": 80, "anchor": "top", "margin": 0.06},  # 0초부터 끝까지 위쪽 고정
    "body": {"name": "본문", "size": 60},  # 72는 화면을 너무 덮어서 줄였다(2026-11-19)
    "reaction": {"name": "반응", "size": 56, "anchor": "top", "margin": 0.38},  # 화면 위에서 약 40%: 캐릭터 머리 위쯤 짧은 반응
    "label": {"name": "라벨", "size": 48, "anchor": "top", "margin": 0.245},  # 게임 이름 같은 라벨. 두 줄 제목(0.06~0.23) 아래, fit 화면(0.29~) 위
}


def role_styles(fit_video=None, caption=None, overrides=None):
    """역할 → captions.setStyle 값. caption은 본문(과 공통) 덮어쓰기, overrides는 {역할: {...}}."""
    out = {}
    for role, extra in ROLES.items():
        mine = (overrides or {}).get(role, {})
        st = {**CAPTION, **(caption or {})}
        st.update({k: v for k, v in extra.items() if k != "name"})
        st.update(mine)
        if role == "body" and fit_video and "margin" not in mine and st.get("anchor") == "bottom":
            st["margin"] = fit_margin(fit_video, float(st.get("size", 72)))
        out[role] = st
    return out


def line_chars(style, lang="ko"):
    """한 줄에 들어가는 글자 수. 실측: 나눔고딕 Bold 크기 72에서 한글 9자를 넘으면 저절로 줄이 바뀐다.
    다른 폰트는 글자 폭 비율로 잰 값(assets/fonts/fonts.json의 chars72)을 쓴다.
    영어는 글자가 좁아서 더 들어간다(대문자 기준 비율 latin). 한글 기준 그대로 알려 주면 영어 제목이 두세 단어로 잘린다."""
    per72 = looks.chars72(style.get("font"), style.get("fontStyle"))
    if str(lang).startswith("en"):
        per72 *= looks.latin(style.get("font"), style.get("fontStyle"))
    return max(3, int(per72 * 72 / float(style.get("size", 72))))


def clamp(cuts, durations):
    fixed = []
    for c in cuts:
        src = int(c.get("src", 0))
        if not 0 <= src < len(durations):
            continue
        dur = durations[src]
        t0, t1 = max(0.0, float(c["t0"])), float(c["t1"])
        if t1 > dur:
            length = t1 - t0
            t1 = dur
            t0 = max(0.0, dur - length)
        if t1 - t0 >= 0.2:
            fixed.append({**c, "src": src, "t0": round(t0, 2), "t1": round(t1, 2)})
    return fixed


def srt(subs):
    def ts(t):
        ms = round(max(0.0, float(t)) * 1000)
        h, ms = divmod(ms, 3_600_000)
        m, ms = divmod(ms, 60_000)
        s, ms = divmod(ms, 1000)
        return f"{h:02}:{m:02}:{s:02},{ms:03}"

    blocks = []
    for i, s in enumerate(subs, 1):
        text = str(s["text"]).replace("[[", "").replace("]]", "").strip()
        if text and float(s["t1"]) > float(s["t0"]):
            blocks.append(f"{len(blocks) + 1}\n{ts(s['t0'])} --> {ts(s['t1'])}\n{text}\n")
    return "\n".join(blocks)


def fit_margin(video, size=72.0):
    """fit 레이아웃에서 자막이 영상 아래 흐린 배경에 들어가는 아래 여백.
    실측(크기 72): 자막 아래끝 = 1 - margin - 0.058, 두 줄 높이 약 0.13 (화면 높이 비율). 다른 크기는 비례로 줄인다."""
    info = fc.probe(video)
    k = size / 72
    bottom = 0.5 + min(1.0, W * info["height"] / info["width"] / H) / 2
    return round(max(0.03, 1 - bottom - 0.058 * k - 0.13 * k - 0.02), 3)


def build(project, videos, cuts, layout, subs=None, caption=None, proxies=None, frame_style="blur", overrides=None, lang="ko", pop=None, box=None):
    """프로젝트 파일을 새로 만든다. 완성본 길이(초)를 돌려준다."""
    project = Path(project)
    project.unlink(missing_ok=True)
    fit = layout == "fit"
    blur = fit and frame_style != "black"

    # 1) 원본 가져오기 + 시퀀스 + 컷을 차례로 올리기. 새 프로젝트에서 처음 가져온 원본은 item 1, 2, ...
    steps = [
        ("file.newProject", {"name": project.stem}),
        ("file.import", {"paths": [str(v) for v in videos]}),
        ("file.newSequence", {"name": "short", "width": W, "height": H, "fps": FPS, "video": 2, "audio": 1}),
    ]
    frame = 0
    for c in cuts:
        n = max(1, round((c["t1"] - c["t0"]) * FPS))
        base = {"item": c["src"] + 1, "frame": frame, "insert": False, "sourceIn": {"seconds": c["t0"]}, "duration": {"seconds": n / FPS}}
        if blur:
            steps.append(("timeline.place", {**base, "track": "V1", "audio": False}))
            steps.append(("timeline.place", {**base, "track": "V2", "audioTrack": "A1"}))
        else:
            steps.append(("timeline.place", {**base, "track": "V1", "audioTrack": "A1"}))
        frame += n
    res = fc.run(steps, save_as=project)
    if res[1]["items"] != list(range(1, len(videos) + 1)):
        raise RuntimeError(f"원본 가져오기 결과가 예상과 달라요: {res[1]}")

    # 2) 화면 맞추기·배경 흐리게·자막. 클립 id는 시퀀스를 읽어서 찾는다.
    seq = fc.inspect_sequence(project)
    tracks = {t["name"]: sorted(t["items"], key=lambda it: it["startFrame"]) for t in seq["video"]}
    v1 = [it["clip"] for it in tracks.get("Video 1", [])]
    v2 = [it["clip"] for it in tracks.get("Video 2", [])]
    steps = [("clip.fillFrame" if not fit or blur else "clip.fitToFrame", {"clips": v1})]
    if blur:
        steps += [("clip.fitToFrame", {"clips": v2}), ("effects.apply", {"clips": v1, "effect": "gaussian_blur"})]
        for clip in v1:
            steps.append(("effects.setParam", {"clip": clip, "effect": "gaussian_blur", "param": "blurriness", "value": BLUR}))
            steps.append(("effects.setParam", {"clip": clip, "effect": "gaussian_blur", "param": "repeat_edge", "value": True}))
    fc.run(steps, project=project, save=True)
    if fit and not blur and box:
        set_box(project, videos, cuts, v1, box)
    attach_proxies(project, proxies)
    if subs:
        set_captions(project, subs, videos[0] if fit else None, caption, overrides, lang, pop)
    return frame / FPS


def box_scale(info, box):
    """영상 상자(box: 화면 높이에 대한 높이 비율 height, 위끝 top)에 원본을 높이로 맞춰 채울 때의 (크기 %, 가운데 y 픽셀).
    가로로 넘치는 양옆은 화면 밖으로 잘린다. 상자보다 좁은 원본(세로 영상)은 폭이 화면을 넘지 않는 데까지만 키운다."""
    height = float(box.get("height", 0.54))
    scale = max(W / info["width"], height * H / info["height"])
    return round(scale * 100, 3), round((float(box.get("top", (1 - height) / 2)) + height / 2) * H, 1)


def set_box(project, videos, cuts, clips, box):
    """검은 띠 레이아웃에서 영상을 가는 띠로 두지 않고 상자 크기로 키워 올린다(실제 한국어 릴스의 띠 있는 화면: 상자 높이가 화면의 절반쯤)."""
    steps = []
    for clip, c in zip(clips, cuts):
        scale, y = box_scale(fc.probe(videos[c["src"]]), box)
        steps.append(("effects.setParam", {"clip": clip, "effect": "motion", "param": "scale", "value": scale}))
        steps.append(("effects.setParam", {"clip": clip, "effect": "motion", "param": "position", "value": [W / 2, y]}))
    if steps:
        fc.run(steps, project=project, save=True)


def attach_proxies(project, proxies):
    """proxies[i]: 원본 i(item i+1)의 프록시 경로 또는 None."""
    pairs = [(i + 1, str(p)) for i, p in enumerate(proxies or []) if p and Path(p).exists()]
    if pairs:
        fc.run([("media.attachProxies", {"items": [i for i, _ in pairs], "paths": [p for _, p in pairs], "force": True}), ("media.toggleProxies", {"enabled": True})], project=project, save=True)
    return len(pairs)


def duration(project):
    return fc.inspect_sequence(project)["durationFrames"] / FPS


POSITIONED_CAPTION = "Sceneit positioned caption"


def active_sequence(doc):
    return doc["project"]["items"][str(doc["view"]["active_sequence"])]["kind"]["Sequence"]


def positioned_captions(seq):
    for track in seq["video_tracks"]:
        for clip in track["items"]:
            for effect in clip["effects"]:
                if effect["effect"] == "graphic_text":
                    params = effect["params"]
                    if params.get("name", {}).get("value", {}).get("Text") == POSITIONED_CAPTION:
                        yield clip, params
                        break


POP = {  # 단어 카드(등장 효과가 있는 글자 그래픽) 기본 모양. 프리셋 preset.json의 "pop"으로 켜고 바꾼다
    "roles": ["body"],  # 이 역할의 자막을 자막 트랙 대신 글자 그래픽으로 올린다
    "font": "Montserrat", "fontStyle": "ExtraBold", "size": 120, "color": "#ffffff", "stroke": 10, "shadow": True,
    "y": 0.68,  # 글자 기준선 높이(화면 위에서 비율). 조사한 영어 릴스의 자막 중심은 0.59~0.76
    "from": 35, "over": 112, "frames": 5,  # 35% 크기에서 3프레임 만에 112%, 5프레임째 100%
}


def set_cards(project, subs, pop):
    """pop 역할의 자막을 한 장씩 글자 그래픽으로 올리고 커지며 나타나는 키프레임을 단다. 전에 올린 카드는 지운다.
    자막 트랙은 등장 효과와 글자색 강조를 못 하므로, 영어 릴스식 단어 카드는 이 방식으로 만든다."""
    project = Path(project)
    st = {**POP, **(pop or {})}
    side = project.with_name(f"{project.stem}.cards.json")
    old = json.loads(side.read_text()) if side.exists() else []
    live = {it["clip"] for t in fc.inspect_sequence(project)["video"] for it in t["items"]}
    old = [c for c in old if c in live]
    if old:
        fc.run([("timeline.delete", {"clips": old})], project=project, save=True)
    cards = [s for s in subs if (s.get("role") or "body") in st["roles"] and str(s.get("text", "")).strip()]
    if not cards:
        side.write_text("[]")
        return 0
    frame = fc.TICKS // FPS
    steps = []
    for s in cards:
        f0 = round(float(s["t0"]) * FPS)
        n = max(2, round(float(s["t1"]) * FPS) - f0)
        steps.append(("graphics.newText", {"text": " ".join(str(s["text"]).split()), "position": [W // 2, round(H * st["y"])], "size": st["size"],
                                           "font": st["font"], "fontStyle": st["fontStyle"], "seconds": n / FPS, "time": f0 * frame, "newClip": True}))
    res = fc.run(steps, project=project, save=True)
    ids = [r["clip"] for r in res]
    steps = []
    for cid, s in zip(ids, cards):
        t0 = round(float(s["t0"]) * FPS) * frame
        n = max(2, round(float(s["t1"]) * FPS) - round(float(s["t0"]) * FPS))
        steps.append(("graphics.set", {"clip": cid, "props": {"align": "center", "fill_color": s.get("color") or st["color"], "stroke": bool(st["stroke"]), "stroke_width": st["stroke"], "shadow": bool(st["shadow"])}}))
        k = min(st["frames"], n - 1)
        if k >= 2:  # 너무 짧은 카드는 효과 없이 바로 띄운다
            steps.append(("graphics.set", {"clip": cid, "props": {"scale": st["from"]}, "time": t0, "keyframe": True}))
            steps.append(("graphics.set", {"clip": cid, "props": {"scale": st["over"]}, "time": t0 + max(1, round(k * 0.6)) * frame, "keyframe": True}))
            steps.append(("graphics.set", {"clip": cid, "props": {"scale": 100}, "time": t0 + k * frame, "keyframe": True}))
    fc.run(steps, project=project, save=True)
    side.write_text(json.dumps(ids))
    return len(ids)


def set_narration(project, audio, speed=1.0):
    """내레이션 음성을 새 오디오 트랙에 올린다. 전에 올린 내레이션은 지운다.
    audio는 파일 하나(맨 앞에 놓는다)이거나 [(파일, 시작 초)] 목록. 파일 하나일 때 speed가 1보다 크면 음높이를 지킨 채 그만큼 빠르게 한다."""
    project = Path(project)
    clips = [(audio, 0.0)] if isinstance(audio, (str, Path)) else list(audio)
    side = project.with_name(f"{project.stem}.narr.json")
    old = json.loads(side.read_text()) if side.exists() else {}
    seq = fc.inspect_sequence(project)
    live = {it["clip"] for t in seq["audio"] for it in t["items"]}
    stale = [c for c in (old.get("clips") or [old.get("clip")]) if c in live]
    if stale:
        fc.run([("timeline.delete", {"clips": stale})], project=project, save=True)
        live -= set(stale)
    if not clips:
        side.unlink(missing_ok=True)
        return False
    steps = [("file.import", {"paths": [str(a) for a, _ in clips]})]
    if len(seq["audio"]) < 2:
        steps.append(("sequence.addTracks", {"video": 0, "audio": 1}))
    items = fc.run(steps, project=project, save=True)[0]["items"]
    fc.run([("timeline.place", {"item": item, "track": "A2", "seconds": float(t), "insert": False}) for item, (_, t) in zip(items, clips)], project=project, save=True)
    after = fc.inspect_sequence(project)
    new = [it["clip"] for t in after["audio"] for it in t["items"] if it["clip"] not in live]
    if len(new) == 1 and speed > 1.005:
        fc.run([("clip.speedDuration", {"clips": [new[0]], "speed": round(speed * 100, 2), "maintainPitch": True})], project=project, save=True)
    side.write_text(json.dumps({"clips": new, "files": [str(a) for a, _ in clips]}))
    return bool(new)


def set_captions(project, subs, fit_video=None, caption=None, overrides=None, lang="ko", pop=None):
    """프로젝트의 자막 트랙을 subs로 바꾼다(역할마다 트랙 하나). 컷 등 나머지는 그대로 둔다(편집 화면에서 손댄 내용 유지).
    pop이 있으면 그 역할의 자막은 자막 트랙이 아니라 등장 효과가 있는 단어 카드로 올린다(set_cards)."""
    project = Path(project)
    if pop is not None:
        set_cards(project, subs, pop)
        skip = set({**POP, **pop}["roles"])
        subs = [s for s in subs if (s.get("role") if s.get("role") in ROLES else "body") not in skip]
    old = json.loads(fc.call(["exec", "captions.list"], project=project)).get("tracks", [])
    steps = [("captions.deleteTrack", {"track": t["id"]}) for t in old]
    positioned = [clip["id"] for clip, _ in positioned_captions(active_sequence(json.loads(project.read_text())))]
    if positioned:
        steps.append(("timeline.delete", {"clips": positioned}))
    names = {}
    for role in ROLES:
        mine = [s for s in subs if (s.get("role") if s.get("role") in ROLES else "body") == role]
        if not mine:
            continue
        path = project.with_name(f"{project.stem}.{role}.srt")
        path.write_text(srt(mine), encoding="utf-8")
        names[ROLES[role]["name"]] = role
        steps.append(("captions.import", {"path": str(path), "name": ROLES[role]["name"], "language": lang}))
    fc.run(steps, project=project, save=True)
    styles = role_styles(fit_video, caption, overrides)
    tracks = json.loads(fc.call(["exec", "captions.list"], project=project)).get("tracks", [])
    steps = [("captions.setStyle", {"track": t["id"], **styles[names[t["name"]]]}) for t in tracks if t["name"] in names]
    if steps:
        fc.run(steps, project=project, save=True)
