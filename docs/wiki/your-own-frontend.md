# Adding your own frontend

[Wiki home](README.md) · Developer guide

This is the standard a frontend meets so that Pantheon AI Ecosystem can **add**, **update** and
**remove** it, from a terminal or the dashboard, without losing anyone's work. It says which
folders are yours, which are the user's and which belong to the stack, and how to use the shared
database. Start from the [frontend template](frontend-template.md): it already does everything
below, so most of the work is keeping it that way as you replace the app.

## The checklist

A frontend is ready when all of these hold. Each links to its section.

- [ ] One git repo, cloned next to `ai-stack/`, whose folder name is its `repo` ([The repo](#the-repo)).
- [ ] A valid `frontend.json`: `stack frontends` lists it with no warning ([`frontend.json`](#frontendjson)).
- [ ] A start script that runs with no arguments, starts one container on `ai-net`, and returns
      once the health URL answers ([The start script](#the-start-script)).
- [ ] A `build` entry, so an update rebuilds the image ([Updating](#updating-and-editing)).
- [ ] App state in `data/`, git-ignored; the user's files in `$JOTUNHEIM_USER_ROOT/<repo>/`;
      nothing written anywhere else ([Folders](#folders-whose-is-what)).
- [ ] A new version's start script moves an older version's files itself, once, and never
      overwrites ([Updating](#updating-and-editing)).
- [ ] Backends by their router names, text through Oracle ([Backends](#backends)).
- [ ] The database, if used, through `stack db add <owner>` and its settings file
      ([The database](#the-database)).
- [ ] Releases tagged `vX.Y.Z` ([Releasing](#releasing-and-the-official-list)).

## The repo

Every frontend is its own repo, cloned into the ecosystem folder (`$ECO`, the folder `ai-stack/`
is in, usually `~/development/ai_ecosystem/`). The stack finds frontends by looking for a
`frontend.json` in each folder there; there is no other registration.

```
$ECO/
├── ai-stack/            the stack (not yours)
├── my-app/              your frontend: the folder name = frontend.json "repo"
│   ├── frontend.json
│   ├── run-podman.sh    the start script (executable)
│   ├── Containerfile
│   ├── app/             your code
│   └── data/            your app's state, git-ignored (see Folders)
└── …                    backends and other frontends (not yours)
```

- The repo's name on its git host, the folder name and `repo` are the same. The stack warns when
  `repo` differs from the origin's name.
- Git submodules are fine: add and update fetch them at the commits you pin.

## `frontend.json`

```json
{
  "repo": "my-app",
  "brand": "My App",
  "description": "What it does, in one line",
  "port": 7890,
  "health": "http://127.0.0.1:7890/api/health",
  "container": "my-app",
  "start": "run-podman.sh",
  "build": "run-podman.sh --build-only",
  "icon": "mdi-puzzle-outline"
}
```

| Field | Rule |
|---|---|
| `repo` | Letters, digits, `_ . -`, up to 64, starting with a letter or digit. What people type: `stack my-app`. Not a stack command or built-in name (`oracle`, `postgres`, `db`, `frontend`, `status`, …). |
| `brand`, `description` | One line each (brand up to 64 characters). Only what screens show. |
| `port` | 1024–65535, free: not 5001, 8188, 8009 or 7863, and not a port `stack frontends` or `stack frontend available` lists. |
| `health` | `http://127.0.0.1:<port>/…` or `localhost`. Answers 200 when the app is ready. |
| `container` | The podman container name your start script uses. Unique. |
| `start` | A path inside the repo to an executable script. |
| `build` | Optional but expected: a script inside the repo plus plain arguments (no shell syntax) that builds the image without starting it. |
| `icon` | Optional, an [MDI](https://pictogrammers.com/library/mdi/) name such as `mdi-robot-outline`. |
| `https_port`, `https_setup` | Optional: the app over HTTPS (for a phone's microphone), and a page on the HTTP port explaining the certificate. |

The stack reads the manifest every time, so a change takes effect at once. A broken manifest is
skipped and reported (`stack doctor`, `stack frontends`, the dashboard), never fatal. Two
frontends with the same port or container name are reported too: they can't run together.

## The start script

`stack my-app`, and Start on the dashboard, run the `start` script with no arguments. It must:

1. **Build the image if it is missing**, and accept `--rebuild` and `--build-only` (what `build`
   runs).
2. **Replace its own container**, and only its own: `podman rm -f "$CONTAINER"`, then `podman run -d`
   with `--restart unless-stopped`.
3. **Join `ai-net`** and publish `port`. Stop with a clear message when `ai-net` doesn't exist.
4. **Mount `data/`** and **the user data root**, and pass `JOTUNHEIM_USER_ROOT` inside the
   container ([Folders](#folders-whose-is-what)).
5. **Pass the database settings** when they exist ([The database](#the-database)).
6. **Move an older version's files**, if this version keeps them somewhere new
   ([Updating](#updating-and-editing)).
7. **Return only once `health` answers**, or fail with a message. Its error output is shown in
   `stack my-app` and on the dashboard, so say what went wrong in words.

Two things that look fine from a terminal and break from the dashboard:

- **No `$HOME` paths.** The dashboard runs the script with `$HOME=/tmp/home`, so `$HOME/anything`
  names a folder that doesn't exist on the machine, and podman can't mount it. Use
  `JOTUNHEIM_USER_ROOT` for the user's files, and paths relative to the script for your own.
- **No prompts.** There is no terminal. Read settings from the environment or a file.

The app inside the container stops cleanly on SIGTERM and keeps nothing in memory that a restart
would lose.

## Folders: whose is what

| Folder | Whose | What goes there | Update | Remove |
|---|---|---|---|---|
| `$ECO/my-app/` (in git) | yours | code, manifest, scripts | replaced by the new version | deleted |
| `$ECO/my-app/data/` | **yours, internal** | the app's own state: settings, indexes, caches, accounts, history. Git-ignored. | kept | deleted, after listing it and asking |
| `$JOTUNHEIM_USER_ROOT/my-app/` | **the user's** | what the user makes, exports or opens in another program, in `<project>/` folders | kept | **kept** |
| `$JOTUNHEIM_USER_ROOT/<another app>/` | that app's user | read it only when the user asks you to open something; never write there | | |
| `$ECO/postgres/clients/<owner>.env` | the stack | your database settings: pass it with `--env-file`, never copy or edit it | | kept |
| everything else in `$ECO` | the stack, or other frontends | never read or write | | |

**Internal to your app: `data/`.** Mount it into the container (`-v "$SCRIPT_DIR/data:/app/data:Z"`)
and keep everything the app needs to run there. The user never has to look inside it. It is
deleted when the frontend is removed, so nothing the user would want to keep belongs in it.

**The user's: the user data root.** By default `~/jotunheimPress`, set by the user
([Your files](frontends.md#your-files-jotunheimpress)). The stack passes its host path to your
start script as `JOTUNHEIM_USER_ROOT` and creates it; mount the whole root and pass the path
inside the container:

```bash
ROOT="${JOTUNHEIM_USER_ROOT:-$HOME/jotunheimPress}"; mkdir -p "$ROOT"   # by hand: ~/jotunheimPress
podman run … -v "$ROOT:/root/jotunheimPress:z" -e JOTUNHEIM_USER_ROOT=/root/jotunheimPress …
```

- Use `<root>/<repo>/<project>/`, with subfolders by kind (`godot/`, `drawio/`, `gallery/`). An app
  without projects uses fixed folders, as Iguana Studio's `gallery/` and Cantinero's `models/` and
  `dance/` do.
- Create `<repo>/` when you first save, never at startup, and never delete the user's files as
  housekeeping. A delete the user asks for says which files it removes.
- Inside a container started without the variable (an older start script, compose), keep the
  files in your repo folder as before, not under the container's own `/root`, which a rebuild
  would wipe. Iguana Studio (`comfyui-auto/userdata.py`) and Cantinero (`services/userdata.py`)
  both do this in a few lines that can be copied.
- Nothing large or machine-made: no models, caches or thumbnails. `:z` relabels the whole root on
  every start.

**The stack's: everything else.** `ai-stack/` (including `host.env` and the dashboard's
`stack-ui/credentials.json`), `postgres/`, the backends' folders (`koboldcpp/`, `ComfyUI/`,
`oracle/`, `fortuna/`, `router/`), model files, `.frontend-install/` (where installs are staged),
and other frontends' folders. A frontend reaches the stack only over the network and through the
files the stack hands it.

**Nothing outside these.** `stack frontend remove` deletes the container, the image and the
repo folder, and tells the user about their files and the database. Anything else you create
(another podman volume, a systemd unit, files in the user's home) is left behind: avoid it, or ship
and document your own uninstaller, as Cantinero's resident does.

## Adding

From the dashboard's Frontends screen, or:

```bash
stack frontend add my-app                                # an official frontend, by name
stack frontend add https://github.com/you/my-app.git     # any other, by URL (asks first)
```

The stack clones into a staging folder, checks the manifest (and, for an official one, that it
matches the official list), refuses a port or container name already in use, fetches submodules,
moves the clone into `$ECO/my-app/` at the **newest `vX.Y.Z` tag** (or the default branch when
there is none), and runs `build`. A private repo needs a read-only token
([Frontends](frontends.md#installing-and-removing)).

During development you can also just clone or create it in `$ECO` yourself; `stack my-app` builds
on the first start.

## Updating and editing

```bash
stack frontend update my-app      # then: stack restart my-app
stack frontend check              # is a newer release out for any installed frontend?
```

`update` refuses when the folder has uncommitted changes. An install at a tag moves to the newest
tag; a clone on a branch is fast-forwarded (`git pull --ff-only`). Then it runs `build` and, if the
app is running, says to restart it. **Without a `build` entry the old image stays**, and the new
code runs only after `run-podman.sh --rebuild`, so declare `build`.

Your new version must cope with the old version's data on the user's machine:

- **Migrate in the start script or at app start, once, idempotently.** A second run finds nothing
  to do.
- **Never overwrite.** A file whose name is already at the destination stays where it was and is
  named in the output.
- **Read the old place as a fallback** until the move is done, so a half-finished move loses
  nothing.

While you work on your own frontend:

| You changed | Do |
|---|---|
| code or the `Containerfile` | `./run-podman.sh --rebuild` (or `stack frontend update` from a pushed branch) |
| `frontend.json` | nothing: it is read live; check `stack frontends` for warnings |
| `port` or `container` | stop it first (`stack down my-app`), then start it |
| `repo` | it is a different frontend: rename the folder and the git remote too |

## Removing

```bash
stack frontend remove my-app      # --yes when there is no terminal to ask in
```

It lists whatever git can't bring back (files in `data/`, uncommitted changes, unpushed commits)
and asks; then it stops the app, removes its container and image, and deletes `$ECO/my-app/`. It
says that the user's files in `$JOTUNHEIM_USER_ROOT/my-app/` are kept, and that the database login
and data are kept (`stack db drop` removes them). It never deletes those itself.

## Backends

From inside your container, on `ai-net`, by the router's names: text `http://oracle:5001`, image
and sound `http://comfyui:8188`, decisions `http://fortuna:8009`, the database `postgres:5432`.
Never a `*-local` container, an IP or a host port: the router decides which copy answers, and text
may be on another machine. Text goes through [Oracle's text API](text-api.md); decisions go to
[Fortuna](decision-models.md). A backend that is down is a message to the user, not a crash.

## The database

**Mimir**, PostgreSQL 18 with pgvector, is part of every stack and shared: each app gets an **owner**, its own
login and schema. Use it when your app's state outgrows files in `data/`; otherwise `data/` is
simpler.

**Setting up** (whoever installs your frontend, once, in a terminal; the dashboard has no database
screens):

```bash
stack install postgres     # only on a machine installed before Mimir was required
stack db add my_app        # a login, a schema and a database, all named my_app
```

**Name the owner after the repo**: lower-case, with `-` and `.` turned into `_` (`my-app` →
`my_app`). That is the name `stack frontend remove` looks for when it tells the user their data is
kept. Owner names are lower-case letters, digits and `_`, starting with a letter, at most 48.

**Connecting.** `stack db add` writes `$ECO/postgres/clients/my_app.env` (private to the user).
Your start script passes it to the container only when it exists:

```bash
ECO="$(dirname "$SCRIPT_DIR")"
DB_ENV="$ECO/postgres/clients/my_app.env"
DB_ARGS=(); [[ -f $DB_ENV ]] && DB_ARGS=(--env-file "$DB_ENV")
podman run … "${DB_ARGS[@]}" …
```

It sets `DATABASE_URL`, `PGHOST`, `PGPORT`, `PGDATABASE`, `PGUSER`, `PGPASSWORD` and `PGSCHEMA`,
so most Postgres libraries connect with no configuration. The owner's `search_path` is its own
schema, then `public`, so unqualified table names land in your schema; the `vector` extension is
already in `public`.

**In the app:**

- Don't assume your owner exists: with no `DATABASE_URL`, tell the user to run
  `stack db add my_app` (or fall back to `data/`), rather than failing to start.
- Retry the first connection for a while: after a reboot Postgres may still be recovering.
- Reconnect when a connection drops; Postgres can be restarted under you.
- Run your own migrations, inside your schema. The stack never creates your tables.
- It is reachable only from containers on `ai-net`; there is no host port. To look inside:
  `stack db shell my_app`.

**Afterwards:**

| Command | What it does |
|---|---|
| `stack db list` / `show my_app` | owners, sizes; settings with the password hidden |
| `stack db rotate my_app` | a new password in the same file; restart the app |
| `stack db backup my_app` | a backup now (daily ones run at 03:30, the newest 7 kept, in `postgres/backups/`) |
| `stack db restore FILE --as my_app_restored`, then `stack db use my_app my_app_restored` | restore into a new database and point the app at it; restart the app |
| `stack db add my_app --in shared_db` | several owners in one database, one schema each |
| `stack db drop my_app` | backs up, asks for the name, then deletes the data and the login |

More: [Backends](backends.md), under *Mimir*.

## Releasing and the official list

- **Tag releases `vX.Y.Z`** (no other tags are read). `stack frontend add` installs the newest,
  `stack frontend check` and the dashboard compare installs against it, and `update` moves to it.
  Describe in the release notes anything the update moves or changes on the user's machine.
- **To become an official frontend**, open a pull request on ai-stack adding a row to
  [`frontends.json`](../../frontends.json): the repo, its https URL, `brand`, `description`,
  `icon`, `port`, `container` (all matching your `frontend.json`), `needs` (any of `text`,
  `image-sound`, `decision`, `database`) and optionally `min_stack`, the oldest Pantheon AI
  Ecosystem it runs on. Official ports are reserved for you.
- A frontend that isn't official installs by URL; the dashboard marks it *Custom*.

## Checking it

```bash
stack frontends                   # listed, no warning
stack doctor                      # no warning about it; shows the user data root
stack my-app                      # builds, starts, waits for health
stack frontend update my-app      # from a pushed branch or a new tag: rebuilds; then stack restart my-app
stack frontend remove my-app      # on a scratch clone: lists what it deletes, keeps the user's files
```

Then once from the dashboard: Start on its card (this catches `$HOME` paths), and Remove.
