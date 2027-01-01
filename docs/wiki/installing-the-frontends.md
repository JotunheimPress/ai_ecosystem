# Installing the frontends

[Wiki home](README.md) · User guide

A walkthrough for a fresh machine: every official frontend installed and verified, one at a
time, with the command and what it actually printed on the machine this guide was written on
(the Halo, an AMD appliance). The stack itself is already installed and green before page
one — that is [Getting started](getting-started.md) and [Running the stack](running-the-stack.md).

Each step pairs the command with real output from the install this walkthrough was written
during. If yours looks like it, move on; if it doesn't, the difference is the clue.

## The rhythm

From the dashboard's **Frontends** screen: **Available → Install** (one confirm), the card
jumps to **Installed apps** as DOWN, **Start**, the card goes green. From a terminal it is
`stack frontend add NAME` then `stack NAME`. Both are the same verbs; this guide shows both.

Open the Frontends screen before anything is installed — Installed apps empty, all six
official frontends under **Available**:

![The Halo dashboard's Frontends screen: Installed apps empty, all six official frontends under Available](images/halo-frontends.png)

For comparison, the same screen on the workstation after a while of use — five frontends
installed and up:

![The workstation dashboard's Frontends screen: five installed apps, all up](images/overseer-frontends.png)

## Before anything

Every backend green, the shared database running:

```console
$ stack status
  router           [up]  :5001
  …
```

Nothing below works without this. Check once, then install.

## The parts

| Part | What it covers |
|---|---|
| [1 — sign-in and databases](installing-frontends-signin.md) | Bifrost (jp-auth), the first admin, the apps' database logins |
| [2 — the six apps](installing-frontends-apps.md) | narrative_engine, npc_maker, Whimsy, world_builder, Iguana Studio, Cantinero; the ports |
| [3 — updates](installing-frontends-updates.md) | What Update does and doesn't do, walking one through, two ways it bites |
| [4 — ComfyUI models](installing-frontends-models.md) | Checkpoints from HuggingFace and Civitai, the ControlNet exception, verification |

