"""Routing text to a hosted provider from the dashboard (TEXT_SERVICE_PLAN.md S-10):
the fixed verb per provider, `providers` through status --json, and the router card's
offer — none, one and two providers with a key. No stack, no backends: faked.

    .venv/bin/python -m pytest -q tests
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "appcode"))

from services import stackctl  # noqa: E402


def _fake_run(json_out: str | None):
    def run(verb, target=None):
        if verb == "status_json":
            if json_out is None:
                raise stackctl.StackError("no stack")
            return {"exit_code": 0, "stdout": json_out, "output": json_out, "duration_ms": 7}
        if verb == "frontends":
            return {"exit_code": 0, "stdout": "{}", "output": "{}", "duration_ms": 1}
        raise AssertionError(verb)
    return run


def _status(where: str = "local", providers: list | None = None) -> dict:
    return {
        "version": 1, "boot": "on",
        "route": {"text": "koboldcpp-local:5001", "where": where,
                  "router_config": "current", "via": "oracle-local:5001" if where != "local" else None,
                  "halo": "ready"},
        "providers": providers or [],
        "apps": [{"name": "router", "group": "backend", "label": "Hermes", "capability": "routing",
                  "port": 5001, "up": True, "container": "backend-router", "description": "Routes text"}],
        "warnings": [],
    }


# --- the verb ------------------------------------------------------------------

def test_one_fixed_verb_per_provider_and_no_target():
    v = stackctl.VERBS["route_text_openrouter"]
    assert v.argv == ["route", "openrouter"] and v.mutating and v.target is None
    assert stackctl.resolve("route_text_openrouter", None) == ["route", "openrouter"]
    with pytest.raises(stackctl.StackError):
        stackctl.resolve("route_text_openrouter", "openrouter")   # the browser never names one


# --- providers through status --json -------------------------------------------

def test_route_halo_state_passes_through_status(monkeypatch):
    # The stack computes the Halo hop's offer state ("ready" | "self" | "none");
    # the dashboard only reads it — this pins that it survives the round trip.
    data = _status()
    data["route"]["halo"] = "self"
    monkeypatch.setattr(stackctl, "run", _fake_run(json.dumps(data)))
    assert stackctl.status()["route"]["halo"] == "self"

@pytest.mark.parametrize("providers, keyed", [
    ([], []),
    ([{"name": "openrouter", "label": "OpenRouter", "has_key": False, "model": "m/x"}], []),
    ([{"name": "openrouter", "label": "OpenRouter", "has_key": True, "model": "m/x"}],
     ["openrouter"]),
    ([{"name": "openrouter", "label": "OpenRouter", "has_key": True, "model": "m/x"},
      {"name": "nanogpt", "label": "NanoGPT", "has_key": True, "model": None}],
     ["openrouter", "nanogpt"]),
])
def test_providers_come_through_status(monkeypatch, providers, keyed):
    monkeypatch.setattr(stackctl, "run", _fake_run(json.dumps(_status(providers=providers))))
    st = stackctl.status()
    assert [p["name"] for p in st["providers"] if p["has_key"]] == keyed


def test_providers_malformed_entries_dropped(monkeypatch):
    data = _status(providers=["nope", {"label": "no name"},
                              {"name": "openrouter", "label": "OpenRouter",
                               "has_key": True, "model": "m/x"}])
    monkeypatch.setattr(stackctl, "run", _fake_run(json.dumps(data)))
    st = stackctl.status()
    assert [p["name"] for p in st["providers"]] == ["openrouter"]


def test_where_openrouter_and_no_providers_field_still_parses(monkeypatch):
    data = _status(where="openrouter")
    del data["providers"]                      # an older stack's status
    monkeypatch.setattr(stackctl, "run", _fake_run(json.dumps(data)))
    st = stackctl.status()
    assert st["route"]["where"] == "openrouter" and st["providers"] == []


# --- the router card (needs wapyt; skipped in a venv without it) -----------------


# --- the local card's facts stay local when text is routed away (S-10) ----------


def _route_file(tmp_path, hop):
    f = tmp_path / "route.conf"
    f.write_text(f"set $kobold_up {hop};\n")
    return f


def test_routed_away_loaded_reads_the_local_container(monkeypatch, tmp_path):
    """Through the router, /api/v1/model answers for whoever is serving (the hosted
    model); the local card's Loaded must stay a fact about this machine's VRAM, so the
    read goes into the local container (inventory._local_kobold_get)."""
    from services import inventory

    monkeypatch.setattr(inventory, "ROUTE_FILE", _route_file(tmp_path, "oracle-local:5001"))
    calls = []

    def fake_run(argv, **_):
        calls.append(argv)
        class R:
            returncode = 0
            stdout = '{"result": "koboldcpp/Qwen3.5-9B-Uncensored-HauhauCS-Aggressive"}'
        return R()

    monkeypatch.setattr(inventory.subprocess, "run", fake_run)
    assert inventory.running_model() == "Qwen3.5-9B-Uncensored-HauhauCS-Aggressive"
    assert calls and calls[0][:3] == ["podman", "exec", "koboldcpp-local"]


def test_routed_away_context_reads_the_local_container(monkeypatch, tmp_path):
    from services import inventory

    monkeypatch.setattr(inventory, "ROUTE_FILE", _route_file(tmp_path, "oracle-local:5001"))

    def fake_run(argv, **_):
        class R:
            returncode = 0
            stdout = '{"value": 32768}'
        return R()

    monkeypatch.setattr(inventory.subprocess, "run", fake_run)
    assert inventory.running_context() == 32768


def test_local_route_still_reads_the_router(monkeypatch, tmp_path):
    from services import inventory

    monkeypatch.setattr(inventory, "ROUTE_FILE", _route_file(tmp_path, "koboldcpp-local:5001"))

    def fail(*a, **k):
        raise AssertionError("podman exec used while text is local")

    monkeypatch.setattr(inventory.subprocess, "run", fail)

    def no_router(*a, **k):
        raise inventory.urllib.error.URLError("no router in the test")

    monkeypatch.setattr(inventory.urllib.request, "urlopen", no_router)
    assert inventory.running_model() is None      # the router is unreachable here: best-effort None
