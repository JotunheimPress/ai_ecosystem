# Installing on macOS — the hybrid install

[Wiki home](README.md) · User guide

macOS runs the stack as a **hybrid**: the services live in a podman machine's Linux
VM, and the two GPU engines — KoboldCPP and ComfyUI — run **native on macOS**, where
Apple Silicon's unified memory is exactly the machine they want. Containers cannot
see Apple GPUs (there is no Metal passthrough into a Linux VM), so this page is not
the Linux install with different commands: it is the piece-by-piece assembly, with
Oracle gluing the native engines to the container services exactly as the route
design intends — [Oracle in front of whatever engine](text-api.md).

## What runs where

| Layer | Where | Why |
|---|---|---|
| Router, Oracle, postgres, Fortuna, dashboard | the podman machine's Linux VM | light amd64 images, fine under Rosetta |
| KoboldCPP | native, **Metal** | unified memory — a 24B-class model at full context on a high-RAM M-series |
| ComfyUI | native, PyTorch **MPS** | no ROCm container; included, and honestly slower than ROCm/CUDA |

## The system layer (once)

```console
brew install podman
podman machine init
podman machine start
```

The VM carries the service images under Rosetta; `podman machine ssh` reaches it.
There is no systemd on macOS and none needed: the services start with
`podman start <name>` once the machine is up, or a launchd plist at login for the
same "boot" semantics the Windows page describes.

## The native engines

- **KoboldCPP**: the macOS build (Metal) — serve the same model file the Linux
  pages download; the API is the same, answering on `127.0.0.1:5001`.
- **ComfyUI**: the macOS/PyTorch install (MPS device) on its usual port. Same
  workflow, models and custom nodes; rendering speed is MPS-tier — fine for
  staging, slower than the Halo's ROCm renders.

## The wiring

The containers reach the native engines through the VM's host gateway. Inside the
VM, the gateway is the default route's address (`ip route | grep default`), and
Oracle's env file points at it:

```ini
# oracle/oracle.env, inside the podman machine VM
ORACLE_ROUTE=local
ORACLE_KOBOLD_URL=http://<gateway>:5001
```

From there everything downstream is the Linux story: the apps call
`http://koboldcpp:5001` as always, Oracle fronts whichever engine it was pointed at,
and [Oracle's API](text-api.md) applies unchanged. The router card, the status
fields and the capabilities endpoint don't know the engine is native — that is
D-14's design doing its job.

## What this page doesn't cover

- **The `stack` script's host layer** — PATH install, systemd user units, the
  doctor — is Linux-only and does not drive macOS. The services are started with
  `podman` directly (or launchd), per above.
- **The installer and its pins** are Linux paths too; the model files arrive by
  [koboldcpp/INSTALL.md](../../koboldcpp/INSTALL.md) and
  [comfyui/INSTALL.md](../../comfyui/INSTALL.md) as on Linux.
- **The frontends** are containers like the services: they run in the VM the same
  way, CPU-only, once their repos are cloned — their engines (text) come from the
  native KoboldCPP through Oracle as everywhere else.
