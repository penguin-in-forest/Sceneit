# FilmCraft 헤드리스 CLI(filmcraft-cli) 호출. 영상 읽기·자르기·자막·렌더를 전부 여기로 한다(ffmpeg 없음).
# 명령 목록: bin/filmcraft-cli commands / describe <id>
import base64
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TICKS = 254_016_000_000  # FilmCraft 시간 단위: 1초 = 이 만큼의 tick
WORK = Path(os.environ.get("SCENEIT_WORK", ROOT / "work")).expanduser().resolve()
DATA = WORK / ".filmcraft"  # 사용자 FilmCraft 설정과 섞이지 않게 따로 둔다
APP_ID = "ai.storyteller.filmcraft"
FONTS = ROOT / "sceneit_fc" / "assets" / "fonts"  # 자막 폰트(라이선스는 같은 폴더). 서버 CLI와 웹 편집 화면이 같은 폰트를 쓴다
# CLI는 $HOME 아래의 사용자 폰트 폴더도 읽는다. CLI를 띄울 때만 HOME을 여기로 바꿔 시스템에 설치하지 않고 쓴다.
FONT_HOME = DATA / "home"


def font_env():
    # macOS의 CLI는 $HOME/Library/Fonts 를, 리눅스의 CLI는 $HOME/.local/share/fonts 와 $HOME/.fonts 를 읽는다.
    for lib in (FONT_HOME / "Library" / "Fonts", FONT_HOME / ".local" / "share" / "fonts", FONT_HOME / ".fonts"):
        lib.mkdir(parents=True, exist_ok=True)
        for f in FONTS.glob("*.[ot]tf"):
            dst = lib / f.name
            if not dst.exists():
                shutil.copyfile(f, dst)
    return {**os.environ, "HOME": str(FONT_HOME)}


def font_template(look=None):
    """웹 FilmCraft에는 한글 폰트가 없다. 폰트를 넣은 그래픽 템플릿(.fcgt)을 적용하면 그 폰트가 등록되므로,
    편집 화면이 열릴 때 이 템플릿을 한 번 적용한다. 폰트가 크니 기본 폰트 + 그 프로젝트의 자막 스타일(look) 폰트만 넣는다."""
    from . import looks

    reg = looks.fonts()
    files = sorted(looks.files_for(look))
    out = DATA / f"sceneit-fonts-{look or 'basic'}.fcgt"
    deps = files + [looks.FONTS / "fonts.json"]
    if out.exists() and all(out.stat().st_mtime >= f.stat().st_mtime for f in deps):
        return out
    t = json.loads((ROOT / "sceneit_fc" / "assets" / "font-template.json").read_text(encoding="utf-8"))
    t["resources"] = {
        "fonts": [
            {"family": reg[f.name]["family"], "style": reg[f.name]["style"], "license": reg[f.name]["license"], "file": f.name, "data": base64.b64encode(f.read_bytes()).decode()}
            for f in files
        ]
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(t, ensure_ascii=False), encoding="utf-8")
    return out


def binary():
    p = os.environ.get("SCENEIT_FC") or ROOT / "bin" / "filmcraft-cli"
    if Path(p).exists():
        return str(p)
    found = shutil.which("filmcraft-cli")
    if found:
        return found
    raise RuntimeError("filmcraft-cli가 없어요. python scripts/get_filmcraft.py 로 받으세요")


def available():
    try:
        binary()
        return True
    except RuntimeError:
        return False


def _cmd(args, project=None, save=False, save_as=None):
    cmd = [binary(), "--compact", "--data-dir", str(DATA)]
    if project:
        cmd += ["--project", str(project)]
    if save:
        cmd.append("--save")
    if save_as:
        cmd += ["--save-as", str(save_as)]
    return cmd + [str(a) for a in args]


def call(args, **kw):
    r = subprocess.run(_cmd(args, **kw), capture_output=True, text=True, env=font_env())
    if r.returncode:
        raise RuntimeError(f"filmcraft-cli {args[0]} 실패: {(r.stderr or r.stdout).strip()[-800:]}")
    return r.stdout


def run(steps, **kw):
    """steps: [(명령 id, params)]. 한 프로세스에서 순서대로 실행하고 각 결과를 돌려준다."""
    with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False, encoding="utf-8") as f:
        for cid, params in steps:
            f.write(json.dumps({"id": cid, "params": params}, ensure_ascii=False) + "\n")
    try:
        r = subprocess.run(_cmd(["run", f.name], **kw), capture_output=True, text=True, env=font_env())
    finally:
        os.unlink(f.name)
    lines = [json.loads(x) for x in r.stdout.splitlines() if x.startswith("{")]
    bad = [x for x in lines if not x.get("ok")]
    if r.returncode or bad or len(lines) != len(steps):
        why = bad[0] if bad else (r.stderr or r.stdout).strip()[-800:]
        raise RuntimeError(f"filmcraft-cli 실패: {why}")
    return [x.get("result") for x in lines]


def probe(path):
    d = json.loads(call(["probe", path]))
    v = d.get("video") or {}
    if not v:
        raise RuntimeError(f"영상 트랙이 없어요: {Path(path).name}")
    return {
        "duration": d["duration"] / TICKS,
        "width": v["width"],  # 회전이 반영된 화면 기준 크기
        "height": v["height"],
        "audio": bool(d.get("audio_streams")),
        "hdr": str(v.get("color", {}).get("transfer", "")).lower() in ("hlg", "pq", "smpte2084"),
    }


def inspect_sequence(project):
    return json.loads(call(["inspect", "sequence"], project=project))


def export_frames(project, out_dir, width, height):
    """프로젝트의 활성 시퀀스를 0.5초마다 한 장씩 PNG로. 시간순 파일 목록을 돌려준다."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    run([("file.exportMedia", {"path": str(out_dir / "f.png"), "format": "png", "fps": 2, "width": width, "height": height, "audio": False, "wait": True})], project=project)
    return sorted(out_dir.glob("f*.png"))


def video_frames(video, out_dir, width=360):
    """원본 영상 하나를 0.5초마다 한 장씩 PNG로."""
    info = probe(video)
    height = max(2, round(width * info["height"] / info["width"] / 2) * 2)
    tmp = Path(out_dir) / "_frames.fcproj"
    tmp.parent.mkdir(parents=True, exist_ok=True)
    run(
        [
            ("file.newProject", {"name": "frames"}),
            ("file.import", {"paths": [str(video)]}),
            ("file.newSequenceFromClip", {"items": [1]}),
        ],
        save_as=tmp,
    )
    try:
        return export_frames(tmp, out_dir, width, height)
    finally:
        tmp.unlink(missing_ok=True)
        (tmp.parent / f".{tmp.name}.lock").unlink(missing_ok=True)


def make_proxy(video, out, scale=0.25):
    """편집 화면용 가벼운 사본(H.264 SDR, ¼ 크기). 웹 FilmCraft는 스레드가 하나라 HDR 원본을 그대로 쓰면 UI가 버벅인다.
    프로젝트에 프록시로 붙여도 렌더는 원본으로 한다."""
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".fcproj")
    run(
        [
            ("file.newProject", {"name": "proxy"}),
            ("file.import", {"paths": [str(video)]}),
            ("file.newSequenceFromClip", {"items": [1]}),
        ],
        save_as=tmp,
    )
    part = out.with_name(out.stem + ".part.mp4")
    try:
        settings = {"bitrateMode": "crf", "crf": 26}
        call(["export", part, "--format", "h264", "--scale", scale, "--gpu-rendering", "auto", "--settings", json.dumps(settings)], project=tmp)
        part.rename(out)
    finally:
        part.unlink(missing_ok=True)
        tmp.unlink(missing_ok=True)
        (tmp.parent / f".{tmp.name}.lock").unlink(missing_ok=True)
    return out


def export_video(project, out, preview=False):
    # file.exportMedia에는 GPU 렌더 옵션이 없어서 export 하위 명령을 쓴다(GPU가 CPU보다 3배쯤 빠르다).
    settings = {"burnCaptions": True, "bitrateMode": "crf", "crf": 28 if preview else 18}
    args = ["export", out, "--format", "h264", "--gpu-rendering", "auto", "--settings", json.dumps(settings)]
    if preview:
        args += ["--scale", "0.5"]
    return json.loads(call(args, project=project))


def open_in_app(project):
    """FilmCraft 데스크톱 앱으로 연다(macOS). 앱이 없으면 RuntimeError."""
    r = subprocess.run(["open", "-b", APP_ID, str(project)], capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError("FilmCraft 앱이 없어요. https://getartcraft.com/apps/filmcraft 에서 받아 설치하세요")
