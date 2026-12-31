# Installing the frontends

[Wiki home](README.md) · User guide

A walkthrough for a fresh machine: every official frontend installed and verified, one at a
time, with the command and what it actually printed on the machine this guide was written on
(the Halo, an AMD appliance). The stack itself is already installed and green before page one —
that is [Getting started](getting-started.md) and [Running the stack](running-the-stack.md).

Each step pairs the command with real output from the install this walkthrough was written
during. If yours looks like it, move on; if it doesn't, the difference is the clue.

## 0. Before anything

Every backend green, the shared database running:

```console
$ stack status
  router           [up]  :5001
  ...
```

Nothing below works without this. Check once, then install.

## 1. Bifrost — the sign-in service

Whimsy and npc_maker ask who you are before they show anything. That is **Bifrost**
(`jp-auth`), and it is deliberately not a frontend: it signs nothing, serves no models, it
only answers who a token belongs to. Installed once, by hand:

```console
$ stack db add jp_auth --in jotunheim
'jp_auth' can log in to database 'jotunheim'
  settings, for podman run --env-file: /home/manticore/jotunheimPress/postgres/clients/jp_auth.env

$ git clone https://github.com/JotunheimPress/bifrost.git
Cloning into 'bifrost'...
Resolving deltas: 100% (77/77), done.

$ ./bifrost/run-podman.sh
==> Building image localhost/jp-auth:latest …
STEP 13/13: CMD ["serve"]
COMMIT localhost/jp-auth:latest
==> jp-auth is starting on ai-net (http://jp-auth:8080)
    logs: podman logs -f jp-auth

$ podman exec -it jp-auth python -m bifrost.auth.server create-admin bill.dickinson
New password:
Again:
admin bill.dickinson created (c84a4072-6f5f-4148-ac5d-45da2192edf4)
```

The one account here is the first admin: it signs in to Whimsy and npc_maker and can invite
everyone else. Check it is answering:

```console
$ podman ps --filter name=jp-auth
jp-auth   Up 6 minutes (healthy)
```

## 2. Database logins for the two apps that store

narrative_engine and npc_maker each get their own login in the shared `jotunheim` database.
One command each; the NOTICE is normal — the vector extension is already installed, it only
confirms:

```console
$ stack db add narrative_engine --in jotunheim
NOTICE:  extension "vector" already exists, skipping
'narrative_engine' can log in to database 'jotunheim'
  settings, for podman run --env-file: /home/manticore/jotunheimPress/postgres/clients/narrative_engine.env

$ stack db add npc_maker --in jotunheim
NOTICE:  extension "vector" already exists, skipping
'npc_maker' can log in to database 'jotunheim'
  settings, for podman run --env-file: /home/manticore/jotunheimPress/postgres/clients/npc_maker.env
```

All three owners together:

```console
$ stack db list
jp_auth                 jotunheim               8390 kB
narrative_engine        jotunheim               8390 kB
npc_maker               jotunheim               8390 kB
```

Fresh schemas at 8390 kB each: nothing has migrated yet. The first start of each app does
that, one migration set at a time.

## 3. narrative_engine

The story engine: Rhapsode for playing, the campaign API the other apps read from. Needs
text and the database, both in place.

```console
$ stack frontend add narrative_engine
==> cloning https://github.com/JotunheimPress/narrative_engine.git
  release v0.1.1
  … build output …

$ stack narrative_engine
```

The build output is long; the tail is what a completed install looks like:

```console
[5/5] STEP 30/30: CMD ["/usr/bin/python3", "-m", "uvicorn", "main:app", "--host", "0.0.0.0", "--port", "7860"]
[5/5] COMMIT localhost/narrative_engine:latest
--> abe9a3613611
Successfully tagged localhost/narrative_engine:latest
abe9a361166f5ccbd59314d5fd9d3ad8ee8a281c747e97709fbf01a5c1e53b56
==> Built localhost/narrative_engine:latest
installed narrative_engine: start it with stack narrative_engine
```

Then **Frontends → Start** on the narrative_engine card. The card goes green:

![The Halo dashboard's Frontends screen with narrative_engine installed and running](images/halo-narrative-running.png)

And the dashboard before anything is installed, for comparison — Installed apps empty,
all six official frontends under **Available**:

![The Halo dashboard's Frontends screen: Installed apps empty, all six official frontends under Available](images/halo-frontends.png)

Open the dashboard and the Frontends screen — on the Halo, before anything is installed,
Installed apps is empty and **Available** lists all six official frontends:

![The Halo dashboard's Frontends screen: Installed apps empty, all six official frontends under Available](images/halo-frontends.png)

For comparison, the same screen on the workstation after a while of use — five frontends
installed and up:

![The workstation dashboard's Frontends screen: five installed apps, all up](images/overseer-frontends.png)

## 4. npc_maker

*(walkthrough to be captured on first run — same shape: add, start, verify the card, open
the maker)*

## 5. Whimsy

*(walkthrough to be captured on first run — Whimsy signs in through jp-auth, so the admin
account from step 1 is what opens it)*

## 6. world_builder

*(walkthrough to be captured on first run — needs the decision backend as well as text;
Fortuna is part of the stack install, so nothing extra)*

## 7. Iguana Studio — and its models

Iguana installs like the rest, but it is only useful once a diffusion checkpoint is present:
Image and audio → find on Civitai or find on HuggingFace, or copy a `checkpoints/` and
`loras/` set from a machine that already has them. Pick the checkpoint in Iguana's own model
picker; until then the card is up and renders nothing.

## 8. Cantina (alpha)

The bartender: a character-card voice assistant. Alpha — expect rough edges, and the HTTPS
note in [Frontends](frontends.md#https) if the microphone is used from another device.
