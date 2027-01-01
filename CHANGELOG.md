# Changelog

AI Ecosystem (repo: `ai-stack`) releases. The version is in [`VERSION`](VERSION) and follows
[Semantic Versioning](https://semver.org/):

- **Major**: a change that breaks something outside this repo: the `frontend.json` format, the
  shape of `stack status --json`, a backend's name or port on `ai-net`, or a command removed or
  renamed.
- **Minor**: a new feature: a backend, a command, a dashboard screen.
- **Patch**: a fix, or a frontend added to the official list.

`stack version` prints the release and the checkout's commit, and the dashboard shows it beside
its name. Each release is tagged `v<version>` on `master`, has a GitHub release with its
section from this file, and republishes the wiki (steps in `CLAUDE.md` → *Versioning and
releases*).

## Unreleased

### Fixed

- `stack db` (logins, backups, restore, shell) works on machines where podman answers "unable to find
  user postgres" (#98).
- `docs/publish-wiki.sh` pushes the wiki over SSH when the checkout's origin is SSH (#97).

## 1.8.2 — 2026-12-28

### Fixed

- `stack install` of the router, Oracle, the dashboard (`stackui`), the boot service or the `stack`
  command on your PATH no longer ends in "install failed" on a machine with no GPU, or with a GPU
  driver problem: none of them uses one.
- The database starts again on podman 6, where `stack up` and every boot ended in "not up: postgres"
  (#80).

## 1.8.1 — 2026-12-20

### Fixed

- The wiki's steps for setting up Whimsy, narrative_engine and npc_maker (*Frontends*) work from a
  fresh install. They left out starting the database (`stack postgres`), and that playing needs an
  account that may create projects. jp-auth's `create-admin` now gives the admin that right; for an
  admin made earlier, tick **can create projects** in npc_maker's Settings → Accounts.
- `stack install postgres` no longer ends in "install failed" on a machine with no GPU, or with a
  GPU driver problem: the database doesn't use one. It also says to start it with `stack postgres`.

## 1.8.0 — 2026-12-19

### Added

- **Whimsy, narrative_engine and npc_maker join the official frontends**, now that their repos are
  public (MIT): RPG campaigns and character chats (port 7861), the storyteller behind them (7866)
  and a tool for casts of NPCs with portraits (7865). `stack frontend add NAME`, or Install on the
  dashboard. First they need database logins and jp-auth, the sign-in: the wiki's *Frontends* page
  has the steps.
- The dashboard's **Accounts** screen (Frontends workspace) sets a new password for a sign-in
  account, for someone locked out of a frontend: the name and the password twice, from your local
  network only. It runs `stack password` with the password on stdin.
- `stack password [NAME]` sets a new password for an account on jp-auth, the frontends' sign-in, so
  being locked out no longer means `podman exec`. It asks for the password twice, hidden (or takes
  one line on stdin), ends the account's sessions and lifts any sign-in wait. With no name it asks,
  offering `admin`.
- The dashboard warns on every screen when it can't reach podman (its socket missing or dead),
  and says how to fix it. Until now it went on looking fine while no button could work.
- A wiki page for building your own frontend, *Adding your own frontend*: what a frontend needs
  so the stack can add, update and remove it, which folders are its own, the user's or the
  stack's, how an update moves old data, and how to use the shared database.
- The dashboard's backend cards can be arranged: drag a card by its title to move it, fold it to
  its title with the arrow beside its status, and **Reset layout** to go back. Heights follow the
  content. Cards can't be removed. The arrangement is kept per browser. Uses gridstack 14.1.1
  (MIT), served by the dashboard itself.
- World Builder (beta) is back on the official frontends now that its repo is public (MIT):
  Godot VR scene generation from a prompt. `stack frontend add world-builder`, or Install on the
  dashboard, gets its newest release, v0.3.0 today (port 7880, uses text and decisions).
- **Your files have one home: `~/jotunheimPress`.** Every frontend is told where it is
  (`JOTUNHEIM_USER_ROOT`), from a terminal or the dashboard, and keeps what you make there in
  `~/jotunheimPress/<frontend>/<project>/`: a World Builder scene is a Godot project you open from
  there. The stack creates the folder; `stack doctor` shows it; each frontend's card shows its
  folder; removing a frontend keeps its files. `USER_ROOT=` in `host.env` moves it. The frontend
  template and the wiki show frontend authors how to use it.

### Changed

- **Mimir's container is `postgres-local`** (it was `postgres`), so a database container of your own
  called `postgres` no longer stops the stack. An existing Mimir keeps working under its old name
  until `stack install postgres` renames it, while it keeps running, or its next start creates it
  under the new one; `stack doctor` says which. Apps still reach it as `postgres:5432`.
- **Mimir, the database, is required.** `stack install` (and `install backends`) now sets it up
  with the other backends, and the dashboard always shows its card. On a machine installed before
  this, the next `stack up` sets it up (it needs the network once, for the image); until then it
  shows as down and `stack doctor` warns.
- The product is now **Pantheon AI Ecosystem**: the dashboard, `stack version`, the README and the
  wiki say so. The repo, the `stack` command and every name you type are unchanged.
- New screenshots of the dashboard in the README and the wiki (Overview, Frontends, VRAM planner,
  About), kept in `docs/wiki/images/`; `docs/publish-wiki.sh` copies them to the wiki.

### Fixed

- Installing a frontend fetches its git submodules. World Builder vendors drawio as one, so its
  image build failed after Install. `stack frontend update` fetches them for an install made
  before this fix, and rebuilds it.
- A frontend whose start script fails now says why, in `stack <name>` and on the dashboard,
  instead of "did not come up" and a "no such container" from its logs, and the stack doesn't
  wait 30 seconds for it.
- `stack version` exits 0. It exited 1 whenever `--check` wasn't given, so a script testing it saw a failure.

## 1.7.0 — 2026-12-04

### Added

- **Oracle, the stack's own text service.** All text now goes through it, in front of KoboldCPP:
  an OpenAI-shaped API with KoboldCPP's samplers as named extensions, `capabilities` saying what
  the engine can do, and KoboldCPP's own endpoints passed through unchanged, so every app keeps
  working. Apps reach it as `http://oracle:5001` (or `http://koboldcpp:5001`, as before). It adds
  about 1.4 ms to the first token. `stack install oracle` (also in `all` and `backends`) sets it
  up, `stack up` starts it, and `stack route` picks its KoboldCPP. The dashboard has an Oracle
  card: the engine, the model, its context and what it can do. OpenRouter is planned as its next
  engine. The wiki's new *Oracle's text API* page says how an app moves onto it.
- **A frontend template**, `templates/frontend/`: a small working frontend that follows every
  convention, with the text client new apps copy. The wiki's new *Frontend template* page.
- **A shared database, optional:** PostgreSQL 18 with pgvector, as `postgres:5432` for apps on
  `ai-net` (no host port). `stack install postgres` sets it up; `stack up` then starts it with the
  other backends, and the dashboard has a card for it, **Mimir**. `stack db` gives each app its own login and
  schema, and makes and restores backups. They are also made daily at 03:30, keeping the newest 7 of
  each database, and `stack doctor` says when they are missing or old.

### Changed

- The dashboard and `stack status` name the router **Hermes** and the database **Mimir**.
  Commands, container names and addresses are unchanged (`stack router`, `postgres:5432`).
- The dashboard's text card is now labelled **KoboldCPP**; "Oracle" is the text service in front
  of it. `stack status --json` carries `route.via` (the router's own hop) beside `route.text`
  (where text is made).
- `stack off` and the dashboard's **Stop backends** leave the database running, if it is set up.
  `stack down backends` stops it.
- Removing a frontend leaves its data in the shared database; `stack db drop` removes that.

## 1.6.0 — 2026-12-01

### Added

- The file list of a model picked under **Find on Civitai** or **Find on HuggingFace**
  (Image and audio) has a filter box, to find one file in a long LoRA list.
- A **Credentials** screen in the dashboard (Frontends workspace) lists the saved
  repo tokens, hidden, with when each was last used and which frontends it covers. **Test**
  tries one (on GitHub it also says whether GitHub still accepts it and when it expires),
  **Remove** forgets one, and **Add a token** saves one. A frontend card whose repo can't be
  reached shows **No access?**, which opens it with the URL filled in. `stack credential list`
  shows the last-used date too.
- Private frontend repos no longer need a hand-edited `GITHUB_TOKEN`. When an install
  fails to clone, the dashboard (from the local network) and a terminal ask for a read-only
  token and try again. Tokens are saved per host or owner in `stack-ui/credentials.json`
  (`stack credential add|list|remove`), so repos from two GitHub owners each use their own
  fine-grained token, and GitLab or Gitea repos work too. A new token works at once, with no
  dashboard restart. Updates, the update check and About's release check use the same tokens.
  `GITHUB_TOKEN` in `tokens.env` still works for github.com when nothing saved matches.
- `stack gpu-release` frees the text model's GPU memory for image work or a game, and
  `stack gpu-restore` loads the same model again in seconds, without restarting its container.
  The dashboard has **Release VRAM** / **Restore** on the text card and the VRAM planner.
  KoboldCPP now runs in admin mode for this, limited to unload and reload, behind a password made
  on each start; a KoboldCPP started before this update is stopped and started instead.
- Fortuna can run on the CPU, or with only some layers on the GPU: `NGL=` in
  `fortuna/fortuna.env`, or **GPU layers…** on the dashboard's Fortuna tab. `NGL=0` frees about
  3.3 GB on a 12 GB card for image work. The VRAM planner counts Fortuna's share accordingly.
  With no `NGL=` line nothing changes.

### Changed

- Removing a frontend removes it completely: its container, its image and its folder,
  including the data it saved. It used to refuse whenever the folder held user data. What
  can't be brought back is listed first; a terminal asks, and the dashboard's confirm says so.

### Fixed

- **Release VRAM** for ComfyUI says what happened: how much was freed, or that ComfyUI is
  busy and the release is queued until its current job finishes. It used to report success either
  way.
- The dashboard starts again on NVIDIA hosts whose `ldconfig -p` lists `libnvidia-ml` early.
  `run-podman.sh` died silently there (a SIGPIPE under `pipefail`), after it had already removed
  the running dashboard, so `stack install stackui` left no dashboard at all. It also no longer
  dies when an NVIDIA device node is missing, and any failure now names the line it stopped at;
  `stack` shows that instead of discarding it.
- The official list no longer says Cantinero needs image and sound; it uses text only
  since it dropped expression sprites and ComfyUI.
- The dashboard starts again on NVIDIA hosts with podman 6.2 on a composefs root (Bazzite
  since 2026-11-23). It gets the host's `nvidia-smi` through plain bind mounts instead of the
  CDI device, whose mounts podman now id-maps under `--userns=keep-id`, which the kernel refuses
  there. The failed start also stopped `podman-restart.service` at boot, taking other
  containers' log readers with it.

### Docs

- A developer wiki page, *Decision models*, on the ongoing proof of concept of moving
  apps' decisions from the LLM to Fortuna: what changed in the stack and in Whimsy, Cantinero and
  World Builder, and the pattern to follow. `fortuna/USE_CASES.md` has each app's results.

## 1.5.2 — 2026-11-23

### Added

- Cantinero (`companion-assistant`), El Iguana's character-card voice assistant, is on the
  official list as an alpha: the dashboard's Frontends screen offers Install, or
  `stack frontend add companion-assistant`.
- `stack install` repeats the items that need you after its summary line, instead of leaving
  them scattered through the image builds.

### Fixed

- On a fresh install `stack on` could never start the router (so no backend came up):
  its port check failed under `pipefail` when no `backend-router` container existed yet.
- Removing a frontend no longer refuses because of a virtualenv or cache (`.venv/`,
  `__pycache__/`, `.pytest_cache/`) at the top of its folder; only those in subfolders were
  ignored.

### Docs

- Clone into a folder of your own (the stack creates its folders next to the checkout);
  Getting started names the podman socket; `koboldcpp/INSTALL.md` says where `KOBOLDCPP_MODEL`
  is set.
- A developer-guide page on Playwright testing: running the dashboard's and Iguana
  Studio's browser smoke tests, and writing one for a new pytincture app.

## 1.5.1 — 2026-11-20

### Removed

- World Builder is off the official list for now. Its repo isn't public yet, so Install failed
  for everyone without access to it. It comes back once it has a public repo.

### Fixed

- The Models wiki page said `GITHUB_TOKEN` is only for About's release check; since 1.5.0 it
  also reaches private frontend repos on GitHub.

## 1.5.0 — 2026-11-20

### Added

- World Builder (beta) joins the official frontends: VR scene generation from a prompt.
  `stack frontend add world-builder`, or Install on the dashboard, gets v0.1.0 (port 7880,
  uses text and decisions).
- `stack frontend add <git URL>` installs any frontend, not just official ones: its newest
  release, checked against the stack and your installed frontends, then built. It shows what
  it is and asks first, since nobody reviewed it (`--yes` to skip).
- The dashboard's Frontends screen installs one from a git URL too, under **From a git URL**,
  from any computer on your local network (the dashboard opened by the stack machine's
  address or local name). Requests from outside the network, or made by another website, are
  refused: the dashboard has no login, and the install runs code nobody reviewed.
- Private frontend repos on GitHub: `GITHUB_TOKEN` in `stack-ui/tokens.env` is used by
  `stack frontend add`, `update` and `check` after your own git login, so the dashboard's
  "vX.Y.Z available" check now reaches them too.

### Fixed

- A frontend cloned over ssh (`git@github.com:owner/repo`) from an official repo listed by its
  https URL is now labelled Official, not Custom.

## 1.4.0 — 2026-11-20

### Added

- A frontend with a newer release on its origin says so: "vX.Y.Z available" on its card on the
  dashboard's Frontends screen, with a green Update button, and a count beside *Installed apps*
  in the sidebar. From a terminal, `stack frontend check`. Checked every 6 hours and after any
  install, update or remove; `STACK_UPDATE_CHECK=off` turns it off.

## 1.3.0 — 2026-11-20

### Added

- Iguana Studio is the first official frontend: `stack frontend add iguana_studio`, or Install
  on the dashboard's Frontends screen, gets its newest release (port 7862, uses image-sound).

## 1.2.1 — 2026-11-20

### Fixed

- Frontend cards: the Official/Custom label is no longer cut off on long names, Update and Remove
  stay together when the buttons wrap, and the empty Available note uses the full width.

## 1.2.0 — 2026-11-20

### Upgrading

The repo moved to `JotunheimPress/ai_ecosystem`, with a new history. An existing clone keeps
pulling the old one until it is pointed at the new one (this discards local commits on `master`;
keep anything you need on a branch first):

```bash
cd ai-stack
git remote set-url origin https://github.com/JotunheimPress/ai_ecosystem.git
git fetch --prune --tags --force origin && git reset --hard origin/master
stack install
```

### Added

- MIT license.
- Official frontends: `frontends.json` lists them, `stack frontend available` shows them, and
  `stack frontend add NAME` installs one (clones its latest release, checks it against the
  list, builds it). `stack frontend update` and `stack frontend remove` work on any installed
  frontend; `remove` refuses while the folder holds data git doesn't have. The list is empty
  until frontends go public.
- `frontend.json` may name a `build` script, run by `stack frontend add` and `update`.
- The dashboard installs official frontends: the Frontends screen lists those not installed under
  **Available**, with an **Install** button (or the reason it can't be installed), and every
  installed frontend gets **Update** and **Remove** buttons and an **Official** or **Custom** label.

### Changed

- The repo is `JotunheimPress/ai_ecosystem` on GitHub (it was `ai-stack`). Clone it as
  `ai-stack/` as before; the dashboard now works whatever the checkout's folder is called.
- The README and wiki are written for anyone installing from scratch: frontends are described in
  general, not as a list of private repos, and hardware is given as what it was tested on.

## 1.1.0 — 2026-11-20

### Added
- An **About** screen in the dashboard: the release you're on, whether a newer one is out, how
  to update, and links to the wiki, source, releases, changelog and issues. An **Update** badge
  appears in the toolbar when a newer release is out. The repo is private, so the check needs a
  `GITHUB_TOKEN` in `stack-ui/tokens.env`; `STACK_UPDATE_CHECK=off` turns it off.
- `stack version --check`: is a newer release out? Uses git and your own login, no token.

### Fixed
- On a narrow window the dashboard's toolbar no longer clips its name, version and state.

## 1.0.0 — 2026-11-20

The first numbered release, of the stack as it is in daily use. Earlier history is in the git
log and the merged pull requests (#1–#21).

### Backends, all behind one router
- **Text**: KoboldCPP, with the chat format picked from the model file, a context window chosen
  in the dashboard, and model swaps that wait for VRAM instead of crashing.
- **Image and sound**: ComfyUI, built from a pinned recipe, with pinned custom nodes (PuLID-FLUX
  for Iguana Studio's Person mode).
- **Decisions**: Fortuna, typed yes/no, choice and score answers on `http://fortuna:8009`, its
  models pinned by sha256 and chosen in the dashboard.
- The **router** owns `koboldcpp`, `comfyui` and `fortuna` on `ai-net`, so text can move to another
  machine with `stack route` and nothing else changes.
- Runs on the NVIDIA workstation and on the AMD Ryzen AI Halo box (`host.env` host profile).

### The `stack` command
- `stack on` / `stack off` start and stop the backends now; `stack boot on|off` sets start at
  boot separately.
- Frontends are discovered from each repo's `frontend.json`; `stack frontends` lists them.
- `stack install` sets everything up and is safe to re-run. It rebuilds the dashboard when its
  code has changed.
- `stack status --json`, `stack doctor` and `stack version`.

### The AI Ecosystem dashboard
- An Infrastructure workspace (the router, one card per capability, the GPU) and a Frontends
  workspace for the installed apps, with HTTPS links where an app offers them.
- Models: installed GGUFs, ComfyUI files and Fortuna's models; HuggingFace and Civitai search
  and downloads, with where each file came from.
- VRAM planner, logs, custom-node pins, doctor.
- Six themes, open to the whole LAN.

### Documentation
- The wiki in `docs/wiki/`: a user guide and a developer guide.
