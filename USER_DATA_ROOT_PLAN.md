# User data root: `~/jotunheimPress`

Status: approved 2026-12-05

Pantheon AI Ecosystem gets one folder for the user's own files, `~/jotunheimPress`, beside the
code and models (which stay in the ecosystem root, `~/development/ai_ecosystem` here). Every
frontend is told where it is, so files it hands to another program (a Godot project, a map, an
export) land in one place the user knows and other programs can open, on any machine and
whether the app was started from a terminal or the dashboard. This is the stack's side of the
JotunheimPress convention `~/jotunheimPress/<app>/<project>/`
(`jp-parent/docs/design-user-data-root.md`, JotunheimPress/jp-parent#47), which World Builder
already follows.

## Today

- **The convention** (jp-parent, owner-approved 2026-12-04): user data under
  `~/jotunheimPress/<repo>/<project>/…`; `JOTUNHEIM_USER_ROOT` overrides the root; apps create
  their folders lazily on first save, never at startup, and never delete user data as
  housekeeping. App-internal state stays in the repo's `data/` for now. `~/scene_check` is
  superseded by each project's `godot/` folder and kept for development only.
- **World Builder** (`userdata.py`: `$JOTUNHEIM_USER_ROOT/world-builder`) mounts
  `${JOTUNHEIM_USER_ROOT:-$HOME/jotunheimPress}` at `/root/jotunheimPress` and
  `${SCENE_CHECK_DIR:-$HOME/scene_check}` at `/root/scene_check`, both `:z`, without creating
  either. On this machine neither exists, so podman refuses to start it
  (`statfs /home/oldmangan/jotunheimPress: no such file or directory`).
- **The stack knows nothing of the root.** Frontends start through `start_app`
  (`stack:1118`), which runs the start script with `>/dev/null 2>&1` (`stack:1136`), so that
  error was invisible: `start_one` (`stack:1252`) said only "did not come up".
- **The dashboard runs `stack` and the start scripts in its own container**
  (`stack-ui/run-podman.sh:170-189`): `HOME=/tmp/home`, only `$ECO` mounted (at its real path,
  `label=disable`). A script's `$HOME/jotunheimPress` there names `/tmp/home/jotunheimPress`,
  which the host's podman then can't find.
- **Host settings** come from `ai-stack/host.env`, parsed, env first (`lib/host.sh:26-81`).
- **Frontend data rule:** frontend-template rule 5 (`docs/wiki/frontend-template.md:60`):
  data in the repo's `data/`; `stack frontend remove` (`stack:924`) deletes it with the folder.
- **Must not change:** where repos, models and backend state live (`$ECO`); `data/` and its
  remove behaviour; existing fields of `stack status --json` and `stack frontends --json`.

## Decisions

- **D-1: The user data root is `~/jotunheimPress`, capital P.** The code, models and state stay
  in `$ECO`. The spelling is the convention's and Bill's existing folder's. (user, 2026-12-05)
- **D-2: Resolved once, by the stack:** `JOTUNHEIM_USER_ROOT` from the environment, else
  `USER_ROOT=` in `host.env`, else `$HOME/jotunheimPress`. It must be an absolute path and is
  refused if it is `/`, `$HOME` itself or above it, under `/etc /usr /bin /sbin /lib /lib64
  /boot /dev /proc /sys /run /var /root`, or `$ECO` or inside a repo there. A refused value is an
  error naming it, and nothing starts that needs it. The same rule in `stack-ui/run-podman.sh`,
  which runs on the host, so the dashboard gets the host's answer and not `/tmp/home`'s.
  (Claude)
- **D-3: Every frontend's start script gets `JOTUNHEIM_USER_ROOT=<host path>`**, and so does its
  `build`. The stack creates the root itself (`mkdir -p`, the root only) before starting a
  frontend, because podman can't mount a missing folder; `<root>/<repo>/` and below stay the
  app's to create, per the convention. Cost if wrong: an empty `~/jotunheimPress` on a machine
  that never saves anything. (Claude)
- **D-4: The dashboard mounts the root at its real path** (`-v "$ROOT:$ROOT"`, no relabel, like
  `$ECO`) and passes `JOTUNHEIM_USER_ROOT`, so `stack` there can create it and the cards can show
  what's in it. This recreates the dashboard container. (Claude)
- **D-5: Remove never touches the root.** `stack frontend remove` says
  `its files in <root>/<repo> are kept` when that folder exists. (Claude, from the convention)
- **D-6: A failing frontend start script's stderr is shown** (last 20 lines, indented), as
  backends' already is (`stack:1120-1134`). (Claude)
- **D-7: The template mounts the whole root**, as World Builder does:
  `ROOT="${JOTUNHEIM_USER_ROOT:-$HOME/jotunheimPress}"; mkdir -p "$ROOT"`,
  `-v "$ROOT:/root/jotunheimPress:z" -e JOTUNHEIM_USER_ROOT=/root/jotunheimPress`. Every app then
  sees every app's files, which is how one hands work to another (npc_maker to narrative_engine).
  Cost if wrong: an app that should see only its own folder would need a narrower mount.
  (Claude)
- **D-8: Minor release, 1.8.0.** A variable passed to frontends, a mount for the dashboard and
  added JSON fields. A frontend run by an older stack falls back to its own default. (Claude)

## Open questions

- **Q-1 (Bill):** World Builder's `scene_check` mount is development-only now. S-6's PR mounts
  it only when `SCENE_CHECK_DIR` is set or `~/scene_check` exists, and says so; Bill can drop it
  instead when he reviews.
- **Q-2 (Bill):** S-7's dashboard half needs world-builder#27 in a release: the installed v0.3.0
  still mounts `~/scene_check` unconditionally and can't start where it is missing.

## Steps

### [x] S-1: The stack resolves the user data root and reports it
- Files: `lib/host.sh` (`USER_ROOT`), `host.env.example`, `stack` (`stack doctor`,
  `status_json`, `frontend_manifests json`), `stack-ui/tests/test_user_root.py` (new).
- Interfaces: `stack status --json` and `stack frontends --json` gain
  `"user_root": {"path": "<abs>", "exists": true|false}`. `stack doctor` prints
  `user data: <path>` (or `… (not created yet)`), and warns when `~/jotunheimpress` (another
  casing) also exists.
- Values: D-2.
- Check: `stack-ui/.venv/bin/python -m pytest -q tests/test_user_root.py` passes: the default,
  the env and `host.env` overrides in that order, each refused class; the full suite still
  passes.
- Needs: nothing.
- Ticket: #60
- Done 2026-12-05: pytest tests/test_user_root.py → 17 passed; full suite 270 passed, 12 skipped

### [x] S-2: Frontends start and build with the root, and a failed start says why
- Files: `stack` (`start_app`, `start_one`, `frontend_build`), tests.
- Values: D-3, D-6.
- Check: pytest with a fake start script that records its environment and exits 1 on demand:
  the variable arrives at start and build; the root exists afterwards and `<root>/<repo>`
  doesn't; the script's stderr appears in `stack <repo>`'s output.
- Needs: S-1.
- Ticket: #61
- Done 2026-12-05: pytest tests/test_frontend_start.py → 4 passed; full suite 274 passed, 12 skipped

### [x] S-3: Remove leaves the user's files and says so
- Files: `stack` (`frontend_remove`), tests.
- Values: D-5.
- Check: pytest: after remove, the repo folder is gone and `<root>/<repo>/x` is still there,
  and the output has the "kept" line.
- Needs: S-1.
- Ticket: #62
- Done 2026-12-05: pytest tests -k remove → 10 passed (2 new); full suite 276 passed, 12 skipped

### [x] S-4: The dashboard mounts the root and each card shows the app's folder (recreates the dashboard: ask first)
- Files: `stack-ui/run-podman.sh`, `stack-ui/appcode/ui/dashboard.py` (`_card`, `:726`),
  `stack-ui/appcode/services/stackctl.py` (`frontends`, `:524`), `stack-ui/CLAUDE.md`,
  `stack-ui/tests/test_run_podman.py`, a card test.
- Values: D-2, D-4. A card whose `<root>/<repo>` exists shows `Files: <path>` (selectable, with a
  copy button); otherwise nothing new.
- Check: `test_run_podman.py` asserts the mount and variable for the default and an override;
  the card test renders both cases; `tests/smoke.py` passes against the dev server on :7873.
  Installing (`stack install stackui`) recreates the running dashboard: ask first; undo is
  installing the previous master.
- Needs: S-1.
- Ticket: #63
- Code done 2026-12-05: pytest → 280 passed, 12 skipped (test_run_podman: mount and variable, refused root; test_status: files; test_user_root: files once the folder exists); smoke.py on the dev server at :7873 → 0 console errors; the World Builder card shows its folder. Install waits for the merge (D-16).
- Done 2026-12-06: `stack install stackui` from master `0a7a670` → dashboard rebuilt and restarted; `podman inspect stackui` shows `/home/oldmangan/jotunheimPress` mounted at the same path and `JOTUNHEIM_USER_ROOT=/home/oldmangan/jotunheimPress`; `/api/health` ok; `stack status --json` inside the container → `user_root` exists, no error.

### [x] S-5: The template and the docs teach it
- Files: `templates/frontend/run-podman.sh` (D-7), `docs/wiki/frontend-template.md` (rule 5: the
  user's files go under the root, app state in `data/`; link the jp-parent note),
  `docs/wiki/frontends.md`, `CLAUDE.md` (*Frontends*, *Structure* → `host.env`), `CHANGELOG.md`
  (*Unreleased*: Added the root; Fixed: a frontend's start error is shown).
- Check: the template frontend, copied and started with `stack`, writes a file that appears
  under `<root>/<its repo>/`; `docs/publish-wiki.sh --dry-run` builds without broken links.
- Needs: S-2.
- Ticket: #64
- Done 2026-12-05: the template copied to a scratch ecosystem and started with this branch's `stack` came up on :7890 with `JOTUNHEIM_USER_ROOT=/root/jotunheimPress`; a file written there appeared under `<root>/my-app/` on the host and in `files`; container and image removed. `docs/publish-wiki.sh --out` built 17 pages; the new anchors resolve.

### [x] S-6: World Builder creates the root before mounting it (a PR in its repo, for Bill)
- Files (world-builder): `run-podman.sh`: `mkdir -p` the root; the `scene_check` mount per Q-1.
- Check: `./run-podman.sh` by hand on a machine without `~/jotunheimPress` comes up at :7880;
  with S-2 built, `stack world-builder` does too.
- Needs: nothing (Q-1 is settled in review).
- Ticket: #65
- Done 2026-12-05: JotunheimPress/world-builder#27 opened for Bill. Its `run-podman.sh` run by hand with neither `~/jotunheimPress` nor `~/scene_check` created the root and came up on :7880 (302), with no scene_check mount; container removed.

### [ ] S-7: World Builder runs here from the terminal and the dashboard (changes running services: ask first)
- Check: `stack world-builder` comes up and `~/jotunheimPress` now exists; with S-4 installed,
  Start on its card works; after saving a scene the card shows
  `~/jotunheimPress/world-builder` and its project's `godot/` folder opens in Godot.
  Undo: `stack down world-builder`; the empty root can be deleted.
- Needs: S-2, S-4; S-6 merged and installed (`stack frontend update world-builder`), or tried on
  its branch.
- Ticket: #66
- Terminal half done 2026-12-05: this branch's `stack world-builder` against world-builder#27's
  script (a scratch ecosystem linking to its clone) came up on :7880 with `~/jotunheimPress`
  created and mounted, `JOTUNHEIM_USER_ROOT=/root/jotunheimPress`, no scene_check. Against the
  installed v0.3.0 it now fails at once with `Error: statfs /home/oldmangan/scene_check: no
  such file or directory` shown (before: "did not come up"). Dashboard installed 2026-12-06 (S-4).
  Left: World Builder with #27 (a release from Bill, or `stack frontend update`
  once it is tagged), then Start on its card.

## Likely failures

1. **A start script that ignores the variable** and mounts `$HOME/…` → from the dashboard it
   names `/tmp/home/…` and podman fails; S-2 now shows that error. → S-2's stderr test.
2. **A root on a disk that isn't mounted** (an override to `/mnt/…`) → `mkdir -p` creates it on
   the wrong disk. → S-1: an override's parent must exist, else refuse; tested there.
3. **`:z` on the root** relabels everything under it at each frontend start, which slows as it
   fills. → S-5's template note: big assets (models) never go in the root.
4. **Two casings** (`~/jotunheimpress` from someone's earlier tool) → two roots that differ by
   case. → S-1's doctor warning.
5. **The dashboard started before S-4** has no mount and passes no variable → the stack in it
   resolves `/tmp/home/jotunheimPress`. → S-1: in the dashboard (`STACK_CHECKOUT` set) with no
   `JOTUNHEIM_USER_ROOT`, frontends start with an error saying to reinstall the dashboard.

## Not doing

- Moving `$ECO` itself, or any app's existing `data/`: app state stays in `data/`, and moving it
  is jp-parent#47's later decision.
- Moving other apps' user files into the root (npc_maker, narrative_engine, Cantinero): each
  owner's change, per the convention.
- Folders outside the root (a game's own mod folder, a Godot project elsewhere): declared
  per-frontend folders were drafted and dropped once the root covered the Godot case; they can
  be added later if an app needs one.
- Migrating `~/scene_check`: development-only (Q-1).

## Decided while building

- **D-9: The root is checked as written, not with symlinks resolved.** On Fedora Atomic
  (Bazzite) `~` is a link into `/var/home`, so a resolved `~/jotunheimPress` would be refused as
  a system folder. Cost if wrong: a symlink pointing into `/etc` gets through; whoever made it
  meant it. (Claude)
- **D-10: A folder above `$ECO` is refused too**, not only `$ECO` and its repos: `:z` on it
  would relabel every repo and model under it. (Claude)
- **D-11: "In the dashboard" is `/run/.containerenv`, not `STACK_CHECKOUT`** (Likely failure
  5): `stackctl` passes `stack` a fixed list of variables, and `STACK_CHECKOUT` isn't one. The
  same test `stack install stackui` already uses. (Claude)
- **D-12: Tests never touch the real root.** `stack-ui/tests/conftest.py` sets
  `JOTUNHEIM_USER_ROOT` to a scratch folder for every test, since starting a frontend creates
  the root. (Claude)
- **D-13: A frontend whose start script fails isn't waited for.** `start_one` reports it and
  returns at once instead of polling health for 30 s; backends keep the health wait, since
  their scripts' exit codes never meant that. Cost if wrong: a frontend whose script exits
  non-zero but comes up anyway reads as failed; its author should fix the exit code. (Claude)
- **D-14: The dashboard's `run-podman.sh` creates the root** when it starts, as well as
  `stack` before a frontend: podman can't mount a missing folder. So a machine running the
  dashboard has an (empty) `~/jotunheimPress`. (Claude)
- **D-15: The card's path is selected on a click instead of a copy button.** The clipboard API
  needs HTTPS off localhost, and the dashboard is plain HTTP on the LAN. (Claude)
- **D-16: The dashboard is installed from `master`, after the PR merges** (S-4's install, S-7's
  dashboard half). Installed from this worktree, its `STACK_CHECKOUT` would point at the
  worktree, which is deleted after the merge. (Claude)
