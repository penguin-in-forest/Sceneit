import argparse
import json
import os
import shutil
import sys
from tempfile import TemporaryDirectory
from pathlib import Path

from . import ai, fc, looks, presets, single_pass, sound, timeline
from .sheets import describe, project_sheets, source_sheets

ROOT = Path(__file__).resolve().parent.parent
PKG = Path(__file__).resolve().parent
WORK = fc.WORK

CUT_RULES = {
    "minimal": "   - **컷 편집은 최소한으로.** 원본을 최대한 길게 이어서 쓰고, 꼭 빼야 하는 부분(흔들림, 의미 없는 구간, 화면이 가려진 구간 등)만 잘라낸다.\n   - 원본 순서를 바꾸지 않는다. 컷 수는 가능한 한 적게.",
    "paced": "   - **모든 컷은 최소 1.5초 이상.** 그보다 짧은 컷은 만들지 않는다. 컷 길이는 1.5~4초 사이에서 장면에 맞게.\n   - 흐름은 전체 → 디테일 → 전체",
    # 로블록스 한국어 릴스 조사: 10~20초마다 장면 전환일 때 조회수가 가장 높았고, 원테이크와 10초에 4번 이상은 낮았다.
    "rhythm": "   - **10~20초마다 한 번 장면이 바뀌게 고른다.** 원본을 통으로 이어 쓰지 말고 하이라이트 구간만 골라 이어 붙인다. 한 컷은 5~20초.\n   - 컷 수는 최소 ⌈목표 길이 ÷ 20초⌉개(30초면 2~3컷). scenes.txt에 적힌 원본 장면 전환 시각도 장면 전환으로 센다.\n   - 10초 안에 장면이 4번 이상 바뀌는 빠른 편집(2.5초보다 짧은 컷 연속)은 하지 않는다.\n   - 원본 순서는 되도록 지킨다.",
    # 로블록스 영어 릴스 관습(약 5초마다 전환). 컷 속도는 조회수와 관계가 없었다.
    "flow": "   - **내용 흐름대로 자른다.** 늘어지는 구간은 버리고, 장면은 보통 3~8초마다 바뀌게 고른다.\n   - 원본 순서는 되도록 지킨다.",
}
CUT_LABELS = {"minimal": "원본 흐름 유지", "paced": "짧은 컷으로 재구성", "rhythm": "10~20초마다 장면 전환", "flow": "흐름대로 3~8초마다"}


def fill(template, **kw):
    text = (PKG / "prompts" / template).read_text(encoding="utf-8")
    for k, v in kw.items():
        text = text.replace(f"<<{k}>>", str(v))
    return text


def wdir(cfg):
    return WORK / cfg["name"]


def project_file(cfg):
    return wdir(cfg) / "edit.fcproj"


def load(name):
    p = WORK / name / "project.json"
    if not p.exists():
        sys.exit(f"프로젝트 없음: {name} (먼저 new 또는 all)")
    return json.loads(p.read_text(encoding="utf-8"))


def save(cfg):
    d = wdir(cfg)
    d.mkdir(parents=True, exist_ok=True)
    # 상태 조회가 저장과 겹쳐도 완전한 설정 파일만 읽게 한다.
    with TemporaryDirectory(prefix=".save-", dir=d) as folder:
        draft = Path(folder) / "project.json"
        draft.write_text(json.dumps(cfg, ensure_ascii=False, indent=1), encoding="utf-8")
        draft.replace(d / draft.name)


def read_json(cfg, name):
    p = wdir(cfg) / name
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def copy_texts(cfg, dest):
    shutil.copyfile(cfg["style"], dest / "style.md")
    shutil.copyfile(cfg["rules"], dest / "rules.md")


def cmd_new(a):
    pre = presets.load(getattr(a, "preset", None))  # 직접 준 옵션 > 프리셋 > 기본값
    editing_format = getattr(a, "editing_format", "auto")
    selected = None
    if editing_format != "auto":
        if pre.get("name") != "roblox_en" or editing_format not in presets.EN_FORMATS:
            raise ValueError("편집 형식은 영어 로블록스 프리셋에서 골라 주세요.")
        selected = presets.EN_FORMATS[editing_format]
    videos = [str(Path(v).resolve()) for v in a.video]
    info = fc.probe(videos[0])
    layout = a.layout
    if layout == "auto":  # 프리셋이 정한 레이아웃 > 화면 비율로 고르기
        layout = pre.get("layout") or ("cover" if info["width"] / info["height"] < 0.7 else "fit")
    cut = a.cut or pre.get("cut", "minimal")
    cfg = {
        "name": a.name,
        "videos": videos,
        "situation": a.situation,
        "style": str(Path(a.style or pre.get("style") or PKG / "assets" / "style.md").resolve()),
        "rules": str(Path(a.rules or pre.get("rules") or PKG / "assets" / "rules.md").resolve()),
        "cut": cut,
        "layout": layout,
        "frame": pre.get("frame", "blur") if layout == "fit" else "blur",
        "length": a.length or (selected or {}).get("length") or pre.get("length", "15~30"),
        "model": a.model,
        "effort": getattr(a, "effort", None) or "",
        "preset": pre.get("name"),
        "lang": pre.get("lang", "ko"),
        "checks": pre.get("checks", {}),
        "captions": pre.get("captions", {}),
        "box": pre.get("box"),  # 검은 띠 레이아웃에서 영상을 키워 놓을 상자(높이·위끝, 화면 높이 비율)
        "pop": pre.get("pop"),  # 있으면 본문 자막을 등장 효과가 있는 단어 카드로 올린다(timeline.set_cards)
        "cost": {},
    }
    if selected:
        cfg["editing_format"] = editing_format
    look = getattr(a, "look", None) or "auto"  # auto: Claude가 컷을 고를 때 고름 / basic: 나눔고딕 / 그 밖: looks.json 이름
    cfg["look_auto"] = look == "auto"
    cfg["look"] = look if look in looks.names() else None
    save(cfg)
    print(f"프로젝트 {a.name}: 영상 {len(videos)}개, 레이아웃 {layout}, 컷 {cut}, 길이 {cfg['length']}초" + (f", 프리셋 {cfg['preset']}" if cfg["preset"] else ""))
    return cfg


def cmd_prep(cfg):
    idx = source_sheets(cfg["videos"], wdir(cfg) / "plan")
    print(f"원본 시트 {len(idx)}장")
    presets.after_prep(cfg, wdir(cfg))
    listen(cfg)


def listen(cfg):
    """원본의 소리를 읽어 sound.json과 plan/sound.txt로 남긴다. 실패해도 편집은 소리 없이 이어 간다."""
    w = wdir(cfg)
    try:
        sounds = {str(i): sound.analyze(v, w / "plan") for i, v in enumerate(cfg["videos"])}
    except Exception as e:  # 받아쓰기 한도, 네트워크 등
        print(f"소리 분석을 건너뜀: {e}")
        (w / "sound.json").unlink(missing_ok=True)
        return
    if not any(sounds.values()):
        (w / "sound.json").unlink(missing_ok=True)
        return
    (w / "sound.json").write_text(json.dumps(sounds, ensure_ascii=False), encoding="utf-8")
    (w / "plan" / "sound.txt").write_text(sound.describe_sources(sounds), encoding="utf-8")
    heard = [x for x in sounds.values() if x]
    print("원본 소리: 말 {}덩이, 이름 붙은 소리 {}개, 그 밖의 큰 소리 {}개{}".format(
        sum(len(x["speech"]) for x in heard), sum(len(x["events"]) for x in heard), sum(len(sound.other_bursts(x)) for x in heard),
        f" ({sound.listener()[0]} 받아쓰기)" if any(x["heard"] for x in heard) else " (받아쓰기 없음: ELEVENLABS_API_KEY나 OPENAI_API_KEY가 없어요)"))


def sounds_of(cfg):
    return read_json(cfg, "sound.json") or {}


def revise(feedback, current):
    return fill("revise.txt", feedback=feedback, current=current)


def record(cfg, step, meta, resumed=False):
    # claude -p는 --resume 하면 대화 전체 누적 비용을 준다. 이번 호출 비용은 이전 누적값을 빼서 구한다.
    prev = cfg["cost"].get(step, {})
    meta["total"] = meta["cost"]
    if resumed and prev.get("session") == meta["session"]:
        meta["cost"] = round(max(0.0, meta["total"] - prev.get("total", prev.get("cost", 0))), 6)
    cfg["cost"][step] = meta
    cfg.setdefault("session", {})[step] = meta["session"]
    cfg["spent"] = round(cfg.get("spent", 0) + meta["cost"], 4)


def project_subs(cfg):
    """편집 프로젝트의 자막 트랙(사용자가 FilmCraft에서 직접 고쳤을 수 있다)을 subs 형식으로."""
    d = json.loads(fc.call(["exec", "captions.list"], project=project_file(cfg)))
    caps = [c for t in d.get("tracks", []) for c in t.get("captions", [])]
    project = json.loads(project_file(cfg).read_text(encoding="utf-8"))
    for clip, params in timeline.positioned_captions(timeline.active_sequence(project)):
        caps.append({"start": clip["start"], "end": clip["start"] + clip["duration"], "text": params["text"]["value"]["Text"]})
    return [{"t0": round(c["start"] / fc.TICKS, 2), "t1": round(c["end"] / fc.TICKS, 2), "text": c["text"]} for c in sorted(caps, key=lambda c: c["start"])]


def subs_now(cfg):
    if cfg.get("manual") and project_file(cfg).exists():
        cur = {"subs": project_subs(cfg)}
        return "사용자가 편집 화면에서 직접 고친 자막입니다. 이것을 기준으로 고치세요.\n```json\n" + json.dumps(cur, ensure_ascii=False, indent=1) + "\n```"
    return now(cfg, "subs.json")


def now(cfg, name):
    data = read_json(cfg, name)
    return f"```json\n{json.dumps(data, ensure_ascii=False, indent=1)}\n```" if data else "(아직 없음)"


def plan_prompt(cfg, d):
    idx = json.loads((d / "index.json").read_text())
    copy_texts(cfg, d)
    look_rule = looks.prompt_rule() if cfg.get("look_auto") else ""
    sound_rule = sound.PLAN_RULE if (d / "sound.txt").exists() else ""
    return fill("plan.txt", situation=cfg["situation"], sheets=describe(idx), length=cfg["length"],
                cut_rule=CUT_RULES[cfg["cut"]], look_rule=look_rule, sound_rule=sound_rule)


def quick_supported(cfg):
    model = cfg.get("model")
    return (cfg.get("preset") == "roblox_ko" and cfg.get("lang", "ko") == "ko"
            and isinstance(model, str) and model.startswith("codex:") and cfg.get("connection_selected", True) is True)


def cmd_quick(cfg):
    """새 프로젝트에서 딱 한 번 요청한다. 실패하면 호출자가 기존 단계별 편집을 진행한다."""
    w = wdir(cfg)
    if not quick_supported(cfg):
        raise RuntimeError("빠른 편집에는 한국어 로블록스 프리셋과 Codex 연결이 필요해요.")
    if any((w / filename).exists() for filename in ("edit.fcproj", "plan.json", "subs.json", "caption.txt", "final.mp4")):
        raise RuntimeError("기존 편집을 보호하려면 새 프로젝트에서 시작하세요.")

    d = w / "plan"
    sounds = sounds_of(cfg)
    rules = cfg["checks"]["subs"]
    prompt = plan_prompt(cfg, d) + "\n" + fill(
        "edit_ko.txt", shape=caption_shape(cfg), coverage=f"{rules['min_coverage'] * 100:g}", gap=f"{rules['max_gap']:g}")
    if sounds:
        # 빠른 편집에는 완성본 시트가 없으므로 원본의 소리 시각을 전달한다.
        prompt += "\n자막을 쓸 때도 원본에서 들린 말을 반영하고, 선택한 구간에 맞게 시각을 옮기세요."
        prompt += "\n[sound.txt]\n" + sound.describe_sources(sounds)
    (d / "prompt.txt").write_text(prompt, encoding="utf-8")
    durations = [fc.probe(v)["duration"] for v in cfg["videos"]]
    data, meta = ai.ask(prompt, d, cfg["model"], effort=cfg.get("effort") or None, output_schema=single_pass.schema())
    plan, subs = single_pass.validate(data, cfg, durations, presets.load_scenes(w), sounds)
    meta["attempts"] = 1
    updated = {**cfg, "look": plan["look"], "cost": dict(cfg["cost"]), "session": dict(cfg.get("session", {}))}
    record(updated, "edit", meta)

    # 검사와 파일 준비가 모두 끝나야 다음 단계가 컷과 자막을 읽을 수 있다.
    with TemporaryDirectory(prefix=".quick-", dir=w) as folder:
        temp = Path(folder)
        for filename, content in (("plan.json", plan), ("subs.json", subs), ("project.json", updated)):
            (temp / filename).write_text(json.dumps(content, ensure_ascii=False, indent=1), encoding="utf-8")
        if subs["caption"].strip():
            (temp / "caption.txt").write_text(subs["caption"].strip() + "\n", encoding="utf-8")
        for filename in ("plan.json", "subs.json", "caption.txt", "project.json"):
            if (temp / filename).exists():
                (temp / filename).replace(w / filename)
    cfg.update(updated)
    return plan, subs


def cmd_plan(cfg, feedback=None):
    from . import demo
    if demo.needs_connection(cfg):
        raise RuntimeError("먼저 AI 연결을 선택해 주세요.")
    d = wdir(cfg) / "plan"
    sess = cfg.get("session", {}).get("plan") if feedback else None
    if sess:
        prompt = revise(feedback, now(cfg, "plan.json"))
    else:
        prompt = plan_prompt(cfg, d)
        if feedback:
            prompt += "\n\n" + revise(feedback, now(cfg, "plan.json"))
    selected = cfg.get("editing_format")
    if selected:
        prompt += f'\n\n[사용자가 선택한 편집 형식] {selected} ({presets.EN_FORMATS[selected]["label"]}). 이 형식의 규칙을 적용하고 JSON의 "format"을 "{selected}"로 고정하세요.'
    (d / ("prompt_revise.txt" if feedback else "prompt.txt")).write_text(prompt, encoding="utf-8")
    kwargs = {"resume": sess}
    if cfg.get("effort"):
        kwargs["effort"] = cfg["effort"]
    plan, meta = ai.ask(prompt, d, cfg["model"], **kwargs)
    durations = [fc.probe(v)["duration"] for v in cfg["videos"]]
    plan["cuts"] = timeline.clamp(plan.get("cuts", []), durations)
    if not plan["cuts"]:
        raise RuntimeError("AI가 쓸 구간을 고르지 못했습니다")
    plan, meta = presets.after_plan(cfg, plan, meta, prompt, d, durations)
    if selected and plan.get("format") != selected:
        raise RuntimeError("AI가 선택한 편집 형식을 지키지 못했어요. 같은 형식으로 다시 요청해 주세요.")
    plan["cuts"], moved = sound.snap_cuts(plan["cuts"], sounds_of(cfg), durations)
    if moved:
        print(f"  소리에 맞춰 컷 경계 {moved}곳을 옮김")
    if cfg.get("look_auto") and plan.get("look") in looks.names():
        cfg["look"] = plan["look"]
    (wdir(cfg) / "plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=1), encoding="utf-8")
    record(cfg, "plan", meta, resumed=bool(sess))
    save(cfg)
    total = sum(c["t1"] - c["t0"] for c in plan["cuts"])
    print(f"1단계: 컷 {len(plan['cuts'])}개, {total:.1f}초, {meta['seconds']:.0f}초 걸림, 자막 스타일 {looks.label(cfg.get('look'))}")
    for c in plan["cuts"]:
        print(f"  v{c['src']} {c['t0']:>6.1f}~{c['t1']:>6.1f}  {c.get('scene', '')}")
    return plan


def cmd_build(cfg, with_subs=True):
    """FilmCraft 프로젝트를 plan.json(+ subs.json)으로 새로 만든다."""
    plan = read_json(cfg, "plan.json")
    subs = (read_json(cfg, "subs.json") or {}).get("subs") if with_subs else None
    duration = timeline.build(
        project_file(cfg), cfg["videos"], plan["cuts"], cfg["layout"], subs, cfg.get("caption"), proxy_paths(cfg),
        cfg.get("frame", "blur"), caption_overrides(cfg), cfg.get("lang", "ko"), cfg.get("pop"), cfg.get("box"),
    )
    cfg["duration"] = duration
    cfg.pop("manual", None)  # 새로 만들었으니 편집 화면에서 손댄 내용은 없다
    cfg["subs_current"] = subs is not None
    if not with_subs:
        cfg.get("session", {}).pop("subs", None)  # 컷이 바뀌면 자막 대화는 새로 시작
    save(cfg)
    print(f"편집 프로젝트: {project_file(cfg)} ({duration:.1f}초, 자막 {len(subs or [])}개)")


def proxy_paths(cfg):
    d = wdir(cfg) / "proxy"
    return [d / f"{i}_{Path(v).stem}_proxy.mp4" for i, v in enumerate(cfg["videos"])]


def cmd_proxy(cfg):
    """편집 화면용 프록시를 만들고, 편집 프로젝트가 있으면 붙인다."""
    for v, p in zip(cfg["videos"], proxy_paths(cfg)):
        if not p.exists():
            fc.make_proxy(v, p)
            print(f"프록시: {p.name}")
    if project_file(cfg).exists():
        timeline.attach_proxies(project_file(cfg), proxy_paths(cfg))


def cmd_cut(cfg):
    cmd_build(cfg, with_subs=False)


def cmd_subs(cfg, feedback=None):
    from . import demo
    if demo.needs_connection(cfg):
        raise RuntimeError("먼저 AI 연결을 선택해 주세요.")
    w = wdir(cfg)
    d = w / "subs"
    sess = cfg.get("session", {}).get("subs") if feedback else None
    if not project_file(cfg).exists():
        cmd_build(cfg, with_subs=False)
        cfg = load(cfg["name"])
    cfg["duration"] = timeline.duration(project_file(cfg))  # 편집 화면에서 길이가 바뀌었을 수 있다
    if sess:
        prompt = revise(feedback, subs_now(cfg))
    else:
        idx = project_sheets(project_file(cfg), d)  # 자막은 입히지 않고 뽑는다
        copy_texts(cfg, d)
        shutil.copyfile(w / "plan.json", d / "plan.json")
        sound_rule = ""
        sounds = sounds_of(cfg)
        if sounds and not cfg.get("manual"):  # 편집 화면에서 컷을 손댔으면 plan.json의 컷과 완성본이 달라 시각을 못 옮긴다
            heard = sound.on_timeline((read_json(cfg, "plan.json") or {}).get("cuts", []), sounds)
            (d / "sound.txt").write_text(sound.describe_timeline(heard), encoding="utf-8")
            sound_rule = sound.SUBS_RULE
        prompt = fill("subs.txt", situation=cfg["situation"], duration=f"{cfg['duration']:.1f}", sheets=describe(idx), shape=caption_shape(cfg), sound_rule=sound_rule)
        if feedback:
            prompt += "\n\n" + revise(feedback, subs_now(cfg))
    selected = cfg.get("editing_format")
    if selected:
        prompt += f'\n\n[사용자가 선택한 편집 형식] {selected}의 자막 규칙을 적용하고 JSON의 "format"을 "{selected}"로 고정하세요.'
    (d / ("prompt_revise.txt" if feedback else "prompt.txt")).write_text(prompt, encoding="utf-8")
    kwargs = {"resume": sess}
    if cfg.get("effort"):
        kwargs["effort"] = cfg["effort"]
    subs, meta = ai.ask(prompt, d, cfg["model"], **kwargs)
    if not isinstance(subs.get("subs"), list):
        raise RuntimeError("AI 응답에 subs 목록이 없습니다")
    if selected and subs.get("format") != selected:
        raise RuntimeError("AI가 선택한 편집 형식의 자막을 만들지 못했어요. 같은 형식으로 다시 요청해 주세요.")
    end = cfg["duration"]
    subs["subs"] = [s for s in subs["subs"] if float(s["t0"]) < end and str(s.get("text", "")).strip()]
    for s in subs["subs"]:
        s["t1"] = min(float(s["t1"]), end)
    subs, meta = presets.after_subs(cfg, subs, meta, prompt, d)
    (w / "subs.json").write_text(json.dumps(subs, ensure_ascii=False, indent=1), encoding="utf-8")
    record(cfg, "subs", meta, resumed=bool(sess))
    save(cfg)
    print(f"2단계: 자막 {len(subs['subs'])}개, {meta['seconds']:.0f}초 걸림")
    for s in subs["subs"]:
        print(f"  {float(s['t0']):>5.1f}~{float(s['t1']):>5.1f}  {s.get('role', 'body'):<8} {s['text'].replace(chr(10), ' / ')}")
    cmd_apply_subs(load(cfg["name"]))
    return subs


def caption_overrides(cfg):
    """역할별 자막 모양 = 자막 스타일 묶음(폰트) 위에 프리셋 모양(크기·자리)."""
    return looks.merge(cfg.get("look"), cfg.get("captions"))


def caption_shape(cfg):
    """자막 프롬프트의 [자막 모양] 설명. 프리셋이 역할을 쓰면 역할별 트랙 모양을 알려 준다."""
    styles = timeline.role_styles(None, cfg.get("caption"), caption_overrides(cfg))
    if not cfg.get("preset"):
        return f" - 자리: 화면 아래쪽 가운데. 한 줄에 공백 포함 {timeline.line_chars(styles['body'], cfg.get('lang', 'ko'))}자 이내"
    where = {"top": "위쪽", "middle": "가운데", "bottom": "아래쪽"}
    lines = ["자막마다 \"role\"을 넣으세요. 역할마다 모양과 자리가 정해져 있습니다(편집 화면의 자막 트랙 하나씩):"]
    for role, desc in (("title", "제목"), ("body", "본문"), ("reaction", "반응"), ("label", "라벨")):
        st = styles[role]
        lines.append(f" - {role}({desc}): 화면 {where.get(st['anchor'], st['anchor'])}, 한 줄에 공백 포함 {timeline.line_chars(st, cfg.get('lang', 'ko'))}자 이내")
    lines.append("같은 역할 자막끼리는 시간이 겹치면 안 됩니다(역할이 다르면 겹쳐도 됩니다). 규칙 파일의 y·size·색·효과·[[ ]] 지시는 무시하세요(모양은 고정).")
    return "\n".join(lines)


def cmd_apply_subs(cfg):
    """subs.json을 편집 프로젝트의 자막 트랙으로 넣는다(컷은 그대로)."""
    subs = (read_json(cfg, "subs.json") or {}).get("subs") or []
    fit = cfg["videos"][0] if cfg["layout"] == "fit" else None
    timeline.set_captions(project_file(cfg), subs, fit, cfg.get("caption"), caption_overrides(cfg), cfg.get("lang", "ko"), cfg.get("pop"))
    cfg["subs_current"] = True
    save(cfg)
    print(f"자막 {len(subs)}개를 편집 프로젝트에 넣음")


def cmd_narrate(cfg, voice=None):
    """내레이션을 넣고 다시 렌더한다. 한국어 프리셋은 타입캐스트, 영어 프리셋은 일레븐랩스."""
    if cfg.get("lang", "ko") == "ko":
        return narrate_ko(cfg, voice or os.environ.get("SCENEIT_KO_VOICE") or "jessica")
    return narrate_en(cfg, voice or "adam")


def narrate_ko(cfg, voice):
    """본문 자막을 한 줄씩 읽혀 그 자막이 뜨는 자리에 놓고, 자막 시간을 말하는 구간에 맞춘다.
    목소리는 일레븐랩스 이름(기본 jessica)이나 타입캐스트 이름(필재). 환경변수 SCENEIT_KO_VOICE로 바꾼다."""
    from . import narrate

    data = read_json(cfg, "subs.json") or {}
    duration = cfg.get("duration") or timeline.duration(project_file(cfg))
    lines = sorted((s for s in data.get("subs", []) if (s.get("role") or "body") == "body" and narrate.speakable(s.get("text"))), key=lambda s: float(s["t0"]))
    if not lines:
        raise SystemExit("읽을 본문 자막이 없어요.")
    d = wdir(cfg) / "narration"
    shutil.rmtree(d, ignore_errors=True)
    d.mkdir(parents=True)
    made = [narrate.synth_line(" ".join(str(s["text"]).split()), d / f"{i:02d}", voice) for i, s in enumerate(lines)]
    lengths = [n for _, n in made]
    placed = narrate.lay_out(lines, lengths, duration)
    clips = [(path, t) for (path, _), (_, t) in zip(made, placed) if t is not None]
    dropped = [s for s, t in placed if t is None]
    data["narration"] = {"voice": voice, "lines": len(clips), "seconds": round(sum(n for n, (_, t) in zip(lengths, placed) if t is not None), 2)}
    (wdir(cfg) / "subs.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    cmd_apply_subs(cfg)
    timeline.set_narration(project_file(cfg), clips)
    print(f"내레이션 {len(clips)}줄({voice}), 말한 시간 {data['narration']['seconds']:.1f}초" + (f" — 영상 끝을 넘어서 {len(dropped)}줄은 읽지 않음" if dropped else ""))
    cmd_render(cfg)


def narrate_en(cfg, voice):
    """대본(subs.json의 script)을 일레븐랩스 목소리로 읽혀 올리고, 본문 카드를 말하는 시각에 맞춘 뒤 다시 렌더한다."""
    from . import narrate

    data = read_json(cfg, "subs.json") or {}
    script = " ".join(str(data.get("script") or "").split())
    if not script:
        raise SystemExit("subs.json에 대본(script)이 없어요. 대본이 있는 형식(intro, story)에서만 내레이션을 넣습니다.")
    duration = cfg.get("duration") or timeline.duration(project_file(cfg))
    out = wdir(cfg) / "narration.mp3"
    words = narrate.synth(script, out, voice)
    spoken = words[-1][1]
    if spoken > duration - 0.1:  # 영상보다 길면 한 번만 더 빠르게 읽힌다(일레븐랩스 속도 한도 1.2배)
        speed = min(1.2, spoken / (duration - 0.3))
        print(f"  내레이션 {spoken:.1f}초가 영상 {duration:.1f}초보다 길어서 {speed:.2f}배속으로 다시 읽힙니다")
        words = narrate.synth(script, out, voice, speed)
        spoken = words[-1][1]
    fit = 1.0
    if spoken > duration - 0.15:  # 그래도 넘치면 편집 프로젝트에서 음높이를 지킨 채 조금 더 빠르게(최대 12%)
        fit = min(1.12, spoken / (duration - 0.25))
        words = [(a / fit, b / fit, w) for a, b, w in words]
        spoken /= fit
    roles = tuple((cfg.get("pop") or {}).get("roles") or ["body"])
    n = narrate.retime(data["subs"], words, duration, roles)
    data["subs"] = [s for s in data["subs"] if str(s.get("text", "")).strip()]
    titles = [s for s in data["subs"] if s.get("role") == "title"]
    cards = [s for s in data["subs"] if (s.get("role") or "body") in roles]
    if len(titles) == 2 and cards:  # "GAME NAME:" → "GAME NAME: 이름": 이름을 말하는 마지막 카드에서 바뀐다
        titles[0]["t1"] = titles[1]["t0"] = cards[-1]["t0"]
    data["narration"] = {"voice": voice, "seconds": round(spoken, 2), "words": len(words)}
    (wdir(cfg) / "subs.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    cmd_apply_subs(cfg)
    timeline.set_narration(project_file(cfg), out, fit)
    print(f"내레이션 {spoken:.1f}초({voice}), 카드 {n}장을 말하는 시각에 맞춤" + (" — 영상보다 길어서 끝이 잘려요" if spoken > duration else ""))
    cmd_render(cfg)


def cmd_preview(cfg):
    out = wdir(cfg) / "preview.mp4"
    fc.export_video(project_file(cfg), out, preview=True)
    print(f"미리보기: {out}")


def cmd_render(cfg):
    out = wdir(cfg) / "final.mp4"
    with TemporaryDirectory(prefix=".render-", dir=out.parent) as folder:
        draft = Path(folder) / out.name
        fc.export_video(project_file(cfg), draft)
        draft.replace(out)
    print(f"완성: {out}")


STEPS = {"prep": cmd_prep, "plan": cmd_plan, "cut": cmd_cut, "subs": cmd_subs, "render": cmd_render}
EXTRA = {"build": cmd_build, "captions": cmd_apply_subs, "preview": cmd_preview, "proxy": cmd_proxy, "narrate": cmd_narrate}


def main():
    ap = argparse.ArgumentParser(prog="python -m sceneit_fc.run")
    sp = ap.add_subparsers(dest="cmd", required=True)
    for name in ("new", "all"):
        p = sp.add_parser(name)
        p.add_argument("name")
        p.add_argument("--video", action="append", required=True)
        p.add_argument("--situation", required=True)
        p.add_argument("--preset", choices=presets.names(), help="말투·규칙·기본값 묶음 (예: roblox_ko, roblox_en)")
        p.add_argument("--editing-format", choices=["auto", *presets.EN_FORMATS], default="auto", help="영어 로블록스 프리셋의 편집 형식")
        p.add_argument("--style")
        p.add_argument("--rules")
        p.add_argument("--cut", choices=list(CUT_RULES), help="기본 minimal (프리셋이 있으면 프리셋 값)")
        p.add_argument("--layout", choices=["auto", "cover", "fit"], default="auto")
        p.add_argument("--length", help="목표 길이(초), 예: 20~30. 기본 15~30 (프리셋이 있으면 프리셋 값)")
        p.add_argument("--model", default="")
        p.add_argument("--effort", choices=["low", "medium", "high", "xhigh"], help="Codex 모델의 추론 수준")
        p.add_argument("--look", choices=["auto", "basic", *looks.names()], default="auto", help="자막 스타일 묶음. auto면 Claude가 컷을 고를 때 고름")
        if name == "all":
            p.add_argument("--no-render", action="store_true")
    for step in [*STEPS, *EXTRA]:
        p = sp.add_parser(step)
        p.add_argument("name")
    a = ap.parse_args()
    if a.cmd in ("new", "all"):
        if a.effort and not a.model.startswith("codex:"):
            ap.error("--effort는 codex: 모델에서만 사용할 수 있어요")
        if a.editing_format != "auto" and a.preset != "roblox_en":
            ap.error("--editing-format은 roblox_en 프리셋에서 사용할 수 있어요")
        cfg = cmd_new(a)
        if a.cmd == "all":
            for step in STEPS:
                if step == "render" and a.no_render:
                    break
                STEPS[step](cfg)
                cfg = load(a.name)
        return
    {**STEPS, **EXTRA}[a.cmd](load(a.name))


if __name__ == "__main__":
    main()
