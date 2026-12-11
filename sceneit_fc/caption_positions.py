"""Draw the paused frame and its movable captions as separate FilmCraft layers."""
import base64
import copy
import io
import json
from pathlib import Path

from PIL import Image

from . import fc, timeline


def at_frame(seq, seconds):
    rate = seq["settings"]["frame_rate"]
    frame_time = rate["den"] / rate["num"]
    # Match the video player's frame when its time falls between frames.
    start = int(seconds / frame_time + 1e-6) * frame_time
    return start, frame_time


def active_text(seq, start):
    ticks = round(start * fc.TICKS)
    for track in seq["caption_tracks"]:
        if not track["enabled"] or track.get("locked"):
            continue
        for cue in track["captions"]:
            if cue["start"] <= ticks < cue["start"] + cue["duration"] and cue["text"].strip():
                yield f'cue:{cue["id"]}', track, cue
    for track in seq["video_tracks"]:
        if not track["enabled"] or track.get("muted") or track.get("locked"):
            continue
        for clip in track["items"]:
            if not clip["enabled"] or not clip["start"] <= ticks < clip["start"] + clip["duration"]:
                continue
            layers = [effect["params"] for effect in clip["effects"] if effect["effect"].startswith("graphic_") and effect["enabled"]]
            if len(layers) == 1 and "text" in layers[0] and not layers[0]["position"].get("keyframes"):
                yield f'graphic:{clip["id"]}', track, clip


def write(doc, path):
    path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")


def png_url(data):
    return "data:image/png;base64," + base64.b64encode(data).decode("ascii")


def color(values):
    return "#" + "".join(f"{channel:02x}" for channel in values[:3])


def isolated_text(doc, key, start, frame_time, folder):
    seq = timeline.active_sequence(doc)
    for track in seq["caption_tracks"]:
        track["enabled"] = track["enabled"] and any(f'cue:{cue["id"]}' == key for cue in track["captions"])
    for track in seq["video_tracks"]:
        track["enabled"] = track["enabled"] and any(f'graphic:{clip["id"]}' == key for clip in track["items"])
        for clip in track["items"]:
            clip["enabled"] = clip["enabled"] and f'graphic:{clip["id"]}' == key
    project = folder / "layer.fcproj"
    write(doc, project)
    # Render one transparent frame, with the original font, effects and line wrapping.
    res = fc.call(
        ["export", folder / "layer.png", "--format", "png", "--range", "custom",
         "--start", start, "--end", start + frame_time * 0.9, "--scale", 0.5,
         "--no-audio", "--settings", '{"burnCaptions":true,"alpha":true}'],
        project=project,
    )
    path = Path(json.loads(res)["path"])
    with Image.open(path) as im:
        return im.copy()


def frame(doc, seconds, folder):
    base = copy.deepcopy(doc)
    seq = timeline.active_sequence(doc)
    start, frame_time = at_frame(seq, seconds)
    layers = []
    base_targets = {key: (track, item) for key, track, item in active_text(timeline.active_sequence(base), start)}
    for key, _, item in active_text(seq, start):
        layer = isolated_text(copy.deepcopy(doc), key, start, frame_time, folder)
        bounds = layer.getchannel("A").getbbox()
        if not bounds:
            continue
        x, y, right, bottom = bounds
        cropped = io.BytesIO()
        layer.crop(bounds).save(cropped, format="PNG")
        text = item.get("text", item.get("name", "자막"))
        layers.append({"target": key, "text": text, "x": x / layer.width, "y": y / layer.height,
                       "width": (right - x) / layer.width, "height": (bottom - y) / layer.height,
                       "image": png_url(cropped.getvalue())})
        track, base_item = base_targets[key]
        if key.startswith("cue:"):
            track["captions"].remove(base_item)
        else:
            base_item["enabled"] = False
    if not layers:
        return {"captions": []}
    draft = folder / "base.fcproj"
    image = folder / "base.png"
    write(base, draft)
    fc.call(["render", "--seconds", start, "--scale", 0.5, "--out", image], project=draft)
    settings = seq["settings"]
    return {"captions": layers, "image": png_url(image.read_bytes()),
            "width": settings["width"], "height": settings["height"]}


def move(doc, project, seconds, target, x, y):
    seq = timeline.active_sequence(doc)
    start, frame_time = at_frame(seq, seconds)
    match = next(((track, item) for key, track, item in active_text(seq, start) if key == target), None)
    if not match:
        raise ValueError("이 장면에 옮길 자막이 없어요.")
    track, item = match
    settings = seq["settings"]
    width, height = settings["width"], settings["height"]
    desired_x, desired_y = x * width, y * height
    if target.startswith("graphic:"):
        clip = item["id"]
        write(doc, project)
    else:
        style = track["style"]
        track["captions"].remove(item)
        write(doc, project)
        scale = height / 1080
        size = style["size"] * scale
        clip = fc.run([("graphics.newText", {
            "text": item["text"], "size": size, "font": style["font"],
            "fontStyle": style["font_style"], "position": [width / 2, height / 2],
            "time": item["start"], "seconds": item["duration"] / fc.TICKS, "newClip": True,
        })], project=project, save=True)[0]["clip"]
        fc.run([("graphics.set", {"clip": clip, "props": {
            "align": "center", "fill_color": color(style["color"]),
            "stroke": style["outline"] > 0, "stroke_width": style["outline"] * scale,
            "stroke_color": color(style["outline_color"]), "background": style["background"],
            "background_color": color(style["background_color"]), "shadow": False,
        }})], project=project, save=True)
    draft = json.loads(project.read_text(encoding="utf-8"))
    # Measure the rendered text, so the position follows the visible lettering, not its baseline.
    isolated = isolated_text(copy.deepcopy(draft), f"graphic:{clip}", start, frame_time, project.parent)
    bounds = isolated.getchannel("A").getbbox()
    if not bounds:
        raise ValueError("이 장면의 글자 위치를 읽지 못했어요. 다른 재생 위치에서 다시 시도해 주세요.")
    left, top, right, bottom = bounds
    center_x = (left + right) / 2 * width / isolated.width
    center_y = (top + bottom) / 2 * height / isolated.height
    half_width = (right - left) / 2 * width / isolated.width
    half_height = (bottom - top) / 2 * height / isolated.height
    desired_x = max(half_width, min(width - half_width, desired_x))
    desired_y = max(half_height, min(height - half_height, desired_y))
    for t in timeline.active_sequence(draft)["video_tracks"]:
        for c in t["items"]:
            if c["id"] == clip:
                params = next(e["params"] for e in c["effects"] if e["effect"] == "graphic_text")
                position = params["position"]["value"]["Vec2"]
                position["x"] += desired_x - center_x
                position["y"] += desired_y - center_y
                if target.startswith("cue:"):
                    params["name"]["value"]["Text"] = timeline.POSITIONED_CAPTION
    write(draft, project)
