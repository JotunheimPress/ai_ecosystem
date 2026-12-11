# Backends

[Wiki home](README.md) · Developer guide

Each backend is a recipe in this repo: a Containerfile per GPU runtime and a `start.sh` that
builds the image if needed, runs the container detached on `ai-net` with
`--restart=on-failure:5`, and returns once it is serving (or fails with its last log lines).

## KoboldCPP (text): [`koboldcpp/`](../../koboldcpp/)

- Images: CUDA (official binary), Vulkan (`-nocuda` binary + Mesa RADV), ROCm (compiled for
  gfx1151). Container `koboldcpp-local`.
- `start.sh` reads `model.env` (parsed, never sourced), waits for the previous copy's memory,
  asks ComfyUI to unload, retries in CUDA unified memory when memory is only fragmented, and
  retries with fewer layers on a real shortage.
- Picks the chat adapter from the GGUF's own vocabulary.
- Notes: [`koboldcpp/CLAUDE.md`](../../koboldcpp/CLAUDE.md); install: [`koboldcpp/INSTALL.md`](../../koboldcpp/INSTALL.md).

## ComfyUI (image and sound): [`comfyui/`](../../comfyui/)

- ComfyUI is cloned into the image at a pinned tag (v0.31.1), with a locked requirements file.
  The host's `ComfyUI/` directory supplies only state, mounted at `/data` with
  `--base-directory /data`; its database is `user/comfyui.db` (`--database-url`).
- NVIDIA needs `--security-opt label=disable` for the CDI device nodes, and therefore no `:z` on
  the 58 GB models mount. AMD runs with `--highvram`.
- Notes: [`comfyui/CLAUDE.md`](../../comfyui/CLAUDE.md); install: [`comfyui/INSTALL.md`](../../comfyui/INSTALL.md).

## Fortuna (decisions): [`fortuna/`](../../fortuna/)

- Answers typed questions about a text (yes/no, choice, score) as calibrated probabilities, in
  TypeSafe's `/v1/systemone` shape, so frontends stop prompting the LLM for labels and parsing
  them. Named after the role, not the engine, so the engine can be swapped.
- Engine: JevK5 (a GGUF) on the official llama.cpp server image pinned by digest, plus a
  stdlib-only adapter (`server.py`). llama-server listens only inside the container.
- Model files come from [`models.table`](../../fortuna/models.table) (pinned commit, sha256, size,
  temperatures, default per GPU), read by both `start.sh` and the dashboard. `--fetch`, `--verify`
  and `--check` maintain and read the integrity stamps.
- Runs with llama-server's context checkpoints and prompt cache off: they cost ~250 ms of CPU per
  question and are never used.
- Notes: [`fortuna/CLAUDE.md`](../../fortuna/CLAUDE.md). How the apps use it: [Decision models](decision-models.md);
  results per app: [`fortuna/USE_CASES.md`](../../fortuna/USE_CASES.md).

## Mimir: Postgres (shared database, required): [`postgres/`](../../postgres/)

- PostgreSQL 18 + pgvector, pinned by digest, as `postgres:5432` on `ai-net` only: no host port and
  no router. Required: `stack install` sets it up with the other backends, and until it is set
  up it shows as down. On a machine installed before it was required, `stack up` sets it up the first
  time (it needs the network once, for the image), or do it yourself:

  ```bash
  stack install postgres   # volume, superuser secret, state directory, daily backup timer
  stack postgres           # start it now; from then on `stack up` does
  ```

- Each app gets an **owner**: a login with its own schema, in its own database or a shared one.
  Passwords are only ever in `postgres/clients/OWNER.env`.

  ```bash
  stack db add my_app      # login, schema and database my_app (--in DATABASE to share one)
  stack db list            # owners, databases, sizes
  stack db rotate my_app   # new password, same file; restart the app
  stack db drop my_app     # backs up, asks for the name, then deletes its data and login
  ```

- **Backups** go to `postgres/backups/`, daily at 03:30, the newest 7 of each database kept (ones
  made by hand count). A database's old backups are deleted only after its new one succeeded. They
  are on the same disk as the data: copy them elsewhere to survive losing it.
- **Restoring** makes a new database and leaves the old one alone:

  ```bash
  stack db backup my_app                       # prints the file it made
  stack db restore FILE --as my_app_restored
  stack db use my_app my_app_restored          # then restart the app
  ```

- It never starts an empty database where there was data, and the image is never upgraded by itself.
- Notes: [`postgres/CLAUDE.md`](../../postgres/CLAUDE.md).

## Oracle (the text service): [`oracle/`](../../oracle/)

The stack's own text API, in front of KoboldCPP: OpenAI-shaped, with KoboldCPP's samplers as named
extensions, `capabilities` saying what the engine can do, and every other path passed through to
KoboldCPP unchanged. One standard-library Python file on a stock Python image pinned by digest,
mounted read-only; no image of our own and no host port. `stack install oracle` (also in `all`
and `backends`) writes `$ECO/oracle/oracle.env`; `stack up` starts it right after the router and
then sends text through it. Its engine follows `stack route`.

- Measured: +1.4 ms to the first streamed token (358.7 against 357.3 ms, median of 20).
- While it is down, text is down: `stack up` starts it again without reloading the model, and a
  crash restarts it in about 7 s.
- The API and how an app moves onto it: [Oracle's text API](text-api.md). Notes:
  [`oracle/CLAUDE.md`](../../oracle/CLAUDE.md). The plan, with OpenRouter as its next engine:
  [`TEXT_SERVICE_PLAN.md`](../../TEXT_SERVICE_PLAN.md).

## Hermes, the router: [`router/`](../../router/)

Stock nginx with a template. Upstreams are variables resolved per request, so a backend that is
down gives a fast 502 instead of keeping nginx from starting. The container is labelled with a
hash of its config, and `stack up` recreates it when that changes. Notes:
[`router/CLAUDE.md`](../../router/CLAUDE.md).
