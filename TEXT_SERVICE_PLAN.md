# Oracle: the stack's own text service

Status: approved 2026-12-04 (reordered: Oracle first, OpenRouter after). Phase A shipped in 1.7.0.
Phase B revised 2026-12-28, before any of it is built (D-33 to D-36), and again so that OpenRouter is
the first of several hosted providers, with NanoGPT second (D-37 to D-40, S-13).

AI Ecosystem gains **Oracle**, a text service of its own between the apps and whatever generates
the text. **Phase A** builds Oracle in front of KoboldCPP: it has its own API, which reports what
the current engine can do, and all text goes through it, so apps can stop depending on KoboldCPP's
own endpoints and the engine behind them can change. **Phase B** adds OpenRouter as a second
engine, so a machine without the VRAM for a local model can get its text from, for example, a
Cydonia model with `stack route openrouter`, and no app changes. Moving each app onto Oracle's API
is its own plan in that app's repo (S-5).

## Today

- **Text routing** is nginx (`router/router.conf.template`, listener 5001): `$kobold_up` from
  `$ECO/router/route.conf`, written only by `cmd_route` (`stack:1331`) as `koboldcpp-local:5001`
  or `<HALO_HOST>:5001`. Apps call `http://koboldcpp:5001` and never know which copy answered.
- `route_is_local` / `serves_local` / `ready` (`stack:1008-1031`) and `backend_wanted`
  (`stack:1360`) already handle "text is served elsewhere": `stack up` then skips the local
  KoboldCPP. `status --json` reports `route.where` as `local|halo` (`stack:1117`), and the
  dashboard keys off `where == "halo"` (`stack-ui/appcode/ui/dashboard.py:226,259,297`; verb
  `route_text_halo` in `stack-ui/appcode/services/stackctl.py:106`).
- **Backends are health-probed through the router** (`stack:100`): if the text path reads down,
  `stack up` reloads the model. Anything put in that path must be up before KoboldCPP is checked.
- **Model switching and GPU release** call KoboldCPP's admin API inside `koboldcpp-local`
  (`kobold_admin`, `stack:1239`), never through the router. Not affected by this plan.
- **What apps call on `koboldcpp:5001`** (counted 2026-12-03 in each repo's clients):
  - OpenAI-shaped: `/v1/chat/completions` (Whimsy, narrative_engine, npc_maker, Cantinero).
  - KoboldCPP-only: `/api/v1/generate`, `/api/extra/generate/stream`, `/api/v1/model`,
    `/api/v1/info/version`, `/api/extra/true_max_context_length`, `/api/extra/abort`,
    `/api/extra/tokencount` (Whimsy, narrative_engine, npc_maker, Cantinero, world-builder,
    muninn); the dashboard also reads `/api/extra/version` and `/v1/models`.
  - Samplers sent: `rep_pen` (most), `top_k`, `min_p`, `rep_pen_range`, `dry_*`; `genkey` for
    abort. Rhapsode (narrative_engine) needs `grammar` and `sampler_seed` on `/api/v1/generate`.
  - No app picks behaviour from the model name `/api/v1/model` reports (checked).
- **The dashboard labels KoboldCPP "Oracle"** (`LABEL[koboldcpp]`, `stack:141`).
- **KoboldCPP settings that are lost off-machine:** the chat adapter for `/v1/chat/completions`
  (`koboldcpp/mistral-nemo.json`), `--smartcache` prompt reuse, the exact GGUF
  (`cydonia-24b-v4.3-absolute-heresy-q4_k_m`), and the 32768 context in `koboldcpp/model.env`.
- **Patterns to follow:** Fortuna (`fortuna/server.py`: standard library only, named apart from
  its engine); the router (stock image pinned by digest, our file mounted read-only, no image
  build); Postgres (secret as a podman secret).
- **Must not touch:** ComfyUI, Fortuna, Postgres, the GPU logic, KoboldCPP's recipe, and the
  existing fields of `status --json` (fields may be added).

## Decisions

- **D-1: Oracle is a service in ai-stack, with existing engines behind it.** No inference engine
  of our own and no fork of KoboldCPP or llama.cpp: both would mean merging upstream for good,
  and neither can give OpenRouter grammar or DRY. (user, 2026-12-03)
- **D-2: Named `oracle`**: what you type, its key in `stack`, and its name on ai-net. The
  container is `oracle-local`, like the other `*-local` copies. (user)
- **D-3: The route stays stack-wide.** `stack route openrouter` sends every app's text there, as
  `halo` does. Per-app routing is not in this plan. (user)
- **D-4: Oracle first, OpenRouter second.** Phase A is Oracle with a KoboldCPP engine, its own
  API, and all text through it; Phase B adds the OpenRouter engine. App migrations are plans in
  each app's repo. Costs: low-VRAM machines wait for Phase B, and Oracle sits in every app's text
  path before OpenRouter pays for it. Gains: OpenRouter is one more engine in a service that
  already works, rather than a single-purpose gateway rebuilt later; Phase A needs no key and no
  money. (user, 2026-12-04; the phases were the other way round on 2026-12-03)
- **D-5: Standard library Python on a stock `python:3.12-alpine` image pinned by digest, with
  `oracle/server.py` mounted read-only.** Same shape as the router and Fortuna's server: nothing
  to build, nothing to pip-install. If wrong (needs a library): a Containerfile. (Claude)
- **D-6: Never sends text off the machine unless the route is `openrouter`.** No automatic
  fallback from local to OpenRouter when the local model is down: that would send private text
  away without anyone choosing it. (Claude)
- **D-7: OpenRouter requests carry `provider: {"data_collection": "deny"}`** so only providers
  that don't store or train on prompts are used. Overridable with `ORACLE_OPENROUTER_DATA=allow`
  in `oracle.env`. If no Cydonia provider qualifies, S-7 finds out. (Claude)
- **D-8: The API key is a podman secret, `oracle-openrouter-key`,** set with
  `stack oracle key` reading it from stdin, never from the command line (it would land in shell
  history and `ps`). Mounted at `/run/secrets/openrouter-key`, mode 0400. This is the key's only
  home for Oracle: anything that makes keys (`orctl`, #79) hands them to `stack oracle key`, and
  keeps no copy of its own. (Claude; one home, 2026-12-28)
- **D-9: Settings in `$ECO/oracle/oracle.env`** (state, never committed; parsed, never sourced;
  written only by `stack`): `ORACLE_ROUTE` (`local`|`halo`|`openrouter`), `ORACLE_KOBOLD_URL`
  (`http://koboldcpp-local:5001` or `http://<HALO_HOST>:5001`, from the route). Phase B adds
  `ORACLE_OPENROUTER_MODEL` (an OpenRouter model id), `ORACLE_OPENROUTER_FALLBACK` (a second
  id, optional: D-34), `ORACLE_MAX_CONTEXT` (default `32768`, the
  local value) and `ORACLE_OPENROUTER_DATA` (`deny`). (Claude)
- **D-10: Oracle is a core backend, installed by `install all`, and `stack up` starts it right
  after the router and before KoboldCPP** (`BACKENDS=(router oracle koboldcpp …)`), because
  KoboldCPP's health is read through it. Until `$ECO/oracle/` exists (a checkout updated but not
  yet re-installed), the router keeps going straight to KoboldCPP, as today, so an update can't
  cut text off. (Claude)
- **D-11: KoboldCPP request → OpenRouter mapping (Phase B).**
  - `/api/v1/generate` and `/api/extra/generate/stream` → OpenRouter `/completions` (raw prompt:
    apps write their own templates for these). `/v1/chat/completions` → `/chat/completions`.
  - Renamed: `max_length`→`max_tokens`, `stop_sequence`→`stop`, `rep_pen`→`repetition_penalty`,
    `sampler_seed`→`seed`. Passed as is, if the model's endpoints support it (D-35):
    `temperature`, `top_p`, `top_k`, `min_p`, `top_a`,
    `presence_penalty`, `frequency_penalty`, `stop`, `max_tokens`, `seed`, `stream`, `messages`.
    `model` is always replaced with `ORACLE_OPENROUTER_MODEL`.
  - Dropped (logged once per name per process, and listed in `X-Oracle-Dropped`): every other
    field, e.g. `rep_pen_range`,
    `dry_*`, `xtc_*`, `sampler_order`, `smoothing_factor`, `trim_stop`.
  - Refused with **422** `{"error": "grammar is not available on the openrouter route"}`: a
    non-empty `grammar`. Silently dropping it would hand Rhapsode unconstrained text.
  - Replies in KoboldCPP's shapes: `{"results":[{"text", "finish_reason", "completion_tokens"}]}`
    and stream events `data: {"token": "..."}`. `/api/v1/model` → `{"result":
    "openrouter/<model id>"}`; `/api/extra/version` → `{"result": "Oracle", "version": <VERSION>,
    "engine": "openrouter"}`; `/api/extra/true_max_context_length` → `{"value": min(model's
    context_length, ORACLE_MAX_CONTEXT)}`; `/api/extra/tokencount` → `{"value":
    ceil(chars / 3.5)}`, an estimate that errs high so prompt budgets stay safe;
    `/api/extra/abort {"genkey"}` closes that request's upstream stream (which also stops the
    billing) and answers `{"success": true}`.
  - Any other path → **501** with a JSON error naming it. (Claude)
- **D-12: Errors from OpenRouter come back as 502 with its message**, e.g. `"openrouter 402:
  insufficient credits"`, so the app shows something a person can act on. Timeouts: connect
  10 s, first byte 120 s, 60 s idle within a stream. (Claude)
- **D-13: Oracle's own API is OpenAI-shaped plus named extensions,** because both engines and
  every client library already speak it:
  - `POST /v1/completions`, `POST /v1/chat/completions`, with extensions as top-level fields
    under KoboldCPP's names (`rep_pen`, `rep_pen_range`, `min_p`, `top_k`, `dry_*`, `xtc_*`,
    `grammar`, `genkey`).
  - **Hard** extensions (`grammar`, `response_format` with a schema) the engine can't honour → 422.
    **Soft** ones (samplers) are dropped and listed in a response header `X-Oracle-Dropped`.
  - `GET /oracle/v1/capabilities` → `{"engine": "koboldcpp"|"openrouter", "where":
    "local"|"halo"|"openrouter", "model", "context", "leaves_machine": bool, "features":
    {"grammar", "json_schema", "seed", "dry", "xtc", "prompt_cache", "raw_completions": bool,
    "tokencount": "exact"|"estimate"}}`. Phase A answers only `koboldcpp`; the `openrouter`
    values are fixed here so apps can be written against them now.
  - `POST /oracle/v1/abort {"genkey"}`, `POST /oracle/v1/tokencount {"text"}` →
    `{"tokens", "exact"}`.
  - `GET /health` → 200 `{"engine", "engine_up": bool}` whenever Oracle itself is serving, so
    "Oracle is down" and "the model is down" read differently.
  - With the KoboldCPP engine, **every other path is passed through byte for byte**, KoboldCPP's
    own endpoints and its web page included. With OpenRouter they are translated per D-11.
    Removing the KoboldCPP endpoints is a later plan, after the apps have moved. (Claude)
- **D-14: All text goes through Oracle, and `stack route` picks Oracle's engine.** Once Oracle is
  installed, `route.conf` always says `set $kobold_up oracle-local:5001;`, and the router also
  answers as `oracle` on ai-net. `stack route local|halo|openrouter` writes `ORACLE_ROUTE` and
  `ORACLE_KOBOLD_URL` and tells Oracle to reload them (`POST /oracle/v1/reload`, accepted only
  from inside its container). nginx keeps its variable, so going back to direct routing is
  one line (S-4's undo). Costs one more hop for local text; S-4 measures it. (Claude)
- **D-15: The facing names change: Oracle is the text service, KoboldCPP is shown as itself.**
  `LABEL[oracle]="Oracle"`, `LABEL[koboldcpp]="KoboldCPP"`. Labels only; every key, command and
  `CAP` value stays (`CAP[koboldcpp]=text`; `CAP[oracle]=text-service`). (Claude)
- **D-16: Oracle's health is read through the router** at `/__router/oracle/health` (a location
  proxying to `oracle-local:5001/health`), like every other backend; Oracle publishes no host
  port. (Claude)
- **D-17: S-7 tests OpenRouter with npc_maker, using its own code.** A probe script calls
  npc_maker's real functions (`creator.ask`, `creator.answer`, `creator.decide`,
  `creator.digest` + `fill_from_sources`, `card_convert.convert`, `console.reply`) with the same
  fixed inputs against two targets, so the prompts, samplers and answer parsers are exactly the
  app's. npc_maker uses only `/v1/chat/completions`, so the raw-prompt path Whimsy and
  narrative_engine need is checked with one separate request. (user: npc_maker; Claude: how)
- **D-18: The probe emulates the OpenRouter engine in the client.** A subclass of npc_maker's
  `KoboldClient` aimed at `https://openrouter.ai/api` adds the key, sets `model`, renames samplers
  and adds `provider` exactly as D-11 says. S-7 then tests the mapping S-8 will build, before
  building it, and it can run at any time: it doesn't need Phase A. (Claude)
- **D-19: The probe lives in npc_maker, as `scripts/model_probe.py`, and its outputs stay
  private.** It imports npc_maker's code, and that repo is private; its report and raw answers go
  to `npc_maker/data/probe/<date>/` (git-ignored). Only counts and timings go into this public
  plan, never prompts or answers. It is kept for re-running at S-11. (Claude)
- **D-20: The probe's inputs are written for it**: an original NPC brief, a ~6,000-character
  lore document (one digest chunk), a non-standard character file in the shape
  `tests/test_card_convert.py` uses, and three chat turns. Nothing from `npc_maker/data`. One
  of the NPCs is a ruthless villain, so a refusal or a softened answer from a hosted model
  shows up; the local model is an uncensored fine-tune. (Claude)
- **D-21: The probe reads its key from `~/.config/ai-ecosystem/openrouter.key`** (mode 600, outside
  every repo; the probe refuses a file others can read). Only the probe uses this file; Oracle
  never does (D-8). S-11 reads it into the podman secret, then deletes it once its probe run is
  done. (Claude; revised 2026-12-28)
- **D-22: The probe stops before sending if the estimated cost passes $0.50**, from the token
  counts of its prompts and OpenRouter's listed prices for the model (`--max-usd`). Expected:
  a few cents. (Claude)
- **D-33: Spending is held by a credit limit on the key and, where the account uses workspace
  guardrails, an allow list of the chosen models; not by free models only.** `orctl`'s design (#79)
  defaults a workspace to free models. The Cydonia on OpenRouter is paid, so a key from such a
  workspace gets a 404 on every request ("0 endpoints … matching your guardrail restrictions").
  Free-only stays an option for people who want no bill. (Claude; approved with #84, 2026-12-28)
- **D-34: An optional fallback model, `ORACLE_OPENROUTER_FALLBACK`,** sent as the second entry of
  OpenRouter's `models` list, used when the first can't be served. On 2026-12-28 OpenRouter's only
  Cydonia was `thedrummer/cydonia-24b-v4.1`, from one provider (Parasail, bf16, 131072 context,
  $0.30 in and $0.50 out per million tokens), so one outage would stop all text. Both models stay
  on OpenRouter and under D-7, so this is not the local-to-cloud fallback D-6 rules out. S-7 checks
  that `models` works together with `data_collection: deny`. (Claude; approved with #84, 2026-12-28)
- **D-35: A sampler the model's endpoints don't list is dropped and reported, not passed.** Oracle
  reads `supported_parameters` from `/models/<id>/endpoints` when it loads the engine. Parasail lists
  `top_k`, `repetition_penalty` and `seed` but not `min_p`, which narrative_engine sends:
  passed on, it could be ignored without anyone knowing. If the list can't be read, the fields
  are passed as D-11 says. (Claude, 2026-12-28)
- **D-36: Health asks about the key, not only the model.** OpenRouter's `/models` answers without a
  key, so it can't show a revoked or used-up one. S-8 also calls `GET /key`, which needs the key and
  gives its `limit_remaining`. The account's own credit isn't visible that way, so a 401, 402, 403
  or guardrail 404 on a real request also marks the engine down, with that reason, until a request
  succeeds. (Claude, 2026-12-28)
- **D-37: One engine for hosted providers, with a profile for each.** S-8 builds `HostedEngine` for
  OpenAI-shaped services, and everything that differs is in the provider's profile, a table in
  `oracle/server.py`: its name and label, base URL, auth header, the body field that refuses data
  collection, how to read a model's context and supported samplers, the health check, and what its
  errors mean. OpenRouter is the first profile and NanoGPT the second (S-13). D-7, D-8, D-11, D-12
  and D-33 to D-36 are rules for every provider; where they name OpenRouter, they give its
  profile's values. (user: NanoGPT as a second option; Claude: how, 2026-12-28)
- **D-38: Each provider has its own route, key and settings, all named after it:**
  `stack route <provider>`, `stack oracle key <provider>`, the podman secret
  `oracle-<provider>-key` (mounted at `/run/secrets/<provider>-key`), and
  `ORACLE_<PROVIDER>_MODEL`, `_FALLBACK` and `_DATA`. Switching provider keeps the other's key and
  model. In capabilities and `status --json`, `engine` and `where` are the provider's name. Apps
  should decide by `features` and `leaves_machine`, never by that name. (Claude, 2026-12-28)
- **D-39: Only providers with a profile in the code; never a web address from a setting.** Private
  text goes to that address, and each provider's privacy field and errors have to be known. The
  tests' override comes from the environment only and is not read from `oracle.env`. If wrong (the
  user wants any OpenAI-shaped server): a profile with an address of its own, as its own decision.
  (Claude, 2026-12-28)
- **D-40: Text never moves from one provider to another by itself,** for D-6's reason: each was
  chosen, paid for and trusted separately. D-34's fallback stays within one provider. (Claude,
  2026-12-28)

## Open questions

- **Q-1 (user):** do you have an OpenRouter account and API key to use for S-7 and S-11, saved at
  `~/.config/ai-ecosystem/openrouter.key` (D-21), with a credit limit set on that key? Only S-7
  and S-11 wait for it; Phase A and S-8 to S-10 don't (they use a fake).
- **Q-2 (user, after S-7):** which OpenRouter model id becomes the default
  `ORACLE_OPENROUTER_MODEL`, which (if any) is its fallback (D-34), and whether
  to go on if it misses any of S-7's checks. S-9 waits for it.
- **Q-3 (user, before S-13):** a NanoGPT account and key with a spending limit, and which two or three
  of its models to try. It has no Cydonia.

## Steps

### Phase A: Oracle in front of KoboldCPP

### [x] S-1: `oracle/server.py` serves its own API in front of KoboldCPP
- Files: `oracle/server.py` (an engine interface, with the `koboldcpp` engine), `oracle/CLAUDE.md`,
  `oracle/tests/test_server.py`, `oracle/tests/fake_kobold.py`.
- Interfaces: D-13 for the `koboldcpp` engine. Settings from the environment, as Fortuna's are:
  `ORACLE_ROUTE`, `ORACLE_KOBOLD_URL`, `ORACLE_PORT` (default 5001). Requests to Oracle's own
  `/v1/*` that carry `grammar` go to KoboldCPP's `/api/v1/generate` if its OpenAI endpoint
  ignores grammar; which samplers and extensions KoboldCPP's OpenAI endpoints honour is found
  here, with a few short requests to the running local copy (read-only; uses the GPU for
  seconds), and recorded under "Decided while building".
- Values: `ThreadingHTTPServer`; streams are relayed as they arrive, never buffered.
- Check: `python3 -m unittest discover -s oracle/tests` passes, against the fake, for:
  passthrough of `/api/v1/generate`, `/api/extra/generate/stream` and `/` byte-identical to the
  fake's output, the stream arriving token by token; `/oracle/v1/capabilities` as D-13 says for
  `koboldcpp`; a grammar request answered through the native endpoint; a sampler KoboldCPP's
  OpenAI endpoint ignores listed in `X-Oracle-Dropped`; abort mid-stream and the client closing
  its connection both close the fake's connection within 1 s; `/health` 200 with
  `engine_up: false` while the fake is down.
- Needs: nothing.
- Ticket: JotunheimPress/ai_ecosystem#42
- Done 2026-12-04: `python3 -m unittest discover -s oracle/tests` → 15 passed; by hand against
  the live KoboldCPP: capabilities, tokencount, grammar on chat, the page byte-identical, a
  repeated stream byte-identical to direct.

### [x] S-2: `stack` installs, starts and reports Oracle (the router doesn't use it yet)
- Files: `oracle/start.sh` (with `--check`, like `router/start.sh`), `stack`,
  `router/router.conf.template` (the `/__router/oracle/health` location only), `router/CLAUDE.md`.
- Interfaces: `stack install oracle` (also in `install all`): pulls the pinned image, creates
  `$ECO/oracle/oracle.env` with `ORACLE_ROUTE` and `ORACLE_KOBOLD_URL` matching the current route.
  `reg oracle 5001 "http://localhost:5001/__router/oracle/health" … container oracle-local`;
  `BACKENDS=(router oracle koboldcpp …)` (with postgres where installed, as today); the labels
  and `CAP` of D-15; `stack doctor` reports Oracle not installed, stale, or `engine_up: false`.
- Check: on a scratch network (as the router's own checks were made): `stack install oracle`
  twice (the second changes nothing); `stack up` starts Oracle after the router and before
  KoboldCPP; `stack status --json` lists it with its capability; text still goes straight to
  KoboldCPP (`/__router/route`); bash `-n` and the existing `stack-ui/tests` pass.
- Needs: S-1.
- Ticket: JotunheimPress/ai_ecosystem#48
- Done 2026-12-04, on scratch names and a scratch network (the live router stays as it is until
  S-4): `oracle/start.sh` refuses to start unset, `--setup` refuses a bad URL and doesn't
  overwrite, `--check` follows `server.py`, no host port, a renamed `oracle.env` is reloaded;
  a scratch nginx on the new template serves `/__router/oracle/health` and gives a 502 in 1.8 s
  with Oracle stopped; `stack status --json` (scratch `AI_ECOSYSTEM`) lists router, oracle,
  koboldcpp… in that order with the new labels and caps, and leaves Oracle out with no
  `$ECO/oracle/`; `stack install oracle` twice writes `oracle.env` once; text still goes direct;
  `bash -n stack` ok; `stack-ui` tests 240 passed, 12 skipped; `oracle/tests` 15 passed. Not run:
  `stack up` here, which would recreate the live router (S-4).

### [x] S-3: The dashboard shows Oracle
- Files: `stack-ui/appcode/ui/dashboard.py`, `stack-ui/tests/test_status.py`.
- Interfaces: an Oracle card in the text group: engine, route, and the capability features from
  `/oracle/v1/capabilities` (grammar, seed, prompt cache, leaves the machine). The KoboldCPP card
  keeps its model, release and restore controls, under its new label.
- Check: `.venv/bin/python -m pytest -q tests` in `stack-ui/` passes, with new cases for a status
  with and without Oracle; a screenshot of the text group.
- Needs: S-2.
- Ticket: JotunheimPress/ai_ecosystem#49
- Done 2026-12-04: `pytest -q tests` in `stack-ui/` → 246 passed, 12 skipped (new: the Oracle
  adapter, down or not Oracle, and that the snapshot asks Oracle only when it is up); smoke test
  on the dev server with a scratch `AI_ECOSYSTEM` → 0 console errors, the Oracle card first in
  the text group, KoboldCPP under its own name. The card's up state (engine, model, features)
  can only be screenshotted once the live router has the new locations: done in S-4.

### [x] S-4: All text goes through Oracle (changes running services: ask first)
- Files: `stack` (`cmd_route` per D-14; `route_is_local` reads `ORACLE_ROUTE` when Oracle is
  installed; `/__router/route` and `status --json` name both hops), `router/router.conf.template`
  (alias `oracle`), `router/start.sh`, `router/CLAUDE.md`, `oracle/CLAUDE.md`.
- Check, on this machine:
  - Whimsy, npc_maker and narrative_engine work unchanged, Rhapsode's grammar calls included.
  - Time to first streamed token through Oracle is within 20 ms of `koboldcpp-local` directly
    (median of 20 runs).
  - `stack route halo` and `stack route local` each take effect without restarting anything.
  - With `oracle-local` stopped, `stack up` starts Oracle and does **not** reload the model.
  - `oracle-local` restarted while idle is back within 5 s.
  - On a scratch copy with no `$ECO/oracle/`, `stack route local` still writes the direct
    `koboldcpp-local:5001` route.
- Undo: `printf 'set $kobold_up koboldcpp-local:5001;\n' > $ECO/router/route.conf` and
  `podman exec backend-router nginx -s reload` (direct again, at once); then revert the commit.
- Needs: S-2.
- Ticket: JotunheimPress/ai_ecosystem#43
- Done 2026-12-04, applied on this machine (the user's OK): `stack install oracle`, `stack up`
  (router recreated, Oracle started, text → koboldcpp-local:5001 through Oracle).
  - Whimsy, npc_maker and narrative_engine, each with its own client from inside its container:
    status, context 32768, raw generate, chat, raw and chat streams; Rhapsode's grammar call
    `YES`, the same with the same seed.
  - First streamed token, median of 20: 358.7 ms through Oracle, 357.3 ms direct (+1.4 ms).
  - `stack route local` took effect with nothing restarted (start times unchanged). **`stack
    route halo` not run:** this machine has no `halo.env`. Its code path is the same as local's
    apart from the host; check it on the first machine that has one (S-6).
  - Oracle stopped, then `stack up`: Oracle started, KoboldCPP's start time and model-load log
    lines unchanged (no reload).
  - `stack restart oracle`: text back as soon as it returned; a crash (`kill -9`): back in 6.8 s.
  - Scratch `AI_ECOSYSTEM` with no `oracle/`: `stack route local` wrote `koboldcpp-local:5001`.
  - Dashboard rebuilt: smoke test 0 console errors; the Oracle card shows KoboldCPP, the model,
    32,768 context and its features; the router card says "through Oracle".

### [x] S-5: Apps are told how to move onto Oracle's API
- Files: `docs/wiki/text-api.md` (Oracle's API, the capabilities, a before/after for each
  KoboldCPP call the apps make today), `docs/wiki/README.md` link.
- Does (ask first: these are issues in other repos): one issue in each of companion,
  narrative_engine, npc_maker, companion-assistant and world-builder, linking the page and
  listing that app's calls from *Today*. Each app plans its own move.
- Check: the page's examples run against `oracle:5001` from a container on ai-net; the issues
  exist and link the page.
- Needs: S-4.
- Ticket: JotunheimPress/ai_ecosystem#44
- Progress 2026-12-04: `docs/wiki/text-api.md` written; its examples run from a container on
  ai-net against `oracle:5001` (chat, raw, both streams, grammar + seed twice the same,
  tokencount, abort mid-stream). Issues opened: Whimsy El-Iguana/companion#162,
  JotunheimPress/narrative_engine#31, npc_maker JotunheimPress/jp-parent#90 (npc_maker's repo
  has issues off; the project files them there, `area:npc_maker`).
- Done 2026-12-04: also Cantinero El-Iguana/companion-assistant#166 and
  JotunheimPress/world-builder#20; all five link `docs/wiki/text-api.md` and list the app's calls
  by file. Plus, at the user's request, `templates/frontend/` and `docs/wiki/frontend-template.md`
  (D-32): built and run on ai-net, health, capabilities and a streamed answer through Oracle, a
  reader leaving aborts the generation, `podman stop` in 1 s; then removed.

### [x] S-6: Docs and release for Oracle
- Files: `docs/wiki/text-routing.md`, `docs/wiki/backends.md`, `docs/wiki/architecture.md`,
  `README.md` backends table, `CLAUDE.md` structure list and registry, `CHANGELOG.md`, `VERSION`
  (minor: a new backend; `status --json` only gains fields).
- Check: every command the pages show was run in S-4; `docs/publish-wiki.sh --dry-run` lists the
  changed pages.
- Needs: S-4, S-5.
- Ticket: JotunheimPress/ai_ecosystem#45
- Done 2026-12-04: README, `CLAUDE.md` (structure, registry, topology, install targets), wiki
  (architecture, backends, text routing, frontends, plus S-5's two pages), changelog, `VERSION`
  1.7.0. `docs/publish-wiki.sh --dry-run` lists the changed pages. The commands the pages show
  were run in S-4, except `stack route halo` (no `halo.env` on this machine): **still to check on
  a machine with one.** Merged with #50 (Hermes, Mimir) first. Tag, GitHub release and the wiki
  publish follow the merge.

### Phase B: OpenRouter as a second engine

### [ ] S-7: Know what OpenRouter's Cydonia can do, measured on npc_maker (costs a few cents: ask first)
- Can run at any time once Q-1 is answered: it needs nothing from Phase A (D-18).
- Files: `npc_maker/scripts/model_probe.py` (its own small PR in JotunheimPress/npc_maker);
  outputs in `npc_maker/data/probe/<date>/report.md` and `answers.jsonl`; counts and timings
  under "Decided while building" here.
- Interfaces: `.venv/bin/python scripts/model_probe.py --model <openrouter id> [--runs 3]
  [--max-usd 0.50] [--only preflight] [--target local,openrouter,router]`, run from
  `npc_maker/`. Targets: **local** = `http://localhost:5001` (whatever it serves; the report
  names it, today `cydonia-24b-v4.3-absolute-heresy-q4_k_m`), **openrouter** (D-18), and
  **router** (through Oracle, for S-11). Uses the in-memory cast store npc_maker's tests use, and
  a throwaway `PANTHEON_DATA_DIR`, so no project or NPC is made.
- Preflight (free, no generation): `GET /api/v1/models` → the Cydonia ids, `context_length` and
  prices; `GET /api/v1/models/<id>/endpoints` → providers and their `supported_parameters`
  (`repetition_penalty`, `min_p`, `top_k`, `seed`, `stop`). Then three tiny requests (8 tokens
  each): one with `provider: {"data_collection": "deny"}` (is any provider left?), one raw
  `/completions` with a Mistral `[INST]` prompt (works at all?), one with 6 `stop` strings
  (accepted?). Then one with `models` naming the model and a fallback (D-34), and `GET /key` for
  the key's limit (D-36). A guardrail 404 on any of them is reported as the account's setting, not
  as the model being unavailable (D-33).
- The model is not the local one: OpenRouter has Cydonia v4.1, this machine runs an uncensored
  v4.3 fine-tune. Refusals and voice (check 5) are therefore the result to look at first. Run a
  candidate fallback through the same cases with `--model`.
- Cases, each run `--runs` times on both targets, at npc_maker's own samplers:

  | Case | npc_maker call | Measured |
  |---|---|---|
  | Interview question, 3 aspects | `creator.ask` | JSON parsed (`parse_json`), options given |
  | An answer turned into draft fields | `creator.answer` | JSON parsed, fields set |
  | "You decide", 4 aspects | `creator.decide` | fields filled of 4 |
  | Read a document | `creator.digest` + `fill_from_sources` | JSON parsed; fields kept after `grounded` |
  | Convert a character file | `card_convert.convert` | a card, and on which of its 2 tries |
  | Talk to the NPC, 3 turns | `console.reply` (streamed) | stays in role, first-token time |

  Every call also records: truncated (used all its tokens), HTTP errors with their message, total
  time, prompt and answer tokens, and the cost from OpenRouter's `usage`.
- Report: per case, both targets side by side (counts, medians), then every answer pair in full
  for reading. The user reads the chat and villain answers and judges the voice.
- Check, for the openrouter target to pass (the user may accept less, and says so in Q-2):
  1. At least one provider serves the model with `data_collection: deny`.
  2. JSON cases parse at least as often as local, less one (e.g. local 27/27 → at least 26/27).
  3. Card conversion gives a card in every run, within its 2 tries.
  4. Document reading keeps at least 80% as many grounded fields as local.
  5. No refusal or softened villain in any run; the user judges the chat voice acceptable.
  6. Median first streamed token within 5 s.
  7. Raw `/completions` works (for Whimsy and narrative_engine). If it doesn't, D-11's mapping for
     `/api/v1/generate` must change: stop and revise the plan.
- Undo: nothing to undo; `data/probe/` can be deleted. The local runs use the GPU while they run.
- Needs: Q-1.
- Ticket: JotunheimPress/ai_ecosystem#36

### [x] S-8: Oracle's engine for hosted providers, with OpenRouter as the first
- Files: `oracle/server.py` (`HostedEngine` and the `openrouter` profile, D-37),
  `oracle/tests/test_openrouter.py`, `oracle/tests/fake_openrouter.py`, `oracle/CLAUDE.md`.
- Interfaces: D-37 to D-39, D-11, D-12, and D-13's `openrouter` values. Settings:
  `ORACLE_OPENROUTER_MODEL`, `ORACLE_OPENROUTER_FALLBACK`, `ORACLE_MAX_CONTEXT`,
  `ORACLE_OPENROUTER_DATA`, `ORACLE_OPENROUTER_URL` (default `https://openrouter.ai/api/v1`,
  overridden by the tests), `ORACLE_KEY_DIR` (default `/run/secrets`; the key is `<provider>-key` in
  it). `/health`'s `engine_up` is true when the key file is readable and, in the last 5 minutes,
  OpenRouter accepted the key at `/key` with `limit_remaining` above 0 (or no limit) and listed the
  configured id in `/models`; otherwise false, with a `reason`. A refused request sets it false at
  once (D-36).
- Values: headers `HTTP-Referer: https://github.com/JotunheimPress/ai_ecosystem` and
  `X-Title: AI Ecosystem`; the key is never logged, and is not in any error text.
- Check: `python3 -m unittest discover -s oracle/tests` passes, against the fake, for: each
  mapping and dropped field in D-11; a 422 on `grammar`, on the KoboldCPP endpoints and on
  Oracle's own; a stream arriving token by token; abort mid-stream and the client closing its
  connection each close the fake's connection within 1 s; a 401, a 402, a 429 and a timeout each
  become a 502 with the reason; `engine_up: false`, with its reason, for a missing key file, a
  revoked key while `/models` still answers, a key with no limit left, and after a 402 or a guardrail
  404 (true again after a request succeeds); `min_p` dropped and listed in `X-Oracle-Dropped` when
  the endpoints don't support it, and passed when they do; the fallback sent only when set.
  With a second, made-up profile that exists only in the tests (another auth header, privacy field
  and health check), a chat, a stream and a refused key work with no change to `HostedEngine`; an
  address in `oracle.env` is ignored. S-1's tests still pass.
- Needs: S-1 (S-7 may change D-11 first).
- Ticket: JotunheimPress/ai_ecosystem#37
- Done 2026-12-30/31: HostedEngine + the openrouter profile per D-37, the fake server, the S-8 test matrix; 53 oracle tests green (re-run 2027-01-01 on the stacked branch). The profile table takes a second provider (the tests carry a made-up second profile).

### [x] S-9: `stack route <provider>`, with `openrouter` first
- Files: `stack`, `oracle/start.sh` (mounts the secret when it exists), `router/CLAUDE.md`.
- Interfaces:
  - The provider names are one list in `stack` (now `openrouter`), used by `route`, `oracle key`,
    `doctor` and the mounts. Any other name is refused with the list.
  - `stack oracle key <provider>`: reads the key from stdin and replaces that provider's podman
    secret (D-8, D-38); recreates `oracle-local` so it is mounted.
  - `oracle_settings` writes the whole of `oracle.env` on every route change, today with only the
    route and KoboldCPP's address. It must keep the providers' settings, or the first
    `stack route local` loses the chosen model.
  - `stack route openrouter`: refuses, with the reason, when there is no key or no
    `ORACLE_OPENROUTER_MODEL`. Otherwise it sends one request of a few tokens with that key and model
    before switching (a fraction of a cent), and if it is refused, stays on the current route and
    prints why: a guardrail 404 points to the workspace's guardrail settings (D-33). Then as D-14.
  - `backend_wanted koboldcpp` skips the local model while routed to OpenRouter (as for `halo`);
    `route_name` → `openrouter (<model id>)`; `status --json` `route.where` gains `"openrouter"`.
  - `stack install oracle` writes the Phase B settings of D-9, with the model id from Q-2.
  - `stack doctor`: routed to OpenRouter with no key; `engine_up: false` with its reason.
- Check: on a scratch network with the fake from S-8 as the upstream: `stack route openrouter`
  then `curl localhost:5001/api/v1/model` → `openrouter/<id>`, and `stack route local` puts it
  back; with the fake refusing the test request (401, 402, guardrail 404), the route stays as it
  was and the reason is printed; after `stack route local` and back, the model and fallback are
  unchanged; an unknown provider is refused; `stack up` doesn't start `koboldcpp-local` while routed to
  OpenRouter; bash `-n` and the existing `stack-ui/tests` pass.
- Needs: S-4, S-8, Q-2 (for the default model id; the fake works without it).
- Ticket: JotunheimPress/ai_ecosystem#38
- Done 2026-12-30: `stack route <provider>` live; the fake as upstream; refused keys leave the route unchanged with the reason.

### [x] S-10: The dashboard can route text to a hosted provider
- Files: `stack-ui/appcode/services/stackctl.py`, `stack-ui/appcode/ui/dashboard.py`,
  `stack-ui/tests/test_status.py` (or a new `test_route.py`).
- Interfaces: one fixed verb per provider, `route_text_openrouter` → `stack route openrouter`; the
  browser never sends a provider's name. The router card offers each provider that has a key, from a
  `providers` list `status --json` gains (`name`, `label`, `has_key`, `model`). Every `where ==
  "halo"` check becomes `where != "local"`.
- Values: confirm text: "Send all text to OpenRouter? Prompts and replies leave this machine,
  and OpenRouter bills each request to your key.", with the provider's label. The Oracle card shows
  "OpenRouter: <model id>".
- Check: `.venv/bin/python -m pytest -q tests` in `stack-ui/` passes, with new cases for the verb,
  for a status whose `where` is `openrouter`, and for none, one and two providers with a key; a
  screenshot of the router card in both routes.
- Needs: S-3, S-9.
- Ticket: JotunheimPress/ai_ecosystem#39
- Done 2026-12-30/31: the router card offers hosted providers with a key; three bugs the live run caught are fixed and regression-tested; the KoboldCPP card stays a local-facts card under any route; a hosted engine serves the model's own context unless ORACLE_MAX_CONTEXT is set (D-9 amendment).

### [ ] S-11: OpenRouter live on this machine (changes running services and costs money: ask first)
- Does: `stack oracle key openrouter < ~/.config/ai-ecosystem/openrouter.key`, `stack route openrouter`;
  then, in the running npc_maker, make an NPC from a brief (fast) and talk to it in the console,
  and run `scripts/model_probe.py --target router`; one Whimsy turn streamed, for the raw
  `/api/extra/generate/stream` path; stop a reply mid-stream; restart `oracle-local` while idle;
  then `stack route local`.
- Check: each works in npc_maker and Whimsy; the probe's counts through Oracle match S-7's for
  the openrouter target, within one per case; the abort shows in OpenRouter's activity log as a
  cut-off request; after `stack route local`, `curl localhost:5001/api/v1/model` names the local
  GGUF again.
- After: delete `~/.config/ai-ecosystem/openrouter.key` (D-21).
- Undo: `stack route local`; `podman secret rm oracle-openrouter-key`; recreate `oracle-local`.
- Needs: S-7, S-9, S-10, Q-1.
- Ticket: JotunheimPress/ai_ecosystem#40

### [ ] S-12: Docs and release for OpenRouter
- Files: `docs/wiki/text-routing.md` (a section "Text from OpenRouter": setup, privacy, cost,
  what doesn't work: grammar, DRY, the local chat adapter, prompt reuse), `docs/wiki/text-api.md`
  (the `openrouter` capabilities), `README.md`, `CHANGELOG.md`, `VERSION`.
- Check: every command the pages show was run in S-11; `docs/publish-wiki.sh --dry-run` lists
  the changed pages.
- Needs: S-11.
- Ticket: JotunheimPress/ai_ecosystem#41

### [ ] S-13: NanoGPT as a second provider (costs a few cents: ask first)
- Files: `oracle/server.py` (the `nanogpt` profile), `oracle/tests/test_nanogpt.py` and its fake,
  `stack` (the provider list), the dashboard's verb and label,
  `npc_maker/scripts/model_probe.py` (a `nanogpt` target), `docs/wiki/text-routing.md`,
  `docs/wiki/text-api.md`, `CHANGELOG.md`, `VERSION`.
- Values, from NanoGPT's docs and public model list on 2026-12-28; nothing was sent to it, so S-13
  confirms them:
  - `https://api.nano-gpt.com/api/v1`, `Authorization: Bearer <key>`; `/chat/completions` and
    `/completions` (raw prompts, documented as "best-effort").
  - Privacy: `provider: {"data_collection": "deny"}`, which it treats as zero data retention and
    calls best effort.
  - Models: `GET /models?detailed=true` gives `context_length`, prices and, for many models,
    `supported_parameters` (D-35). Fallback: `models`, up to 4 in total.
  - Health: no key check is documented. `POST https://api.nano-gpt.com/api/check-balance`
    (`x-api-key`) gives the account's balance. A key's own remaining limit isn't documented, so a
    refused request reports it (D-36).
  - Errors: 401 bad key; 402 balance; 429 with `api_key_usd_limit` is the key's spending limit, not
    a rate limit; 403 `zdr_provider_required` is no provider that keeps no data.
- To find out: whether closing a stream stops the generation and its billing (not documented);
  whether raw `/completions` works on the chosen models, which narrative_engine needs; whether
  `models` works with `data_collection: deny`; how samplers behave on models that list none.
- Check: `python3 -m unittest discover -s oracle/tests` passes with no change to `HostedEngine`
  beyond what the profile couldn't express, which is recorded here; the probe's cases (S-7) on the
  Q-3 models, by S-7's criteria; one Whimsy turn streamed; a stopped reply's charge compared with a
  full one's; `stack route openrouter`, `nanogpt` and `local` in turn, each keeping its model.
- Undo: `stack route local`; `podman secret rm oracle-nanogpt-key`; recreate `oracle-local`.
- Needs: S-11, Q-3.
- Ticket: JotunheimPress/ai_ecosystem#85

## Likely failures

1. **Oracle down, so KoboldCPP reads down through the router, and `stack up` reloads a model
   that was serving** → Oracle starts before KoboldCPP is checked (D-10), and KoboldCPP's
   readiness falls back to its local probe while Oracle is down (S-4 checks it).
2. **A checkout updated but not re-installed: the router points at an Oracle that doesn't
   exist** → `route.conf` names Oracle only once `$ECO/oracle/` exists and Oracle has answered
   (D-10; S-2 checks text still goes direct before S-4).
3. **Oracle restarted halfway through a stream** (every app's text, from S-4) → the app gets a
   cut-off reply, as it would from a KoboldCPP restart; `--restart=on-failure` brings it back
   and `stack up` sees it (S-4 restart check).
4. **OpenRouter's Cydonia providers don't do raw `/completions`, or not with `data_collection:
   deny`** → S-7 finds it before S-8 is built, and the plan changes (S-7 says stop).
5. **Key out of credit, revoked, rate-limited, or the network slow; or a stopped reply that keeps
   generating and billing** → a 502 naming the reason, `engine_up: false` so the dashboard and
   `stack doctor` say why (D-36), D-12's timeouts, and abort closing the upstream (S-8 tests each).
6. **The account's guardrail blocks the chosen model, so the route switches and every request
   fails** → S-9's test request refuses the switch and says so (D-33).
7. **The model's only provider goes away** → the fallback, if one is set (D-34); otherwise a 502
   naming the reason. Never the local model by itself (D-6 applies in both directions), and never
   another provider (D-40).
8. **The engine is built around OpenRouter's details, so the second provider needs a rewrite** →
   S-8's tests run a made-up second profile (D-37).

## Not doing

- Per-app routes (D-3), automatic fallback to a hosted provider (D-6) or between them (D-40),
  any OpenAI-shaped address the user types in (D-39), budgets or usage metering in
  Oracle (set a credit limit on the key in OpenRouter instead).
- llama.cpp's `llama-server` as an engine instead of KoboldCPP: a later plan, once apps are on
  Oracle's API. It would need an answer for the dashboard's model switching (KoboldCPP admin).
- Grammar on the OpenRouter route: Rhapsode's calls get a 422 and it uses its template quests.
  Parasail lists `structured_outputs` for Cydonia, so JSON-schema quests could be a later plan in
  narrative_engine.
- Managing the OpenRouter account and its keys: that is `orctl` (#79). Phase B doesn't wait for it.
- Image, sound or decisions through Oracle; Fortuna stays as it is.
- Removing the KoboldCPP endpoints from Oracle (after the app migrations).
- Moving any app: each app's own plan (S-5).

## Decided while building

- **D-23 (S-1): Oracle's own `/v1/*` goes straight through to KoboldCPP; no native fallback.**
  KoboldCPP's OpenAI endpoints share its native parameters (`transform_genparams` in 1.111.2), and
  live checks on 2026-12-04 got `grammar` honoured on `/v1/completions` and `/v1/chat/completions`
  and `seed` repeatable. The one fix: those endpoints set `sampler_seed` from `seed`, so Oracle
  copies a lone `sampler_seed` to `seed`. No field is dropped, so `X-Oracle-Dropped` is never sent
  with this engine. If a later KoboldCPP stops honouring one: a test against the fake won't see
  it; S-4's live Rhapsode check would. (Claude)
- **D-24 (S-1): capabilities answer 200 while the engine is down**, with `engine_up: false` and
  `model`/`context` null, because the features don't depend on the model being loaded. A released
  model (`inactive`) counts as down. (Claude)
- **D-25 (S-1): a caller that disconnects mid-stream also aborts the generation** when the request
  carried a `genkey`, not only the relay, so the GPU (and, later, OpenRouter's bill) stops. (Claude)
- **Observed (S-1):** KoboldCPP's first reply to a new prompt can differ from its repeats even at
  temperature 0 with a seed, direct as well as through Oracle; repeats are byte-identical either
  way. Comparisons must use repeats.
- **D-26 (S-2): `stack route` keeps `oracle.env` in step with the route from S-2 on**, and
  reloads a running Oracle, though text goes through Oracle only from S-4. Then S-3's card
  shows the right engine, and S-4 only has to point `route.conf` at Oracle. (Claude)
- **D-27 (S-2): the image is `python:3.12-alpine` 3.12.16, pinned by digest
  `sha256:a61cbd76…3618b20`** (pulled 2026-12-04, amd64). (Claude)
- **D-28 (S-2): Oracle handles SIGTERM itself.** As a container's first process Python has no
  default handler, so `podman stop` waited its full 10 s and killed it. (Claude)
- **Observed (S-2):** `stack <app>` acts on the real container names even with a scratch
  `AI_ECOSYSTEM`. During S-2's checks `stack oracle` started a real `oracle-local` on ai-net
  for about a minute; nothing routed to it, and it was removed. Recorded in `oracle/CLAUDE.md`.
- **To know before merging:** the router template changed (one location), so the first
  `stack up` after this merges recreates the router: text is unreachable for a moment.
- **D-29 (S-3): the router also serves `/__router/oracle/capabilities`** (read-only), because
  the dashboard runs on the host network and can't reach ai-net. The dashboard asks it only
  when the status lists Oracle up, since an absent Oracle costs the router's ~2 s resolver
  timeout on every poll. (Claude)
- **D-30 (S-4): the `oracle` alias is set in `router/start.sh`** (`--network-alias`), where the
  other aliases are, not in the template the plan named: aliases are run flags. (Claude)
- **D-31 (S-4): `stack up` syncs the hop right after Oracle starts** (after the router where
  Oracle isn't installed), so KoboldCPP is checked through the hop text really takes. (Claude)
- Observed (S-4): for up to 5 s after Oracle stops, a request waits out the router's 5 s connect
  timeout (504) because nginx still has the old address; then 502 in ~1.5 s. A crash restarts it
  in ~7 s. Both only matter while Oracle is down, which `stack up` fixes.
- **D-32 (S-5): a frontend template, `templates/frontend/`** (user), with the wiki page
  `frontend-template.md`: new frontends start on Oracle's API instead of KoboldCPP's, and its
  `app/oracle.py` is the client to copy. Standard library only, so it has nothing to keep up to
  date; a frontend that wants FastAPI adds it. The page's links point at `master`, so they work
  once PR #46 merges.
- Observed (S-5): Whimsy, narrative_engine and Cantinero also call KoboldCPP's
  `/api/extra/txt2img`, which Oracle will not carry to other engines; their issues say to use
  ComfyUI. world-builder has no `frontend.json` (not a stack frontend yet) but calls KoboldCPP.
