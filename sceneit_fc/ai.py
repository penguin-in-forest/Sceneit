"""Claude Code, Codex 또는 이미지 입력 API로 컷과 자막 JSON을 받는다."""
import base64
import json
import os
import re
import shutil
import ssl
import subprocess
import tempfile
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, HTTPSHandler, Request, build_opener

TIMEOUT = 300
_API_KEY = ""
_API_KEYS = {}
API_VENDORS = {
    "openai": ("OpenAI", "OPENAI_API_KEY", "https://api.openai.com/v1/responses"),
    "anthropic": ("Anthropic", "ANTHROPIC_API_KEY", "https://api.anthropic.com/v1/messages"),
    "moonshot": ("Moonshot", "MOONSHOT_API_KEY", "https://api.moonshot.ai/v1/chat/completions"),
    "deepseek": ("DeepSeek", "DEEPSEEK_API_KEY", "https://api.deepseek.com/chat/completions"),
    "openrouter": ("OpenRouter", "OPENROUTER_API_KEY", "https://openrouter.ai/api/v1/chat/completions"),
}


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None  # API 키를 다른 URL로 전달하지 않는다.


def urlopen(req, *, timeout, context):
    return build_opener(_NoRedirect(), HTTPSHandler(context=context)).open(req, timeout=timeout)


def validate_api_model(vendor, model):
    if not isinstance(vendor, str) or vendor not in API_VENDORS:
        raise ValueError("지원하지 않는 API 공급자예요.")
    if not isinstance(model, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,199}", model):
        raise ValueError("사용할 API 모델 ID를 입력해 주세요.")
    name = model.lower().rsplit("/", 1)[-1]
    if vendor == "deepseek" and model not in ("deepseek-flash", "deepseek-v4-flash", "deepseek-v4-flash-vision-exp"):
        raise ValueError("DeepSeek 영상 분석에는 이미지 입력을 지원하는 deepseek-flash를 선택해 주세요.")
    text_only = (name in ("deepseek-chat", "deepseek-reasoner", "deepseek-v4-pro", "kimi-k2", "kimi-k2-thinking", "kimi-k2-thinking-turbo")
                 or name.startswith(("text-embedding-", "text-davinci-", "gpt-3.5", "claude-2", "claude-instant", "whisper-", "tts-", "dall-e-", "gpt-image-"))
                 or (name.startswith("moonshot-v1-") and "vision" not in name)
                 or (name.startswith("kimi-k2-") and name not in ("kimi-k2.5", "kimi-k2.6")))
    if text_only:
        raise ValueError("이 모델은 이미지 입력을 지원하지 않아 영상 분석에 사용할 수 없어요. 이미지 입력 모델을 선택해 주세요.")



def set_api_key(value, vendor="openai"):
    global _API_KEY
    if not isinstance(vendor, str) or vendor not in API_VENDORS:
        raise ValueError("지원하지 않는 API 공급자예요.")
    if not isinstance(value, str) or len(value) > 4096 or any(not 33 <= ord(c) <= 126 for c in value):
        raise ValueError("API 키 형식이 올바르지 않아요.")
    if vendor == "openai":
        _API_KEY = value
    else:
        _API_KEYS[vendor] = value


def _api_key(vendor):
    if not isinstance(vendor, str) or vendor not in API_VENDORS:
        raise ValueError("지원하지 않는 API 공급자예요.")
    value = _API_KEY if vendor == "openai" else _API_KEYS.get(vendor)
    return value or os.environ.get(API_VENDORS[vendor][1])


def has_api_key(vendor="openai"):
    return bool(_api_key(vendor))


def cli_path(provider):
    if provider not in ("claude", "codex"):
        raise ValueError("지원하지 않는 연결 방식이에요.")
    explicit = os.environ.get(f"SCENEIT_{provider.upper()}")
    if explicit:
        found = shutil.which(explicit)
        return found if found else None
    found = shutil.which(provider)
    if found:
        return found
    home = Path.home()
    candidates = [home / ".local/bin" / provider, Path("/opt/homebrew/bin") / provider,
                  Path("/usr/local/bin") / provider]
    if provider == "codex":
        candidates.append(Path("/Applications/ChatGPT.app/Contents/Resources/codex-cli/bin/codex"))
    else:
        candidates += sorted((home / ".nvm/versions/node").glob("*/bin/claude"), reverse=True)
    return next((str(p) for p in candidates if p.is_file() and os.access(p, os.X_OK)), None)


def extract_json(text):
    i, j = text.find("{"), text.rfind("}")
    if i < 0 or j <= i:
        raise ValueError("no json in response")
    data = json.loads(text[i : j + 1])
    if not isinstance(data, dict):
        raise ValueError("response is not an object")
    return data


def _context(prompt, cwd):
    """해당 단계에서 만든 시트와 정해진 파일만 전송한다."""
    folder = Path(cwd).resolve()
    text = [prompt]
    for name in ("style.md", "rules.md", "plan.json", "scenes.txt"):
        path = folder / name
        if path.exists():
            if path.resolve().parent != folder:
                raise RuntimeError("작업 폴더 밖의 파일은 AI에 보낼 수 없어요.")
            text.append(f"\n[{name}]\n{path.read_text(encoding='utf-8')}")
    index = json.loads((folder / "index.json").read_text(encoding="utf-8"))
    images = []
    size = 0
    for row in index:
        name = row["file"]
        if not isinstance(name, str):
            raise RuntimeError("프레임 시트 경로가 올바르지 않아요.")
        path = folder / name
        if path.resolve().parent != folder or path.suffix.lower() not in (".jpg", ".jpeg", ".png"):
            raise RuntimeError("프레임 시트 경로가 올바르지 않아요.")
        size += path.stat().st_size
        images.append(path)
    if not images:
        raise RuntimeError("영상 프레임 시트가 없어요. 영상 분석을 다시 시작해 주세요.")
    if len(images) > 500 or size > 30 * 1024 * 1024:
        raise RuntimeError("영상이 너무 길어요. 더 짧은 원본으로 다시 시도해 주세요.")
    text.append("\n첨부 이미지는 index.json 순서이며, 이미지 위에 원본 번호와 시간이 있습니다. Read 지시는 첨부한 이미지와 위 파일 내용으로 처리하세요. 도구를 호출하지 말고 요청한 JSON 객체 하나만 출력하세요.")
    return "\n".join(text), images


def _run(cmd, **kwargs):
    try:
        env = dict(kwargs.pop("env", os.environ))
        env["PATH"] = os.pathsep.join([str(Path(cmd[0]).parent), env.get("PATH", ""), "/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin"])
        return subprocess.run(cmd, capture_output=True, text=True, timeout=TIMEOUT, env=env, **kwargs)
    except subprocess.TimeoutExpired:
        raise RuntimeError("AI 응답 시간이 초과됐어요. 잠시 후 다시 시도해 주세요.") from None
    except OSError:
        raise RuntimeError("AI 실행 파일을 열 수 없어요. 연결 설정을 확인해 주세요.") from None


def _claude(prompt, cwd, model, tries, resume):
    binary = cli_path("claude")
    if not binary:
        raise RuntimeError("Claude Code가 설치되지 않았어요. AI 연결 화면에서 설치해 주세요.")
    cmd = [binary, "-p", prompt, "--allowedTools", "Read", "--output-format", "json"]
    if model:
        cmd += ["--model", model]
    if resume:
        cmd += ["--resume", resume]
    for _ in range(tries):
        r = _run(cmd, cwd=cwd)
        if r.returncode:
            raise RuntimeError("Claude 요청에 실패했어요. 로그인과 사용량을 확인해 주세요.")
        try:
            meta = json.loads(r.stdout)
            data = extract_json(meta.get("result", ""))
            return data, {"cost": meta.get("total_cost_usd", 0),
                          "seconds": meta.get("duration_ms", 0) / 1000,
                          "session": meta.get("session_id"), "cost_known": True}
        except (ValueError, TypeError):
            pass
    raise RuntimeError("Claude 응답을 읽지 못했어요. 다시 요청해 주세요.")


def _codex(prompt, cwd, model, effort=None, output_schema=None):
    binary = cli_path("codex")
    if not binary:
        raise RuntimeError("Codex가 설치되지 않았어요. GPT 연결 화면에서 설치해 주세요.")
    text, images = _context(prompt, cwd)
    with tempfile.TemporaryDirectory(prefix="sceneit-ai-") as temp:
        out = Path(temp) / "result.json"
        cmd = [binary, "exec", "--ignore-user-config", "--ephemeral", "--sandbox", "read-only",
               "--skip-git-repo-check", "-c", "features.shell_tool=false", "-c", "features.apps=false",
               "-c", 'web_search="disabled"', "-c", "mcp_servers={}", "--output-last-message", str(out)]
        if output_schema is not None:
            schema = Path(temp) / "schema.json"
            schema.write_text(json.dumps(output_schema, ensure_ascii=False), encoding="utf-8")
            cmd += ["--output-schema", str(schema)]
        if model:
            cmd += ["--model", model]
        if effort:
            cmd += ["-c", f'model_reasoning_effort="{effort}"']
        for path in images:
            cmd += ["--image", str(path)]
        cmd.append("-")
        env = {k: v for k, v in os.environ.items() if k not in ("OPENAI_API_KEY", "CODEX_API_KEY")}
        r = _run(cmd, cwd=temp, input=text, env=env)
        if r.returncode or not out.exists():
            raise RuntimeError("GPT 요청에 실패했어요. Codex 로그인과 사용량을 확인해 주세요.")
        try:
            return extract_json(out.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            raise RuntimeError("GPT 응답을 읽지 못했어요. 다시 요청해 주세요.") from None


def _request_json(vendor, payload):
    label, _, endpoint = API_VENDORS[vendor]
    key = _api_key(vendor)
    if not key:
        raise RuntimeError(f"먼저 AI 연결 화면에서 {label} API 키를 입력해 주세요.")
    body = json.dumps(payload).encode()
    if len(body) > 45 * 1024 * 1024:
        raise RuntimeError("영상 분석 요청이 너무 커요. 더 짧은 원본으로 다시 시도해 주세요.")
    headers = {"Content-Type": "application/json"}
    if vendor == "anthropic":
        headers.update({"x-api-key": key, "anthropic-version": "2026-10-21"})
    else:
        headers["Authorization"] = "Bearer " + key
    req = Request(endpoint, data=body, headers=headers, method="POST")
    import certifi
    try:
        with urlopen(req, timeout=TIMEOUT, context=ssl.create_default_context(cafile=certifi.where())) as response:
            result = json.load(response)
    except HTTPError as e:
        if 300 <= e.code < 400:
            raise RuntimeError(f"{label} API 주소 이동을 차단했어요. API 키는 새 주소로 보내지 않았어요.") from None
        raise RuntimeError(f"{label} API 요청에 실패했어요(HTTP {e.code}). API 키, 이미지 입력 모델, 사용 권한과 잔액을 확인해 주세요.") from None
    except (OSError, ValueError):
        raise RuntimeError(f"{label} API에 연결하지 못했어요. 인터넷 연결을 확인해 주세요.") from None
    if not isinstance(result, dict) or result.get("error"):
        raise RuntimeError(f"{label} API가 요청을 처리하지 못했어요. 모델과 계정의 사용 권한을 확인해 주세요.")
    return result


def _api(prompt, cwd, vendor, model):
    try:
        validate_api_model(vendor, model)
    except ValueError as e:
        raise RuntimeError(str(e)) from None
    if not has_api_key(vendor):
        raise RuntimeError(f"먼저 AI 연결 화면에서 {API_VENDORS[vendor][0]} API 키를 입력해 주세요.")
    text, images = _context(prompt, cwd)
    content = [{"type": "input_text" if vendor == "openai" else "text", "text": text}]
    for path in images:
        mime = "image/png" if path.suffix.lower() == ".png" else "image/jpeg"
        data = base64.b64encode(path.read_bytes()).decode("ascii")
        if vendor == "openai":
            content.append({"type": "input_image", "image_url": f"data:{mime};base64,{data}"})
        elif vendor == "anthropic":
            content.append({"type": "image", "source": {"type": "base64", "media_type": mime, "data": data}})
        else:
            content.append({"type": "image_url", "image_url": {"url": f"data:{mime};base64,{data}"}})
    payload = {"model": model}
    if vendor == "openai":
        payload.update({"store": False, "input": [{"role": "user", "content": content}],
                        "text": {"format": {"type": "json_object"}}})
    else:
        payload.update({"messages": [{"role": "user", "content": content}], "max_tokens": 8192})
        if vendor == "deepseek":
            payload["response_format"] = {"type": "json_object"}
        if vendor == "openrouter":
            payload["provider"] = {"require_parameters": True, "allow_fallbacks": False}
    result = _request_json(vendor, payload)
    label = API_VENDORS[vendor][0]
    if vendor == "openai":
        if result.get("status") != "completed":
            raise RuntimeError(f"{label} API가 답변을 완료하지 못했어요. 모델과 입력 영상을 확인해 주세요.")
        answer = "".join(c.get("text", "") for item in result.get("output", [])
                         for c in item.get("content", []) if c.get("type") == "output_text")
    elif vendor == "anthropic":
        if result.get("stop_reason") not in ("end_turn", "stop_sequence"):
            raise RuntimeError(f"{label} API가 답변을 완료하지 못했어요. 더 짧은 영상으로 다시 시도해 주세요.")
        answer = "".join(c.get("text", "") for c in result.get("content", []) if c.get("type") == "text")
    else:
        choices = result.get("choices") or []
        if not choices or choices[0].get("finish_reason") != "stop":
            raise RuntimeError(f"{label} API가 답변을 완료하지 못했어요. 이미지 입력 모델과 입력 길이를 확인해 주세요.")
        answer = choices[0].get("message", {}).get("content") or ""
    try:
        return extract_json(answer), result.get("usage", {})
    except (TypeError, ValueError):
        raise RuntimeError(f"{label} API 응답을 읽지 못했어요. 다시 요청해 주세요.") from None


def ask(prompt, cwd, model, tries=3, resume=None, effort=None, output_schema=None):
    provider, _, name = model.partition(":")
    if output_schema is not None and provider != "codex":
        raise ValueError("이 출력 형식은 Codex 연결에서만 사용할 수 있어요.")
    if effort and (provider != "codex" or effort not in ("low", "medium", "high", "xhigh")):
        raise RuntimeError("선택한 모델에서 지원하는 추론 수준을 확인해 주세요.")
    if provider not in ("codex", *API_VENDORS):
        return _claude(prompt, cwd, model, tries, resume)
    started = time.monotonic()
    usage = {}
    if provider == "codex":
        data = _codex(prompt, cwd, name, effort=effort, output_schema=output_schema)
    else:
        data, usage = _api(prompt, cwd, provider, name)
    return data, {"cost": 0, "seconds": time.monotonic() - started, "session": None,
                  "cost_known": False, "usage": usage}
