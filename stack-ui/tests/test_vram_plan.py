"""The planner's budget on each host profile (INST-002 R-5).

`vram.plan()` already subtracts the ComfyUI checkpoint and Fortuna's share from one
pool; what the AMD appliance changes is the hold-back: on the unified-memory box the
OS shares the physical RAM the pool borrows, so the 12 GB card's desktop allowance is
not enough (design-inst002-halo-bringup.md R-5; HALO_PLAN.md).
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "appcode"))

from services import vram  # noqa: E402


def test_headroom_default_is_the_12gb_desktop_allowance(monkeypatch):
    monkeypatch.delenv("STACK_GPU", raising=False)
    assert vram.headroom_bytes() == vram.DESKTOP_HEADROOM


def test_headroom_amd_is_the_unified_os_allowance(monkeypatch):
    monkeypatch.setenv("STACK_GPU", "amd")
    assert vram.headroom_bytes() == vram.UNIFIED_OS_HEADROOM
    assert vram.UNIFIED_OS_HEADROOM > vram.DESKTOP_HEADROOM


def test_plan_budget_subtracts_the_profile_headroom(monkeypatch):
    monkeypatch.setenv("STACK_GPU", "amd")
    meta = {"arch": "qwen3", "n_layers": 48, "n_heads": 8, "n_kv_heads": 4,
            "key_len": 128, "value_len": 128, "n_embd": 4096, "train_ctx": 40960}
    monkeypatch.setattr(vram, "gguf_meta", lambda _p: meta)
    model = Path("/models/fake.gguf")
    pool = 94 * 1024**3          # the measured unified pool on the Halo
    r = vram.plan(model, model_size=8 * 1024**3, checkpoint_size=0, vram_total=pool)
    assert r["headroom"] == vram.UNIFIED_OS_HEADROOM
    assert r["budget"] == pool - vram.UNIFIED_OS_HEADROOM
    assert r["suggested_layers"] == r["n_layers"] and r["fits_fully"]
