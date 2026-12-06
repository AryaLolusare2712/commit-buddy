"""Optional Gemini LLM integration for commit-buddy."""

import json
import os
from pathlib import Path
import urllib.error
import urllib.request

MAX_DIFF_CHARS = 8000
DEFAULT_MODEL = "gemini-2.0-flash"


def load_dotenv(env_path: Path) -> None:
    """Minimal stdlib .env loader; never overwrites existing os.environ keys."""
    if not env_path.is_file():
        return
    for line in env_path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        k, v = stripped.split("=", 1)
        key = k.strip()
        val = v.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = val


def suggest_with_llm(
    diff_text: str,
    cwd: Path | None = None,
    opener=urllib.request.urlopen,
) -> list[str]:
    """Call Gemini REST API for 3 conventional commit messages; raise RuntimeError on any failure."""
    base = cwd or Path.cwd()
    load_dotenv(base / ".env")
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is not set.")

    model = os.environ.get("GEMINI_MODEL", DEFAULT_MODEL).strip() or DEFAULT_MODEL
    truncated = diff_text[:MAX_DIFF_CHARS]
    prompt = (
        "Suggest exactly 3 concise conventional commit messages (under 72 chars each, "
        "format `type(scope): subject` or `type: subject`) for the following staged git diff. "
        "Return ONLY a JSON array of 3 strings.\n\n"
        f"{truncated}"
    )

    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    payload = json.dumps({"contents": [{"parts": [{"text": prompt}]}]}).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=payload,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "x-goog-api-key": api_key,
        },
    )

    try:
        with opener(req, timeout=15) as resp:
            body = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, ValueError) as exc:
        raise RuntimeError(f"LLM request failed: {type(exc).__name__}") from exc

    try:
        raw_text = body["candidates"][0]["content"]["parts"][0]["text"].strip()
        if raw_text.startswith("```"):
            raw_text = raw_text.strip("`").lstrip("json").strip()
        suggestions = json.loads(raw_text)
        if not isinstance(suggestions, list) or len(suggestions) < 3:
            raise ValueError("Expected JSON list of 3 commit messages.")
        return [str(s).strip()[:72] for s in suggestions[:3]]
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise RuntimeError("Could not parse LLM commit suggestions.") from exc
