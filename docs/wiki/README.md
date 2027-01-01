# Pantheon AI Ecosystem wiki

**Pantheon AI Ecosystem** runs a local, self-hosted AI stack on one machine: shared GPU **backends**
(text, image and sound, decisions) behind one **router**, the **frontends** that use them, and a
dashboard for all of it. One command, `stack`, drives everything. Pantheon AI Ecosystem is the brand; the
repo is `ai-stack` and the command is `stack`. Releases: [`VERSION`](../../VERSION),
[changelog](../../CHANGELOG.md), `stack version`.

This wiki has two halves. The **user guide** is for running the stack. The **developer guide**
explains how it is built and points into the detailed notes (`CLAUDE.md` files) that sit next to
the code.

## User guide

| Page | What it covers |
|---|---|
| [Getting started](getting-started.md) | Requirements, install, the first start, where models go |
| [Fresh install — the bootstrap script](fresh-install.md) | A bare box to seven green services, one pinned bootstrap run |
| [Installing on Windows 11](installing-on-windows.md) | The stack under WSL-2 (Ubuntu 24.04): the Omen's NVIDIA install on Windows |
| [Installing on macOS](installing-on-macos.md) | The hybrid install: engines native (Metal, MPS), services in the podman machine VM |
| [Running the stack](running-the-stack.md) | Start and stop, start at boot, status, gaming, logs |
| [The dashboard](dashboard.md) | Pantheon AI Ecosystem: workspaces, screens, actions, themes, LAN access |
| [Models](models.md) | Text (KoboldCPP), image and sound (ComfyUI), decisions (Fortuna); downloads, verification, the VRAM planner |
| [Frontends](frontends.md) | The apps that use the backends: installing, starting, ports, HTTPS |
| [Installing the frontends](installing-the-frontends.md) | A watched walkthrough: all six official frontends on a fresh machine, command and real output |
| [Frontend install 1 — sign-in and databases](installing-frontends-signin.md) | Bifrost (jp-auth), the first admin account, the apps' database logins |
| [Frontend install 2 — the six apps](installing-frontends-apps.md) | Each app installed and started with its real output; the ports table |
| [Frontend install 3 — updates](installing-frontends-updates.md) | What Update does and doesn't do; walking one through; two ways it bites |
| [Frontend install 4 — ComfyUI models](installing-frontends-models.md) | Checkpoints from HuggingFace and Civitai in the dashboard, the ControlNet exception |
| [Text on another machine](text-routing.md) | Routing text to the Halo box with `stack route` |
| [Troubleshooting](troubleshooting.md) | `stack doctor`, logs, and the problems seen so far |

## Developer guide

| Page | What it covers |
|---|---|
| [Architecture](architecture.md) | Containers, the `ai-net` network, the router, host profiles, state on disk |
| [The `stack` script](stack-script.md) | The registry, `status --json`, install and doctor, the boot unit |
| [Backends](backends.md) | The KoboldCPP, ComfyUI, Fortuna and Postgres recipes and their quirks |
| [Adding your own frontend](your-own-frontend.md) | The standard a frontend meets to be added, updated and removed: its manifest and start script, whose folders are whose, migrations, the shared database, releases |
| [Frontend template](frontend-template.md) | Starting a new frontend from `templates/frontend/`, and the contract every frontend keeps |
| [Oracle's text API](text-api.md) | The stack's own text service: its API, what the engine can do, and moving an app off KoboldCPP's API |
| [Decision models](decision-models.md) | An ongoing POC: moving apps' decisions from the LLM to Fortuna, how Whimsy, Cantinero and World Builder changed, and the pattern to follow |
| [Dashboard internals](dashboard-internals.md) | stack-ui: pytincture/wapyt, BFFs, the action allowlist, the systemctl shim, themes |
| [Contributing](contributing.md) | Branches and PRs, tests, the smoke test, rebuilding |
| [Playwright testing](playwright-testing.md) | Browser smoke tests for the pytincture apps: running them, writing one, gotchas |

## Where else to look

- [`README.md`](../../README.md): the repo's front page.
- [`CLAUDE.md`](../../CLAUDE.md): the stack's full working notes. Each component has its own:
  [`router/`](../../router/CLAUDE.md), [`koboldcpp/`](../../koboldcpp/CLAUDE.md),
  [`comfyui/`](../../comfyui/CLAUDE.md), [`fortuna/`](../../fortuna/CLAUDE.md),
  [`stack-ui/`](../../stack-ui/CLAUDE.md).
- Install guides: [`koboldcpp/INSTALL.md`](../../koboldcpp/INSTALL.md),
  [`comfyui/INSTALL.md`](../../comfyui/INSTALL.md).
- Plans: [`HALO_PLAN.md`](../../HALO_PLAN.md) (the AMD Halo box), [`STACK_UI_PLAN.md`](../../STACK_UI_PLAN.md).

When a wiki page and a `CLAUDE.md` disagree, the `CLAUDE.md` is the one kept current with the
code; please fix the wiki page.
