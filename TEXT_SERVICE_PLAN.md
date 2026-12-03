# Oracle: the stack's own text service

Status: approved 2026-12-03 (S-1 revised to test with npc_maker)

AI Ecosystem gains **Oracle**, a text service of its own between the apps and whatever generates
the text. Phase A lets a machine without the VRAM for a local model get its text from OpenRouter
(for example a Cydonia model) with `stack route openrouter`, and no app changes. Phase B gives
Oracle its own API, which reports what the current engine can do, and puts all text through it,
so apps stop depending on KoboldCPP's own endpoints and the engine behind them can change.
Moving each app onto that API is its own plan in that app's repo (S-9).

## Today

- **Text routing** is nginx (`router/router.conf.template`, listener 5001): `$kobold_up` from
  `$ECO/router/route.conf`, written only by `cmd_route` (`stack:1331`) as `koboldcpp-local:5001`
  or `<HALO_HOST>:5001`. Apps call `http://koboldcpp:5001` and never know which copy answered.
- `route_is_local` / `serves_local` / `ready` (`stack:1008-1031`) and `backend_wanted`
  (`stack:1360`) already handle "text is served elsewhere": `stack up` then skips the local
  KoboldCPP. `status --json` reports `route.where` as `local|halo` (`stack:1117`), and the
  dashboard keys off `where == "halo"` (`stack-ui/appcode/ui/dashboard.py:226,259,297`; verb
  `route_text_halo` in `stack-ui/appcode/services/stackctl.py:106`).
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
- **KoboldCPP settings that are lost off-machine:** the chat adapter for `/v1/chat/completions`
  (`koboldcpp/mistral-nemo.json`), `--smartcache` prompt reuse, the exact GGUF
  (`cydonia-24b-v4.3-absolute-heresy-q4_k_m`), and the 32768 context in `koboldcpp/model.env`.
- **Patterns to follow:** Fortuna (`fortuna/server.py`: standard library only, named apart from
  its engine); the router (stock image pinned by digest, our file mounted read-only, no image
  build); Postgres (optional until installed, `$ECO/<name>/` marks it; secret as a podman secret).
- **Must not touch:** ComfyUI, Fortuna, Postgres, the GPU logic, KoboldCPP's recipe, and the
  existing fields of `status --json` (fields may be added).

## Decisions

- **D-1: Oracle is a service in ai-stack, with existing engines behind it.** No inference engine
  of our own and no fork of KoboldCPP or llama.cpp: both would mean merging upstream for good,
  and neither can give OpenRouter grammar or DRY. (user, 2026-12-03)
- **D-2: Named `oracle`**: what you type, its key in `stack`, and its name on ai-net. The
  container is `oracle-local`, like the other `*-local` copies. The dashboard already labels the
  text card "Oracle". (user)
- **D-3: The route stays stack-wide.** `stack route openrouter` sends every app's text there, as
  `halo` does. Per-app routing is not in this plan. (user)
- **D-4: This plan covers Phase A and Phase B; app migrations are plans in each app's repo.** (user)
- **D-5: Standard library Python on a stock `python:3.12-alpine` image pinned by digest, with
  `oracle/server.py` mounted read-only.** Same shape as the router and Fortuna's server: nothing
  to build, nothing to pip-install. If wrong (needs a library): a Containerfile. (Claude)
- **D-6: Never sends text off the machine unless the route is `openrouter`.** No automatic
  fallback from local to OpenRouter when the local model is down: that would send private text
  away without anyone choosing it. (Claude)
- **D-7: OpenRouter requests carry `provider: {"data_collection": "deny"}`** so only providers
  that don't store or train on prompts are used. Overridable with `ORACLE_OPENROUTER_DATA=allow`
  in `oracle.env`. If no Cydonia provider qualifies, S-1 finds out. (Claude)
- **D-8: The API key is a podman secret, `oracle-openrouter-key`,** set with
  `stack oracle key` reading it from stdin, never from the command line (it would land in shell
  history and `ps`). Mounted at `/run/secrets/openrouter-key`, mode 0400. (Claude)
- **D-9: Settings in `$ECO/oracle/oracle.env`** (state, never committed; parsed, never sourced):
  `ORACLE_OPENROUTER_MODEL` (an OpenRouter model id), `ORACLE_MAX_CONTEXT` (default `32768`, the
  local value), `ORACLE_OPENROUTER_DATA` (`deny`). Written by `stack install oracle` with the
  model id S-1 picks. (Claude)
- **D-10: Oracle is optional, like Postgres.** Absent from status, `up` and the dashboard until
  `stack install oracle` creates `$ECO/oracle/`. In Phase A `stack up` starts it only while the
  route is `openrouter`. Phase B makes it part of `install all` (S-8). (Claude)
- **D-11: KoboldCPP request → OpenRouter mapping (Phase A).**
  - `/api/v1/generate` and `/api/extra/generate/stream` → OpenRouter `/completions` (raw prompt:
    apps write their own templates for these). `/v1/chat/completions` → `/chat/completions`.
  - Renamed: `max_length`→`max_tokens`, `stop_sequence`→`stop`, `rep_pen`→`repetition_penalty`,
    `sampler_seed`→`seed`. Passed as is: `temperature`, `top_p`, `top_k`, `min_p`, `top_a`,
    `presence_penalty`, `frequency_penalty`, `stop`, `max_tokens`, `seed`, `stream`, `messages`.
    `model` is always replaced with `ORACLE_OPENROUTER_MODEL`.
  - Dropped (logged once per name per process): every other field, e.g. `rep_pen_range`,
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
- **D-13: Phase B API is OpenAI-shaped plus named extensions,** because both engines and every
  client library already speak it:
  - `POST /v1/completions`, `POST /v1/chat/completions`, with extensions as top-level fields
    under KoboldCPP's names (`rep_pen`, `rep_pen_range`, `min_p`, `top_k`, `dry_*`, `xtc_*`,
    `grammar`, `genkey`).
  - **Hard** extensions (`grammar`, `response_format` with a schema) the engine can't honour → 422.
    **Soft** ones (samplers) are dropped and listed in a response header `X-Oracle-Dropped`.
  - `GET /oracle/v1/capabilities` → `{"engine": "koboldcpp"|"openrouter", "where":
    "local"|"halo"|"openrouter", "model", "context", "leaves_machine": bool, "features":
    {"grammar", "json_schema", "seed", "dry", "xtc", "prompt_cache", "raw_completions": bool,
    "tokencount": "exact"|"estimate"}}`.
  - `POST /oracle/v1/abort {"genkey"}`, `POST /oracle/v1/tokencount {"text"}` →
    `{"tokens", "exact"}`.
  - The KoboldCPP endpoints keep working through Phase B (passed through byte for byte to a
    KoboldCPP engine, translated per D-11 for OpenRouter). Removing them is a later plan, after
    the apps have moved. (Claude)
- **D-14: In Phase B, all text goes through Oracle, and `stack route` picks Oracle's engine.**
  nginx's text upstream becomes fixed at `oracle-local:5001`, and the router answers as `oracle`
  on ai-net as well as `koboldcpp`. `stack route local|halo|openrouter` writes `ORACLE_ROUTE` to
  `oracle.env` and tells Oracle to reload it (`POST /oracle/v1/reload`, accepted only from inside
  its container). Costs one more hop for local text; S-8 measures it. If wrong: S-8's rollback.
  (Claude)

- **D-15: S-1 tests with npc_maker, using its own code.** A probe script calls npc_maker's real
  functions (`creator.ask`, `creator.answer`, `creator.decide`, `creator.digest` +
  `fill_from_sources`, `card_convert.convert`, `console.reply`) with the same fixed inputs against
  two targets, so the prompts, samplers and answer parsers are exactly the app's. npc_maker uses
  only `/v1/chat/completions`, so the raw-prompt path Whimsy and narrative_engine need is checked
  with one separate request. (user: npc_maker; Claude: how)
- **D-16: The probe emulates Oracle in the client, without Oracle.** A subclass of npc_maker's
  `KoboldClient` aimed at `https://openrouter.ai/api` adds the key, sets `model`, renames samplers
  and adds `provider` exactly as D-11 says. S-1 then tests the mapping S-2 will build, before
  building it. (Claude)
- **D-17: The probe lives in npc_maker, as `scripts/model_probe.py`, and its outputs stay
  private.** It imports npc_maker's code, and that repo is private; its report and raw answers go
  to `npc_maker/data/probe/<date>/` (git-ignored). Only counts and timings go into this public
  plan, never prompts or answers. It is kept for re-running at S-5 and S-8. (Claude)
- **D-18: The probe's inputs are written for it**: an original NPC brief, a ~6,000-character
  lore document (one digest chunk), a non-standard character file in the shape
  `tests/test_card_convert.py` uses, and three chat turns. Nothing from `npc_maker/data`. One
  of the NPCs is a ruthless villain, so a refusal or a softened answer from a hosted model
  shows up; the local model is an uncensored fine-tune. (Claude)
- **D-19: The key is read from `~/.config/ai-ecosystem/openrouter.key`** (mode 600, outside
  every repo; the probe refuses a file others can read). Not `$ECO/oracle/`, which would mark
  Oracle installed (D-10). S-5's `stack oracle key` can read the same file. (Claude)
- **D-20: The probe stops before sending if the estimated cost passes $0.50**, from the token
  counts of its prompts and OpenRouter's listed prices for the model (`--max-usd`). Expected:
  a few cents. (Claude)

## Open questions

- **Q-1 (user):** do you have an OpenRouter account and API key to use for S-1 and S-5, saved at
  `~/.config/ai-ecosystem/openrouter.key` (D-19), with a credit limit set on that key? S-1 and S-5 wait for it; S-2 to S-4 don't (they use a fake).
- **Q-2 (user, after S-1):** which OpenRouter model id becomes the default
  `ORACLE_OPENROUTER_MODEL`, and whether to go on if it misses any of S-1's checks. S-3's
  `stack install oracle` waits for it.

## Steps

### Phase A: OpenRouter for machines without the VRAM

### [ ] S-1: Know what OpenRouter's Cydonia can do, measured on npc_maker (costs a few cents: ask first)
- Files: `npc_maker/scripts/model_probe.py` (its own small PR in JotunheimPress/npc_maker);
  outputs in `npc_maker/data/probe/<date>/report.md` and `answers.jsonl`; counts and timings
  under "Decided while building" here.
- Interfaces: `.venv/bin/python scripts/model_probe.py --model <openrouter id> [--runs 3]
  [--max-usd 0.50] [--only preflight]`, run from `npc_maker/`. Targets: **local** =
  `http://localhost:5001` (whatever it serves; the report names it, today
  `cydonia-24b-v4.3-absolute-heresy-q4_k_m`) and **openrouter** (D-16). Uses the in-memory cast
  store npc_maker's tests use, and a throwaway `PANTHEON_DATA_DIR`, so no project or NPC is made.
- Preflight (free, no generation): `GET /api/v1/models` → the Cydonia ids, `context_length` and
  prices; `GET /api/v1/models/<id>/endpoints` → providers and their `supported_parameters`
  (`repetition_penalty`, `min_p`, `top_k`, `seed`, `stop`). Then three tiny requests (8 tokens
  each): one with `provider: {"data_collection": "deny"}` (is any provider left?), one raw
  `/completions` with a Mistral `[INST]` prompt (works at all?), one with 6 `stop` strings
  (accepted?).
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

### [ ] S-2: `oracle/server.py` answers KoboldCPP's API from OpenRouter
- Files: `oracle/server.py`, `oracle/CLAUDE.md`, `oracle/tests/test_server.py`,
  `oracle/tests/fake_openrouter.py`.
- Interfaces: everything in D-11 and D-12; `GET /health` → 200 when the key file is readable
  and OpenRouter answered `/models` for the configured id in the last 5 minutes, else 503 with
  `{"reason"}`. Listens on `ORACLE_PORT` (default 5001). Settings from the environment, as
  Fortuna's do: `ORACLE_OPENROUTER_MODEL`, `ORACLE_MAX_CONTEXT`, `ORACLE_OPENROUTER_DATA`,
  `ORACLE_OPENROUTER_URL` (default `https://openrouter.ai/api/v1`, overridden by the tests),
  `ORACLE_KEY_FILE` (default `/run/secrets/openrouter-key`).
- Values: `ThreadingHTTPServer`; headers `HTTP-Referer: https://github.com/JotunheimPress/ai_ecosystem`
  and `X-Title: AI Ecosystem`; the key is never logged, and is not in any error text.
- Check: `python3 -m unittest discover -s oracle/tests` passes, against the fake, for: each
  mapping and dropped field in D-11; a 422 on `grammar`; a stream arriving token by token, not
  all at the end; abort mid-stream, and the client closing its connection mid-stream, each close
  the fake's connection within 1 s; a 401, a 402, a 429 and a timeout each become a 502 with the
  reason; a missing key file makes `/health` 503.
- Needs: nothing (S-1 may change D-11 first).
- Ticket: JotunheimPress/ai_ecosystem#37

### [ ] S-3: `stack` installs, starts and routes to Oracle
- Files: `oracle/start.sh` (with `--check`, like `router/start.sh`), `stack`, `router/CLAUDE.md`.
- Interfaces:
  - `stack install oracle`: pulls the pinned image, creates `$ECO/oracle/` and `oracle.env`
    (D-9). Not part of `install all` in Phase A (D-10).
  - `stack oracle key`: reads the key from stdin and replaces the podman secret.
  - `stack route openrouter`: refuses, with the reason, when Oracle isn't installed or has no
    key; starts `oracle-local` if it isn't up; writes `set $kobold_up oracle-local:5001;`.
  - `reg oracle … container oracle-local`; `LABEL[oracle]="Oracle gateway"`;
    `CAP[oracle]=text-gateway`; `backend_wanted oracle` only while routed to OpenRouter;
    `route_name` → `openrouter (<model id>)`; `status --json` `route.where` gains `"openrouter"`.
  - `stack doctor`: Oracle installed but no key; key set but `/health` 503 (says why).
- Check: on a scratch network (as the router's own checks were made), with the fake from S-2 as
  the upstream, `stack route openrouter` then `curl localhost:5001/api/v1/model` →
  `openrouter/<id>`, and `stack route local` puts it back; `stack status --json` shows `where`;
  `stack up` doesn't start `koboldcpp-local` while routed to OpenRouter; bash `-n` and the
  existing `stack-ui/tests` pass.
- Needs: S-2, Q-2 (for the default model id; the fake works without it).
- Ticket: JotunheimPress/ai_ecosystem#38

### [ ] S-4: The dashboard can route text to OpenRouter
- Files: `stack-ui/appcode/services/stackctl.py`, `stack-ui/appcode/ui/dashboard.py`,
  `stack-ui/tests/test_status.py` (or a new `test_route.py`).
- Interfaces: verb `route_text_openrouter` → `stack route openrouter`. The router card offers it
  only when Oracle is installed with a key. Every `where == "halo"` check becomes
  `where != "local"`.
- Values: confirm text: "Send all text to OpenRouter? Prompts and replies leave this machine,
  and OpenRouter bills each request to your key." The text card shows "OpenRouter: <model id>".
- Check: `.venv/bin/python -m pytest -q tests` in `stack-ui/` passes, with new cases for the
  verb and for a status whose `where` is `openrouter`; screenshot of the router card in both
  routes.
- Needs: S-3.
- Ticket: JotunheimPress/ai_ecosystem#39

### [ ] S-5: Live on this machine (changes running services and costs money: ask first)
- Does: `stack install oracle`, `stack oracle key`, `stack route openrouter`; then, in the running
  npc_maker, make an NPC from a brief (fast) and talk to it in the console, and run
  `scripts/model_probe.py` again with `--target router` (through Oracle, not the probe's own
  emulation); one Whimsy turn streamed, for the raw `/api/extra/generate/stream` path; stop a
  reply mid-stream; restart `oracle-local` while idle; then `stack route local`.
- Check: each works in npc_maker and Whimsy; the probe's counts through Oracle match S-1's for
  the openrouter target, within one per case; the abort shows in OpenRouter's activity log as a cut-off request;
  after `stack route local`, `curl localhost:5001/api/v1/model` names the local GGUF again.
- Undo: `stack route local`; `podman rm -f oracle-local`; `podman secret rm oracle-openrouter-key`;
  remove `$ECO/oracle/`.
- Needs: S-3, S-4, Q-1.
- Ticket: JotunheimPress/ai_ecosystem#40

### [ ] S-6: Docs and release for Phase A
- Files: `docs/wiki/text-routing.md` (a section "Text from OpenRouter": setup, privacy, cost,
  what doesn't work: grammar, DRY, the local chat adapter, prompt reuse), `docs/wiki/backends.md`,
  `README.md` backends table, `CLAUDE.md` structure list, `CHANGELOG.md`, `VERSION`.
- Check: every command the pages show was run in S-5; `docs/publish-wiki.sh --dry-run` lists the
  changed pages.
- Needs: S-5.
- Ticket: JotunheimPress/ai_ecosystem#41

### Phase B: Oracle's own API, and all text through it

### [ ] S-7: Oracle serves its own API with a KoboldCPP engine too
- Files: `oracle/server.py` (engines `koboldcpp` and `openrouter` behind one interface),
  `oracle/tests/`, `oracle/CLAUDE.md`.
- Interfaces: D-13. The `koboldcpp` engine takes a base URL (`koboldcpp-local:5001` or
  `<HALO_HOST>:5001`) and passes the KoboldCPP endpoints through unchanged. Requests to Oracle's
  own `/v1/*` that carry `grammar` go to KoboldCPP's `/api/v1/generate` if its OpenAI endpoint
  ignores grammar; which it does is found here, against the live local copy, and recorded.
- Check: unit tests against a fake KoboldCPP and the fake OpenRouter: `/oracle/v1/capabilities`
  matches D-13 for each engine; a grammar request works on `koboldcpp` and is a 422 on
  `openrouter`; a dropped sampler shows in `X-Oracle-Dropped`; passthrough of
  `/api/extra/generate/stream` is byte-identical to the fake's output.
- Needs: S-2.
- Ticket: JotunheimPress/ai_ecosystem#42

### [ ] S-8: All text goes through Oracle (changes running services: ask first)
- Files: `router/router.conf.template` (text upstream fixed at `oracle-local:5001`, alias
  `oracle`), `router/start.sh`, `stack` (`cmd_route` writes `ORACLE_ROUTE` and calls
  `/oracle/v1/reload`; Oracle joins `BACKENDS` after the router and `install all`; health of
  `koboldcpp` still probed through `LOCAL_PROBE`), `router/CLAUDE.md`, `oracle/CLAUDE.md`.
- Check: with the local route, Whimsy, npc_maker and narrative_engine (including Rhapsode's
  grammar calls) work unchanged; time to first streamed token through Oracle is within 20 ms of
  going to `koboldcpp-local` directly (median of 20 runs); `stack route halo|openrouter|local`
  each take effect without restarting anything; a restart of `oracle-local` mid-idle is
  recovered by `stack up`.
- Undo: revert the commit; `stack router` recreates nginx from the old template;
  `stack route local` writes the old `route.conf`.
- Needs: S-7, S-5.
- Ticket: JotunheimPress/ai_ecosystem#43

### [ ] S-9: Apps are told how to move
- Files: `docs/wiki/text-api.md` (Oracle's API, the capabilities, a before/after for each
  KoboldCPP call the apps make today), `docs/wiki/README.md` link.
- Does (ask first: these are issues in other repos): one issue in each of companion,
  narrative_engine, npc_maker, companion-assistant and world-builder, linking the page and
  listing that app's calls from *Today*. Each app plans its own move.
- Check: the page's examples run against `oracle:5001` from a container on ai-net; the issues
  exist and link the page.
- Needs: S-8.
- Ticket: JotunheimPress/ai_ecosystem#44

### [ ] S-10: Docs and release for Phase B
- Files: `docs/wiki/text-routing.md`, `architecture.md`, `README.md`, `CLAUDE.md`,
  `CHANGELOG.md`, `VERSION`.
- Check: as S-6.
- Needs: S-8, S-9.
- Ticket: JotunheimPress/ai_ecosystem#45

## Likely failures

1. **OpenRouter's Cydonia providers don't do raw `/completions`, or not with `data_collection:
   deny`** → S-1 finds it before any code, and the plan changes (S-1 says stop).
2. **Key out of credit, revoked, or rate-limited mid-session** → a 502 naming the reason, and
   `/health` turns 503 so the dashboard and `stack doctor` say why (S-2 tests 401, 402 and 429).
3. **An app or a person stops a reply and the upstream keeps generating (and billing)** →
   abort and a closed client connection both close the upstream stream (S-2 tests both).
4. **Network slow or down** → D-12's timeouts end the request with a 502 rather than hanging an
   app for the router's full hour (S-2 timeout test).
5. **Oracle restarted halfway through a stream** (Phase B: every app's text) → the app gets a
   cut-off reply, as it would from a KoboldCPP restart; `--restart=on-failure` brings it back and
   `stack up` sees it (S-8 restart check).

## Not doing

- Per-app routes (D-3), automatic fallback to OpenRouter (D-6), budgets or usage metering in
  Oracle (set a credit limit on the key in OpenRouter instead).
- llama.cpp's `llama-server` as an engine instead of KoboldCPP: a later plan, once apps are on
  Oracle's API. It would need an answer for the dashboard's model switching (KoboldCPP admin).
- Image, sound or decisions through Oracle; Fortuna stays as it is.
- Removing the KoboldCPP endpoints from Oracle (after the app migrations).
- Moving any app: each app's own plan (S-9).

## Decided while building

