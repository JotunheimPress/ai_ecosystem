"""Shared for every test: keep `stack` away from the real user data root.

Starting a frontend creates the user data root (~/jotunheimPress unless JOTUNHEIM_USER_ROOT
says otherwise), so a test that starts one would create it in the real home folder."""
from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _scratch_user_root(tmp_path_factory, monkeypatch):
    monkeypatch.setenv("JOTUNHEIM_USER_ROOT", str(tmp_path_factory.mktemp("home") / "jotunheimPress"))
