"""
Minimal chat client for the evals: Google Gemini through its OpenAI-compatible endpoint (free tier).
Paces calls and retries on rate limits, so a long eval run survives the free-tier quotas.
"""

import os
import time

import httpx

URL = "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
MIN_INTERVAL = float(os.environ.get("EVAL_MIN_INTERVAL", "4.5"))   # ~13 requests/minute
_last = [0.0]


class LLMError(Exception):
    pass


class QuotaExhausted(LLMError):
    """The free tier's daily request limit for this model is used up; retrying today is pointless."""


def chat(model, messages, tools=None, temperature=0.4):
    """One chat completion. Returns the message dict (content and/or tool_calls)."""
    body = {"model": model, "messages": messages, "temperature": temperature}
    if tools:
        body["tools"] = tools
    key = os.environ.get("GEMINI_API_KEY", "")
    if not key:
        raise LLMError("GEMINI_API_KEY is not set")
    delay = 10
    for attempt in range(8):
        wait = MIN_INTERVAL - (time.time() - _last[0])
        if wait > 0:
            time.sleep(wait)
        _last[0] = time.time()
        try:
            r = httpx.post(URL, json=body, headers={"Authorization": "Bearer " + key}, timeout=90)
        except httpx.HTTPError as e:
            err = "network: %s" % e
        else:
            if r.status_code == 200:
                choices = r.json().get("choices") or []
                if choices:
                    return choices[0]["message"]
                err = "empty response"
            elif r.status_code == 429 and "PerDay" in r.text:
                raise QuotaExhausted("daily free-tier quota used up for %s" % model)
            elif r.status_code in (429, 500, 502, 503, 504):
                err = "HTTP %d" % r.status_code
            else:
                raise LLMError("HTTP %d: %s" % (r.status_code, r.text[:300]))
        print("    (model busy: %s; retrying in %ds)" % (err, delay), flush=True)
        time.sleep(delay)
        delay = min(delay * 2, 120)
    raise LLMError("gave up after retries: %s" % err)


def _clean_schema(s):
    """JSON Schema as the Gemini endpoint accepts it: no titles, Optional[X] as plain X."""
    if isinstance(s, dict):
        s = dict(s)
        s.pop("title", None)
        s.pop("default", None)
        if "anyOf" in s:
            options = [o for o in s["anyOf"] if o.get("type") != "null"]
            if len(options) == 1:
                merged = dict(options[0])
                if "description" in s:
                    merged["description"] = s["description"]
                s = merged
        return {k: _clean_schema(v) for k, v in s.items()}
    if isinstance(s, list):
        return [_clean_schema(x) for x in s]
    return s


def tools_from_mcp(mcp_tools):
    return [{"type": "function", "function": {"name": t.name, "description": t.description or "",
                                              "parameters": _clean_schema(t.inputSchema)}}
            for t in mcp_tools]
