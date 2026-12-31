# Fresh install — the bootstrap script

[Wiki home](README.md) · User guide

Two ways onto a machine. [Getting started](getting-started.md) is the developer's path:
you clone the checkout and run `./stack install` yourself. This page is the other one —
a bare box, one bootstrap script, everything pinned, ending with all seven services green
and the dashboard open. It is how the Halo appliance was brought up.

The bootstrap is deliberately dumb. `install.sh` finds python 3.11+ (or installs it via
dnf/apt), then hands everything to `installer.pyz` — a stdlib-only zipapp that carries
its own manifest: which ai-stack commit to check out, and the default text model's URL
and sha256. Nothing unpinned gets downloaded, and upstream work-in-flight can't move an
install underneath you.

## Before you run

- **GPU**: NVIDIA with the container toolkit, or AMD (Strix Halo / gfx1151) with
  `/dev/kfd` and `/dev/dri` and your user in the `render` and `video` groups.
- **Disk**: tens of GB for models (the text model alone is ~5.3 GB).
- Nothing else — python is found or installed for you; the stack builds its own images.

## The run

The Halo brought itself up from a **pinned profile** — a small wrapper around the
installer that says exactly what to build, from what, for which network. Keep yours; it
*is* the machine's record:

```bash
# ~/inst/run-install.sh — pinned profile (host.env pins), external manifest,
# ai-stack pinned to the commit the manifest names.
exec python3 installer.pyz --yes \
  --manifest "$HOME/inst/manifest-halo.json" \
  --pin-gpu amd \
  --pin-llm-backend vulkan \
  --pin-bind 192.168.50.20 \
  --pin-comfyui-port 8189 \
  --user-root '~/jotunheimPress/data'
```

The manifest names the checkout pin and every model, with URL, size and sha256:

```json
{
  "version": 1, "install_root": "~/jotunheimPress",
  "gpu": "amd", "min_python": [3, 11],
  "repos":  [{ "name": "ai-stack", "pin": "4466c44", … }],
  "models": [{ "name": "Qwen3.5-9B-Instruct-Q4_K_M.gguf", "url": …,
               "size_bytes": 5627044224, "sha256": "2ca636d9…" }],
  "services": { "up": ["koboldcpp", "comfyui"],
                "koboldcpp_health_url": "http://192.168.50.20:5001/api/v1/model",
                "health_timeout_s": 600 }
}
```

And the plain path, without a profile:

```console
$ ./install.sh --check-only      # read-only preflight: installs nothing
$ ./install.sh --yes             # full install into ~/jotunheimPress
```

## What the four phases print

**Preflight** — the box must say what it is before anything is built:

```console
[install] install root: /home/manticore/jotunheimPress
[install] preflight (platform adapter: linux)
[ok]      podman version 5.4.2
[ok]      /dev/kfd and render nodes present (AMD host)
[ok]      1734.8 GiB free under /home/manticore/jotunheimPress
[ok]      preflight passed
```

**Checkout and configure** — pinned, then pinned again:

```console
    Cloning into '/home/manticore/jotunheimPress/ai-stack'...
    HEAD is now at 4466c44 stack-ui: planner hold-back is per host profile
[ok]      ai-stack cloned and pinned at 4466c4485c62
[install] configure: GPU=amd (new)
[install] configure: LLM_BACKEND=vulkan (new)
[install] configure: BIND=192.168.50.20 (new)
[install] configure: COMFYUI_PORT=8189 (new)
[install] configure: USER_ROOT=~/jotunheimPress/data (new)
[install] configure: USER_ROOT=~/jotunheimPress/data
[ok]      configure: wrote 5 pinned value(s) to …/ai-stack/host.env
```

**Install** — ai-stack's own checklist runs first, and on an AMD appliance it checks the
specifics that actually bite (kernel floor, the unified-memory window):

```text
Prerequisites
  ✓ podman 5.4.2
  ✓ host profile: GPU amd, LLM runtime vulkan, ports on 192.168.50.20 only
  ✓ user data: /home/manticore/jotunheimPress/data (not created yet)
  ✓ /dev/kfd present (ROCm compute)
  ✓ render node /dev/dri/renderD128
  ✓ user in group render
  ✓ user in group video
  ✓ kernel 7.3.4+rex-amd64 (>= 6.18.4)
  ✓ GPU may use up to 105 GiB (ttm.pages_limit)
  ✓ ttm.page_pool_size covers the limit (27648000 pages)
```

Then images build, the `ai-net` network is created, the systemd user unit goes in, and
`stack` lands on your PATH.

**Models** — the manifest's weights download (resume-capable: a dropped connection
continues where it stopped) and are verified against the pinned sha256:

```console
[ok]      Qwen3.5-9B-Uncensored-HauhauCS-Aggressive-Q4_K_M.gguf present and verified
```

## First boot — when it doesn't come up

The last phase starts the stack and waits. The Halo's own first boot failed there, and the
tail of its log is what a fresh-box failure looks like:

```console
    ==> starting router …
    Backend router did not answer on :5001. Logs:
        2026/12/30 21:59:12 [notice] 1#1: start worker process 49
        …
        router did not come up — check: stack logs router
[error]   ./stack koboldcpp exited 1
[install] check './stack logs koboldcpp', then re-run
```

That failure was real, and it was **[gotcha G-14](installer-gotchas.md)**: with BIND
pinned, nothing listens on loopback, so the router's own start-wait probe read its fresh
service as down. Fixed, re-run, green. The lesson is the point of this section: **a failed
first boot is a list of gotchas, not a mystery** — read the log, find the gotcha, re-run
(the installer is idempotent).

## First check

```console
$ stack status
```

Seven services, all up — the same block the verification walk expects. Two settings
remain *yours* (login-session things `stack install` warns about rather than changes):
linger, and anything you pinned beyond the defaults.

From here: the model card in the dashboard is already loaded, decisions run on the CPU,
and the only thing missing is what the manifest deliberately leaves to you — diffusion
checkpoints, via [Image and audio](models.md#image-and-audio). Then the apps:
[Installing the frontends](installing-the-frontends.md).
