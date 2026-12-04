"""A client for Oracle, Pantheon AI Ecosystem's text service. Standard library only: copy it as it is.

Oracle's API is OpenAI-shaped, with KoboldCPP's sampler names as extra top-level fields
(docs/wiki/text-api.md in ai_ecosystem). Ask `capabilities()` what the engine can do before
sending optional features: an engine without grammar answers 422.
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from typing import Iterator

URL = os.environ.get("ORACLE_URL", "http://oracle:5001").rstrip("/")


class OracleError(RuntimeError):
    """Oracle or its engine refused or failed the request; the message says which."""


def _request(path: str, body: dict | None = None, timeout: float = 300):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(URL + path, data=data,
                                 headers={"Content-Type": "application/json"} if data else {})
    try:
        return urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.HTTPError as e:
        raise OracleError(f"{path}: {e.code} {e.read()[:300].decode(errors='replace')}") from None
    except (urllib.error.URLError, OSError) as e:
        raise OracleError(f"{path}: Oracle is not answering ({e})") from None


def _json(path: str, body: dict | None = None, timeout: float = 300) -> dict:
    with _request(path, body, timeout) as r:
        return json.load(r)


_caps: tuple[float, dict] | None = None


def capabilities(max_age: float = 30) -> dict:
    """{"engine", "where", "model", "context", "leaves_machine", "engine_up", "features"}.

    Cached for `max_age` seconds: the route can change while the app runs (`stack route`), so
    don't keep it forever. `engine_up: false` means Oracle is fine but the model isn't answering.
    """
    global _caps
    if _caps is None or time.monotonic() - _caps[0] > max_age:
        _caps = (time.monotonic(), _json("/oracle/v1/capabilities", timeout=10))
    return _caps[1]


def chat(messages: list[dict], **params) -> str:
    """One chat reply. params: max_tokens, temperature, stop, seed, rep_pen, min_p, genkey, …"""
    r = _json("/v1/chat/completions", {"messages": messages, **params})
    return r["choices"][0]["message"]["content"]


def complete(prompt: str, **params) -> dict:
    """A raw prompt (your own template). Returns {"text", "finish_reason"}; "length" = cut off."""
    c = _json("/v1/completions", {"prompt": prompt, **params})["choices"][0]
    return {"text": c["text"], "finish_reason": c.get("finish_reason")}


def stream(path: str, body: dict) -> Iterator[str]:
    """The text of each event, for "/v1/chat/completions" or "/v1/completions".

    Give the request a `genkey` so `abort(genkey)` can stop it; closing the iterator early (the
    caller left) also stops the generation when it has one.
    """
    with _request(path, {**body, "stream": True}) as r:
        for line in r:
            line = line.strip()
            if not line.startswith(b"data:"):
                continue
            data = line[5:].strip()
            if data == b"[DONE]":
                return
            choice = json.loads(data)["choices"][0]
            yield choice.get("text") or (choice.get("delta") or {}).get("content") or ""


def tokencount(text: str) -> tuple[int, bool]:
    """(tokens, exact). Not exact on engines that can't count; leave a margin then."""
    r = _json("/oracle/v1/tokencount", {"text": text}, timeout=30)
    return r["tokens"], r["exact"]


def abort(genkey: str) -> None:
    """Stop the generation started with this genkey. Best effort: it may have finished."""
    try:
        _json("/oracle/v1/abort", {"genkey": genkey}, timeout=10)
    except OracleError:
        pass
