"""내장 프리셋: 말투(style) + 규칙(rules) + 기본값 + 자막 트랙 모양 + 자동 검사.

roblox_ko와 roblox_en은 한국어·영어 로블록스 릴스 조사 결과를 반영한다.
검사에 걸리면 문제 목록을 붙여 선택한 모델에 한 번 다시 만들게 하고, 문제가 더 적은 쪽을 쓴다.
"""
import json
from pathlib import Path

from . import ai
from .checks import check_cuts, check_subs, close_gaps
from .scenes import scene_changes
from .timeline import clamp

DIR = Path(__file__).resolve().parent / "presets"
MAX_LISTED = 300
ROBLOX_PRESETS = ("roblox_ko", "roblox_en")
ROBLOX_FORMATS = {
    "intro": {"label": "게임 소개", "length": "14~36",
              "guide": "게임에서 무엇을 하고 어떤 규칙이나 재미가 있는지 보여 준다. 보통의 플레이 영상에서 소개할 거리가 있을 때 쓴다."},
    "moment": {"label": "한 장면", "length": "6~25",
               "guide": "웃기거나 인상적인 플레이, 밈, POV, ASMR, 쇼케이스에서 중심 장면 하나와 그 결과를 살린다."},
    "cards": {"label": "단계·비교·목록", "length": "8~30",
              "guide": "공략이나 팁은 따라 할 단계 순서로, 비교나 목록은 대상별 순서로 보여 준다."},
    "note": {"label": "제작자 메시지", "length": "15~35",
             "guide": "상황 줄에 적힌 공지, 근황, 제작자가 전하고 싶은 말을 중심에 두고 플레이는 그 메시지를 뒷받침한다."},
    "story": {"label": "1인칭 이야기", "length": "60~130",
              "guide": "설정 → 사건 → 고비 → 결말을 1인칭으로 들려준다. 자동 선택에서는 사용자가 창작 이야기를 요청했을 때만 고른다."},
}


def format_options(preset):
    return ROBLOX_FORMATS if preset in ROBLOX_PRESETS else {}


def valid_format(value):
    return isinstance(value, str) and value in ROBLOX_FORMATS


def format_prompt(cfg, selected):
    options = format_options(cfg.get("preset"))
    if not options:
        return ""
    if selected:
        item = options[selected]
        guide = f'선택된 형식은 "{selected}" ({item["label"]})입니다. {item["guide"]}'
        output = f'이 형식을 적용하고 출력 JSON의 "format"은 "{selected}"로 고정하세요.'
    else:
        guide = "\n".join(f'- "{key}" ({item["label"]}): {item["guide"]}' for key, item in options.items())
        output = '원본과 상황에 맞는 형식 하나를 골라 출력 JSON의 "format"에 키를 적으세요.'
    return ("\n\n[공통 로블록스 편집 형식]\n" + guide + "\n" + output
            + "\n형식과 영상 구성은 이 기준을 따르세요. 언어별 규칙은 선택된 형식의 자막 표현과 밀도에 적용하세요.")


def names():
    return sorted(p.name for p in DIR.iterdir() if (p / "preset.json").exists())


def load(name):
    if not name:
        return {}
    d = DIR / name
    if not (d / "preset.json").exists():
        raise SystemExit(f"프리셋 없음: {name} (있는 것: {', '.join(names())})")
    meta = json.loads((d / "preset.json").read_text(encoding="utf-8"))
    return {**meta, "name": name, "style": str(d / "style.md"), "rules": str(d / "rules.md")}


def feedback(problems, previous=None):
    text = "[자동 검사 결과] 방금 출력이 아래 규칙을 어겼습니다. 고쳐서 같은 형식의 JSON 전체를 다시 출력하세요.\n" + "\n".join(f"- {p}" for p in problems)
    if previous is not None:
        shown = {k: v for k, v in previous.items() if k != "checks"}
        text += "\n[방금 출력]\n```json\n" + json.dumps(shown, ensure_ascii=False) + "\n```"
    return text


def retry_ask(cfg, problems, previous, meta, prompt, d):
    """검사에 걸렸을 때 한 번 더 묻는다. 같은 대화를 이어 갈 수 있으면 문제 목록만 보내고(시트를 다시 읽지 않음),
    아니면 처음 프롬프트에 붙여 새로 묻는다. 실패하면 (None, 원래 meta)."""
    sess = meta.get("session")
    kwargs = {"effort": cfg["effort"]} if cfg.get("effort") else {}
    try:
        if sess:
            data, m2 = ai.ask(feedback(problems), d, cfg["model"], resume=sess, **kwargs)
        else:
            data, m2 = ai.ask(prompt + "\n\n" + feedback(problems, previous), d, cfg["model"], **kwargs)
    except RuntimeError as e:
        print(f"  다시 만들기 실패, 처음 결과를 씁니다: {e}")
        return None, meta
    if not sess or m2.get("session") != sess:
        # 새 대화면 비용이 누적되지 않으니 직접 더한다(같은 대화를 이어 가면 claude -p가 누적 비용을 준다)
        m2 = {**m2, "cost": round(meta.get("cost", 0) + m2.get("cost", 0), 6)}
    return data, m2


def load_scenes(w):
    p = Path(w) / "scenes.json"
    return {int(k): v for k, v in json.loads(p.read_text()).items()} if p.exists() else {}


def after_prep(cfg, w):
    """장면 전환 리듬을 쓰는 설정이면 원본의 장면 전환 시각을 재서 scenes.json과 plan/scenes.txt로 남긴다."""
    if cfg.get("cut") != "rhythm" and not cfg.get("checks", {}).get("rhythm"):
        return
    w = Path(w)
    scenes = {i: scene_changes(v) for i, v in enumerate(cfg["videos"])}
    (w / "scenes.json").write_text(json.dumps(scenes))
    lines = ["원본 안에서 화면이 크게 바뀌는 시각(초)입니다. 컷 경계와 똑같이 장면 전환으로 셉니다."]
    for i, ts in scenes.items():
        shown = ", ".join(f"{t:.1f}" for t in ts[:MAX_LISTED]) or "없음"
        lines.append(f"- v{i} ({len(ts)}개): {shown}" + (" …" if len(ts) > MAX_LISTED else ""))
    (w / "plan" / "scenes.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("원본 장면 전환: " + ", ".join(f"v{i} {len(ts)}개" for i, ts in scenes.items()))


def after_plan(cfg, plan, meta, prompt, d, durations):
    """1단계 결과(컷 목록) 검사. 돌려주는 meta는 다시 물었으면 그 호출의 것(비용·대화 id 포함)."""
    rules = cfg.get("checks") or {}
    if not rules:
        return plan, meta
    scenes = load_scenes(Path(d).parent)
    problems, m = check_cuts(plan["cuts"], scenes, cfg["length"], rules)
    chosen = cfg.get("editing_format")
    shared = bool(format_options(cfg.get("preset")))
    current = plan.get("format")
    valid = current == chosen if chosen else not shared or valid_format(current)
    if not valid and chosen:
        problems.append(f'사용자가 고른 형식을 적용하고 "format"에 "{chosen}"을 넣으세요.')
    elif not valid:
        problems.append('공통 편집 형식 중 하나를 골라 "format"에 적으세요.')
    retried = False
    if problems:
        print("  검사에 걸림: " + " / ".join(problems))
        retry, meta = retry_ask(cfg, problems, plan, meta, prompt, d)
        retry = retry or {}
        cuts = clamp([c for c in retry.get("cuts", []) if 0 <= int(c.get("src", 0)) < len(durations)], durations)
        retried = True
        retry_format = retry.get("format")
        match = retry_format == chosen if chosen else not shared or valid_format(retry_format)
        if cuts and match:
            p2, m2 = check_cuts(cuts, scenes, cfg["length"], rules)
            if not valid or len(p2) <= len(problems):
                plan, problems, m = {**retry, "cuts": cuts}, p2, m2
    plan["checks"] = {"metrics": m, "problems": problems, "retried": retried}
    line = f"  검사: 길이 {m['total']:.1f}초"
    if rules.get("rhythm"):
        line += f", 장면 전환 {m['transitions']}번(10초당 {m['per10s']}), 가장 긴 무전환 {m['longest'][1] - m['longest'][0]:.1f}초"
    print(line + (" — 통과" if not problems else f" — 남은 문제 {len(problems)}개"))
    return plan, meta


def after_subs(cfg, subs, meta, prompt, d):
    """2단계 결과(자막) 검사와 설명란 저장. 돌려주는 meta는 다시 물었으면 그 호출의 것."""
    rules = cfg.get("checks") or {}
    selected = subs.get("format") if format_options(cfg.get("preset")) else None
    sparse = selected in ("moment", "note")
    if sparse:
        rules = {**rules, "subs": None, "title_check": rules.get("title_check") and any(
            subtitle.get("role") == "title" for subtitle in subs["subs"]
        )}
    duration = cfg.get("duration") or cfg["cut_info"]["duration"]
    if rules.get("subs") or rules.get("title_check"):
        limit = (rules.get("subs") or {}).get("close_gap", 1.0)
        if rules.get("subs"):
            close_gaps(subs.get("subs", []), duration, limit)
        problems, m = check_subs(subs, duration, rules)
        retried = False
        if problems:
            print("  검사에 걸림: " + " / ".join(problems))
            retry, meta = retry_ask(cfg, problems, subs, meta, prompt, d)
            retry = retry or {}
            retried = True
            if isinstance(retry.get("subs"), list) and retry["subs"] and (not selected or retry.get("format") == selected):
                if rules.get("subs"):
                    close_gaps(retry["subs"], duration, limit)
                p2, m2 = check_subs(retry, duration, rules)
                if len(p2) <= len(problems):
                    subs, problems, m = retry, p2, m2
        subs["checks"] = {"metrics": m, "problems": problems, "retried": retried}
        line = "  검사:"
        if "coverage" in m:
            line += f" 본문 자막 {m['coverage']:.0%}, 3초 넘는 빈 구간 {len(m['holes'])}개"
        elif subs.get("showcase"):
            line += " 쇼케이스라 자막 비율 검사는 건너뜀"
        print(line + (" — 통과" if not problems else f" — 남은 문제 {len(problems)}개: " + " / ".join(problems)))
    caption = str(subs.get("caption") or "").strip()
    if caption:
        (Path(d).parent / "caption.txt").write_text(caption + "\n", encoding="utf-8")
        print("  설명란: " + caption.replace("\n", " / "))
    return subs, meta
