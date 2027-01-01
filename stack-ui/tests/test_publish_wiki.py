"""docs/publish-wiki.sh reaches the wiki the way origin is reached (#97). Its `git clone` is answered
with a local repo, so nothing touches GitHub."""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("origin, wiki", [
    ("git@github.com:o/r.git", "git@github.com:o/r.wiki.git"),
    ("git@github.com:o/r", "git@github.com:o/r.wiki.git"),
    ("ssh://git@github.com/o/r.git", "ssh://git@github.com/o/r.wiki.git"),
    ("https://github.com/o/r.git", "https://github.com/o/r.wiki.git"),
])
def test_the_wiki_url_follows_origin(tmp_path, origin, wiki):
    git = shutil.which("git")
    who = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@t"}
    env = {**os.environ, **who}
    repo, bare, shim = tmp_path / "repo", tmp_path / "wiki.git", tmp_path / "shim"
    shutil.copytree(ROOT / "docs", repo / "docs")
    shutil.copy(ROOT / "VERSION", repo)
    for args in (["init", "-q"], ["remote", "add", "origin", origin], ["add", "-A"], ["commit", "-qm", "x"]):
        subprocess.run([git, *args], cwd=repo, env=env, check=True)
    subprocess.run([git, "init", "-q", "--bare", str(bare)], check=True)
    shim.mkdir()
    (shim / "git").write_text(f'''#!/bin/sh
if [ "$1" = clone ]; then echo "$3" > {tmp_path}/url; exec {git} clone -q {bare} "$4"; fi
exec {git} "$@"
''')
    (shim / "git").chmod(0o755)
    r = subprocess.run([str(repo / "docs" / "publish-wiki.sh")], text=True, capture_output=True, timeout=60,
                       env={**env, "PATH": f"{shim}:{os.environ['PATH']}"})
    assert r.returncode == 0, r.stderr
    assert (tmp_path / "url").read_text().strip() == wiki
    assert "published: https://github.com/o/r/wiki" in r.stdout
    home = subprocess.run([git, "--git-dir", str(bare), "show", "HEAD:_Sidebar.md"], text=True,
                          capture_output=True).stdout
    assert "https://github.com/o/r/blob/master/CHANGELOG.md" in home
