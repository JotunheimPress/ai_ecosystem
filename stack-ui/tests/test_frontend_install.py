"""`stack frontend available|add|update|remove` against a real git origin and a test
catalog (STACK_CATALOG), in a throwaway ecosystem (AI_ECOSYSTEM). podman is a fake that
only logs, so nothing here touches the machine's containers."""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

STACK = Path(__file__).resolve().parents[2] / "stack"


def _git(cwd, *args):
    subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True,
                   env={**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
                        "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"})


def _exe(path: Path, body: str):
    path.write_text("#!/bin/sh\n" + body)
    path.chmod(0o755)


def _manifest(**over):
    return {"repo": "demo", "brand": "Demo", "description": "A test frontend", "port": 7890,
            "health": "http://127.0.0.1:1/health", "container": "demo", "start": "run.sh",
            "build": "build.sh --quiet", **over}


@pytest.fixture()
def env(tmp_path):
    """An origin repo tagged v0.2.0 and v0.10.0, a catalog naming it, an empty ecosystem."""
    origin = tmp_path / "src" / "demo"     # named like the repo: stack warns otherwise
    origin.mkdir(parents=True)
    _git(origin, "init", "-q", "-b", "main")
    (origin / "frontend.json").write_text(json.dumps(_manifest()))
    _exe(origin / "run.sh", "exit 0\n")
    _exe(origin / "build.sh", 'echo "$1 $(git describe --tags --always)" >> built.log\n')
    (origin / ".gitignore").write_text("built.log\ndata/\n__pycache__/\n")
    _git(origin, "add", "-A")
    _git(origin, "commit", "-qm", "one")
    _git(origin, "tag", "v0.2.0")
    _git(origin, "commit", "-qm", "two", "--allow-empty")
    _git(origin, "tag", "v0.10.0")
    _git(origin, "commit", "-qm", "unreleased", "--allow-empty")

    eco = tmp_path / "eco"
    eco.mkdir()
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    log = tmp_path / "podman.log"
    _exe(bin_ / "podman", f'echo "$*" >> {log}\n'
                          'case "$1 $2" in "container inspect") echo localhost/demo:latest;; esac\n'
                          'exit 0\n')
    catalog = tmp_path / "frontends.json"

    def write_catalog(**over):
        entry = {"repo": "demo", "url": f"file://{origin}", "brand": "Demo", "port": 7890,
                 "container": "demo", "needs": ["text"], **over}
        catalog.write_text(json.dumps({"version": 1, "frontends": [entry]}))

    write_catalog()

    def run(*args, check=True, allow_file=False, extra=None):
        # allow_file: let git fetch the tests' file:// submodules, which it refuses by default.
        out = subprocess.run(
            [str(STACK), *args], capture_output=True, text=True, stdin=subprocess.DEVNULL,
            env={**os.environ, "AI_ECOSYSTEM": str(eco), "STACK_CATALOG": str(catalog),
                 "STACK_GPU": "none", "PATH": f"{bin_}:{os.environ['PATH']}",
                 **({"GIT_ALLOW_PROTOCOL": "file"} if allow_file else {}), **(extra or {})})
        if check:
            assert out.returncode == 0, out.stdout + out.stderr
        return out

    return dict(origin=origin, eco=eco, run=run, catalog=write_catalog, log=log)


def _available(env):
    return json.loads(env["run"]("frontend", "available", "--json").stdout)["frontends"]


def test_available_lists_the_catalog(env):
    [row] = _available(env)
    assert row["repo"] == "demo" and not row["installed"] and row["problems"] == []
    assert "available" in env["run"]("frontend", "available").stdout


def test_add_clones_the_newest_release_checks_and_builds(env):
    out = env["run"]("frontend", "add", "demo").stdout
    dest = env["eco"] / "demo"
    assert "release v0.10.0" in out and "installed demo" in out
    assert subprocess.run(["git", "-C", dest, "describe", "--tags"], capture_output=True,
                          text=True).stdout.strip() == "v0.10.0"
    assert (dest / "built.log").read_text().split() == ["--quiet", "v0.10.0"]
    assert not (env["eco"] / ".frontend-install").exists()
    assert "demo" in env["run"]("frontends").stdout
    [row] = _available(env)
    assert row["installed"] and row["dir"] == str(dest)
    again = env["run"]("frontend", "add", "demo", check=False)
    assert again.returncode != 0 and "already installed" in again.stderr


def test_add_refuses_a_clone_that_does_not_match_the_list(env):
    env["catalog"](port=7891)
    out = env["run"]("frontend", "add", "demo", check=False)
    assert out.returncode != 0 and "doesn't match the official list" in out.stdout
    assert "port" in out.stderr
    assert sorted(p.name for p in env["eco"].iterdir()) == []


@pytest.mark.parametrize("over, why", [
    ({"port": 7863}, "the stack's own"),
    ({"container": "stackui"}, "the stack's own"),
    ({"min_stack": "99.0.0"}, "needs Pantheon AI Ecosystem 99.0.0"),
])
def test_add_refuses_clashes_before_cloning(env, over, why):
    env["catalog"](**over)
    out = env["run"]("frontend", "add", "demo", check=False)
    assert out.returncode != 0 and why in out.stderr
    assert list(env["eco"].iterdir()) == []


def test_add_refuses_a_port_an_installed_frontend_uses(env):
    other = env["eco"] / "other"
    other.mkdir()
    (other / "frontend.json").write_text(json.dumps(_manifest(repo="other", container="other",
                                                              build="")))
    _exe(other / "run.sh", "exit 0\n")
    out = env["run"]("frontend", "add", "demo", check=False)
    assert out.returncode != 0 and "port clash with other" in out.stderr


def test_bad_catalog_entries_are_skipped_with_a_warning(env):
    env["catalog"](url="http://example.com/demo.git")
    doc = json.loads(env["run"]("frontend", "available", "--json").stdout)
    assert doc["frontends"] == [] and "url must be https://" in doc["warnings"][0]


def test_update_moves_to_the_newest_release_and_rebuilds(env):
    env["run"]("frontend", "add", "demo")
    assert "up to date" in env["run"]("frontend", "update", "demo").stdout
    _git(env["origin"], "tag", "v0.11.0")
    out = env["run"]("frontend", "update", "demo").stdout
    assert "now at v0.11.0" in out
    assert (env["eco"] / "demo" / "built.log").read_text().split()[-1] == "v0.11.0"


def test_update_fast_forwards_a_working_clone(env):
    subprocess.run(["git", "clone", "-q", str(env["origin"]), str(env["eco"] / "demo")], check=True)
    _git(env["origin"], "commit", "-qm", "three", "--allow-empty")
    out = env["run"]("frontend", "update", "demo").stdout
    assert "pull --ff-only (main)" in out and "now at" in out


def _with_submodule(env, tmp_path, *, pin_tip=True):
    """The origin's next release (v0.12.0) vendors lib/vendored as a git submodule; with
    pin_tip=False the submodule moves on after the pin, so the pinned commit is no branch tip."""
    sub = tmp_path / "src" / "vendored"
    sub.mkdir(parents=True)
    _git(sub, "init", "-q", "-b", "main")
    (sub / "asset.txt").write_text("pinned\n")
    _git(sub, "add", "-A")
    _git(sub, "commit", "-qm", "pinned")
    _git(env["origin"], "-c", "protocol.file.allow=always", "submodule", "add", "-q",
         f"file://{sub}", "lib/vendored")
    _git(env["origin"], "commit", "-qm", "vendor it")
    _git(env["origin"], "tag", "v0.12.0")
    if not pin_tip:
        (sub / "asset.txt").write_text("newer\n")
        _git(sub, "commit", "-qam", "newer")
    return sub


def test_add_fetches_the_submodules_the_release_pins(env, tmp_path):
    _with_submodule(env, tmp_path)
    out = env["run"]("frontend", "add", "demo", allow_file=True).stdout
    assert "release v0.12.0" in out and "fetching its submodules" in out and "installed demo" in out
    assert (env["eco"] / "demo" / "lib" / "vendored" / "asset.txt").read_text() == "pinned\n"


def test_add_fetches_a_pinned_commit_that_is_not_a_branch_tip(env, tmp_path):
    """Git's protocol v0, like servers without uploadpack.allowReachableSHA1InWant, won't
    send such a commit shallowly: the full fetch gets it."""
    _with_submodule(env, tmp_path, pin_tip=False)
    out = env["run"]("frontend", "add", "demo", allow_file=True,
                     extra={"GIT_CONFIG_PARAMETERS": "'protocol.version'='0'"}).stdout
    assert "fetching their full history" in out and "installed demo" in out
    assert (env["eco"] / "demo" / "lib" / "vendored" / "asset.txt").read_text() == "pinned\n"


def test_add_without_its_submodules_installs_nothing(env, tmp_path):
    """git refuses file:// submodules by default: the same failure as an unreachable one."""
    _with_submodule(env, tmp_path)
    out = env["run"]("frontend", "add", "demo", check=False)
    assert out.returncode != 0 and "couldn't fetch its submodules" in out.stdout
    assert not (env["eco"] / "demo").exists() and not (env["eco"] / ".frontend-install").exists()


def test_update_fetches_submodules_an_older_install_never_got(env, tmp_path):
    _with_submodule(env, tmp_path)
    dest = env["eco"] / "demo"
    subprocess.run(["git", "clone", "-q", str(env["origin"]), str(dest)], check=True)
    _git(dest, "-c", "advice.detachedHead=false", "checkout", "-q", "v0.12.0")
    out = env["run"]("frontend", "update", "demo", allow_file=True).stdout
    assert "fetched its missing submodules" in out
    assert (dest / "lib" / "vendored" / "asset.txt").read_text() == "pinned\n"
    assert (dest / "built.log").read_text().split() == ["--quiet", "v0.12.0"]
    assert "up to date" in env["run"]("frontend", "update", "demo", allow_file=True).stdout


def _caches(dest):
    """Non-empty caches at the clone's top level: git lists them, an empty dir it wouldn't."""
    for d in ("__pycache__", ".venv", ".pytest_cache"):
        (dest / d).mkdir()
        (dest / d / "x").write_text("x")


def test_remove_lists_user_data_and_needs_yes_without_a_terminal(env):
    env["run"]("frontend", "add", "demo")
    dest = env["eco"] / "demo"
    (dest / "data").mkdir()
    (dest / "data" / "save.db").write_text("x")
    _caches(dest)
    out = env["run"]("frontend", "remove", "demo", check=False)    # no terminal, no --yes
    assert out.returncode != 0 and "data/" in out.stdout and "--yes" in out.stdout
    assert not any(c in out.stdout for c in ("__pycache__", ".venv", ".pytest_cache"))
    assert dest.exists() and "built.log" in out.stdout


def test_remove_yes_deletes_everything_data_included(env):
    env["run"]("frontend", "add", "demo")
    dest = env["eco"] / "demo"
    (dest / "data").mkdir()
    (dest / "data" / "save.db").write_text("x")
    (dest / "frontend.json").write_text((dest / "frontend.json").read_text() + "\n")  # a local change
    out = env["run"]("frontend", "remove", "--yes", "demo").stdout        # the dashboard's order
    assert "deleted too" in out and "removed demo" in out and not dest.exists()
    log = env["log"].read_text()
    assert "rm -f demo" in log and "rmi localhost/demo:latest" in log


def test_remove_keeps_the_database_login_and_says_so(env):
    env["run"]("frontend", "add", "demo")
    client = env["eco"] / "postgres" / "clients" / "demo.env"
    client.parent.mkdir(parents=True)
    client.write_text("PGUSER=demo\n")
    out = env["run"]("frontend", "remove", "--yes", "demo").stdout
    assert "removed demo" in out and "stack db drop demo" in out and client.exists()
    assert "psql" not in env["log"].read_text()


def test_remove_keeps_its_files_in_the_user_data_root_and_says_so(env):
    env["run"]("frontend", "add", "demo")
    mine = Path(os.environ["JOTUNHEIM_USER_ROOT"]) / "demo" / "my-project"   # conftest.py
    mine.mkdir(parents=True)
    (mine / "map.drawio").write_text("x")
    out = env["run"]("frontend", "remove", "--yes", "demo").stdout
    assert "removed demo" in out and not (env["eco"] / "demo").exists()
    assert (mine / "map.drawio").read_text() == "x"
    assert f"its files in {mine.parent} are kept" in out


def test_remove_says_nothing_of_files_it_never_saved(env):
    env["run"]("frontend", "add", "demo")
    assert "are kept" not in env["run"]("frontend", "remove", "--yes", "demo").stdout


def test_a_frontend_can_need_the_database(env):
    env["catalog"](needs=["text", "database"])
    [row] = _available(env)
    assert row["needs"] == ["text", "database"] and row["problems"] == []


def test_remove_finds_the_image_of_a_frontend_that_never_ran(env):
    # No container to ask: the image comes from the start script's IMAGE= line.
    env["run"]("frontend", "add", "demo")
    dest = env["eco"] / "demo"
    (dest / "run.sh").write_text('IMAGE="localhost/demo-app:latest"\nexit 0\n')
    bin_ = env["log"].parent / "bin"
    (bin_ / "podman").write_text(f'#!/bin/bash\necho "$*" >> {env["log"]}\n'
                                 'case "$1 $2" in "container inspect") exit 125;; esac\nexit 0\n')
    out = env["run"]("frontend", "remove", "demo", "--yes").stdout
    assert "removed image localhost/demo-app:latest" in out and not dest.exists()


def test_remove_stops_it_and_deletes_a_clean_clone(env):
    env["run"]("frontend", "add", "demo")
    dest = env["eco"] / "demo"
    (dest / "built.log").unlink()
    _caches(dest)   # top-level caches don't block (`!! .venv/` once failed the filter)
    out = env["run"]("frontend", "remove", "demo").stdout
    assert "removed demo" in out and not dest.exists()
    log = env["log"].read_text()
    assert "rm -f demo" in log and "rmi localhost/demo:latest" in log


def test_build_with_shell_syntax_is_refused(env):
    other = env["eco"] / "other"
    other.mkdir()
    (other / "frontend.json").write_text(json.dumps(_manifest(repo="other", port=7895,
                                                              container="other",
                                                              build="run.sh; rm -rf ~")))
    _exe(other / "run.sh", "exit 0\n")
    doc = json.loads(env["run"]("frontends", "--json").stdout)
    assert doc["frontends"] == [] and "build must be a script" in doc["warnings"][0]


def test_official_means_cloned_from_the_listed_url(env):
    env["run"]("frontend", "add", "demo")
    [row] = _available(env)
    assert row["installed"] and row["official"]
    # Same repo name, cloned from somewhere else: installed, but not official.
    _git(env["eco"] / "demo", "remote", "set-url", "origin", "https://example.com/fork/demo.git")
    [row] = _available(env)
    assert row["installed"] and not row["official"]


def _check(env):
    return {r["repo"]: r for r in json.loads(env["run"]("frontend", "check", "--json").stdout)["frontends"]}


def test_check_reports_a_newer_release_until_update_takes_it(env):
    env["run"]("frontend", "add", "demo")
    row = _check(env)["demo"]
    assert row == {"repo": "demo", "current": "v0.10.0", "latest": "v0.10.0", "newer": False,
                   "checked": True, "reason": "", "origin": f"file://{env['origin']}"}
    _git(env["origin"], "tag", "-a", "v0.11.0", "-m", "annotated")   # peeled to its commit
    row = _check(env)["demo"]
    assert row["newer"] and row["latest"] == "v0.11.0" and row["current"] == "v0.10.0"
    assert "v0.11.0 is out" in env["run"]("frontend", "check").stdout
    head = subprocess.run(["git", "-C", env["eco"] / "demo", "rev-parse", "HEAD"],
                          capture_output=True, text=True).stdout
    assert not (env["eco"] / "demo" / "FETCH_HEAD").exists() and head    # check fetched nothing
    env["run"]("frontend", "update", "demo")
    assert not _check(env)["demo"]["newer"]


def test_check_a_working_clone_past_the_newest_tag_is_up_to_date(env):
    subprocess.run(["git", "clone", "-q", str(env["origin"]), str(env["eco"] / "demo")], check=True)
    row = _check(env)["demo"]
    assert row["latest"] == "v0.10.0" and not row["newer"]


def test_check_without_releases_or_origin_reports_nothing_newer(env, tmp_path):
    bare = tmp_path / "eco" / "demo"
    bare.mkdir()
    (bare / "frontend.json").write_text(json.dumps(_manifest()))
    _exe(bare / "run.sh", "exit 0\n")
    _exe(bare / "build.sh", "exit 0\n")
    _git(bare, "init", "-q")
    row = _check(env)["demo"]
    assert not row["newer"] and not row["checked"] and row["reason"] == "no origin"
    _git(bare, "remote", "add", "origin", str(tmp_path / "nowhere"))
    row = _check(env)["demo"]
    assert not row["newer"] and row["reason"] == "unreachable"


# ---- custom frontends: `stack frontend add URL` -------------------------------------------

def _origin(tmp_path, name, **over):
    """Another frontend repo, not on the list, tagged v1.0.0."""
    origin = tmp_path / "src" / name
    origin.mkdir(parents=True)
    _git(origin, "init", "-q", "-b", "main")
    (origin / "frontend.json").write_text(json.dumps(_manifest(
        **{"repo": name, "brand": "Mine", "port": 7895, "container": name, **over})))
    _exe(origin / "run.sh", "exit 0\n")
    _exe(origin / "build.sh", 'echo "$1 $(git describe --tags --always)" >> built.log\n')
    (origin / ".gitignore").write_text("built.log\n")
    _git(origin, "add", "-A")
    _git(origin, "commit", "-qm", "one")
    _git(origin, "tag", "v1.0.0")
    return origin


def test_add_url_installs_a_custom_frontend_with_yes(env, tmp_path):
    origin = _origin(tmp_path, "mine")
    out = env["run"]("frontend", "add", f"file://{origin}", "--yes").stdout
    dest = env["eco"] / "mine"
    assert "not on the official list" in out and "port 7895" in out and "installed mine" in out
    assert (dest / "built.log").read_text().split() == ["--quiet", "v1.0.0"]
    assert not (env["eco"] / ".frontend-install").exists()
    assert "mine" in env["run"]("frontends").stdout
    # Installed, but not official: it isn't on the list at all.
    assert [r["repo"] for r in _available(env)] == ["demo"]
    again = env["run"]("frontend", "add", f"file://{origin}", "--yes", check=False)
    assert again.returncode != 0 and "already installed" in again.stderr


def test_add_url_without_a_terminal_needs_yes(env, tmp_path):
    origin = _origin(tmp_path, "mine")
    out = env["run"]("frontend", "add", f"file://{origin}", check=False)
    assert out.returncode != 0 and "add --yes" in out.stdout
    assert list(env["eco"].iterdir()) == []


def test_add_url_of_the_official_repo_installs_it_the_official_way(env):
    out = env["run"]("frontend", "add", f"file://{env['origin']}.git/").stdout
    assert "is the official demo" in out and "installed demo" in out
    [row] = _available(env)
    assert row["installed"] and row["official"]


def test_add_url_refuses_an_official_name_from_elsewhere(env, tmp_path):
    fork = _origin(tmp_path / "fork", "demo")
    out = env["run"]("frontend", "add", f"file://{fork}", "--yes", check=False)
    assert out.returncode != 0 and "a fork needs its own repo name" in out.stderr
    assert list(env["eco"].iterdir()) == []


def test_add_url_refuses_a_manifest_named_differently(env, tmp_path):
    origin = _origin(tmp_path, "mine")
    (origin / "frontend.json").write_text(json.dumps(_manifest(repo="other", port=7895,
                                                               container="other")))
    _git(origin, "commit", "-qam", "rename")
    _git(origin, "tag", "v1.0.1")
    out = env["run"]("frontend", "add", f"file://{origin}", "--yes", check=False)
    assert out.returncode != 0 and "they must match" in out.stderr
    assert list(env["eco"].iterdir()) == []


def test_add_url_refuses_clashes_after_cloning(env, tmp_path):
    env["run"]("frontend", "add", "demo")
    origin = _origin(tmp_path, "mine", port=7890)          # demo's port
    out = env["run"]("frontend", "add", f"file://{origin}", "--yes", check=False)
    assert out.returncode != 0 and "port clash with demo" in out.stderr
    assert sorted(p.name for p in env["eco"].iterdir()) == ["demo"]


def test_add_url_warns_about_a_port_the_list_reserves(env, tmp_path):
    origin = _origin(tmp_path, "mine", port=7890)          # demo's, but demo isn't installed
    out = env["run"]("frontend", "add", f"file://{origin}", "--yes")
    assert "the official demo's" in out.stderr and "installed mine" in out.stdout


@pytest.mark.parametrize("url", [
    "ext::sh -c touch% /tmp/pwned", "http://example.com/a/mine.git", "-uhack:x/y",
    "https://example.com/a/mine;rm", "https://example.com/a/status.git", "file:///",
])
def test_add_url_refuses_what_is_not_a_plain_git_url(env, url):
    out = env["run"]("frontend", "add", url, "--yes", check=False)
    assert out.returncode != 0
    assert list(env["eco"].iterdir()) == []


def test_ssh_and_https_urls_of_one_repo_are_the_same_official_repo(env):
    env["catalog"](url="https://github.com/Acme/demo.git")
    subprocess.run(["git", "clone", "-q", str(env["origin"]), str(env["eco"] / "demo")], check=True)
    _git(env["eco"] / "demo", "remote", "set-url", "origin", "git@github.com:acme/demo")
    [row] = _available(env)
    assert row["official"]


def test_github_token_reaches_git_only_through_its_environment(env, tmp_path):
    """The old single token (GITHUB_TOKEN, or tokens.env) still answers for github.com when the
    store has nothing: the credential helper is set in GIT_CONFIG_* and reads it from
    STACK_GIT_TOKEN; it is never on the helper's command line or in the clone's .git/config."""
    real_git = subprocess.run(["which", "git"], capture_output=True, text=True).stdout.strip()
    seen = tmp_path / "git-env.json"
    bin_ = tmp_path / "bin"
    _exe(bin_ / "git", "python3 -c 'import json,os; json.dump({k: v for k, v in os.environ.items() "
                       "if k.startswith((\"GIT_CONFIG_\", \"STACK_GIT_\", \"STACK_CREDPY\", \"STACK_CREDS\"))}, "
                       f"open(\"{seen}\", \"a\")); print(file=open(\"{seen}\", \"a\"))'\n"
                       f'exec {real_git} "$@"\n')
    tokens = tmp_path / "tokens.env"
    tokens.write_text("HF_TOKEN=x\nGITHUB_TOKEN='ghp_secret'\n")
    out = subprocess.run(
        [str(STACK), "frontend", "add", "demo"], capture_output=True, text=True,
        stdin=subprocess.DEVNULL,
        env={**{k: v for k, v in os.environ.items() if k != "GITHUB_TOKEN"},
             "AI_ECOSYSTEM": str(env["eco"]), "STACK_CATALOG": str(tmp_path / "frontends.json"),
             "STACK_TOKENS": str(tokens), "STACK_CREDENTIALS": str(tmp_path / "none.json"),
             "STACK_GPU": "none", "PATH": f"{bin_}:{os.environ['PATH']}"})
    assert out.returncode == 0, out.stdout + out.stderr
    calls = [json.loads(line) for line in seen.read_text().splitlines() if line.strip()]
    [got] = [c for c in calls if c]      # only the clone, nothing else, carries the helper
    assert got["GIT_CONFIG_KEY_0"] == "credential.helper"
    assert got["STACK_GIT_TOKEN"] == "ghp_secret" and "ghp_secret" not in got["GIT_CONFIG_VALUE_0"]
    assert "ghp_secret" not in (env["eco"] / "demo" / ".git" / "config").read_text()
    # What git gets when it asks for github.com (no other helpers: an empty HOME).
    home = tmp_path / "home"
    home.mkdir()
    fill = _fill(real_git, home, got, "github.com")
    assert "username=x-access-token" in fill and "password=ghp_secret" in fill
    assert "ghp_secret" not in _fill(real_git, home, got, "example.com")


def _fill(git, home, extra, host, path=""):
    """`git credential fill` for https://HOST with only the stack's helper configured."""
    req = f"protocol=https\nhost={host}\n" + (f"path={path}\n" if path else "") + "\n"
    return subprocess.run([git, "credential", "fill"], input=req, capture_output=True, text=True,
                          env={"PATH": os.environ["PATH"], "HOME": str(home),
                               "GIT_TERMINAL_PROMPT": "0", **extra}).stdout


def test_the_store_picks_each_owners_token(env, tmp_path):
    """Two GitHub owners, two fine-grained tokens: the repo stack is reaching (STACK_GIT_URL,
    or git's own path) picks the longest saved prefix, and the store beats GITHUB_TOKEN."""
    store = tmp_path / "credentials.json"
    for where, tok in (("https://github.com/El-Iguana/companion-assistant.git", "tok_iguana_1"),
                       ("github.com/JotunheimPress", "tok_jotun_22"),
                       ("github.com/jotunheimpress/ai_ecosystem", "tok_repo_333")):
        out = subprocess.run([str(STACK), "credential", "add", where], input=tok + "\n",
                             capture_output=True, text=True,
                             env={**os.environ, "STACK_CREDENTIALS": str(store)})
        assert out.returncode == 0, out.stdout + out.stderr
    assert oct(store.stat().st_mode & 0o777) == "0o600"
    listed = subprocess.run([str(STACK), "credential", "list"], capture_output=True, text=True,
                            env={**os.environ, "STACK_CREDENTIALS": str(store)}).stdout
    assert "github.com/el-iguana" in listed and "tok_iguana_1" not in listed
    real_git = subprocess.run(["which", "git"], capture_output=True, text=True).stdout.strip()
    home = tmp_path / "home"
    home.mkdir()
    helper = {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "credential.helper",
              "GIT_CONFIG_VALUE_0": f'!python3 "{STACK.parent}/stack-ui/appcode/services/credentials.py" '
                                    f'--store "{store}"',
              "STACK_GIT_TOKEN": "legacy_token"}

    def fill(url):
        return _fill(real_git, home, {**helper, "STACK_GIT_URL": url}, url.split("/")[2])

    assert "password=tok_iguana_1" in fill("https://github.com/el-iguana/other")
    assert "password=tok_jotun_22" in fill("https://github.com/JotunheimPress/iguana_studio.git")
    assert "password=tok_repo_333" in fill("https://github.com/JotunheimPress/ai_ecosystem")
    assert "password=legacy_token" in fill("https://github.com/someone-else/x")
    # git's own path (credential.useHttpPath, if the user turned it on) works without the hint
    with_path = {**helper, "GIT_CONFIG_COUNT": "2", "GIT_CONFIG_KEY_1": "credential.useHttpPath",
                 "GIT_CONFIG_VALUE_1": "true"}
    assert "password=tok_jotun_22" in _fill(real_git, home, with_path, "github.com",
                                            "JotunheimPress/x.git")


def test_a_failed_https_clone_asks_for_a_credential(env, tmp_path):
    """No terminal: the clone fails, and stack names the prefix and URL a token would be saved
    under (the line the dashboard turns into a token box). Nothing is left staged."""
    url = "https://127.0.0.1:9/Someone/mine.git"
    out = env["run"]("frontend", "add", url, "--yes", check=False)
    assert out.returncode != 0
    assert f"credential needed: 127.0.0.1:9/someone {url}" in out.stdout
    assert "stack credential add" in out.stdout
    assert list(env["eco"].iterdir()) == []


def test_check_reports_the_origin_without_what_was_written_into_it(env):
    env["run"]("frontend", "add", "demo")
    _git(env["eco"] / "demo", "remote", "set-url", "origin",
         "https://x-access-token:ghp_secret@127.0.0.1:9/acme/demo.git")
    [row] = json.loads(env["run"]("frontend", "check", "--json").stdout)["frontends"]
    assert row["origin"] == "https://127.0.0.1:9/acme/demo.git" and row["reason"] == "unreachable"
