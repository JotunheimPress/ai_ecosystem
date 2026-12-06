# Frontend template

[Wiki home](README.md) · Developer guide

A new frontend starts from [`templates/frontend/`](../../templates/frontend/): a working app, small
enough to read in a few minutes, that already does what every frontend in this stack has to do.
Copy it, rename it, and replace the app; keep the contract below. The full standard, with add,
update and remove, whose folders are whose, and the database, is
[Adding your own frontend](your-own-frontend.md).

## Start

```bash
cd ~/development/ai_ecosystem                 # the folder ai-stack is in ($ECO)
cp -r ai-stack/templates/frontend my-app
cd my-app && git init
```

Then rename it, in these places, to the same new values:

| What | Where |
|---|---|
| The name you type (`stack my-app`) and the folder | `frontend.json` `repo`, and the folder name |
| What screens show | `frontend.json` `brand`, `description`, `icon` (an [MDI](https://pictogrammers.com/library/mdi/) name) |
| Container | `frontend.json` `container`, `CONTAINER` and `IMAGE` in `run-podman.sh` |
| Port | `frontend.json` `port` and `health`, `PORT` in `run-podman.sh`. Pick one that `stack frontend available` and `stack frontends` don't list. An official frontend gets its port in [`frontends.json`](../../frontends.json). |
| Database name, if you use it | `APP_DB` in `run-podman.sh` |

`stack frontends` should now list it with no warning, and `stack my-app` builds it, starts it and
waits until `/api/health` answers. It shows on the dashboard's Frontends workspace.

## What is in it

| File | What |
|---|---|
| `frontend.json` | How the stack finds it ([Frontends](frontends.md#frontendjson)). `build` lets `stack frontend add` and `update` build the image ahead of the first start. |
| `run-podman.sh` | Builds the image if missing (`--rebuild`, `--build-only`), replaces the container, joins `ai-net`, publishes the port, passes the backend addresses and the database settings when they exist, mounts `data/`, and returns once health answers. |
| `Containerfile` | A stock Python image and the app. Standard library only, so there is nothing to install yet. |
| `app/oracle.py` | **The text client. Copy it into your app as it is.** `capabilities()`, `chat()`, `complete()`, `stream()`, `tokencount()`, `abort()` ([Oracle's text API](text-api.md)). |
| `app/main.py` | The app: `/api/health`, `/api/text` (what serves text), `/api/ask` (a streamed answer), and a page that uses them. |

## The contract

What the stack and the other frontends rely on. The template does each of these; keep them when
you replace it.

1. **A manifest and a start script** that the stack can run with no arguments, and that returns
   only once the app answers its health URL (on `127.0.0.1`).
2. **On `ai-net`, through the router's names.** Text `http://oracle:5001`, image and sound
   `http://comfyui:8188`, decisions `http://fortuna:8009`, the database `postgres:5432`. Never a
   `*-local` container, an IP, or a host port: the router decides which copy answers, and text may
   be on another machine.
3. **Text through Oracle's API**, not KoboldCPP's `/api/…` endpoints, which are going away
   ([Oracle's text API](text-api.md)):
   - read `capabilities()` and send `grammar`, a schema, DRY or XTC only when `features` says so;
   - size prompts from `context`, and count with `tokencount()` (an estimate when `exact` is false);
   - give each generation a `genkey`, and abort it when the user leaves or cancels, so the model is
     free for the next app;
   - say so in the interface when `leaves_machine` is true.
4. **Decisions** (yes/no, a choice, a score) go to Fortuna rather than asking the text model for a
   label ([Decision models](decision-models.md)).
5. **The app's own state in `data/`** inside the repo (git-ignored), or in its own schema of the
   shared database ([Frontends](frontends.md#the-shared-database)). `stack frontend remove` deletes
   the folder, data included, after asking. **The user's files** (what they make, export, or open
   in another program, such as a Godot project) go in the
   [user data root](frontends.md#the-user-data-root), under `<root>/<repo>/<project>/`. The stack
   passes the root as `JOTUNHEIM_USER_ROOT`; mount it and pass the path inside the container, as
   the template does, and fall back to `~/jotunheimPress` when the script is run by hand. Never
   another `$HOME` path: from the dashboard `$HOME` is not your home.
6. **Stops cleanly**: handles SIGTERM (the template's `main.py` shows how), and keeps nothing
   that a restart would lose.
7. **Survives the backends coming and going**: a backend that is down is a message to the user,
   not a crash. The template's `/api/text` answers `{"up": false}` while text is unavailable.

## Checked

2026-12-04, on the workstation with text through Oracle: `stack frontends --json` accepted the
manifest with no warning; `run-podman.sh` built and started it; `/api/health`, `/api/text` and a
streamed `/api/ask` answered; a reader who left mid-answer stopped the generation (the next request
waited 0.17 s); and `podman stop` took 1 s.
