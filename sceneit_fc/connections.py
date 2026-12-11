"""Connection setup for the local editor. Never return credentials to the browser."""
import json
import os
import subprocess
import tempfile
import threading
from pathlib import Path

from fastapi import APIRouter, HTTPException
from . import ai

router = APIRouter(prefix="/api/connections")
VENDORS = [
    {"id": "openai", "label": "OpenAI", "model_hint": "gpt-6-luna", "vision": True,
     "key_prefixes": ["sk-proj-", "sk-svcacct-"]},
    {"id": "anthropic", "label": "Anthropic", "model_hint": "claude-sonnet-5-5", "vision": True,
     "key_prefixes": ["sk-ant-api03-"]},
    {"id": "moonshot", "label": "Moonshot", "model_hint": "kimi-k3.1-pro", "vision": True},
    {"id": "deepseek", "label": "DeepSeek", "model_hint": "deepseek-flash", "vision": True},
    {"id": "openrouter", "label": "OpenRouter", "model_hint": "openai/gpt-6-luna", "vision": True,
     "key_prefixes": ["sk-or-v1-"]},
]
OPTIONS = [
    {"id": "claude", "label": "Claude 연결", "default_model": "", "models": [
        {"id": "", "label": "Claude Code 기본 모델", "efforts": []},
        {"id": "sonnet", "label": "Sonnet", "efforts": []},
        {"id": "opus", "label": "Opus", "efforts": []},
    ]},
    {"id": "codex", "label": "GPT 연결", "default_model": "", "models": [
        {"id": "", "label": "Codex 기본 모델", "efforts": []},
        *[{"id": name, "label": label, "efforts": ["low", "medium", "high", "xhigh"]}
          for name, label in (("gpt-6.2-sol", "GPT-6.2 Sol"), ("gpt-6.1-sol", "GPT-6.1 Sol"), ("gpt-6-luna", "GPT-6 Luna"))],
    ]},
    {"id": "api", "label": "API로 사용하기", "default_model": VENDORS[0]["model_hint"], "vendors": VENDORS, "models": [
        {"id": "gpt-6-luna", "label": "GPT-6 Luna", "efforts": []},
        {"id": "gpt-4.1-mini", "label": "GPT-4.1 mini", "efforts": []},
        {"id": "gpt-4.1", "label": "GPT-4.1", "efforts": []},
    ]},
]
INSTALLERS = {"claude": ("https://claude.ai/install.sh", "/bin/bash"),
              "codex": ("https://chatgpt.com/codex/install.sh", "/bin/sh")}
_jobs = {}
_lock = threading.Lock()



def selection(body):
    if not isinstance(body, dict):
        raise HTTPException(400, "AI 연결 설정을 확인해 주세요.")
    provider = body.get("provider")
    option = next((p for p in OPTIONS if p["id"] == provider), None)
    if not option:
        raise HTTPException(400, "AI 연결 방식을 선택해 주세요.")
    model = body.get("model")
    effort = body.get("effort") or ""
    if provider == "api":
        vendor = api_vendor(body.get("vendor", "openai"))
        if model is None:
            model = next(v["model_hint"] for v in VENDORS if v["id"] == vendor)
        if effort:
            raise HTTPException(400, "이미지를 지원하는 API 모델 ID를 입력해 주세요.")
        try:
            ai.validate_api_model(vendor, model)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None
        return {"provider": provider, "vendor": vendor, "model": model, "effort": ""}
    if model is None:
        model = option["default_model"]
    item = next((m for m in option["models"] if m["id"] == model), None)
    if not item or (effort and effort not in item["efforts"]):
        raise HTTPException(400, "지원하는 모델과 추론 수준을 선택해 주세요.")
    return {"provider": provider, "model": model, "effort": effort}


def api_vendor(value):
    if not isinstance(value, str) or value not in {v["id"] for v in VENDORS}:
        raise HTTPException(400, "지원하는 API 제공자를 선택해 주세요.")
    return value


def model_value(chosen):
    if chosen["provider"] == "api":
        return api_vendor(chosen.get("vendor", "openai")) + ":" + chosen["model"]
    return {"claude": "", "codex": "codex:"}[chosen["provider"]] + chosen["model"]


def project_selection(cfg):
    value = cfg.get("model", "")
    vendor, delimiter, _ = value.partition(":")
    provider = "codex" if value.startswith("codex:") else "api" if delimiter and vendor in {v["id"] for v in VENDORS} else "claude"
    from . import demo
    selected = not demo.needs_connection(cfg)
    result = {"provider": provider if selected else "", "model": value.split(":", 1)[-1] if selected else "",
              "effort": cfg.get("effort", "") if selected else "", "connection_selected": selected}
    if selected and provider == "api":
        result["vendor"] = vendor
    return result


def require_ready(cfg):
    chosen = project_selection(cfg)
    if not chosen["connection_selected"]:
        raise HTTPException(409, "AI 연결 방식을 선택하고 연결을 완료해 주세요.")
    if chosen["provider"] == "api":
        selection(chosen)
    if not status(chosen["provider"], chosen.get("vendor", "openai"))["ready"]:
        raise HTTPException(409, "선택한 AI 연결을 먼저 완료해 주세요.")


@router.get("/options")
def options():
    return {"providers": OPTIONS}


@router.get("/default")
def get_default():
    from . import run
    try:
        return selection(json.loads((run.WORK / ".connection.json").read_text(encoding="utf-8")))
    except (OSError, ValueError, HTTPException):
        return {"provider": "", "model": "", "effort": ""}


@router.put("/default")
def set_default(body: dict):
    from . import run
    chosen = selection(body)
    run.WORK.mkdir(parents=True, exist_ok=True)
    with _lock, tempfile.NamedTemporaryFile("w", dir=run.WORK, encoding="utf-8", delete=False) as f:
        temp = Path(f.name)
        try:
            json.dump(chosen, f, ensure_ascii=False)
            f.close()
            temp.replace(run.WORK / ".connection.json")
        finally:
            temp.unlink(missing_ok=True)
    return chosen

def cli_env(binary):
    return {**os.environ, "PATH": str(Path(binary).parent) + os.pathsep + os.environ.get("PATH", os.defpath)}


def status(provider, vendor="openai"):
    if not any(p["id"] == provider for p in OPTIONS):
        raise HTTPException(400, "지원하지 않는 AI 연결입니다.")
    if provider == "api":
        vendor = api_vendor(vendor)
        return {"ready": ai.has_api_key(vendor), "installed": True, "vendor": vendor}
    binary = ai.cli_path(provider)
    with _lock:
        job = _jobs.get(provider, {})
        note = dict(job)
    ready = False
    if binary:
        args = ["auth", "status", "--json"] if provider == "claude" else ["login", "status"]
        try:
            result = subprocess.run([binary, *args], env=cli_env(binary), capture_output=True,
                                    text=True, timeout=8, stdin=subprocess.DEVNULL)
            if result.returncode == 0:
                ready = (json.loads(result.stdout).get("loggedIn") is True if provider == "claude"
                         else "chatgpt" in (result.stdout + result.stderr).lower())
        except (OSError, ValueError, subprocess.TimeoutExpired):
            pass
    return {"installed": bool(binary), "ready": ready, **note}


@router.get("/{provider}")
def connection_status(provider: str, vendor: str = "openai"):
    return status(provider, vendor)


@router.post("/api/key")
def set_key(body: dict):
    key = body.get("key")
    if not isinstance(key, str) or len(key) > 4096 or not all(33 <= ord(c) <= 126 for c in key):
        raise HTTPException(400, "키 형식을 확인해 주세요.")
    inferred = next((v["id"] for v in VENDORS if any(key.startswith(p) for p in v.get("key_prefixes", []))), None)
    vendor = api_vendor(body.get("vendor", inferred))
    if inferred and vendor != inferred:
        raise HTTPException(400, "API 키 발급처와 선택한 공급자가 달라요.")
    ai.set_api_key(key, vendor)
    return status("api", vendor)


@router.post("/{provider}/{action}")
def start_setup(provider: str, action: str):
    if provider not in INSTALLERS or action not in ("install", "login"):
        raise HTTPException(400, "지원하지 않는 연결 작업입니다.")
    binary = ai.cli_path(provider)
    if action == "login" and not binary:
        raise HTTPException(409, "먼저 공식 연결 도구를 설치해 주세요.")
    if action == "install" and binary:
        return status(provider)
    with _lock:
        if _jobs.get(provider, {}).get("busy"):
            raise HTTPException(409, "연결 작업이 진행 중입니다.")
        _jobs[provider] = {"busy": True, "action": action}

    def work():
        failed = True
        try:
            with tempfile.TemporaryDirectory(prefix="sceneit-connect-") as folder:
                if action == "install":
                    url, shell = INSTALLERS[provider]
                    installer = Path(folder) / "install.sh"
                    subprocess.run(["/usr/bin/curl", "--fail", "--location", "--silent", "--show-error",
                                    "--proto", "=https", "--proto-redir", "=https", "--max-time", "120",
                                    "-o", str(installer), url], check=True, capture_output=True, timeout=130)
                    cmd, env = [shell, str(installer)], os.environ.copy()
                else:
                    args = ["auth", "login"] if provider == "claude" else ["login"]
                    cmd, env = [binary, *args], cli_env(binary)
                result = subprocess.run(cmd, cwd=folder, env=env, stdin=subprocess.DEVNULL,
                                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=600)
                failed = result.returncode != 0
        except (OSError, subprocess.SubprocessError):
            pass
        finally:
            with _lock:
                _jobs[provider] = {"busy": False, "failed": failed, "action": action}

    threading.Thread(target=work, daemon=True).start()
    return {"busy": True}
