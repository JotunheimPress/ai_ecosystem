"""The image's own healthcheck must probe the address the server actually binds.

On a BIND-pinned host (R-8 family), run-podman.sh passes STACK_UI_HOST=<pinned IP> and
uvicorn listens on that IP only — never on loopback. A healthcheck that curls 127.0.0.1
then reads the container unhealthy while the dashboard answers fine (found live on the
Halo, 2026-12-31). Drift test: the HEALTHCHECK keeps the env fallback, and the build
sites keep --format docker (podman drops docker-format HEALTHCHECK without it).

    .venv/bin/python -m pytest -q tests/test_containerfile_health.py
"""
from __future__ import annotations

import re
from pathlib import Path

UI = Path(__file__).resolve().parents[1]


def test_healthcheck_probes_the_bound_host():
    text = (UI / "Containerfile").read_text()
    # CMD sits on its own continuation line after the HEALTHCHECK options.
    m = re.search(r"^\s*CMD\s+(curl.*)$", text, re.M)
    assert m, "the HEALTHCHECK's curl CMD line not found in the Containerfile"
    cmd = m.group(1)
    assert "${STACK_UI_HOST:-127.0.0.1}" in cmd, cmd
    assert ":7863/api/health" in cmd, cmd


def test_build_sites_pass_docker_format():
    assert "--format docker" in (UI / "run-podman.sh").read_text()
    stack = (UI.parents[0] / "stack").read_text()
    assert "--format docker" in stack, "stack install stackui must build with --format docker"
