#!/usr/bin/env python3
"""orctl probe — mine a live OpenRouter account for the Management API's
real shapes (design: docs/design-openrouter-management.md).

The management key is read from a 0600 file or stdin, never argv. Every
captured response is redacted (raw key values -> <REDACTED>) before it
lands in tests/captured/ — those files seed fake_openrouter.py.

Usage:
    python3 tools/orctl/probe.py --key-file ~/.config/orctl/mgmt-key
    python3 tools/orctl/probe.py            # key on stdin
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.request

BASE = "https://openrouter.ai/api/v1"
HERE = os.path.dirname(os.path.abspath(__file__))
CAPTURED = os.path.join(HERE, "tests", "captured")


def _redact(obj):
    """Replace any raw key material with <REDACTED>; keep shapes/hashes."""
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if k in ("key", "raw_key", "secret") and isinstance(v, str):
                out[k] = "<REDACTED>"
            else:
                out[k] = _redact(v)
        return out
    if isinstance(obj, list):
        return [_redact(x) for x in obj]
    return obj


def _call(method: str, path: str, key: str, body=None, label: str = ""):
    """One request; returns (status, parsed). The key is never printed."""
    req = urllib.request.Request(
        BASE + path,
        data=json.dumps(body).encode() if body is not None else None,
        method=method,
        headers={
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
            "HTTP-Referer": "https://github.com/JotunheimPress/ai_ecosystem",
            "X-Title": "AI Ecosystem orctl probe",
        })
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            status, payload = r.status, json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        status = e.code
        try:
            payload = json.loads(e.read().decode())
        except Exception:
            payload = {"raw": repr(e)}
    name = (label or (method + path.replace("/", "_")))
    cap = os.path.join(CAPTURED, f"{name}.json")
    with open(cap, "w") as f:
        json.dump({"request": {"method": method, "path": path,
                               "body": body},
                   "status": status, "response": _redact(payload)},
                  f, indent=1, sort_keys=True)
        f.write("\n")
    print(f"{method} {path} -> {status}  (captured {os.path.basename(cap)})")
    return status, payload


def main() -> int:
    args = sys.argv[1:]
    key = ""
    if "--key-file" in args:
        path = args[args.index("--key-file") + 1]
        mode = oct(os.stat(path).st_mode & 0o777)
        if mode not in ("0o600", "0o400"):
            print(f"refusing: {path} is mode {mode} (want 0600/0400)")
            return 2
        key = open(path).read().strip()
    else:
        print("management key on stdin:")
        key = sys.stdin.readline().strip()
    if not key:
        print("no key")
        return 2
    os.makedirs(CAPTURED, exist_ok=True)

    # public first (no key needed)
    _call("GET", "/models", key, label="models_public")
    time.sleep(1)

    # the calling key itself
    _call("GET", "/key", key, label="key_self")
    time.sleep(1)
    _call("GET", "/credits", key, label="credits")
    time.sleep(1)

    # the key list (the core management payload)
    _call("GET", "/keys", key, label="keys_list")
    time.sleep(1)

    # creation: baseline, then optional fields probed one at a time so
    # accepted vs rejected field names are captured exactly.
    created = []
    probes = [
        ("create_baseline", {"name": "orctl-probe-baseline"}),
        ("create_limit", {"name": "orctl-probe-limit", "limit": 1.0}),
        ("create_expires", {"name": "orctl-probe-expires",
                            "limit": 1.0,
                            "expires_at": "2027-01-31T00:00:00Z"}),
        ("create_free", {"name": "orctl-probe-free", "limit": 0.0,
                         "free_model": True}),
        ("create_labels", {"name": "orctl-probe-labels",
                           "labels": ["orctl", "probe"]}),
    ]
    for label, body in probes:
        status, payload = _call("POST", "/keys", key, body, label)
        data = (payload or {}).get("data") or {}
        if status in (200, 201) and data.get("hash"):
            created.append(data["hash"])
        time.sleep(2)

    # per-model endpoints for the D-7 question (a couple of known ids)
    _, models = (None, {})
    try:
        models = json.load(open(os.path.join(CAPTURED, "models_public.json")))[
            "response"]
    except Exception:
        pass
    ids = [m.get("id") for m in (models.get("data") or [])
           if m.get("id")][:2]
    for mid in ids:
        _call("GET", f"/models/{mid}/endpoints", key, None,
              label="model_endpoints")
        time.sleep(1)

    # cleanup: the probe deletes only keys IT created
    for h in created:
        _call("DELETE", f"/keys/{h}", key, label="delete_created")
        time.sleep(1)
    _call("GET", "/keys", key, label="keys_list_after")
    print("\nprobe done; captures in", CAPTURED)
    return 0


if __name__ == "__main__":
    sys.exit(main())
