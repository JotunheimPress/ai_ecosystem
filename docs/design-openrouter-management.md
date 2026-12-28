# Design — orctl: OpenRouter account management for the AI Ecosystem

**Status:** design note, 2026-12-20 — owner-approved direction. Spec next,
mirrored to a type:discussion issue for Brian before any feature code.
**Home:** ai_ecosystem `tools/orctl/` (stdlib Python, house style per the
router/Fortuna pattern), developed on `dev_openrouter` (never master).
**Related:** TEXT_SERVICE_PLAN.md Phase B (S-7 probe #36, S-8 the
OpenRouter engine #37, S-9 route+key #38, S-10 the dashboard verb) —
orctl is Phase B's **account/key lifecycle companion**, feeding S-9's
key path, not replacing S-8's engine work.

## Problem

OpenRouter becomes an ecosystem option (Phase B), and the path from
"zero" to "routed to OpenRouter" today assumes a human comfortable with
portals, API keys, and secrets: create an account, buy credits, make a
management key, make an inference key, set spend limits, paste the key
into a podman secret, write oracle.env, route. Tom's blocker is exactly
this complexity (the same reason the harness's OpenRouter/Cline setup
pains him). Brian's S-9 `stack oracle key` handles the paste-once tail;
nothing handles the account lifecycle around it: key creation with
correct limits, rotation, spend visibility, model selection evidence.

The owner also wants this for their own account management.

## Sources

- Management API doc (openrouter.ai/docs/guides/overview/auth/
  management-api-keys) + the API Key Rotation cookbook
  (docs/cookbook/administration/api-key-rotation) + the OpenAPI spec
  (docs/openapi/openapi.yaml).
- Live probing against the owner's account (2026-12-20) — the probe
  script is `tools/orctl/probe.py`; its captured shapes (redacted) seed
  `tools/orctl/tests/fake_openrouter.py` and this note's endpoint
  section. The live evidence outranks the docs wherever they differ.

## Owner decisions (2026-12-20)

1. **Home and branch:** `tools/orctl/` in ai_ecosystem; all work on
   `dev_openrouter` — never commit or push to master.
2. **VS Code + Cline in v1:** `orctl setup` checks for VS Code, asks
   permission, installs the Cline extension, and pre-configures what can
   be pre-configured from the owner's local setup as the template. The
   user supplies only their OpenRouter inference key.
3. **Knobs, not defaults:** expose every reasonable OpenRouter key knob
   (free-vs-paid, spend caps, expiration, tags) as flags — **nothing
   preset**. The knob list comes from the live API probe, not the docs
   alone; a free-vs-paid knob is confirmed-wanted.
4. **`orctl key create` replaces `stack oracle key`'s stdin paste** as
   the primary path (it is strictly better: the key never appears in a
   human's clipboard at all); the stdin path stays as the manual
   fallback, at Brian's discretion.

## The lifecycle orctl automates

- **Keys:** create (named, optional knobs), list (with usage/limit
  state), delete by hash, and **rotate** — OpenRouter's own cookbook's
  procedure: create new (dated name) → swap consumers → verify the new
  key works → delete the old. orctl never deletes the old key until the
  new one is confirmed live.
- **Models:** the public /models + per-model /endpoints (no key
  needed): prices, context lengths, supported parameters, and the
  D-7 check — does any provider serve the model with
  data_collection: deny? This feeds S-7's probe and the
  ORACLE_OPENROUTER_MODEL choice.
- **Spend:** credits balance, per-key usage and limit_remaining,
  recent generations — the "where is my money going" answer.
- **Setup:** the Tom flow (below).

## What stays in the portal (the honest list)

Account signup, buying credits, creating the FIRST management key, and
changing a management key's scope after creation. Everything after
that first key is orctl's.

## Security posture (house rules, inherited)

- The management key enters via stdin or a 0600 file; it is never on
  argv, never in shell history, never logged, never in error text.
- The inference key is stored as the podman secret oracle-openrouter-key
  (D-8 of TEXT_SERVICE_PLAN), 0400 in-container.
- Requests keep D-7: provider data_collection deny is the default;
  orctl offers the knob but shows the warning when loosened.
- Captured API examples are redacted (every raw key value becomes
  <REDACTED>); hashes and shapes are kept — they seed the fake.

## The setup flow (orctl setup, the Tom target)

1. Preflight: is `stack` here? is podman up? is VS Code installed
   (`code` on PATH)?
2. The portal checklist (printed, ~5 minutes, the only portal-only
   parts): create/confirm the account, buy credits (any amount),
   create the first MANAGEMENT key on the Management Keys page.
3. The management key enters (stdin or file); orctl validates it live
   (GET /key) and stores it 0600.
4. The inference key: orctl creates it via the API, offering the knobs
   (name auto-dated; free-vs-paid; spend cap; expiration; tags — all
   optional, none preset). The raw key is shown once, as the portal
   would, and installed straight into the podman secret.
5. oracle.env written (model id chosen with orctl models' evidence,
   ORACLE_OPENROUTER_DATA default deny).
6. Offer: stack route openrouter (refuses gracefully per S-9 if
   preconditions are missing).
7. VS Code + Cline (owner decision 2): if VS Code is present, ask
   permission; install the Cline extension
   (saoudrizwan.claude-dev); pre-configure what is pre-configurable
   from the owner's local setup (provider, base URL, model id); the
   user pastes their inference key once where Cline requires it.

Target: zero to routed in ~10 minutes, with the portal visit the only
human-in-a-browser part.

## Commands (v1)

- orctl setup — the flow above.
- orctl keys list|create|delete|rotate — the lifecycle; rotate prints
  the swap-and-verify instructions and never deletes until confirmed.
- orctl models [--deny-only] — public evidence for the model choice.
- orctl status — credits, key usage/limit_remaining, route state.
- orctl spend [--days N] — recent generations summary.

## Testing

- Offline: unittest against tools/orctl/tests/fake_openrouter.py,
  seeded from the live probe's redacted captures (house pattern:
  oracle/tests/fake_kobold.py).
- Live: the owner runs the real flows on their account (S-7's spirit:
  it costs nothing to probe; keys enter via stdin, never chat).

## Live probe findings (2026-12-20, the owner account — redacted captures in tools/orctl/tests/captured/)

- **Create key:** `POST /api/v1/keys/` returns **201** with `data.{key, hash, name, limit, limit_remaining, limit_reset, expires_at, usage, usage_daily, usage_monthly, usage_weekly, byok_usage*, tags, label(masked), disabled, last_used_at, created_at, creator_user_id, workspace_id, external_user, include_byok_in_limit}`. The raw `key` is in the response exactly once — orctl shows it once and installs it straight into the podman secret.
- **Accepted create fields (verified):** `name`, `limit` (float, spend cap), `expires_at` (ISO-8601 Z accepted verbatim). **Not accepted:** `free_model`, `labels` — both returned 201 but produced no such field on the key object. The **free-vs-paid knob is not a key-creation property**; it will be an orctl-level guardrail (recorded intent + the D-7/model-choice layer), not an API field.
- **Tags:** the key object carries `tags`, but creating with `labels` was ignored — the correct create-time field (if any) needs one more probe; otherwise tags are portal-set and orctl reads them.
- **Delete:** `DELETE /api/v1/keys/{hash}` -> 200. **List:** `GET /api/v1/keys` -> `{data:[...]}`. **Self:** `GET /key` -> the calling key's own object. **Credits:** `GET /credits` -> `{data:{total_credits, total_usage}}`.
- **data_collection is NOT in the /models or /endpoints listings** (276 models checked, zero policy fields; endpoints carry provider_name/context/pricing/supported_parameters/uptime/throughput but no privacy field). The D-7 deny check therefore cannot be precomputed from listings — it is a request-time experiment: send a tiny `provider:{"data_collection":"deny"}` request and see whether any provider serves it (S-7's exact preflight). orctl models drops that column; S-7 keeps the check.
- **Probe hygiene:** the first run left 5 probe keys (a 200-vs-201 bug in the cleanup check — fixed); all five were deleted by hash and `GET /keys` confirms only the account's Default key remains. Captures redact the raw `key` field to <REDACTED>; the only key-shaped strings left are OpenRouter's own masked `label` previews (first-3/last-3).

## Live probe findings, part 2 — workspaces and guardrails (2026-12-20)

- **Guardrails:** `GET /guardrails`, `POST /guardrails` (201 — accepts
  `name`, `description`, and the knobs `limit_usd`, `reset_interval`,
  `allowed_providers`, `ignored_providers`, `allowed_models`; omitting
  the knobs creates an UNRESTRICTED guardrail — the owner-policy
  shape), `DELETE /guardrails/{id}` (200).
- **Workspaces:** `GET /workspaces`, `POST /workspaces` (201 —
  **requires `name` AND `slug`**; a name alone is a 400 ZodError),
  `DELETE /workspaces/{id}` (200).
- **The confusing interaction, confirmed live:** creating a workspace
  AUTO-CREATES an implicit default guardrail for it — and that
  auto-guardrail is INVISIBLE in `GET /guardrails` (it has an id and is
  the workspace's default_guardrail_id, but is absent from the list).
  Deleting the workspace removes it silently. orctl must therefore
  always resolve a workspace's `default_guardrail_id` directly instead
  of trusting the list, and setup must say out loud: "this workspace
  came with an invisible default guardrail; here is its state."
- **The owner's account audit — CORRECTED after the owner read the
  portal view (the API sees only the workspace layer):** the one
  guardrail the API returns (allowed_providers [moonshotai],
  allowed_models = five Kimi/GLM ids, limit_usd null) is the
  WORKSPACE-level guardrail the owner edited — the "heavy lifting"
  layer. The portal additionally shows an ACCOUNT-level v2 "Default"
  Model & provider access guardrail with 0 models blocked / 0 providers
  blocked (unrestricted, Synced to the workspace), an Unlimited Budget,
  and Content moderation — none of which the management API exposes.
  **The owner's stated policy IS followed:** account-level unrestricted,
  workspace-level does the heavy lifting. The earlier "mismatch" reading
  was the API visibility boundary, not a policy failure.
- **The guardrail model (owner-confirmed, 2026-12-20):** a new account
  has only ACCOUNT-level guardrails, in three types per workspace:
  Budget, Model & provider access, Content moderation. Creating a
  WORKSPACE applies the account-level guardrails as the workspace's
  defaults (the probe's auto-created default guardrail). One may create
  a new guardrail at account level and apply ("Sync") it at workspace
  level, or edit the workspace guardrail — which then can resurface in
  the portal's account-level list (states seen: Synced / Unassigned;
  lineage markers "From v1 guardrail" / "v2 Models"). The portal can
  list the same guardrail at BOTH levels; the management API shows only
  the workspace-scoped view.
- **Setup documentation consequence (user-facing):** the management API
  CANNOT see account-level guardrails, so the portal visit must include:
  "check the ACCOUNT-level guardrails on the portal's Guardrails page
  and confirm they are unrestricted (0 blocked / Unlimited) — the
  workspace layer is where restrictions belong, and that layer is the
  one orctl can see and manage." orctl setup prints this and, from the
  API side, audits what IS visible: the workspace default guardrail's
  allowed_providers / allowed_models / limit_usd.
- **Account-level settings are not reachable with this management
  key:** `GET /organization` -> 403 ("Connect enabled" required);
  members routes 404. The API surface orctl can manage is
  workspaces/guardrails/keys/credits — org-level settings stay in the
  portal.
- **Cleanup:** both probe objects (workspace, guardrail) deleted;
  account back to Default Workspace + its one guardrail.

## The Test Workspace (2026-12-20, owner-directed testing ground)

`orctl` created **"Test Workspace" (slug orctl-test)** for the owner's
testing, keeping the Default Workspace untouched. Findings from its
creation:

- The workspace's implicit default guardrail (id
  9d5a9b37-...-a695fa7523) is **404 even by direct id** — a fresh
  workspace's guardrail state is completely invisible to the management
  API until a human edits it in the portal (which materializes it into
  GET /guardrails). orctl cannot report a fresh workspace's inherited
  knobs; it can only report "inherited from account level — verify in
  the portal," or observe AFTER the user's first portal edit.
- This makes the two-layer UX story sharper for setup: the portal is
  authoritative for everything account-level AND for a fresh
  workspace's inherited state; the API is authoritative only for
  workspace guardrails the user has actually edited (or keys/credits).
- The Test Workspace stays for orctl's live validation (key rotation,
  guardrail edits) so every probe lands there, never on the Default
  Workspace.

## Keys belong to workspaces (2026-12-20, owner insight + live proof)

The owner's Assignments page settled the "which workspace does a client
use" question: **membership rides on the API key** — the Default key is
assigned to the Default Workspace; a client (Cline, Oracle) is in
whichever workspace its key is assigned to. Live-verified:
`POST /keys` accepts `workspace_id` at create time and the returned key
object carries it (201; a throwaway probe verified, then deleted).

**Applied:** a dedicated **"AI Ecosystem Dev"** inference key now lives
in the Test Workspace — bare (no limit, no expiry; knobs-not-defaults),
raw value stored at `~/.config/orctl-ecosystem-key` (0600, never
printed). Verified: `GET /key` with it reports the Test Workspace; the
Default Workspace still holds only its Default key. Ecosystem
development has clean isolation — the dev key's spend, logs, and
assignments all land in the Test Workspace.

**Two API lessons from the process (client-code facts):**
- `GET /keys` unfiltered returns ONLY the management key's own
  workspace's keys — a workspace-assigned key is invisible there.
  orctl must pass `?workspace_id=<id>` to list another workspace's
  keys (verified: the filter returns the Test Workspace's keys).
- `GET /key` (self) returns a reduced object (no `name` field), so a
  key cannot identify itself by name — identification is by hash
  (which orctl records at creation). A create-then-lose-the-raw-key
  mistake is recoverable only by deleting by hash; the three-attempt
  mess during this probe (each POST succeeded; only the first save
  kept the raw value) was cleaned up by deleting the two duplicates
  whose hashes differed from the saved one.

**Response-shape lesson (for the client code):** the create-key
response's raw key sits at the TOP level (`{data: {...}, key:
"sk-or-..."}`), not inside `data` — the capture notes it. Also: a name
with spaces ("AI Ecosystem Dev") is accepted.

## Enforcement model of workspace guardrails (2026-12-20, live-proven)

The owner decision: **default access = Free models only.** Paid access
is an explicit user decision with UI confirmations ("Are you sure you
want to allow access to paid models?", "Have you set up a payment plan
in your OpenRouter account?" — the management API cannot do that one —
"Have you set a budget guardrail?").

The mechanics, discovered by living through them (and one paid-model
cost slip, noted below):

1. **Assignment is NOT activation.** `POST /guardrails` accepts
   `workspace_id` and returns 201 — but per the create-docs (and proven
   live: a paid request still succeeded) a workspace-assigned guardrail
   "places the guardrail in a workspace but does not apply it to that
   workspace's traffic." Such a guardrail enforces NOTHING and is
   clutter; orctl does not create them.
2. **Enforcement = the workspace DEFAULT guardrail.** PATCH the
   workspace's implicit default id (the one that 404s on GET) — this is
   the docs' "materialize an unconfigured workspace default guardrail"
   — and its knobs become the workspace's traffic policy. Proven: after
   PATCHing `allowed_models` to the free set, a paid-model request
   through a key in that workspace returns **404 "0 endpoints out of N
   requested are available matching your guardrail restrictions and
   data policy"**; free-model requests pass the gate (they reach
   providers — the current 429s are upstream free-tier rate limits, not
   the guardrail).
3. **Propagation is eventual (minutes).** The paid refusal did not
   appear until ~2 minutes after the PATCH (two paid completions went
   through during the window). orctl setup must say "allow a few
   minutes for restrictions to take effect" and must NOT bill-bearing
   test until the refusal is observed.
4. **Allowed-models hygiene:** wildcards rejected (400 "Invalid
   allowed_models: *:free") — explicit ids only; ids from /models
   starting with `~` are rejected too (strip them); PATCHing `:free`
   ids returns the DATED snapshot variants (OpenRouter pins what is
   currently served), so orctl re-lists after PATCH instead of assuming
   its input echoed; and the free set rotates — orctl needs a refresh
   command (re-list /models, re-PATCH) to keep a free-only workspace
   current.
5. **A workspace default guardrail's NAME is immutable** (400 "A
   workspace default guardrail's name is not editable") — the
   auto-generated name stands; orctl identifies it by
   `workspace.default_guardrail_id`, never by name. (Description
   editability untested.)
6. **Cost honesty:** four paid completions (gpt-5.4, 8 max tokens)
   went through during the propagation window — a few cents, on the
   owner's account, by the owner's own instruction to test.

**Applied to the Test Workspace:** its default guardrail now allows
only the four current free models (+ nothing else); the **AI Ecosystem
Dev** key (the only key in that workspace) can no longer spend on paid
models. The Default Workspace is untouched.

## The UI surface: the dashboard's Language Models page, a fourth tab

**Owner decision (2026-12-20):** the OpenRouter management UI lives on
the Pantheon dashboard under **Language Models** as a fourth tab —
**"OpenRouter"** — beside the existing three (Installed / Find on
HuggingFace / Fortuna).

Where that means in code: `stack-ui/appcode/ui/llms.py` declares the
tabs (TabConfig: installed / find / fortuna); the new tab follows the
FortunaModels pattern — a models-class in `stack-ui/appcode/ui/`
(e.g. `openrouter_models.py`) with mount/unmount/load, driven by the
orctl operations (or the same logic ported into a stackctl service).

What the tab shows (v1): the OpenRouter card row — credits balance,
route state (which workspace the oracle key is assigned to), the
workspace's guardrail summary (free-only or lifted), key list with
usage/limit_remaining; the paid-enablement flow with its three
confirmations lives here too (the S-10 route verb joins it). The CLI
(orctl) stays the automation surface; the dashboard tab is the
human surface — same operations, same service, no new authority.

Sequencing note: S-10 (the dashboard can route text to OpenRouter) is
the same tab's first slice — the tab ships with the route verb and the
Oracle card status, then grows the account/key/guardrail views as
orctl lands.

## Open questions (for the discussion issue)

1. ~~Exact create-key fields~~ RESOLVED by the live probe (see findings):
   name/limit/expires_at are it; free-vs-paid is not an API field.
2. Does `stack oracle key` remain the manual fallback, or does orctl
   absorb it? (Owner lean: replace-as-primary; Brian decides.)
3. Dashboard surface (S-10) — should key/credits visibility land in
   the stack-ui Oracle card too? (Later; v1 is CLI.)
4. Cline config: which parts of the owner's local setup are file-
   writable vs paste-once — verified on the owner's machine in v1.
