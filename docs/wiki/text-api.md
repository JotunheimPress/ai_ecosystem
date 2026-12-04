# Oracle's text API

[Wiki home](README.md) · Developer guide

**Oracle** is the stack's own text service. Every app's text already goes through it (since
2026-12-04, [`TEXT_SERVICE_PLAN.md`](../../TEXT_SERVICE_PLAN.md) S-4), but most apps still speak
KoboldCPP's own API, which Oracle passes through unchanged. This page is for moving an app onto
**Oracle's API**, so that it keeps working when text is served by an engine that isn't KoboldCPP
(OpenRouter is next, plan Phase B), and can ask what the engine can do.

Nothing breaks if an app doesn't move yet. KoboldCPP's endpoints keep working until a later plan
removes them, after the apps have moved. Each app plans its own move.

## Where it is

| From | Address |
|---|---|
| A container on `ai-net` | `http://oracle:5001`. The old `http://koboldcpp:5001` reaches the same service. |
| The host | `http://localhost:5001` |

## The API

OpenAI-shaped, so any OpenAI client library works, plus extensions as **top-level fields under
KoboldCPP's names**.

| Endpoint | What |
|---|---|
| `POST /v1/chat/completions` | Chat. `messages`, `max_tokens`, `temperature`, `top_p`, `stop`, `seed`, `stream` |
| `POST /v1/completions` | A raw prompt, for apps that build their own template. The same fields, with `prompt` |
| `GET /oracle/v1/capabilities` | The engine, where it runs, the model, its context, and what it can do (below) |
| `POST /oracle/v1/tokencount` `{"text"}` | `{"tokens", "exact"}`; an estimate where the engine can't count |
| `POST /oracle/v1/abort` `{"genkey"}` | Stop the generation started with that `genkey` |
| `GET /health` | 200 `{"engine", "route", "engine_up", "version"}` while Oracle serves. Oracle down and the model down read differently. |

**Extensions:** `rep_pen`, `rep_pen_range`, `min_p`, `top_k`, `dry_*`, `xtc_*`, `grammar` (GBNF),
`genkey`. Once other engines arrive, an extension the engine can't honour is handled one of two
ways. `grammar` and a JSON-schema `response_format` would change what you get back, so they are
refused with **422**. Samplers are dropped and named in a response header, `X-Oracle-Dropped`.
Check `features` first rather than relying on either.

```json
GET /oracle/v1/capabilities
{"engine": "koboldcpp", "where": "local", "model": "cydonia-24b-v4.3-absolute-heresy-q4_k_m",
 "context": 32768, "leaves_machine": false, "engine_up": true,
 "features": {"grammar": true, "json_schema": true, "seed": true, "dry": true, "xtc": true,
              "prompt_cache": true, "raw_completions": true, "tokencount": "exact"}}
```

- `engine`: `koboldcpp` or, later, `openrouter`. `where`: `local`, `halo` or `openrouter`.
- `leaves_machine: true` means the text is sent to a third party. Say so to the user.
- `engine_up: false` with a 200: Oracle is fine, the model isn't answering.

## Before and after

| KoboldCPP call today | On Oracle |
|---|---|
| `POST /api/v1/generate` | `POST /v1/completions`; the text is `choices[0].text`, not `results[0].text` |
| `POST /api/extra/generate/stream` | `POST /v1/completions` with `"stream": true` (events below) |
| `POST /v1/chat/completions` | The same, at `oracle:5001`; KoboldCPP-only fields become the extensions above |
| `GET /api/v1/model` | `capabilities.model` |
| `GET /api/v1/info/version` | `capabilities.engine` and `/health` |
| `GET /api/extra/true_max_context_length` | `capabilities.context` |
| `POST /api/extra/tokencount` | `POST /oracle/v1/tokencount` |
| `POST /api/extra/abort` | `POST /oracle/v1/abort` |
| `POST /api/extra/txt2img` | Not text: use ComfyUI (Morpheus) at `http://comfyui:8188` |

Fields of `/api/v1/generate` on `/v1/completions`:

| KoboldCPP | Oracle |
|---|---|
| `max_length` | `max_tokens` |
| `stop_sequence` | `stop` |
| `trim_stop` | not needed: the stop string is already left out |
| `sampler_seed` | `seed` (Oracle copies a lone `sampler_seed` for now) |
| `max_context_length` | leave it out; trim the prompt to `capabilities.context` |
| `rep_pen`, `top_k`, `min_p`, `dry_*`, `grammar`, `genkey`, … | the same names, top level |

**Streams.** KoboldCPP's own stream sends `data: {"token": "…"}`. Oracle's are OpenAI's:
`data: {"choices": [{"text": "…"}]}` for completions, `{"choices": [{"delta": {"content": "…"}}]}`
for chat, and a last `data: [DONE]`. A caller that disconnects mid-stream stops the generation if
the request had a `genkey`.

## Examples

Run from a container on `ai-net` (2026-12-04, local KoboldCPP behind Oracle). Standard library only.

```python
import json, urllib.request

ORACLE = "http://oracle:5001"

def post(path, body):
    req = urllib.request.Request(ORACLE + path, data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.load(r)

def stream(path, body):
    """Yield the text of each event of an OpenAI-shaped stream."""
    req = urllib.request.Request(ORACLE + path, data=json.dumps({**body, "stream": True}).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=120) as r:
        for line in r:
            line = line.strip()
            if not line.startswith(b"data:"):
                continue
            data = line[5:].strip()
            if data == b"[DONE]":
                return
            choice = json.loads(data)["choices"][0]
            yield choice.get("text") or (choice.get("delta") or {}).get("content") or ""

# Chat, with KoboldCPP samplers as extensions                         → 'Apple.'
post("/v1/chat/completions", {"messages": [{"role": "user", "content": "Name one fruit, one word."}],
                              "max_tokens": 6, "temperature": 0, "rep_pen": 1.05, "min_p": 0.05})

# A raw prompt with a grammar and a seed: the same answer twice       → 'YES', 'YES'
post("/v1/completions", {"prompt": "Is the sea wet? Answer yes or no.\n", "max_tokens": 4,
                         "temperature": 1.2, "seed": 11, "grammar": 'root ::= "YES" | "NO"'})

# A raw stream                                                         → '1\n\n2\n\n3'
"".join(stream("/v1/completions", {"prompt": "[INST]Count to three.[/INST]", "max_tokens": 8}))

# Tokens                                                              → {'tokens': 7, 'exact': True}
post("/oracle/v1/tokencount", {"text": "Hello there, traveller."})

# Stop a stream started (in another thread) with "genkey": "story-1"  → {'success': True};
# the stream then ends
post("/oracle/v1/abort", {"genkey": "story-1"})
```

## Moving an app

1. Read `capabilities` at start-up and when a request fails. Use `context` for prompt budgets and
   `features` to decide whether to send `grammar`, a schema or DRY.
2. Move raw generation and streaming to `/v1/completions` and chat to `/v1/chat/completions`, with
   the field names above.
3. Show `leaves_machine` where the user chooses or sees the model.
4. Keep `koboldcpp:5001` working until the app no longer calls any `/api/…` path. After that, its
   address can become `oracle:5001`.

Notes: [`oracle/CLAUDE.md`](../../oracle/CLAUDE.md). The plan, with what is decided and what is
next: [`TEXT_SERVICE_PLAN.md`](../../TEXT_SERVICE_PLAN.md).
