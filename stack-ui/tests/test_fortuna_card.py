"""The Fortuna card states where Fortuna runs on every host (ai_ecosystem#94).
Needs wapyt to import the dashboard; skipped whole in a venv without it.

    .venv/bin/python -m pytest -q tests/test_fortuna_card.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "appcode"))

pytest.importorskip("wapyt")
from ui import dashboard  # noqa: E402


def _card(ov: dict):
    c = dashboard._Cards.__new__(dashboard._Cards)
    c.ov = ov
    c.app = type("A", (), {"busy": False})()
    return c


def _fortuna(**facts) -> dict:
    base = {"up": True, "model": "fake-a", "selected": "fake-a",
            "selected_integrity": "verified", "restart_needed": False,
            "ngl": None, "ngl_effective": 99, "ngl_invalid": False, "n_layers": None}
    return {**base, **facts}


def test_gpu_line_is_stated_when_fortuna_env_is_missing():
    # The fresh-install gap: no fortuna.env, and the card used to say nothing.
    html = _card({"a": {}})._fortuna_body({"name": "fortuna", "up": True}, _fortuna())
    assert "not pinned" in html
    assert "all layers on the GPU" in html


def test_cpu_run_is_stated():
    html = _card({})._fortuna_body({"name": "fortuna", "up": True},
                                   _fortuna(ngl=0, ngl_effective=0))
    assert "runs on the CPU" in html
    assert "NGL=0" in html


def test_partial_offload_states_the_layers():
    html = _card({})._fortuna_body({"name": "fortuna", "up": True},
                                   _fortuna(ngl=5, ngl_effective=5, n_layers=36))
    assert "5 of 36 layers" in html


def test_partial_offload_without_a_layer_count_still_states_the_layers():
    html = _card({})._fortuna_body({"name": "fortuna", "up": True},
                                   _fortuna(ngl=5, ngl_effective=5))
    assert "5 layers" in html


def test_explicit_all_layers_is_stated():
    html = _card({})._fortuna_body({"name": "fortuna", "up": True},
                                   _fortuna(ngl=99, ngl_effective=99))
    assert "all layers on the GPU" in html
    assert "NGL=99" in html


def test_invalid_ngl_is_a_bad_line():
    html = _card({})._fortuna_body({"name": "fortuna", "up": True},
                                   _fortuna(ngl_invalid=True))
    assert "not a whole" in html


def test_gpu_less_host_reads_as_cpu_even_with_all_layers_pinned():
    # gpu == "none" forces ngl_effective to 0 whatever NGL= says.
    html = _card({})._fortuna_body({"name": "fortuna", "up": True},
                                   _fortuna(ngl=99, ngl_effective=0))
    assert "runs on the CPU" in html
