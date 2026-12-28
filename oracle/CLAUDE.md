# Oracle — the stack's own text service

Oracle sits between the apps and whatever generates text, so the apps can depend on one API of
ours instead of one engine's. Named `oracle` everywhere, not after its engine, so the engine can
change (as Fortuna is). The plan and its progress: `../TEXT_SERVICE_PLAN.md`.

## Purpose

| What | Where |
|---|---|
| Oracle's own API | `POST /v1/completions`, `POST /v1/chat/completions` (OpenAI-shaped, KoboldCPP's names for the extensions: `rep_pen`, `dry_*`, `grammar`, `genkey`, …), `GET /oracle/v1/capabilities`, `POST /oracle/v1/abort {"genkey"}`, `POST /oracle/v1/tokencount {"text"}`, `POST /oracle/v1/reload` |
| Health | `GET /health` → 200 while Oracle serves, `{"engine", "route", "engine_up", "version"}`. Oracle down and the model down read differently. |
| Everything else | passed through to the KoboldCPP engine **byte for byte**: KoboldCPP's own `/api/…` endpoints and its web page, so apps written for KoboldCPP keep working. With a hosted engine they are translated per D-11 instead, and anything not served answers **501** naming itself. |

Engines: `koboldcpp` (this machine's `koboldcpp-local`, or the Halo box); `openrouter`, the first
of the hosted providers (plan Phase B, S-8). One `HostedEngine` serves them all; everything that
differs is in the provider's profile (`PROVIDERS` in `server.py`: base URL, auth header, the
privacy field, how to read the model's context and supported samplers, the health check, and what
its errors mean). A provider without a profile in the code does not exist (D-39); the tests prove
it with a made-up one.

**All text goes through it** once it is installed and answering: the router's text hop is
`oracle-local:5001` and Oracle's `oracle.env` names the engine (D-14). Apps reach it as
`koboldcpp:5001`, as before, or `oracle:5001`. Measured on this machine: median time to first
streamed token 358.7 ms through Oracle against 357.3 ms direct.

## Structure

| File | What |
|---|---|
| `server.py` | The whole service. Standard library only: it runs on a stock python image with this file mounted read-only (no image of our own). `KoboldEngine` and `HostedEngine` (with the `PROVIDERS` profile table) are the engines; `Oracle` holds the settings and swaps engine and settings together on reload. |
| `start.sh` | Runs container `oracle-local` on ai-net from a stock python image pinned by digest, `server.py` and `$ECO/oracle/` mounted read-only, no host port. `--check` compares its config label (run flags + `server.py`); `--setup` writes `oracle.env` once. `stack install oracle` (also in `install all`) pulls the image and runs `--setup`; `stack oracle` / `stack up` start it, right after the router. |
| `tests/test_server.py`, `tests/fake_kobold.py`, `tests/test_openrouter.py`, `tests/fake_openrouter.py` | Unit tests against a fake KoboldCPP and a fake OpenRouter (`python3 -m unittest discover -s oracle/tests`). |
| `$ECO/oracle/oracle.env` | **State, never committed.** `ORACLE_ROUTE` (`local`/`halo`/a provider name), `ORACLE_KOBOLD_URL`, and the hosted engine's `ORACLE_<PROVIDER>_MODEL`, `_FALLBACK` and `_DATA`, `ORACLE_MAX_CONTEXT`, `ORACLE_KEY_DIR`. Written only by `stack`; parsed, never sourced. **Never a web address** (D-39): the tests' URL override comes from the process environment only. |

## Running

```bash
python3 -m unittest discover -s oracle/tests          # ~15 s
ORACLE_KOBOLD_URL=http://127.0.0.1:5001 ORACLE_PORT=5091 python3 oracle/server.py   # by hand, against the router
curl localhost:5091/oracle/v1/capabilities
```

## Gotchas

- **KoboldCPP's OpenAI endpoints take all its native fields** (`grammar`, `rep_pen`, `dry_*`, …;
  read in its `transform_genparams`, and checked live on 1.111.2), so Oracle's `/v1/*` goes
  straight through. **Except the seed:** there KoboldCPP sets `sampler_seed` from `seed`, so a
  request with only `sampler_seed` would lose it. Oracle copies it to `seed`
  (`KoboldEngine.adjust`).
- **Streams are relayed as they arrive** (`read1`), never buffered. KoboldCPP's SSE replies have
  no length, so Oracle sends them on chunked.
- **A caller that leaves mid-stream stops the generation**: the write fails, Oracle closes the
  engine connection and, if the request had a `genkey`, asks KoboldCPP to abort it.
- **Request bodies may arrive chunked** (nginx with `proxy_request_buffering off`); `_body` reads
  both framings.
- **`/oracle/v1/reload` is accepted only from 127.0.0.1**, i.e. from inside Oracle's own
  container (`podman exec`). The router reaches Oracle from its ai-net address and is refused.
- **Bad settings on reload leave the old ones running** and answer 400.
- **`stack route` rewrites `oracle.env` and reloads a running Oracle**, so its settings follow the
  route even before text goes through it. `$ECO/oracle/` is mounted as a directory because
  `stack` replaces the file by rename, which a file mount would never see.
- **Its health goes through the router** (`/__router/oracle/health`), like every backend's. A
  router from before that location answers 404 there, so Oracle reads down until `stack up`
  recreates the stale router (it does that first).
- **SIGTERM is handled in `main`**: as a container's first process Python has no default
  handler, and `podman stop` waited out its 10 s before killing it.
- **`stack <app>` acts on the real containers whatever `AI_ECOSYSTEM` says**: that variable moves
  the state folders, not the container names. Test start-up with `oracle/start.sh` and the
  `ORACLE_STATE`, `ORACLE_CONTAINER`, `ORACLE_NET` overrides on a scratch network.
- **`stack up` never reloads the model because Oracle is down**: `ready koboldcpp` asks
  KoboldCPP's own copy while Oracle doesn't answer, since its served health goes through Oracle.
- **A crash restarts it in ~7 s** (`--restart=on-failure`; measured with `kill -9` from the host).
  `podman kill` and `podman stop` count as deliberate stops and are not restarted.
- **Not Oracle:** KoboldCPP's first reply to a new prompt can differ from its repeats, even at
  temperature 0 with a seed (seen 2026-12-04, direct too). Compare repeats, not first runs.

## The hosted engine (S-8)

- **The translation (D-11)**: `/api/v1/generate` and `/api/extra/generate/stream` → the
  provider's `/completions` (raw prompt), `/v1/chat/completions` → `/chat/completions`;
  `max_length`→`max_tokens`, `stop_sequence`→`stop`, `rep_pen`→`repetition_penalty`,
  `sampler_seed`→`seed`; the model is always replaced (with the fallback as the second entry of
  `models`, only when `ORACLE_<PROVIDER>_FALLBACK` is set, D-34); every other field is dropped,
  logged once per name per process, and listed in `X-Oracle-Dropped`. A non-empty `grammar` (or a
  `response_format` with a schema) is refused with **422**, never dropped silently.
- **D-35's gate is about samplers, not structure**: `prompt`, `messages` and `stream` always go
  through; the D-11 samplers are sent only if the model's `supported_parameters` (read from the
  provider's endpoints listing when the engine loads, a failed read retried at most once a
  minute) lists them. Real listings never name `stream` or `messages` — checked in the probe's
  captures — so gating them would break every app.
- **KoboldCPP shapes come back**: `results[0].{text, finish_reason, completion_tokens}` for the
  generate path, `data: {"token": ...}` per token for the stream, estimated `tokencount`
  (`ceil(chars/3.5)`), `openrouter/<model id>` as the model, and `/api/extra/version` naming
  Oracle and the engine. `/v1/*` replies and streams pass through as they are (already
  OpenAI-shaped).
- **Errors are 502 with the provider's message** (D-12), e.g. `openrouter 402: insufficient
  credits`. Timeouts: connect 10 s, first byte 120 s, 60 s idle within a stream. The key is never
  logged and is in no error text.
- **Health asks about the key** (D-36): the key file readable, `GET /key` accepted within the
  last 5 minutes with credit left, and the model listed — else `engine_up: false` with a reason
  in `/health` and capabilities. A 401, 402, 403 or guardrail 404 on a real request marks the
  engine down at once; a succeeding request marks it up again.
- **Aborting a hosted stream needs an RST, not a close**: the response's `makefile` reader keeps
  the socket's fd alive, so `conn.close()` neither unblocks the relay's parked read nor reaches
  the wire, and a graceful shutdown is a *legal half-close* the provider never notices (its
  writes are simply ACKed). `reset_upstream` shuts the socket down (unblocks the read), closes
  the reader, and sets `SO_LINGER 0` so the close sends an RST — the provider stops the
  generation and the billing. Both the abort endpoint and a caller leaving mid-stream go through
  it, both within the 1 s the plan asks for.
- **The made-up second profile in the tests** (another auth header, privacy field and health
  check) exists only in `test_openrouter.py`; it is the proof that `HostedEngine` takes a new
  provider with no code change beyond its profile.
