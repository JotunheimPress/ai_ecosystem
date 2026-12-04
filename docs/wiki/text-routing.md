# Text on another machine

[Wiki home](README.md) · User guide

Text can be served by a KoboldCPP on another machine, the AMD Halo box, while image, sound and
decisions stay local. Frontends notice nothing: they keep using `http://oracle:5001` (or the older
`http://koboldcpp:5001`).

Text goes through **Oracle**, the stack's text service ([Oracle's text API](text-api.md)), and
`stack route` tells Oracle which KoboldCPP to use. Where Oracle isn't installed, or isn't
answering, the router sends text straight to that KoboldCPP instead.

## Setting it up

Put the other machine's address in `ai-stack/halo.env` (git-ignored):

```
HALO_HOST=halo.lan
```

Only letters, digits, dots and hyphens are accepted.

## Switching

```bash
stack route            # show where text goes now: text → koboldcpp-local:5001 (through Oracle)
stack route halo       # send text to HALO_HOST
stack route local      # back to this machine's copy
```

In the dashboard, the router's card (Hermes) has **Route text to Halo** / **Serve text locally**. A switch is
graceful: nothing restarts, and replies already streaming finish on the old route.

## What changes while text is routed away

- `stack up` skips starting the local KoboldCPP.
- The text card shows the other machine's model; its buttons say "local copy".
- Choosing a local model offers no restart: restarting the local copy can't change what the
  other machine serves.

Background and the full Halo plan: [`HALO_PLAN.md`](../../HALO_PLAN.md),
[`router/CLAUDE.md`](../../router/CLAUDE.md), [`oracle/CLAUDE.md`](../../oracle/CLAUDE.md).
