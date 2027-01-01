# Installing on Windows 11 — WSL-2 (Ubuntu 24.04)

[Wiki home](README.md) · User guide

The stack is Linux-native, and Windows 11 runs it well through **WSL-2 with Ubuntu
24.04**. This page is the Omen's install on Windows: the same NVIDIA path (an RTX
3060 12 GB as the reference card), the same doctor checks, the same pinned model
download. What differs from the Linux pages is only the system layer underneath —
this page is that layer. After it, [Getting started](getting-started.md) and
[Fresh install](fresh-install.md) apply unchanged.

## Before you run

- **Windows 11** (22H2 or newer), with the standard **NVIDIA driver** installed on
  Windows. The Windows driver brings the WSL CUDA layer with it; do **not** install
  a Linux display driver inside WSL — the stack's containers use the WSL CUDA
  passthrough, not a display.
- **WSL-2 with Ubuntu 24.04**: `wsl --install -d Ubuntu-24.04` (or `wsl --update`
  first, if WSL is already on the machine). Everything below runs inside that
  distro.
- ~30 GB of disk for models, as on Linux.

## The system layer (once)

Inside the Ubuntu distro, in order:

```console
# systemd: the stack's boot service is a systemd user unit
sudo tee /etc/wsl.conf <<'CONF'
[boot]
systemd=true
CONF

# podman, rootless (Ubuntu 24.04 ships 5.x)
sudo apt update && sudo apt install -y podman curl git

# linger: the boot unit keeps the stack up while WSL runs
sudo loginctl enable-linger $USER
```

Then the NVIDIA piece, which is the one thing `stack doctor` will look for: the
**NVIDIA container toolkit** inside WSL, and the CDI spec it generates:

```console
sudo nvidia-ctk cdi generate --output=/etc/cdi/nvidia.yaml
nvidia-ctk cdi list        # must show: nvidia.com/gpu=all
```

`stack doctor` checks exactly this — `nvidia-smi` answering, and the
`nvidia.com/gpu=all` CDI device present. The kernel checks the AMD path does
(`/dev/kfd`, TTM) do not apply to an NVIDIA host and are not run. Restart WSL once
(`wsl --shutdown` from Windows, then reopen the distro) — the units need systemd,
and systemd needs the restart to take effect.

## The install (the Linux path, unchanged)

```bash
mkdir ai_ecosystem && cd ai_ecosystem   # the stack puts its other folders next to the checkout
git clone https://github.com/JotunheimPress/ai_ecosystem.git ai-stack
cd ai-stack
./stack install        # idempotent: safe to re-run any time
```

`host.env`, if you want it pinned like the Halo's profile was:

```ini
GPU=nvidia
LLM_BACKEND=cuda
# no BIND: the default keeps every port on 127.0.0.1 — see Networking below
```

Without it, detection finds the same thing: NVIDIA from the CDI spec, `cuda` as the
LLM backend ([Host profiles](architecture.md#host-profiles)). The model arrives the
same way as on Linux — the pinned download from the installer, or
[koboldcpp/INSTALL.md](../../koboldcpp/INSTALL.md) by hand.

## What "boot" means here

The stack's boot unit starts the services when the **WSL distro starts**. WSL does
not run unless something uses it: opening the distro, or any `wsl` command, brings
the services up within seconds (systemd + linger are what make that quick). For
always-on, a Windows Task Scheduler entry that runs `wsl -d Ubuntu-24.04 --exec
true` at logon keeps the stack up from login to shutdown.

## Networking: the default is loopback, like the Omen

Without a `BIND` setting — the default, and this page's assumption — every open
port publishes on `127.0.0.1` inside WSL, and WSL's localhost forwarding makes each
dashboard reachable on the Windows host's own `127.0.0.1`. Nothing listens on the
LAN; the podman network `ai-net` carries container-to-container traffic.

Other machines reach this stack by being routed *to* it — the same
[`stack route`](text-routing.md) design the Linux pages describe. If you want the
reverse (other devices on the LAN reaching your dashboards), Windows 11's mirrored
networking (`networkingMode=mirrored` in `%UserProfile%\.wslconfig`) makes the LAN
IP work like the Halo's `BIND` pin. Optional either way.

## What doesn't change

Everything after the install is the Linux guide: [Getting
started](getting-started.md), [Fresh install](fresh-install.md), the frontends, the
updates. The containers don't know they're on WSL; the GPU is the only host-specific
part, and the NVIDIA layer above is the only page-specific step.
