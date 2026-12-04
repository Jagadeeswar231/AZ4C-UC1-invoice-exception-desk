import json
import os
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

CODE_DIR = Path(__file__).resolve().parent.parent
LOG_FILE = CODE_DIR / "logs" / "llm_calls.jsonl"


def _log_call(record: dict[str, Any]) -> None:
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    with LOG_FILE.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


def _call_gemini(
    system_prompt: str,
    user_prompt: str,
    model: str = "gemini-2.5-flash-lite",
    temperature: float = 0.0,
) -> tuple[str, dict[str, int]]:
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    base_url = os.environ.get("GEMINI_BASE_URL", "https://generativelanguage.googleapis.com").rstrip("/")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is not configured")

    url = f"{base_url}/v1beta/models/{model}:generateContent?key={api_key}"
    payload = {
        "systemInstruction": {"parts": [{"text": system_prompt}]},
        "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
        "generationConfig": {
            "temperature": temperature,
            "responseMimeType": "application/json",
        },
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    text = data["candidates"][0]["content"]["parts"][0]["text"]
    usage_meta = data.get("usageMetadata", {})
    usage = {
        "prompt_tokens": int(usage_meta.get("promptTokenCount", 0)),
        "completion_tokens": int(usage_meta.get("candidatesTokenCount", 0)),
    }
    return text, usage


def _call_groq(
    system_prompt: str,
    user_prompt: str,
    model: str = "openai/gpt-oss-120b",
    temperature: float = 0.0,
) -> tuple[str, dict[str, int]]:
    api_key = os.environ.get("GROQ_API_KEY", "").strip()
    base_url = os.environ.get("GROQ_BASE_URL", "https://api.groq.com").rstrip("/")
    if not api_key:
        raise RuntimeError("GROQ_API_KEY is not configured")

    url = f"{base_url}/openai/v1/chat/completions"
    payload = {
        "model": model,
        "temperature": temperature,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    text = data["choices"][0]["message"]["content"]
    usage_meta = data.get("usage", {})
    usage = {
        "prompt_tokens": int(usage_meta.get("prompt_tokens", 0)),
        "completion_tokens": int(usage_meta.get("completion_tokens", 0)),
    }
    return text, usage


def invoke_json_agent(
    trace_id: str,
    agent_name: str,
    system_prompt: str,
    user_prompt: str,
    preferred_provider: str = "gemini",
    max_retries: int = 2,
) -> dict[str, Any]:
    """Call an LLM with JSON output, exponential backoff, model fallback, and telemetry."""
    if agent_name == "OrchestratorPlanner":
        candidates = [
            ("gemini", "gemini-2.5-flash"),
            ("gemini", "gemini-2.5-flash-lite"),
        ]
    else:
        candidates = [
            ("gemini", "gemini-2.5-flash-lite"),
            ("gemini", "gemini-2.5-flash"),
        ]

    if os.environ.get("GROQ_API_KEY", "").strip():
        candidates.append(("groq", "openai/gpt-oss-120b"))

    last_err = None
    for provider, model in candidates:
        for attempt in range(max_retries + 1):
            t0 = time.perf_counter()
            try:
                if provider == "gemini":
                    raw_text, usage = _call_gemini(system_prompt, user_prompt, model=model)
                else:
                    raw_text, usage = _call_groq(system_prompt, user_prompt, model=model)

                parsed = json.loads(raw_text)
                latency_ms = round((time.perf_counter() - t0) * 1000, 1)
                _log_call(
                    {
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                        "trace_id": trace_id,
                        "agent": agent_name,
                        "provider": provider,
                        "model": model,
                        "attempt": attempt + 1,
                        "status": "ok",
                        "latency_ms": latency_ms,
                        **usage,
                    }
                )
                return parsed
            except (urllib.error.HTTPError, urllib.error.URLError, json.JSONDecodeError, KeyError, RuntimeError) as exc:
                last_err = exc
                latency_ms = round((time.perf_counter() - t0) * 1000, 1)
                _log_call(
                    {
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                        "trace_id": trace_id,
                        "agent": agent_name,
                        "provider": provider,
                        "model": model,
                        "attempt": attempt + 1,
                        "status": f"error:{type(exc).__name__}",
                        "detail": str(exc)[:240],
                        "latency_ms": latency_ms,
                    }
                )
                if attempt < max_retries:
                    time.sleep(0.5 * (2**attempt))

    raise RuntimeError(f"All LLM providers failed for {agent_name}: {last_err}")

