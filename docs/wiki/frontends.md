# Frontends

[Wiki home](README.md) · User guide

A frontend is an app that uses the backends. Each is its own repo, cloned **next to** ai-stack,
with a `frontend.json` at its root. The stack lists exactly what is installed:

```bash
stack frontends          # repo name, brand, port, directory
stack <repo>             # start one by its repo name
stack down <repo>        # stop it
stack logs <repo>
```

Frontends run side by side on their own ports, so several can be up at once. The backends'
ports (5001, 8188, 8009) and the dashboard's (7863) are taken; pick something else for yours.

![The dashboard's Frontends workspace, with every installed app and its status](images/frontends.png)

## Installing and removing

**Official frontends** are listed in the stack itself (`frontends.json`, updated with each
release). The dashboard's Frontends screen installs, updates and removes them with a button; from
a terminal:

```bash
stack frontend available          # what's listed, and whether each is installed
stack frontend add <name>         # clone its latest release next to ai-stack, check it, build it
stack frontend update <name>      # its newest release (or git pull on a branch), rebuilt
stack frontend remove <name>      # remove it completely: container, image, folder and its data
stack frontend check              # is a newer release out for any installed frontend?
stack frontend add <git URL>      # any other frontend: see "Any other frontend" below
```

- `add <name>` takes names from the list. It refuses before cloning if the frontend's port or
  container name is already taken, or if it needs a newer Pantheon AI Ecosystem, and refuses after
  cloning if the frontend's own `frontend.json` doesn't match the list.
- `check` asks each installed frontend's origin for its release tags (`vX.Y.Z`) and changes
  nothing. A frontend counts as behind when the newest tag isn't in its history yet, so a clone
  you work in on a branch past that tag is up to date. The dashboard runs the same check
  (cached for 6 hours, again after an install, update or remove) and shows "vX.Y.Z available"
  on the frontend's card and a count beside *Installed apps*. `STACK_UPDATE_CHECK=off` turns it
  off. A private repo is checked with its saved token (below); without one the dashboard can't
  check it, since it has no git login of its own.
- `remove` deletes the frontend's folder with its data. Anything git can't bring back (saved
  data, local changes, unpushed commits) is listed first and asked about; without a terminal it
  needs `--yes`. Your files in the user data root (below) are kept.

### Your files: `~/jotunheimPress`

What you make in a frontend, export from it, or open in another program goes in one folder
in your home, the **user data root**: `~/jotunheimPress/<frontend>/<project>/`. A World Builder
scene, for example, is a Godot project there that you open in the Godot editor. The stack creates
the folder and tells every frontend where it is, whether you start the frontend from a terminal or
the dashboard; each frontend's card on the dashboard shows its folder once it has saved
something. Removing a frontend never deletes its files there.

To keep them somewhere else, set `USER_ROOT=/path/to/folder` in `ai-stack/host.env` (or
`JOTUNHEIM_USER_ROOT` in the environment), then `stack install stackui` so the dashboard uses it
too. `stack doctor` shows where it is. The stack refuses `/`, your home folder itself, system
folders, and the ecosystem folder or a repo in it, since every frontend can read and write there.

**Any other frontend** installs from its git URL, the same way as an official one: newest
release, checked, built. Nobody reviewed it, so `add` shows what it is and what it will run, and
asks first (`--yes` skips the question, and is needed without a terminal):

```bash
stack frontend add https://github.com/someone/my-app.git
stack frontend add git@github.com:someone/my-app.git
```

- The repo's name is the frontend's name, and its `frontend.json` must say the same `repo`.
- It refuses a port or container name that's already taken, and an official frontend's name
  under another URL: a fork needs its own name. Taking a port the official list reserves is
  allowed, with a warning: you won't be able to install both.
- The dashboard marks it *Custom*. `stack frontend update`, `check` and `remove` work on it.
- The dashboard's Frontends screen does the same under **From a git URL**, from any computer
  on your local network, with the dashboard opened by the stack machine's IP address or local
  name (`halo`, `halo.local`, `.lan`, `.home.arpa`). The dashboard has no login, so a request
  from outside your network, or one another website makes through your browser, is refused;
  the section then says where to do it instead.
- Cloning it into the ecosystem root yourself, next to `ai-stack/`, still works too; it builds
  its image on its first `stack <repo>`.

**Private repos:** your own git login (gh, a credential manager, ssh) works from a terminal.
Otherwise, and always in the dashboard, the stack uses a read-only token you give it:

- **When an install can't clone**, the dashboard shows a token box under *From a git URL*
  naming where the token is for (`github.com/OWNER`). Paste one and choose **Save and retry**.
  In a terminal, `stack frontend add` asks the same question.
- **Or save one first:** the dashboard's **Credentials** screen (*Add a token*), or
  `stack credential add https://github.com/OWNER/REPO` (it asks for the token without showing
  it). The screen, or `stack credential list`, shows what's saved with the tokens hidden, when
  each was last used and which frontends it covers; **Test** checks one still works (GitHub
  also says when it expires). **Remove**, or `stack credential remove github.com/OWNER`,
  forgets one.
- A frontend whose repo can't be reached for its update check shows **No access?** on its card,
  which opens Credentials with its URL filled in.
- On GitHub, make a **fine-grained token**: resource owner *OWNER*, only the repos it needs,
  *Contents: Read-only*. A token is saved per owner, so repos from two owners each get their
  own. GitLab (`read_repository` scope) and other hosts work the same way.
- Tokens are kept in `stack-ui/credentials.json` (private to your user, never committed) and
  used at once, with no restart. git asks your own login first, and a token is never written
  into a clone.
- An older `GITHUB_TOKEN=…` line in `stack-ui/tokens.env` still works for github.com when
  nothing saved matches.

### Whimsy, narrative_engine and npc_maker

[Whimsy](https://github.com/JotunheimPress/whimsy) is the app you play in. **narrative_engine** keeps its campaigns
and writes the story; **npc_maker** makes characters and portraits, and works on its own too. The
sign-in for Whimsy and npc_maker is **jp-auth**, from
[bifrost](https://github.com/JotunheimPress/bifrost), which isn't a frontend and is set up by hand.
From the folder that holds ai-stack, once:

```bash
stack install postgres                              # the shared database, if it isn't installed yet
stack postgres                                      # start it: the next steps need it running
stack db add jp_auth --in jotunheim
stack db add narrative_engine --in jotunheim
stack db add npc_maker --in jotunheim               # only for npc_maker (below)

git clone https://github.com/JotunheimPress/bifrost.git
./bifrost/run-podman.sh
podman exec -it jp-auth python -m bifrost.auth.server create-admin NAME    # asks for a password

stack frontend add narrative_engine && stack narrative_engine
stack frontend add npc_maker && stack npc_maker     # optional
stack frontend add whimsy && stack whimsy           # http://127.0.0.1:7861
```

Sign in to Whimsy with the name and password you gave `create-admin`.

- **Playing needs the right to create projects**, because Whimsy keeps each player's games in a
  project of their own. An admin made with `create-admin` has it. One made before 2026-12-20
  doesn't: in npc_maker (http://127.0.0.1:7865), **Settings → Accounts**, tick **can create
  projects**.
- **npc_maker is optional if you play alone.** To let other people in you need it: its
  **Settings → Accounts** makes their invite codes, and the same tick there lets them play.
- **Story text needs a text model** running in the stack ([Backends](backends.md)), and portraits
  need ComfyUI. Without them you can still sign in and make characters and worlds.

## `frontend.json`

```json
{
  "repo": "my-app",
  "brand": "My App",
  "description": "What it does, in one line",
  "port": 7870,
  "health": "http://127.0.0.1:7870/api/health",
  "container": "my-app",
  "start": "run-podman.sh",
  "icon": "mdi-robot-outline",
  "https_port": 7871,
  "https_setup": "/ca"
}
```

- `repo` is the identity: what you type after `stack`. `brand` is only what screens show.
- `build` (optional, not in the example): a script in the repo plus plain arguments, e.g.
  `"run-podman.sh --build-only"`, that builds the image without starting it. `stack frontend add`
  and `update` run it, so the first start is quick.
- A fork must change `repo`, `port` and `container`.
- `https_port` / `https_setup` (optional): the same app over HTTPS, so a phone's browser allows the
  microphone. `https_setup` is a page on the HTTP port that explains trusting its certificate.
- A broken manifest is skipped and reported by `stack doctor`, `stack frontends` and the
  dashboard's Frontends workspace, never fatal. A `repo` that clashes with a stack command or a
  built-in app is refused.

## Reaching the backends

From inside a frontend's container (on `ai-net`): text `http://oracle:5001` (the older
`http://koboldcpp:5001` reaches the same service), `http://comfyui:8188`, `http://fortuna:8009`.
These names belong to the router, so they keep working when text moves to another machine. Text
goes through [Oracle's text API](text-api.md); a new frontend starts from the
[frontend template](frontend-template.md) and meets the standard in
[Adding your own frontend](your-own-frontend.md).

### The user data root

The user's own files go under `$JOTUNHEIM_USER_ROOT/<repo>/<project>/`
([Your files](#your-files-jotunheimpress); the JotunheimPress convention,
`jp-parent/docs/design-user-data-root.md`). `stack` passes the root's host path to your start
script and to its `build` as `JOTUNHEIM_USER_ROOT`, and creates the root. Mount it and pass the
path inside the container:

```bash
ROOT="${JOTUNHEIM_USER_ROOT:-$HOME/jotunheimPress}"; mkdir -p "$ROOT"   # by hand: ~/jotunheimPress
podman run … -v "$ROOT:/root/jotunheimPress:z" -e JOTUNHEIM_USER_ROOT=/root/jotunheimPress …
```

- Create `<repo>/` when you first save, not at startup, and never delete the user's files as
  housekeeping.
- The app's own state (indexes, caches, settings) stays in `data/`.
- Never another `$HOME` path in a start script: from the dashboard `$HOME` is `/tmp/home`, and
  podman can't mount what isn't there. A start script that fails shows its error in
  `stack <repo>` and on the dashboard.
- Nothing large (models) in the root: `:z` relabels it on every start.

### The shared database

`postgres:5432`, where it is set up ([Backends](backends.md)). Whoever installs the frontend runs
`stack db add my_app` once; your start script passes the file it wrote to the container:

```bash
podman run … --env-file "$ECO/postgres/clients/my_app.env" …
```

It sets `DATABASE_URL`, the usual `PG*` variables (`PGHOST`, `PGPASSWORD`, …) and `PGSCHEMA`, so most
libraries need no configuration. `$ECO` here is the folder your repo is in.

- Your owner may not exist yet: check that the file exists, and say to run `stack db add my_app` when it doesn't.
- Retry the first connection. The stack starts it before the frontends, but it may still be recovering.
- Reconnect when a connection drops, and do your own migrations, inside your schema.
- `stack frontend remove` leaves the data in the database; `stack db drop my_app` removes it.
