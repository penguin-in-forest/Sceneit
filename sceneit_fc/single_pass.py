"""한국어 빠른 편집에서 함께 생성한 컷과 자막을 기존 편집 자료로 분리한다."""
import math

from . import checks, looks, sound, timeline


def schema():
    # plan.txt의 소재 선정과 스크립트를 유지하고, 같은 응답으로 최종 자막까지 받는다.
    def obj(**props):
        return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}

    def rows(**props):
        return {"type": "array", "items": obj(**props)}

    text = {"type": "string"}
    number = {"type": "number"}
    source = {"type": "integer"}
    return obj(
        reply=text, situation=text,
        material=rows(src=source, t=number, what=text, why_watch=text, use={"type": "boolean"}),
        script=rows(scene=text, what=text, tempo=text, sub=text),
        cuts=rows(src=source, t0=number, t1=number, scene=text, why=text),
        dropped=rows(src=source, t0=number, t1=number, why=text),
        look={"type": "string", "enum": looks.names()}, look_why=text,
        title=text, title_check=obj(대상=text, 상황=text, 이유=text),
        counterpart={"type": ["string", "null"]}, showcase={"type": "boolean"},
        subs=rows(role={"type": "string", "enum": ["body", "reaction", "label"]},
                  t0=number, t1=number, text=text, why=text),
        caption=text,
    )


def interval(row, end):
    a, b = row["t0"], row["t1"]
    return (all(type(n) in (int, float) and math.isfinite(n) for n in (a, b))
            and 0 <= a < b <= end and round(b * timeline.FPS) > round(a * timeline.FPS))


def validate(data, cfg, durations, scenes, sounds):
    """컷은 원본 시각, 자막은 완성본 시각이다. 하나라도 맞지 않으면 둘 다 쓰지 않는다."""
    cuts = data["cuts"]
    if not cuts or any(type(c["src"]) is not int or not 0 <= c["src"] < len(durations)
                       or not interval(c, durations[c["src"]]) or c["t1"] - c["t0"] < 0.2 for c in cuts):
        raise ValueError("원본 범위 안의 유효한 컷이 필요해요.")
    for item in data["material"]:
        src, t = item["src"], item["t"]
        if (type(src) is not int or not 0 <= src < len(durations)
                or type(t) not in (int, float) or not 0 <= t <= durations[src]
                or type(item["use"]) is not bool or not item["what"].strip()
                or not item["why_watch"].strip()):
            raise ValueError("소재 후보의 원본 시각과 선정 근거를 확인하세요.")
    if not data["script"] or not data["situation"].strip() or data["look"] not in looks.names():
        raise ValueError("편집 계획과 자막 스타일을 확인하세요.")

    # 컷을 옮기면 이미 생성한 자막이 밀린다. 이때는 단계별 편집으로 경계를 보정한 뒤 자막을 만든다.
    _, moved = sound.snap_cuts(cuts, sounds, durations)
    if moved:
        raise ValueError("말이나 효과음에 맞게 컷 경계를 조정해야 해요.")
    rules = cfg["checks"]
    cut_errors, cut_stats = checks.check_cuts(cuts, scenes, cfg["length"], rules)
    if cut_errors:
        raise ValueError(" / ".join(cut_errors))
    plan = {k: data[k] for k in ("reply", "situation", "material", "script", "cuts", "dropped", "look_why")}
    plan.update(look=data["look"] if cfg.get("look_auto") else cfg.get("look"),
                title=data["title"].strip(), checks={"metrics": cut_stats, "problems": [], "retried": False})

    # timeline.build와 같은 기준으로 각 컷을 프레임에 맞춘 다음 고정 제목의 끝을 정한다.
    frames = sum(round((c["t1"] - c["t0"]) * timeline.FPS) for c in cuts)
    return plan, validate_subs(data, frames / timeline.FPS, rules)


def validate_subs(data, end, rules):
    title = data["title"].strip()
    if not title:
        raise ValueError("상단 고정 제목을 채워 주세요.")
    items = [{"role": "title", "text": title, "t0": 0, "t1": end}]
    last = {}
    for sub in sorted(data["subs"], key=lambda s: s["t0"]):
        role = sub["role"]
        if (role not in timeline.ROLES or role == "title" or not sub["text"].strip()
                or not interval(sub, end) or sub["t0"] < last.get(role, 0)):
            raise ValueError("자막의 문구와 시간 범위, 같은 역할의 겹침을 확인하세요.")
        last[role] = sub["t1"]
        items.append(dict(sub))
    if type(data["showcase"]) is not bool:
        raise ValueError("쇼케이스 여부를 확인하세요.")
    if data["showcase"] and len(items) > 4:
        raise ValueError("쇼케이스는 고정 제목 외에 최대 세 줄만 허용해요.")
    subs = {k: data[k] for k in ("showcase", "title_check", "counterpart", "caption")}
    subs.update(subs=items, reply=data["reply"], story=data["situation"])
    if rules.get("subs"):
        checks.close_gaps(items, end, rules["subs"].get("close_gap", 1.0))
    errors, stats = checks.check_subs(subs, end, rules)
    if errors:
        raise ValueError(" / ".join(errors))
    subs["checks"] = {"metrics": stats, "problems": [], "retried": False}
    return subs
