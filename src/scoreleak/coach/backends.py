"""Flexible AI coach backends using standard API keys, local CLIs, or paste mode.

Public open-source default: standard API keys (`ANTHROPIC_API_KEY`,
`OPENAI_API_KEY`, `GEMINI_API_KEY`) via stdlib `urllib.request` (zero external
SDK dependencies), alongside optional local CLI (`claude`, `codex`) and a
universal copy-paste route that runs through the exact same code checker.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import urllib.error
import urllib.request
from typing import Any

from scoreleak.coach.brief import render_coach_prompt


class BackendError(RuntimeError):
    """Raised when an AI backend is unconfigured or fails to return valid JSON."""


def detect_available_backends() -> dict[str, bool]:
    return {
        "anthropic": bool(os.environ.get("ANTHROPIC_API_KEY")),
        "openai": bool(os.environ.get("OPENAI_API_KEY")),
        "gemini": bool(os.environ.get("GEMINI_API_KEY")),
        "claude_cli": shutil.which("claude") is not None,
        "codex_cli": shutil.which("codex") is not None,
        "paste": True,
    }


def _extract_json_object(text: str) -> dict[str, Any]:
    raw = (text or "").strip()
    if raw.startswith("```"):
        lines = raw.splitlines()
        raw = "\n".join(lines[1:-1] if lines[-1].strip().startswith("```") else lines[1:]).strip()
    start = raw.find("{")
    end = raw.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise BackendError("Backend response did not contain a JSON object")
    try:
        obj = json.loads(raw[start : end + 1])
    except json.JSONDecodeError as exc:
        raise BackendError(f"Backend returned invalid JSON: {exc}") from exc
    if not isinstance(obj, dict):
        raise BackendError("Expected top-level JSON object")
    return obj


def _post_json(url: str, headers: dict[str, str], body: dict[str, Any], timeout: int = 90) -> dict[str, Any]:
    data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json", **headers}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:300]
        raise BackendError(f"HTTP {exc.code} from {url}: {detail}") from exc
    except Exception as exc:
        raise BackendError(f"Request failed for {url}: {exc}") from exc


def run_anthropic(brief: dict[str, Any], model: str | None = None) -> dict[str, Any]:
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        raise BackendError("ANTHROPIC_API_KEY is not set")
    mdl = model or os.environ.get("SCORELEAK_MODEL") or "claude-sonnet-4-5"
    resp = _post_json(
        "https://api.anthropic.com/v1/messages",
        headers={"x-api-key": api_key, "anthropic-version": "2023-06-01"},
        body={
            "model": mdl,
            "max_tokens": 4096,
            "messages": [{"role": "user", "content": render_coach_prompt(brief)}],
        },
    )
    text = "".join(b.get("text", "") for b in resp.get("content", []) if b.get("type") == "text")
    return _extract_json_object(text)


def run_openai(brief: dict[str, Any], model: str | None = None) -> dict[str, Any]:
    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key:
        raise BackendError("OPENAI_API_KEY is not set")
    mdl = model or os.environ.get("SCORELEAK_MODEL") or "gpt-4.1"
    base_url = os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    resp = _post_json(
        f"{base_url}/chat/completions",
        headers={"Authorization": f"Bearer {api_key}"},
        body={
            "model": mdl,
            "response_format": {"type": "json_object"},
            "messages": [{"role": "user", "content": render_coach_prompt(brief)}],
        },
    )
    text = resp["choices"][0]["message"]["content"]
    return _extract_json_object(text)


def run_gemini(brief: dict[str, Any], model: str | None = None) -> dict[str, Any]:
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise BackendError("GEMINI_API_KEY is not set")
    mdl = model or os.environ.get("SCORELEAK_MODEL") or "gemini-2.5-pro"
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{mdl}:generateContent?key={api_key}"
    resp = _post_json(
        url,
        headers={},
        body={
            "contents": [{"parts": [{"text": render_coach_prompt(brief)}]}],
            "generationConfig": {"responseMimeType": "application/json"},
        },
    )
    text = resp["candidates"][0]["content"]["parts"][0]["text"]
    return _extract_json_object(text)


def run_claude_cli(brief: dict[str, Any], model: str | None = None) -> dict[str, Any]:
    if not shutil.which("claude"):
        raise BackendError("`claude` CLI not found on PATH")
    cmd = ["claude", "-p", "--output-format", "json", "--json-schema", json.dumps(brief["schema"])]
    if model:
        cmd.extend(["--model", model])
    proc = subprocess.run(cmd, input=render_coach_prompt(brief), capture_output=True, text=True, timeout=180)
    if proc.returncode != 0:
        raise BackendError(f"`claude -p` failed ({proc.returncode}): {proc.stderr[:300]}")
    outer = _extract_json_object(proc.stdout)
    if isinstance(outer.get("structured_output"), dict):
        return outer["structured_output"]
    if isinstance(outer.get("result"), str):
        return _extract_json_object(outer["result"])
    return outer


def run_codex_cli(brief: dict[str, Any], model: str | None = None) -> dict[str, Any]:
    if not shutil.which("codex"):
        raise BackendError("`codex` CLI not found on PATH")
    cmd = ["codex", "exec", "-"]
    if model:
        cmd.extend(["-m", model])
    proc = subprocess.run(cmd, input=render_coach_prompt(brief), capture_output=True, text=True, timeout=180)
    if proc.returncode != 0:
        raise BackendError(f"`codex exec` failed ({proc.returncode}): {proc.stderr[:300]}")
    return _extract_json_object(proc.stdout)


def run_backend(brief: dict[str, Any], backend: str = "auto", model: str | None = None) -> tuple[str, dict[str, Any]]:
    """Select and execute a backend. Prefers standard API keys over local CLI tools."""
    choice = (backend or "auto").lower()
    if choice == "auto":
        avail = detect_available_backends()
        for name in ("anthropic", "openai", "gemini", "claude_cli", "codex_cli"):
            if avail[name]:
                choice = name
                break
        else:
            raise BackendError(
                "No API key (ANTHROPIC_API_KEY / OPENAI_API_KEY / GEMINI_API_KEY) or CLI found. "
                "Use `--backend paste` to export the prompt and paste JSON back."
            )

    runners = {
        "anthropic": run_anthropic,
        "openai": run_openai,
        "gemini": run_gemini,
        "claude": run_claude_cli,
        "claude_cli": run_claude_cli,
        "codex": run_codex_cli,
        "codex_cli": run_codex_cli,
    }
    if choice not in runners:
        raise BackendError(f"Unknown backend {choice!r}")
    return choice, runners[choice](brief, model=model)
