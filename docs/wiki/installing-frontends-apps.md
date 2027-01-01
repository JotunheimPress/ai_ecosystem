# Frontend install 2 — the six apps

[Wiki home](README.md) · [Installing the frontends](installing-the-frontends.md)

One rhythm for every app, from the dashboard's Frontends screen: **Available → Install**
(one confirm; the console streams the clone, the manifest check and the build), the card
jumps to **Installed apps** as DOWN, **Start**, the card goes green. The CLI does the same
with `stack frontend add NAME` and `stack NAME` — use whichever you are driving. What the
console printed, on the machine this guide was written on:

## narrative_engine

The story engine: Rhapsode for playing, the campaign API the other apps read from. Needs
text and the database, both in place.

```console
$ stack frontend add narrative_engine
==> cloning https://github.com/JotunheimPress/narrative_engine.git
  release v0.1.0
  … build output …

$ stack narrative_engine
```

The build output is long; the tail is what a completed install looks like:

```console
[5/5] STEP 30/30: CMD ["/usr/bin/python3", "-m", "uvicorn", "main:app", "--host", "0.0.0.0", "--port", "7860"]
[5/5] COMMIT localhost/narrative_engine:latest
--> abe9a361166f
Successfully tagged localhost/narrative_engine:latest
abe9a361166f5ccbd59314d5fd9d3ad8ee8a281c747e97709fbf01a5c1e53b56
==> Built localhost/narrative_engine:latest
installed narrative_engine: start it with stack narrative_engine
```

Start (from the dashboard's Start action):

```console
==> starting narrative_engine …
  ✓ narrative_engine up at http://localhost:7866
```

The card goes green:

![The Halo dashboard's Frontends screen with narrative_engine installed and running](images/halo-narrative-running.png)

## npc_maker

A GM's tool for creating casts of NPCs. Needs text, the image and sound service (for
portraits) and the database. Install and start:

```console
==> starting npc_maker …
  ✓ npc_maker up at http://localhost:7865
```

It opens on the jp-auth sign-in — the admin account from
[part 1](installing-frontends-signin.md). The maker works without a checkpoint; portraits
wait for one — see [the models page](installing-frontends-models.md).

## Whimsy

MythWarden's single-player table: RPG campaigns and character chats. Needs text and the
sign-in service, nothing else. Install and start:

```console
[9/9] COMMIT localhost/whimsy:latest
--> 7da22e4912c6
Successfully tagged localhost/whimsy:latest
7da22e4912c6c8dfbe5cfb8ba0906ff2ab4908015d6f24c3c33da222c6aa9eee
==> Built localhost/whimsy:latest
installed whimsy: start it with stack whimsy

==> starting whimsy …
  ✓ whimsy up at http://localhost:7861
```

Same jp-auth front door.

## world_builder

Godot VR scene generation from a prompt. Needs text and the decision backend (Fortuna is
part of the stack install). Install and start:

```console
[9/9] COMMIT localhost/world-builder:latest
--> 8f7d0b73f278
Successfully tagged localhost/world-builder:latest
8f7d0b73f278cd7561aaeaea11e7119cec93bc99bb143b74a5c5b576e0ed019d
✓ image localhost/world-builder:latest ready (--build-only: not starting)
installed world-builder: start it with stack world-builder

==> starting world-builder …
  ✓ world-builder up at http://localhost:7880
```

Note the extra line the builder's build prints — `--build-only: not starting` — before the
installed banner; the install still completes normally. One shape difference to know:
world_builder opens straight into the app at `/wb/` instead of bouncing to a login page.

## Iguana Studio

Prompt-first image and video generation for ComfyUI. Installs and starts like the rest:

```console
==> starting iguana_studio …
  ✓ iguana_studio up at http://localhost:7862
```

It is only useful once a diffusion checkpoint exists — until then the card is up and the
render buttons have nothing to load. That is the next page:
[ComfyUI models](installing-frontends-models.md).

## Cantinero (alpha)

The bartender: a character-card voice assistant. Alpha — expect rough edges, and the HTTPS
note in [Frontends](frontends.md#https) if the microphone is used from another device.

## The ports, once they are all up

| App | Port |
|---|---|
| Whimsy | 7861 |
| npc_maker | 7865 |
| narrative_engine | 7866 |
| Cantinero | 7867 |
| Iguana Studio | 7862 |
| world_builder | 7880 |

---

Next: [updates](installing-frontends-updates.md) — what happens when a card says a newer
release is available.
