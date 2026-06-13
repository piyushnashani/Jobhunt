"""LLM-powered answer resolution for application form questions.

Supports:
- Google Gemini (set GEMINI_API_KEY)
- OpenAI (set OPENAI_API_KEY)
- Ollama local (set OLLAMA_URL, defaults to http://localhost:11434)

Set LLM_PROVIDER env var to choose: "gemini", "openai", or "ollama".
Default: tries gemini -> openai -> ollama based on which key is available.
"""

from __future__ import annotations

import json
import logging
import os
import re
from urllib.request import Request, urlopen
from urllib.error import URLError

logger = logging.getLogger("jobhunt.llm_answer")

# Cache to avoid repeated API calls for the same question
_answer_cache: dict[str, str | None] = {}


def _post_json(url: str, payload: dict, headers: dict | None = None) -> dict:
    """POST JSON and return parsed response."""
    data = json.dumps(payload).encode("utf-8")
    req_headers = {"Content-Type": "application/json"}
    if headers:
        req_headers.update(headers)
    request = Request(url, data=data, headers=req_headers, method="POST")
    with urlopen(request, timeout=30) as response:
        return json.loads(response.read().decode("utf-8"))


def _build_context_block(profile: dict, answers: dict) -> str:
    """Build a structured text block of all user data for the LLM."""
    candidate = profile.get("candidate", {})
    lines = ["=== CANDIDATE PROFILE ==="]
    for key, value in candidate.items():
        if value:
            lines.append(f"{key}: {value}")

    lines.append("\n=== SAVED ANSWERS ===")
    for key, value in answers.items():
        if value and str(value).strip():
            lines.append(f"{key}: {value}")

    prefs = profile.get("preferences", {})
    if prefs:
        lines.append("\n=== JOB PREFERENCES ===")
        for key, value in prefs.items():
            if value and key not in ("target_description_keywords",):
                if isinstance(value, list):
                    lines.append(f"{key}: {', '.join(str(v) for v in value)}")
                else:
                    lines.append(f"{key}: {value}")

    restricted = profile.get("restricted_companies", [])
    if restricted:
        lines.append(f"\nRestricted companies (DO NOT apply here): {', '.join(restricted)}")

    return "\n".join(lines)


SYSTEM_PROMPT = """You are a job application form assistant. Your task is to answer application form questions using ONLY the candidate's profile and saved answers provided below.

Rules:
1. Answer ONLY from the provided data. Never make up information.
2. Return ONLY the answer value, nothing else. No explanation, no prefix.
3. For yes/no questions, return exactly "Yes" or "No".
4. For numeric questions (years of experience, etc.), return just the number.
5. If the question asks about a specific technology/skill, match it to the closest relevant answer.
6. If no relevant information exists in the data, return exactly "UNKNOWN".
7. Keep answers concise and directly usable in a form field.
8. For salary questions, use the value from saved answers as-is.
9. For name fields: "first name" = first word of name, "last name" = remaining words.
10. Be smart about matching - "How many years of Python experience" maps to "years of python experience".
"""


def _ask_gemini(question: str, context: str, api_key: str) -> str | None:
    """Query Google Gemini API."""
    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.0-flash:generateContent?key={api_key}"
    payload = {
        "contents": [
            {
                "parts": [
                    {"text": f"{SYSTEM_PROMPT}\n\n{context}\n\n=== FORM QUESTION ===\n{question}\n\nAnswer:"}
                ]
            }
        ],
        "generationConfig": {
            "temperature": 0.1,
            "maxOutputTokens": 100,
        },
    }
    try:
        result = _post_json(url, payload)
        candidates = result.get("candidates", [])
        if candidates:
            parts = candidates[0].get("content", {}).get("parts", [])
            if parts:
                answer = parts[0].get("text", "").strip()
                if answer and answer.upper() != "UNKNOWN":
                    return answer
    except (URLError, Exception) as exc:
        logger.warning("Gemini API error: %s", exc)
    return None


def _ask_openai(question: str, context: str, api_key: str) -> str | None:
    """Query OpenAI API."""
    url = "https://api.openai.com/v1/chat/completions"
    payload = {
        "model": "gpt-4o-mini",
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": f"{context}\n\n=== FORM QUESTION ===\n{question}\n\nAnswer:"},
        ],
        "temperature": 0.1,
        "max_tokens": 100,
    }
    headers = {"Authorization": f"Bearer {api_key}"}
    try:
        result = _post_json(url, payload, headers=headers)
        choices = result.get("choices", [])
        if choices:
            answer = choices[0].get("message", {}).get("content", "").strip()
            if answer and answer.upper() != "UNKNOWN":
                return answer
    except (URLError, Exception) as exc:
        logger.warning("OpenAI API error: %s", exc)
    return None


def _ask_ollama(question: str, context: str, base_url: str) -> str | None:
    """Query local Ollama instance."""
    url = f"{base_url}/api/generate"
    payload = {
        "model": os.environ.get("OLLAMA_MODEL", "llama3.2"),
        "prompt": f"{SYSTEM_PROMPT}\n\n{context}\n\n=== FORM QUESTION ===\n{question}\n\nAnswer:",
        "stream": False,
        "options": {
            "temperature": 0.1,
            "num_predict": 100,
        },
    }
    try:
        result = _post_json(url, payload)
        answer = result.get("response", "").strip()
        if answer and answer.upper() != "UNKNOWN":
            return answer
    except (URLError, Exception) as exc:
        logger.debug("Ollama error (may not be running): %s", exc)
    return None


def _detect_provider() -> str:
    """Detect which LLM provider to use based on env vars."""
    explicit = os.environ.get("LLM_PROVIDER", "").strip().lower()
    if explicit:
        return explicit

    if os.environ.get("GEMINI_API_KEY", "").strip():
        return "gemini"
    if os.environ.get("OPENAI_API_KEY", "").strip():
        return "openai"
    return "ollama"


def resolve_answer_with_llm(
    question: str,
    profile: dict,
    answers: dict,
) -> str | None:
    """Use an LLM to find the best answer for a form question.
    
    Returns the answer string, or None if no answer could be determined.
    """
    # Check cache
    cache_key = question.strip().lower()
    if cache_key in _answer_cache:
        return _answer_cache[cache_key]

    context = _build_context_block(profile, answers)
    provider = _detect_provider()

    answer = None

    if provider == "gemini":
        api_key = os.environ.get("GEMINI_API_KEY", "").strip()
        if api_key:
            answer = _ask_gemini(question, context, api_key)
        else:
            logger.warning("GEMINI_API_KEY not set.")

    elif provider == "openai":
        api_key = os.environ.get("OPENAI_API_KEY", "").strip()
        if api_key:
            answer = _ask_openai(question, context, api_key)
        else:
            logger.warning("OPENAI_API_KEY not set.")

    elif provider == "ollama":
        base_url = os.environ.get("OLLAMA_URL", "http://localhost:11434").strip()
        answer = _ask_ollama(question, context, base_url)

    else:
        logger.warning("Unknown LLM_PROVIDER: %s", provider)

    # Clean up the answer
    if answer:
        # Remove quotes if the LLM wrapped it
        answer = answer.strip().strip('"').strip("'").strip()
        # Remove "Answer:" prefix if present
        answer = re.sub(r"^answer:\s*", "", answer, flags=re.IGNORECASE).strip()

    _answer_cache[cache_key] = answer
    return answer


def clear_answer_cache() -> None:
    """Clear the LLM answer cache."""
    _answer_cache.clear()


def is_llm_available() -> bool:
    """Check if any LLM provider is configured and reachable."""
    provider = _detect_provider()

    if provider == "gemini":
        return bool(os.environ.get("GEMINI_API_KEY", "").strip())
    if provider == "openai":
        return bool(os.environ.get("OPENAI_API_KEY", "").strip())
    if provider == "ollama":
        try:
            request = Request(
                f"{os.environ.get('OLLAMA_URL', 'http://localhost:11434')}/api/tags",
                headers={"Accept": "application/json"},
            )
            with urlopen(request, timeout=3) as response:
                return response.status == 200
        except Exception:
            return False
    return False
