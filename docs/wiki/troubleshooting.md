# Troubleshooting

[Wiki home](README.md) · User guide

## Start here

```bash
stack doctor           # prerequisites, images, network, unit, model files, frontends, status
stack status           # what's up right now
stack logs <app>       # follow one app
```

`stack doctor` changes nothing. From the dashboard's Doctor screen, two checks always fail
(the NVIDIA CDI spec and the systemd unit file can't be seen from its container); run it in a
terminal for those.

## Known problems

**KoboldCPP won't start, or runs out of memory.** ComfyUI keeps models in GPU memory after a
render. Release its memory (**Release VRAM** on the image card, or **Release ComfyUI VRAM** in the VRAM planner), then restart KoboldCPP.
Its start script already asks ComfyUI to free memory, waits for the old copy's memory, and retries
with fewer GPU layers; lower the layers yourself if it still fails.

**`podman ps` says KoboldCPP is "starting" for days.** Ignore it: that is podman's own health
field. The stack checks KoboldCPP directly.

**A capability returns 502.** The router is up but the backend behind it is down or still
loading. Check `stack status`, then `stack logs <backend>`.

**The dashboard says the router config is older.** The router was created from an older
template. The next `stack up` (or `stack router`) recreates it.

**Port 8188 is taken.** Some AMD-focused distributions ship their own ComfyUI service on
`127.0.0.1:8188`. Set
`COMFYUI_PORT=8189` in `host.env`; inside `ai-net` it is still `comfyui:8188`. If that OS service
crash-loops ("No CUDA GPUs are available"), it can be turned off with
`systemctl --user mask comfyui@8188.socket` (undo with `unmask`).

**Don't re-enable the old `comfyui.service`.** It competed with the stack for port 8188 and undid
`stack down comfyui`. It stays disabled.

**Fortuna won't start: sha256 mismatch.** The file is not the pinned one. Delete it
(Language models → Fortuna → Delete, or remove it from `fortuna/models/`) and download it again.

**The dashboard's buttons do nothing.** Its container reaches podman through the user's
`podman.socket`: `systemctl --user enable --now podman.socket`, then rebuild it
(`stack-ui/run-podman.sh --rebuild`).

**The dashboard still looks old after an update.** Its code is baked into its image. Run
`stack install stackui`: it sees that `stack-ui/` changed since the image was built, rebuilds it
and restarts the dashboard. Then hard-refresh the browser (Ctrl+Shift+R).

**No "Start at boot" toggle.** The systemd unit isn't installed: `stack install service`.

**A gated download fails with 401/403.** Add `HF_TOKEN` or `CIVITAI_TOKEN` to
`stack-ui/tokens.env` and rebuild the dashboard.

**Postgres won't start: the volume is missing or empty.** It was set up before, so the stack refuses
to start an empty database in its place. If the `ai-stack-postgres` volume was removed, the backups are
still in `postgres/backups/`. To start over with them, move `postgres/` aside, run `stack install
postgres` and `stack postgres`, add each owner again, then `stack db restore` (the
backups are in the folder you moved) and `stack db use`.

**A container called `postgres-local` is in the way.** Mimir's container has that name (until
December 2026 it was `postgres`; `stack install postgres` renames the stack's own, or its next
start does). The stack
replaces only its own: rename or remove yours, then run `stack postgres`. A container of your own
called `postgres` is fine, but if it is on `ai-net` too, apps asking for `postgres:5432` may reach it
instead of Mimir: keep it off `ai-net`. `stack doctor` says so when it finds one.

**`stack doctor`: no database backup in the last 48 hours.** Backups are skipped while Postgres is
down. Otherwise see `journalctl --user -u ai-stack-db-backup`, and make one now with `stack db backup`. A
`.partial` file in `postgres/backups/` is a backup that failed, usually for lack of disk space.

**An app can't log in after `stack db rotate` or `stack db use`.** It still has the old settings:
restart it.

**A backend crashed.** Each one restarts itself up to 5 times. A stopped container stays around
until its next start, so `stack logs <app>` still shows what happened.
