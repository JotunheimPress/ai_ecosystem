# Frontend install 3 — updates

[Wiki home](README.md) · [Installing the frontends](installing-the-frontends.md)

A card in **Installed apps** grows a green **update available** badge when its repo has a
newer release than the one installed. Updating is the same two verbs as installing: the
card's **Update** button (or `stack frontend update NAME`), then **Restart**.

## What Update does and does not do

The confirm says exactly what happens:

> Update narrative_engine? It moves to its newest release (or pulls its branch) and rebuilds
> its image. If it is running, restart it afterwards to use the new version.

So Update **moves the checkout and rebuilds the image — it does not touch the running
container.** The card keeps serving the old build until you press **Restart**; the console
says so in its last line:

```console
[5/5] STEP 30/30: CMD ["python3", "-m", "uvicorn", "main:app", "--host", "0.0.0.0", "--port", "7860"]
[5/5] COMMIT localhost/narrative_engine:latest
--> 437fdf2f5629
Successfully tagged localhost/narrative_engine:latest
437fdf2f56290174b0749109813b923932eea2ad084cc8ab4f9053b5077cd0fa
==> Built localhost/narrative_engine:latest
  it's running: stack restart narrative_engine to use the new version

[exit 0]
```

Two apps mid-update on the machine this guide was written on — narrative_engine and
npc_maker both a release behind:

![The Halo dashboard's Frontends screen with an Update confirm dialog over two cards showing update available](images/install-updates-confirm.png)

## Walking one through

1. **Update** on the card → **Go ahead** on the confirm. The console streams the fetch, the
   checkout and the image build; it ends `[exit 0]` with the *restart it to use the new
   version* line.
2. **Restart** on the card. No confirm for Restart — it goes straight away.
3. The badge is gone; the card is green on the same port as before.

## Two things that can bite

**A checkout someone works in follows its branch, not the releases.** Fresh installs sit on
a release tag and Update moves them tag to tag — that is the normal case and it just works.
A checkout moved onto a branch (to test a fix, say) is pulled `--ff-only` on that branch
instead, and if the branch is gone from its origin the update refuses:

```console
==> git pull --ff-only (fix/hub-anchored-to-eco)
Your configuration specifies to merge with the ref 'refs/heads/fix/hub-anchored-to-eco'
from the remote, but no such ref was fetched.
couldn't fast-forward /home/manticore/jotunheimPress/narrative_engine (diverged, offline, or a private repo without a working
  token: stack credential list, or the dashboard's Credentials screen)

[exit 1]
```

The way back is to put the checkout where a fresh install would have it, then update:

```console
$ git -C ~/jotunheimPress/NAME fetch origin --tags
$ git -C ~/jotunheimPress/NAME checkout --detach v0.2.0
$ stack frontend update NAME
```

**Keep the console open until the build finishes.** The update runs behind the console
panel that is streaming it; leaving the page mid-build can leave the rebuild half-done —
the checkout moves, the badge clears, but the image is still the old one. If that happens,
update again from the CLI after moving the checkout back one release (the two commands
above), or just rebuild: `stack frontend update NAME` skips the build when the checkout is
already current, so the one-release-back dance is the reliable way.

---

Next: [ComfyUI models](installing-frontends-models.md) — the weights Iguana Studio and
npc_maker's portraits render with.
