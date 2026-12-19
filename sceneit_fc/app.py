# 채팅 편집 화면: 왼쪽 미리보기 영상, 오른쪽 채팅.
# 단계마다 결과를 보여 주고, 사용자가 확인하면 다음 단계로, 의견을 말하면 그 단계를 다시 돌린다.
#   cut  : 원본 보고 구간 고르기(plan) + FilmCraft 타임라인에 올리기
#   subs : 자막 쓰기 + 타임라인에 자막 트랙 넣기
#   done : 최종 렌더 끝
# 단계가 끝날 때마다 FilmCraft로 절반 크기 미리보기(preview.mp4)를 뽑아 왼쪽에 보여 준다.
import argparse
import json
import mimetypes
import threading
import time
import tempfile
import traceback
from pathlib import Path
from types import SimpleNamespace

import uvicorn
from fastapi import FastAPI, HTTPException, Query, Request
from pydantic import BaseModel, Field
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles

from . import caption_positions, connections, demo, fc, follow, looks, presets, preview as preview_cache, run, timeline, voiceover

WEB = run.PKG / "web"
FC_WEB = run.ROOT / "bin" / "filmcraft-web"  # FilmCraft 웹 빌드(왼쪽 편집 화면). scripts/get_filmcraft.py 가 받는다
mimetypes.add_type("application/wasm", ".wasm")
app = FastAPI()
app.include_router(connections.router)
app.mount("/examples", StaticFiles(directory=WEB / "examples"), name="examples")


@app.middleware("http")
async def local_requests(request: Request, call_next):
    # The editor can use local account credentials, so browser writes must come from this origin.
    if request.url.hostname not in {"localhost", "127.0.0.1", "::1"}:
        return Response(status_code=403)
    origin = request.headers.get("origin")
    if request.method not in {"GET", "HEAD"} and origin and origin != str(request.base_url).rstrip("/"):
        return Response(status_code=403)
    if request.url.path.endswith("/narration") and origin and origin != str(request.base_url).rstrip("/"):
        return Response(status_code=403)
    if request.method == "POST" and (request.url.path.startswith("/api/connections/") or request.url.path.endswith("/narration")):
        if request.headers.get("content-type", "").split(";")[0] != "application/json":
            return Response(status_code=415)
    return await call_next(request)


@app.post("/api/demo")
def open_demo():
    return {"name": demo.create()}

JOBS = {}
LOCK = threading.Lock()


def pdir(name):
    if not name or name != Path(name).name or name.startswith("."):
        raise HTTPException(400, "이름에 / 를 넣거나 . 으로 시작할 수 없어요")
    return run.WORK / name


def cfg_of(name):
    p = pdir(name) / "project.json"
    if not p.exists():
        raise HTTPException(404, f"프로젝트 없음: {name}")
    return json.loads(p.read_text(encoding="utf-8"))


def chat(name):
    p = pdir(name) / "chat.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else []


def post(name, role, text, **extra):
    with LOCK:
        msgs = chat(name)
        msgs.append({"role": role, "text": text, "t": time.time(), **extra})
        path = pdir(name) / "chat.json"
        with tempfile.TemporaryDirectory(dir=path.parent) as folder:
            temp = Path(folder) / path.name
            temp.write_text(json.dumps(msgs, ensure_ascii=False, indent=1), encoding="utf-8")
            temp.replace(path)


def set_stage(name, stage, bump=False):
    cfg = run.load(name)
    cfg["stage"] = stage
    if bump:
        cfg["rev"] = cfg.get("rev", 0) + 1
    run.save(cfg)
    return cfg


def progress(name, text):
    JOBS[name]["progress"] = text


def start(name, fn, *args):
    with LOCK:
        if name in JOBS:
            raise HTTPException(409, "아직 작업 중이에요")
        # 저장된 단계는 작업 성공 시에만 바꾸고, 진행 표시만 먼저 갱신한다.
        step = {job_cut: "cut", job_subs: "subs", job_render: "render", job_narrate: "subs"}.get(fn)
        JOBS[name] = {"progress": "준비 중", "since": time.time(), "step": step}

    def work():
        try:
            fn(name, *args)
        except (Exception, SystemExit) as e:
            if fn is job_narrate:
                # Never put provider errors, submitted text or credentials into a project.
                message = str(e) if isinstance(e, voiceover.VoiceError) else "내레이션을 만들지 못했어요. API 키와 잔여 사용량, 자막 내용을 확인해 주세요."
                post(name, "error", message)
                return
            traceback.print_exc()
            if fn is job_render:
                post(name, "error", f"MP4 저장에 실패했어요. 저장된 컷과 자막으로 다시 시도할 수 있어요. ({e})", kind="render_failed")
            else:
                post(name, "error", f"오류가 났어요: {e}")
        finally:
            JOBS.pop(name, None)

    threading.Thread(target=work, daemon=True).start()


def spent(cfg, step):
    m = cfg["cost"].get(step, {})
    return {"cost": m.get("cost", 0), "seconds": m.get("seconds", 0)}


def warn_manual(name):
    if run.load(name).get("manual"):
        post(name, "note", "컷을 새로 고르면 편집 화면에서 직접 고친 내용은 사라져요.")


def proxies_missing(name):
    return FC_WEB.exists() and not all(p.exists() for p in run.proxy_paths(run.load(name)))


def make_proxies(name, box):
    try:
        cfg = run.load(name)
        for v, p in zip(cfg["videos"], run.proxy_paths(cfg)):
            if not p.exists():
                fc.make_proxy(v, p)
    except Exception as e:
        traceback.print_exc()
        box.append(e)


def try_quick(name):
    """Attempt once on an empty project. Keep source analysis for ordinary editing."""
    before = run.load(name)
    root = run.wdir(before)
    generated = [root / f for f in ("plan.json", "subs.json", "caption.txt", "edit.fcproj")]
    if before.get("rev") or any(p.exists() for p in [*generated, root / "final.mp4"]):
        raise RuntimeError("기존 편집을 보호하려면 새 프로젝트에서 시작하세요.")
    try:
        progress(name, "AI가 컷과 자막을 함께 만드는 중")
        _, subs = run.cmd_quick(run.load(name))
        progress(name, "FilmCraft 타임라인에 올리는 중")
        run.cmd_build(run.load(name))
        if not run.project_file(before).is_file():
            raise RuntimeError("편집 프로젝트가 없어요.")
    except (Exception, SystemExit):
        # Only remove new outputs of this attempt, never a saved timeline.
        for path in generated:
            path.unlink(missing_ok=True)
        run.save(before)
        progress(name, "기본 방식으로 컷을 다시 고르는 중")
        post(name, "note", "빠른 편집을 완료하지 못해 기본 방식으로 전환했어요. 컷을 확인한 뒤 자막을 만들 수 있어요.", kind="quick_fallback")
        return False
    cfg = set_stage(name, "subs", bump=True)
    post_subs(name, cfg, subs, "edit")
    return True


def job_cut(name, feedback=None, quick=False):
    # 편집 화면용 프록시는 Claude가 컷을 고르는 동안 옆에서 만든다
    box, proxy = [], None
    if proxies_missing(name):
        proxy = threading.Thread(target=make_proxies, args=(name, box), daemon=True)
        proxy.start()
    if not (run.WORK / name / "plan" / "index.json").exists():
        progress(name, "원본에서 0.5초마다 화면을 뽑는 중")
        run.cmd_prep(run.load(name))
    if not quick:
        progress(name, "의견 반영해서 컷 고치는 중" if feedback else "AI가 원본을 보고 쓸 구간을 고르는 중")
        plan = run.cmd_plan(run.load(name), feedback)
    if proxy:
        progress(name, "편집 화면용 가벼운 영상(프록시) 만드는 중")
        proxy.join()
        if box:
            post(name, "note", f"편집 화면용 프록시를 만들지 못했어요. 편집 화면이 느릴 수 있어요. ({box[0]})")
    if quick:
        if try_quick(name):
            return
        plan = run.cmd_plan(run.load(name))
    progress(name, "FilmCraft 타임라인에 올리는 중")
    run.cmd_cut(run.load(name))
    cfg = set_stage(name, "cut", bump=True)
    cuts = [{k: c.get(k) for k in ("src", "t0", "t1", "scene", "why")} for c in plan["cuts"]]
    text = plan.get("reply") or f"컷 {len(cuts)}개로 {cfg['duration']:.1f}초 영상을 만들었어요."
    post(name, "ai", text, kind="cut", data={"cuts": cuts, "duration": cfg["duration"], "checks": plan.get("checks"), "look": looks.label(cfg.get("look")), **spent(cfg, "plan")})


def job_subs(name, feedback=None):
    progress(name, "의견 반영해서 자막 고치는 중" if feedback else "AI가 완성본을 보고 자막 쓰는 중")
    subs = run.cmd_subs(run.load(name), feedback)
    voiceover.clear(run.load(name))
    cfg = set_stage(name, "subs", bump=True)
    post_subs(name, cfg, subs, "subs")


def post_subs(name, cfg, subs, step):
    items = [{k: s.get(k) for k in ("t0", "t1", "text", "role")} for s in subs["subs"]]
    text = subs.get("reply") or f"자막 {len(items)}개를 넣었어요."
    data = {"subs": items, "checks": subs.get("checks"), "caption": subs.get("caption"), **spent(cfg, step)}
    post(name, "ai", text, kind="subs", data=data)


def job_proxy(name):
    progress(name, "편집 화면용 가벼운 영상(프록시) 만드는 중")
    run.cmd_proxy(run.load(name))
    set_stage(name, run.load(name).get("stage", "cut"), bump=True)
    post(name, "note", "편집 화면용 프록시를 붙였어요. 이제 편집 화면이 가볍게 돌아요.")


def job_render(name):
    progress(name, "최종 영상 렌더링 중")
    run.cmd_render(run.load(name))
    set_stage(name, "done")
    post(name, "ai", "완성했어요. 아래에서 보고 받을 수 있어요. 더 고칠 게 있으면 말해 주세요.", kind="done")


def job_narrate(name, voice, api_key, version):
    cfg = run.load(name)
    if cfg.get("stage") != "subs" or preview_cache.revision(cfg) != version:
        post(name, "error", "화면을 다시 열고 현재 편집 내용을 확인해 주세요.")
        return
    progress(name, "내레이션을 만드는 중")
    result = voiceover.apply(cfg, voice, api_key=api_key, version=version)
    set_stage(name, "subs", bump=True)
    post(name, "note", "내레이션을 추가했어요. 미리보기에서 소리를 확인하고 MP4로 저장해 주세요.", kind="narrated")
    if result.get("dropped"):
        post(name, "note", "영상 끝에 맞지 않는 음성은 제외했어요.")


@app.get("/api/projects/{name}/narration")
def narration_options(name: str):
    follow_project(name)
    return voiceover.options(cfg_of(name))


@app.post("/api/projects/{name}/narration")
async def add_narration(name: str, request: Request):
    # Parse manually so validation errors cannot echo credentials.
    try:
        payload = await request.body()
        body = json.loads(payload) if len(payload) <= 8192 else None
    except (ValueError, RecursionError):
        body = None
    if not isinstance(body, dict):
        raise HTTPException(400, "내레이션 설정을 확인해 주세요.")
    opts = narration_options(name)
    version = body.get("version")
    if not version or version != opts.get("version"):
        raise HTTPException(409, "화면을 다시 열고 현재 편집 내용을 확인해 주세요.")
    choice = next((v for v in opts["voices"] if v["id"] == body.get("voice")), None)
    if not opts["available"] or not choice:
        raise HTTPException(400, opts.get("reason") or "내레이션 설정을 확인해 주세요.")
    key = body.get("api_key", "")
    if (not isinstance(key, str) or len(key) > 4096 or any(not 33 <= ord(c) <= 126 for c in key)
            or not (key or choice["configured"])):
        raise HTTPException(400, "이 목소리에 사용할 API 키를 입력해 주세요.")
    start(name, job_narrate, choice["id"], key or None, version)
    return state(name)


@app.get("/api/projects/{name}/voice-file/{fname}")
def voice_file(name: str, fname: str):
    for path in voiceover.files(cfg_of(name)):
        if path.name == fname:
            return FileResponse(path, headers={"Cache-Control": "private, no-store"})
    raise HTTPException(404, "내레이션 파일이 없어요.")


class FollowRequest(BaseModel):
    version: str = Field(pattern=r"^[0-9a-f]{64}$")
    frame: int = Field(ge=0)
    seconds: float = Field(ge=0.3, le=3, allow_inf_nan=False)
    x: float = Field(ge=0, le=1, allow_inf_nan=False)
    y: float = Field(ge=0, le=1, allow_inf_nan=False)
    text: str = Field(min_length=1, max_length=12)


def follow_project(name):
    cfg = cfg_of(name)
    if name in JOBS or cfg.get("stage") != "subs":
        raise HTTPException(409, "자막 단계의 작업이 끝난 뒤 다시 열어 주세요.")
    return run.project_file(cfg)


@app.get("/api/projects/{name}/follow-frame")
def follow_frame(name: str, frame: int = Query(0, ge=0)):
    project = follow_project(name)
    revision = follow.version(project)
    count = fc.inspect_sequence(project)["durationFrames"]
    if frame >= count:
        raise HTTPException(400, "영상 길이 안에서 시작 시간을 선택해 주세요.")
    with tempfile.TemporaryDirectory(dir=project.parent) as folder:
        image = Path(folder) / "pick.png"
        fc.call(["render", "--seconds", frame / timeline.FPS, "--scale", 0.25, "--out", image], project=project)
        if follow.version(project) != revision:
            raise HTTPException(409, "프로젝트가 바뀌었어요. 장면을 다시 열어 주세요.")
        return Response(image.read_bytes(), media_type="image/png", headers={
            "X-Project-Version": revision, "X-Frame-Count": str(count), "Cache-Control": "no-store"})


def job_follow(name, body):
    cfg = run.load(name)
    project = run.project_file(cfg)
    progress(name, "선택한 대상을 추적하는 중")
    with tempfile.TemporaryDirectory(dir=project.parent) as folder:
        temp = Path(folder)
        draft = temp / project.name
        draft.write_bytes(project.read_bytes())
        if follow.version(draft) != body.version:
            raise ValueError("장면을 다시 열고 대상을 선택해 주세요.")
        style = timeline.role_styles(overrides=run.caption_overrides(cfg))["reaction"]
        duration = follow.add(draft, temp, body.frame, body.seconds, body.x, body.y, body.text.strip(), style)
        if follow.version(project) != body.version:
            raise ValueError("프로젝트가 바뀌었어요. 장면을 다시 선택해 주세요.")
        draft.replace(project)
    cfg.update(manual=True, rev=cfg.get("rev", 0) + 1)
    run.save(cfg)
    post(name, "note", f"‘{body.text.strip()}’ 반응 자막이 {body.frame / timeline.FPS:.1f}초부터 {duration:.1f}초 동안 대상을 따라가요.")


@app.post("/api/projects/{name}/follow")
def add_follow(name: str, body: FollowRequest):
    project = follow_project(name)
    if follow.version(project) != body.version:
        raise HTTPException(409, "프로젝트가 바뀌었어요. 장면을 다시 열어 주세요.")
    if not body.text.strip() or not body.text.isprintable():
        raise HTTPException(400, "반응 자막을 한 줄로 적어 주세요.")
    start(name, job_follow, body)
    return state(name)


class CaptionPosition(BaseModel):
    version: str = Field(pattern=r"^[0-9a-f]+-[0-9a-f]+$")
    seconds: float = Field(ge=0, le=(2**63 - 1) / fc.TICKS)
    target: str = Field(pattern=r"^(cue|graphic):[0-9]+$")
    x: float = Field(ge=0, le=1, allow_inf_nan=False)
    y: float = Field(ge=0, le=1, allow_inf_nan=False)


def caption_project(name):
    cfg = cfg_of(name)
    if name in JOBS or cfg.get("stage") not in ("subs", "done"):
        raise HTTPException(409, "자막 작업이 끝난 뒤 다시 시도해 주세요.")
    return cfg, run.project_file(cfg)


@app.get("/api/projects/{name}/caption-frame")
def caption_frame(name: str, seconds: float = Query(ge=0, le=(2**63 - 1) / fc.TICKS)):
    cfg, project = caption_project(name)
    version = preview_cache.revision(cfg)
    if not version:
        raise HTTPException(404, "편집 프로젝트가 없어요.")
    doc = json.loads(project.read_text(encoding="utf-8"))
    try:
        with tempfile.TemporaryDirectory(dir=project.parent) as folder:
            result = caption_positions.frame(doc, seconds, Path(folder))
    except RuntimeError as e:
        raise HTTPException(400, "이 장면의 미리보기를 만들지 못했어요. 다른 장면에서 다시 시도해 주세요.") from e
    if name in JOBS or preview_cache.revision(cfg) != version:
        raise HTTPException(409, "편집 내용이 바뀌었어요. 미리보기를 다시 열어 주세요.")
    return {**result, "version": version}


@app.post("/api/projects/{name}/caption-position")
def save_caption_position(name: str, body: CaptionPosition):
    cfg, project = caption_project(name)
    if preview_cache.revision(cfg) != body.version:
        raise HTTPException(409, "편집 내용이 바뀌었어요. 미리보기를 다시 열어 주세요.")
    doc = json.loads(project.read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory(dir=project.parent) as folder:
        draft = Path(folder) / project.name
        try:
            caption_positions.move(doc, draft, body.seconds, body.target, body.x, body.y)
        except (ValueError, RuntimeError) as e:
            raise HTTPException(400, str(e)) from e
        with LOCK:
            cfg, _ = caption_project(name)
            if preview_cache.revision(cfg) != body.version:
                raise HTTPException(409, "편집 내용이 바뀌었어요. 미리보기를 다시 열어 주세요.")
            draft.replace(project)
            cfg.update(stage="subs", manual=True, rev=cfg.get("rev", 0) + 1)
            run.save(cfg)
    return state(name)


def state(name):
    cfg = cfg_of(name)
    job = JOBS.get(name)
    preview_version = preview_cache.revision(cfg)
    d = run.WORK / name
    return {
        "name": name,
        **connections.project_selection(cfg),
        "stage": cfg.get("stage", "cut"),
        "preset": cfg.get("preset"),
        "look": cfg.get("look"),
        "look_label": looks.label(cfg.get("look")),
        "rev": cfg.get("rev", 0),
        "spent": cfg.get("spent", 0),
        "preview_version": preview_version,
        "ready": {"cut": bool(preview_version), "subs": (d / "subs.json").exists(), "preview": bool(preview_version)},
        "busy": job is not None,
        "active_step": job and job.get("step"),
        "progress": job and job["progress"],
        "since": job and job["since"],
        "fc": fc.available(),
        "fc_web": FC_WEB.exists(),
        "videos": [Path(v).name for v in cfg["videos"]],
        "voice_files": [p.name for p in voiceover.files(cfg)],
        "proxies": [p.name if p.exists() else None for p in run.proxy_paths(cfg)],
        "chat": chat(name),
    }


@app.get("/")
def index():
    return FileResponse(WEB / "index.html")


@app.get("/api/projects")
def projects():
    items = []
    for p in sorted(run.WORK.glob("*/project.json"), key=lambda p: p.stat().st_mtime, reverse=True):
        cfg = json.loads(p.read_text(encoding="utf-8"))
        if "stage" in cfg:
            items.append({"name": cfg["name"], "stage": cfg["stage"]})
    return {"projects": items, "fc": fc.available(), "fc_web": FC_WEB.exists()}


@app.get("/api/presets")
def preset_list():
    items = [{"name": "", "label": "기본", "cut": "minimal", "length": "15~30"}]
    for n in presets.names():
        p = presets.load(n)
        items.append({"name": n, "label": p.get("about", n), "cut": p.get("cut"), "length": p.get("length"),
                      "frame": p.get("frame"), "formats": presets.EN_FORMATS if n == "roblox_en" else {}})
    looks_list = [
        {"name": "auto", "label": "자동 (AI가 고름)", "description": "컷을 고를 때 영상 분위기에 맞는 스타일을 선택해요."},
        {"name": "basic", "label": "기본", "description": "모든 자막에 나눔고딕 Bold를 사용해요."},
    ]
    for name, style in looks.load().items():
        looks_list.append({"name": name, "label": style["label"], "description": style["when"]})
    return {"presets": items, "cuts": run.CUT_LABELS, "looks": looks_list}


@app.get("/api/projects/{name}")
def get_project(name: str):
    return state(name)


@app.put("/api/upload/{name}/{fname}")
async def upload(name: str, fname: str, request: Request):
    d = pdir(name)
    if (d / "project.json").exists():
        raise HTTPException(409, "같은 이름의 프로젝트가 있어요")
    fname = Path(fname).name
    if not fname or fname.startswith("."):
        raise HTTPException(400, "파일 이름이 이상해요")
    (d / "src").mkdir(parents=True, exist_ok=True)
    with open(d / "src" / fname, "wb") as f:
        async for chunk in request.stream():
            f.write(chunk)
    return {"ok": True}


@app.post("/api/projects")
def create(body: dict):
    name = str(body.get("name", "")).strip()
    d = pdir(name)
    if (d / "project.json").exists():
        raise HTTPException(409, "같은 이름의 프로젝트가 있어요")
    files = [d / "src" / Path(f).name for f in body.get("files", [])]
    if not files or not all(f.exists() for f in files):
        raise HTTPException(400, "원본 영상을 먼저 올려 주세요")
    situation = str(body.get("situation", "")).strip()
    if not situation:
        raise HTTPException(400, "상황을 한 줄 적어 주세요")
    preset = body.get("preset") if body.get("preset") in presets.names() else None
    editing_format = body.get("editing_format", "auto")
    if editing_format != "auto" and (
        preset != "roblox_en" or not isinstance(editing_format, str) or editing_format not in presets.EN_FORMATS
    ):
        raise HTTPException(400, "편집 형식은 영어 로블록스 프리셋에서 골라 주세요.")
    if "provider" in body:
        chosen = connections.selection(body)
        model = connections.model_value(chosen)
        if not connections.status(chosen["provider"], chosen.get("vendor", "openai"))["ready"]:
            raise HTTPException(409, "AI 연결을 먼저 완료해 주세요.")
    else:
        model = body.get("model") or ""  # Older local clients pass the model directly.
        chosen = {"effort": body.get("effort") or ""}
        legacy = connections.project_selection({"model": model})
        if legacy["provider"] == "api":
            chosen = connections.selection({**legacy, "effort": chosen["effort"]})
            connections.require_ready({"model": model})
    quick = body.get("quick_edit") is True
    if quick and not run.quick_supported({"preset": preset, "model": model}):
        raise HTTPException(400, "빠른 편집에는 한국어 로블록스 프리셋과 Codex 연결이 필요해요.")
    a = SimpleNamespace(
        name=name,
        video=[str(f) for f in files],
        situation=situation,
        preset=preset,
        editing_format=editing_format,
        style=None,
        rules=None,
        cut=body.get("cut") if body.get("cut") in run.CUT_RULES else None,
        layout=body.get("layout") if body.get("layout") in ("auto", "cover", "fit") else "auto",
        length=str(body.get("length") or "").strip() or None,
        model=model,
        effort=chosen["effort"],
        look=body.get("look") if body.get("look") in ("auto", "basic", *looks.names()) else "auto",
    )
    try:
        cfg = run.cmd_new(a)
    except Exception as e:
        raise HTTPException(400, f"영상을 읽지 못했어요: {e}")
    cfg.update(stage="cut", rev=0, connection_selected=True)
    run.save(cfg)
    names = ", ".join(f.name for f in files)
    post(name, "user", situation, kind="start", data={"files": names, "cut": cfg["cut"], "layout": cfg["layout"], "length": cfg["length"], "preset": cfg.get("preset"), "frame": cfg.get("frame")})
    if quick:
        start(name, job_cut, None, True)
    else:
        start(name, job_cut)
    return state(name)


@app.put("/api/projects/{name}/connection")
def change_connection(name: str, body: dict):
    chosen = connections.selection(body)
    with LOCK:
        cfg = cfg_of(name)
        if name in JOBS:
            raise HTTPException(409, "작업이 끝난 뒤 AI 연결을 바꿔 주세요.")
        model = connections.model_value(chosen)
        if cfg.get("model") != model or cfg.get("effort", "") != chosen["effort"]:
            cfg["session"] = {}
        cfg.update(model=model, effort=chosen["effort"], connection_selected=True)
        run.save(cfg)
    return state(name)


@app.post("/api/projects/{name}/message")
def message(name: str, body: dict):
    cfg = cfg_of(name)
    text = str(body.get("text", "")).strip()
    if not text:
        raise HTTPException(400, "내용이 비었어요")
    if name in JOBS:
        raise HTTPException(409, "아직 작업 중이에요")
    connections.require_ready(cfg)
    post(name, "user", text)
    if cfg.get("stage") == "cut":
        warn_manual(name)
        start(name, job_cut, text)
    else:  # subs, done: 자막 단계에서 다시
        set_stage(name, "subs")
        start(name, job_subs, text)
    return state(name)


@app.post("/api/projects/{name}/confirm")
def confirm(name: str):
    cfg = cfg_of(name)
    if name in JOBS:
        raise HTTPException(409, "아직 작업 중이에요")
    stage = cfg.get("stage")
    if stage == "cut":
        if not (run.WORK / name / "edit.fcproj").exists():
            raise HTTPException(400, "컷이 아직 없어요")
        reusable = cfg.get("subs_current", bool(cfg.get("session", {}).get("subs")))
        if reusable and (run.WORK / name / "subs.json").exists():
            # 컷을 다시 돌리지 않고 돌아왔다가 넘어가는 경우: 자막은 그대로
            post(name, "user", "좋아요, 자막 넣어 주세요", kind="confirm")
            set_stage(name, "subs")
            post(name, "ai", "컷이 그대로라 자막도 그대로 뒀어요. 고칠 점을 말해 주세요.")
        else:
            connections.require_ready(cfg)
            post(name, "user", "좋아요, 자막 넣어 주세요", kind="confirm")
            start(name, job_subs)
    elif stage == "subs":
        post(name, "user", "좋아요, 영상으로 뽑아 주세요", kind="confirm")
        start(name, job_render)
    else:
        raise HTTPException(400, "이 단계에서는 넘어갈 곳이 없어요")
    return state(name)


@app.post("/api/projects/{name}/back")
def back(name: str):
    cfg = cfg_of(name)
    if name in JOBS:
        raise HTTPException(409, "아직 작업 중이에요")
    if cfg.get("stage") not in ("subs", "done"):
        raise HTTPException(400, "이미 컷 단계예요")
    set_stage(name, "cut")
    post(name, "note", "컷 단계로 돌아왔어요. 컷을 다시 고치면 자막은 새로 씁니다.")
    return state(name)


@app.post("/api/projects/{name}/proxy")
def proxy_start(name: str):
    cfg_of(name)
    if not (run.WORK / name / "edit.fcproj").exists():
        raise HTTPException(400, "아직 편집 프로젝트가 없어요")
    start(name, job_proxy)
    return state(name)


@app.post("/api/projects/{name}/open")
def open_app(name: str):
    cfg_of(name)
    p = run.WORK / name / "edit.fcproj"
    if not p.exists():
        raise HTTPException(400, "아직 편집 프로젝트가 없어요")
    try:
        fc.open_in_app(p)
    except RuntimeError as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


@app.get("/api/projects/{name}/source/{i}")
def source(name: str, i: int):
    videos = cfg_of(name)["videos"]
    if not 0 <= i < len(videos):
        raise HTTPException(404, "그런 원본은 없어요")
    return FileResponse(videos[i])


@app.get("/api/fonts.fcgt")
def fonts_template(look: str = ""):
    return FileResponse(fc.font_template(look if look in looks.names() else None), media_type="application/json")


@app.get("/api/projects/{name}/proxy/{i}")
def proxy_file(name: str, i: int):
    paths = run.proxy_paths(cfg_of(name))
    if not 0 <= i < len(paths) or not paths[i].exists():
        raise HTTPException(404, "프록시가 없어요")
    return FileResponse(paths[i], media_type="video/mp4")


@app.get("/api/projects/{name}/fcproj")
def get_fcproj(name: str):
    return FileResponse(media(name, "edit.fcproj", "편집 프로젝트"), media_type="application/json")


@app.put("/api/projects/{name}/fcproj")
async def put_fcproj(name: str, request: Request):
    """FilmCraft 웹에서 저장한 프로젝트를 받는다. 원본 경로는 브라우저 안 경로라서 서버의 실제 경로로 되돌린다."""
    cfg = cfg_of(name)
    if name in JOBS:
        raise HTTPException(409, "작업 중에는 저장할 수 없어요")
    try:
        doc = json.loads(await request.body())
        assert doc.get("format") == "filmcraft.project"
        items = doc["project"]["items"].values()
    except Exception:
        raise HTTPException(400, "FilmCraft 프로젝트 파일이 아니에요")
    if not any("Sequence" in (it.get("kind") or {}) for it in items):
        raise HTTPException(400, "시퀀스가 없는 프로젝트라 저장하지 않았어요")
    real = {Path(v).name: v for v in cfg["videos"]}
    real.update({p.name: str(p) for p in run.proxy_paths(cfg)})
    real.update({p.name: str(p) for p in voiceover.files(cfg)})
    for item in doc.get("project", {}).get("items", {}).values():
        m = (item.get("kind") or {}).get("Media") or {}
        for f in ((m.get("media") or {}).get("File"), (m.get("proxy") or {}).get("File")):
            if isinstance(f, dict) and Path(str(f.get("path", ""))).name in real:
                f["path"] = real[Path(f["path"]).name]
    p = run.WORK / name / "edit.fcproj"
    with LOCK:
        if name in JOBS:
            raise HTTPException(409, "작업 중에는 저장할 수 없어요")
        p.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    cfg["manual"] = True
    if cfg.get("stage") == "done":
        cfg["stage"] = "subs"
    run.save(cfg)
    post(name, "note", "편집 화면에서 고친 내용을 저장했어요. 영상 뽑기에 그대로 반영돼요.")
    return {"ok": True}


def media(name, fname, label):
    cfg_of(name)
    p = run.WORK / name / fname
    if not p.exists():
        raise HTTPException(404, f"아직 {label}이 없어요")
    return p


@app.get("/api/projects/{name}/preview")
def preview_video(name: str, v: str = ""):
    try:
        path = preview_cache.prepare(cfg_of(name), None if v.isdecimal() else v)
    except ValueError as error:
        raise HTTPException(409, str(error)) from error
    return FileResponse(path, media_type="video/mp4", headers={"Cache-Control": "no-cache"})


@app.get("/api/projects/{name}/video")
def video(name: str):
    return FileResponse(media(name, "final.mp4", "완성 영상"), media_type="video/mp4", filename=f"{name}.mp4")


if FC_WEB.exists():
    app.mount("/filmcraft", StaticFiles(directory=FC_WEB, html=True), name="filmcraft")


def main():
    ap = argparse.ArgumentParser(prog="python -m sceneit_fc.app")
    ap.add_argument("--port", type=int, default=8000)
    a = ap.parse_args()
    run.WORK.mkdir(parents=True, exist_ok=True)
    if not fc.available():
        print("주의: filmcraft-cli가 없어요. python scripts/get_filmcraft.py 로 먼저 받으세요")
    print(f"Sceneit FC: http://localhost:{a.port}")
    uvicorn.run(app, host="127.0.0.1", port=a.port, log_level="warning")


if __name__ == "__main__":
    main()
