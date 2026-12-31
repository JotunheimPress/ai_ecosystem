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

```console
$ ./install.sh --check-only      # read-only preflight: installs nothing
```

*(output to be captured on the first fresh run — the preflight prints what it sees:
GPU class, disk, ports, python)*

```console
$ ./install.sh --yes             # full install into ~/jotunheimPress
```

Then four phases, each idempotent — safe to re-run after a failure or interruption:

1. **checkout** — clone ai-stack at the commit the manifest pins.
2. **stack install** — delegate to ai-stack's own installer: backend images built, the
   `ai-net` network created, the systemd user unit installed, `stack` on your PATH.
3. **models** — the default text model downloaded and sha256-verified (resume-capable:
   a dropped connection continues, it doesn't restart).
4. **up + health** — `stack up`, then poll until KoboldCPP answers on :5001.

The configure step also writes the pins a fresh machine can't guess: `host.env`
(GPU, LLM_BACKEND, BIND — pinned, never auto-detected on an appliance), and seeds
`fortuna.env` with `NGL=0` (Fortuna runs on the CPU unless you choose otherwise) and
`model.env` with the manifest's default model — so the cards in the dashboard read
full facts from first boot.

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
