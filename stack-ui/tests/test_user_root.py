"""The user data root (lib/host.sh user_root_load): where it is, what is refused, and how
`stack` reports it. USER_DATA_ROOT_PLAN.md S-1."""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

STACK = Path(__file__).resolve().parents[2] / "stack"


@pytest.fixture()
def run(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    eco = tmp_path / "dev" / "eco"   # its parent is not above home
    (eco / "some_repo" / ".git").mkdir(parents=True)
    host_env = tmp_path / "host.env"

    def run(*args, root=None, host_env_text=None):
        env = {"PATH": os.environ["PATH"], "HOME": str(home), "AI_ECOSYSTEM": str(eco),
               "STACK_GPU": "none", "HOST_ENV_FILE": str(host_env)}
        if root is not None:
            env["JOTUNHEIM_USER_ROOT"] = root
        if host_env_text is not None:
            host_env.write_text(host_env_text)
        out = subprocess.run([str(STACK), *args], capture_output=True, text=True,
                             stdin=subprocess.DEVNULL, env=env)
        return out

    def user_root(**kw):
        out = run("frontends", "--json", **kw)
        assert out.returncode == 0, out.stderr
        return json.loads(out.stdout)["user_root"]

    return dict(run=run, user_root=user_root, home=home, eco=eco)


def test_default_is_jotunheimPress_in_home(run):
    assert run["user_root"]() == {"path": f"{run['home']}/jotunheimPress", "exists": False,
                                  "error": None}
    (run["home"] / "jotunheimPress").mkdir()
    assert run["user_root"]()["exists"] is True


def test_host_env_then_environment(run, tmp_path):
    assert run["user_root"](host_env_text="USER_ROOT=~/files\n")["path"] == f"{run['home']}/files"
    got = run["user_root"](root=str(tmp_path / "elsewhere"), host_env_text="USER_ROOT=~/files\n")
    assert got["path"] == str(tmp_path / "elsewhere")


def test_path_is_normalised(run, tmp_path):
    assert run["user_root"](root=f"{tmp_path}/a/../b//")["path"] == str(tmp_path / "b")


@pytest.mark.parametrize("root, why", [
    ("relative/path", "absolute"),
    ("/", "it is /"),
    ("HOME", "home folder"),
    ("HOME/..", "home folder"),
    ("/etc/jp", "system folder (/etc)"),
    ("/usr/local/jp", "system folder (/usr)"),
    ("ECO", "ecosystem folder"),
    ("ECO/..", "ecosystem folder"),
    ("ECO/some_repo/files", "inside the repo"),
    ("/no/such/disk/jotunheimPress", "parent folder"),
])
def test_refused(run, root, why):
    root = root.replace("HOME", str(run["home"])).replace("ECO", str(run["eco"]))
    got = run["user_root"](root=root)
    assert got["path"] is None and why in got["error"], got


def test_a_folder_in_the_ecosystem_that_is_not_a_repo_is_allowed(run):
    assert run["user_root"](root=str(run["eco"] / "userdata"))["error"] is None


def test_status_json_carries_it(run):
    out = run["run"]("status", "--json")
    assert json.loads(out.stdout)["user_root"]["path"] == f"{run['home']}/jotunheimPress"


def test_doctor_reports_it_and_a_second_casing(run):
    assert f"user data: {run['home']}/jotunheimPress (not created yet)" in run["run"]("doctor").stdout
    (run["home"] / "jotunheimPress").mkdir()
    (run["home"] / "jotunheimpress").mkdir()
    out = run["run"]("doctor").stdout
    assert "differs from the user data root" in out and "only by case" in out


def test_doctor_warns_about_a_refused_root(run):
    assert "can't be used: it is /" in run["run"]("doctor", root="/").stdout


def test_status_json_names_a_frontends_folder_once_it_has_one(run):
    app = run["eco"] / "demo"
    app.mkdir()
    (app / "frontend.json").write_text(json.dumps({
        "repo": "demo", "port": 7890, "health": "http://127.0.0.1:1/h", "container": "demo",
        "start": "run.sh"}))
    (app / "run.sh").write_text("#!/bin/sh\n")
    (app / "run.sh").chmod(0o755)

    def files():
        apps = json.loads(run["run"]("status", "--json").stdout)["apps"]
        return next(a for a in apps if a["name"] == "demo")["files"]

    assert files() is None
    (run["home"] / "jotunheimPress" / "demo").mkdir(parents=True)
    assert files() == f"{run['home']}/jotunheimPress/demo"


def test_the_dashboard_passes_the_root_to_stack():
    import sys
    sys.path.insert(0, str(STACK.parent / "stack-ui" / "appcode"))
    from services import stackctl
    assert "JOTUNHEIM_USER_ROOT" in stackctl._PASSTHROUGH
