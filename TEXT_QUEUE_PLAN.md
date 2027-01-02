# The text queue: everyone's turn gets a fair place in line

Status: draft, for the owner and Bill to review (2026-12-28). Nothing is built, and no tickets are open.

Whimsy, MythWarden and the tools share one model that writes one reply at a time. When several people
play at once, requests are served in arrival order, whoever and whatever they are for, and nobody can see
that they are waiting. This plan gives Oracle one queue for all text: live turns go first, tables and solo
players take turns, and the page says "2 ahead of you, about 40 s".

It makes waiting fair and visible. It doesn't make the model faster: four people pressing Send together
still wait for four replies.

## Today

- **All text already goes through Oracle.** Apps call `oracle:5001` (narrative_engine) or `koboldcpp:5001`
  (Whimsy's Create with AI, npc_maker, World Builder, Cantinero). Both names are the router, whose text hop is
  `oracle-local:5001` (`$ECO/router/route.conf`). Host port 5001 is the same router, so scripts pass through too.
- **Oracle doesn't queue.** `oracle/server.py` serves each request on its own thread and `_forward` passes it
  straight to KoboldCPP, which runs one generation at a time and holds the rest.
- **Whimsy's and MythWarden's turns are narrative_engine's.** Its background memory work already steps aside
  for a turn (`campaign/jobs.py`: a turn aborts it by `genkey`, at most `MAX_YIELDS` 2 times running). Nothing
  ranks one turn against another, or against another app's request.
- **One turn is several requests:** the narration, up to 3 more of 80 tokens to finish a cut-off sentence
  (`services/kobold.py`, `CONTINUE_ROUNDS`), then the guard and the extraction.
- **MythWarden needs this:** R-43 asks for fair queueing across scenes, a visible place, and live scenes ahead of
  memory work (X-7). R-44 wants a second scene's first word within 35 s and memory work to cost a live scene
  at most 10 s. S0 measured the second scene at 24 s (median) and 33 s (worst), and about a minute of memory
  work after both scenes were done (`mythwarden/docs/s0-results.md`).
- **Apps give up after 300 s of silence** (the httpx timeout in narrative_engine, Whimsy, npc_maker and
  Cantinero). Time spent waiting in line counts.

It must not break: pass-through of KoboldCPP's own API byte for byte, abort by `genkey`, streaming as text arrives,
apps that know nothing about the queue, and Bill's hosted engines (TEXT_SERVICE_PLAN.md S-8 to S-13).

## Decisions

All proposed by Claude. Neither reviewer has agreed to any of them yet.

- **D-1: The queue is in Oracle.** It is the one place every request already passes. In narrative_engine
  (its #11) it would miss npc_maker, World Builder, Cantinero and scripts; in MythWarden it would miss Whimsy.
  Cost if wrong: Oracle gains state; it has almost none today.
- **D-2: Only engines that write one reply at a time have a queue.** An engine says so (`slots = 1` for
  `KoboldEngine`, `None` for `HostedEngine`), and with `None` requests go straight out as in S-8. A hosted
  provider serves requests side by side, and its own rate limits stay TEXT_SERVICE_PLAN.md's business.
- **D-3: Built after S-8 merges.** `feature/oracle-openrouter-engine` changes about 500 lines of the same
  `oracle/server.py`. Building first would hand Bill the conflicts.
- **D-4: Four optional request headers.** Oracle reads them and never forwards them to any engine, so nothing
  about who is playing reaches a hosted provider.

  | header | values | absent |
  |---|---|---|
  | `X-Oracle-Class` | `live`, `waiting`, `background` | `waiting` |
  | `X-Oracle-Group` | who shares a turn in line, up to 64 of `[A-Za-z0-9_-]` | one group for all unlabelled requests |
  | `X-Oracle-Ticket` | a random id the caller asks about, same characters | nobody can ask |
  | `X-Oracle-Continue` | `1`: the rest of a reply already on screen | `0` |

  A malformed value counts as absent. A bad label never fails a request.
- **D-5: What the classes hold.** `live`: a campaign turn or chat reply, with its guard and extraction (that
  table's next turn waits for them). `waiting`: someone is watching for it, such as Write for me, Suggestions,
  Create with AI, npc_maker or a GM's preparation. `background`: memory, summaries, recaps nobody asked for.
- **D-6: The order.** When the model is free, Oracle picks:
  1. a `Continue` of the reply that ran last, so a sentence never stops half-way for someone else's turn;
  2. the best class waiting; each 60 s of waiting raises a request one class, so nothing waits forever;
  3. in that class, the group served longest ago, so a busy table or a fast typist can't crowd others out;
  4. in that group, first come, first served.
- **D-7: The groups.** A MythWarden campaign is one group, however many players it has. A Whimsy player's
  project is one group. narrative_engine sends a hash, not the ids.
- **D-8: Oracle never cuts off a reply that is being written.** narrative_engine keeps stopping its own memory
  work, which it does safely because it knows how to start it again. An abort by `genkey` works as before.
- **D-9: A caller that leaves loses its place at once.** Oracle checks waiting connections every 0.5 s. A
  Stop, a closed tab or a resend therefore never leaves a second request in line. An abort for a request
  still waiting answers that request 409 `{"error": "stopped while waiting"}`.
- **D-10: At most 32 requests wait.** The next gets 503 `{"error": "the text queue is full"}`.
- **D-11: The place in line is asked for, not pushed.** `GET /oracle/v1/queue/<ticket>` →
  `{"state": "waiting"|"running"|"unknown", "ahead": 2, "eta_s": 40}`. `eta_s` is `ahead` × the median of the last
  20 generations plus what is left of the running one, and `null` until 5 have been timed. Pushing it down
  the reply's stream would mean answering 200 before the engine has. Only the ticket asked for is described:
  no groups, apps or text.
- **D-12: `GET /oracle/v1/capabilities` gains `"queue": true|false`,** so apps on an older Oracle, or a hosted
  engine, don't ask.
- **D-13: narrative_engine waits up to 900 s** for a labelled request instead of 300 s, because being in line is
  not a failure. The other apps keep 300 s.

## Open questions

- **Q-1 (Bill): does D-2 to D-4 fit the hosted engine?** In particular `slots` on the engine, and stripping the
  headers before `HostedEngine` sends. S-1 waits for it.
- **Q-2 (Bill): does S-8 merge as it stands, or is `_forward` about to change again?** S-1 waits for it.
- **Q-3 (owner): should a GM's request jump ahead within their own table?** Suggested: not at first. A round's
  actions are already played as one turn, so a table seldom has two live requests at once. Adding it later is
  one more header. No step waits.
- **Q-4 (owner): is Cantinero talking to someone `live` or `waiting`?** Suggested: `live`, in its own group, since
  a spoken answer that waits behind four games feels broken. Until it is labelled it counts as `waiting`.
  No step waits.

## Steps

Phase A is this repo's. Each app in phase B gets a short plan of its own in its repo once this one is agreed;
the steps here fix what they must provide.

### Phase A: Oracle

### [ ] S-1: Oracle serves one-at-a-time engines through the queue
- Files: `oracle/text_queue.py`, `oracle/server.py`, `oracle/start.sh` (mount and label the second file),
  `oracle/tests/test_queue.py`, `oracle/tests/fake_kobold.py` (slow replies on request).
- Values, naming: not `queue.py`, which would hide Python's own `queue` module from `server.py`.
- Interfaces: D-4's headers; `Queue.enter(cls, group, ticket, genkey, cont, gone) -> Lease`, released in a `finally`.
- Values: D-6, D-9, D-10. Queued: `POST` to `/v1/completions`, `/v1/chat/completions`, `/api/v1/generate`,
  `/api/latest/generate` and `/api/extra/generate/stream`. Every other path passes straight through.
- Check: `python3 -m unittest discover -s oracle/tests` passes with cases for each rule of D-6; an unlabelled
  request answered byte for byte as before; a caller leaving while waiting; an abort while waiting; an engine that
  dies mid-reply (the next request runs); a reload while requests wait; the 33rd request; no header reaching an engine.
- Needs: TEXT_SERVICE_PLAN.md S-8 merged, Q-1, Q-2.

### [ ] S-2: Oracle says where a request is in line
- Files: `oracle/server.py`, `oracle/text_queue.py`, `docs/wiki/text-api.md`, `oracle/CLAUDE.md`.
- Interfaces: D-11, D-12.
- Check: tests for each state, for `eta_s` before and after 5 generations and with a running reply past 3 times
  the median (`null`), and for an unknown ticket; capabilities say
  `queue: false` with a hosted engine.
- Needs: S-1.

### [ ] S-3: The queue is live here (changes running services: ask first)
- What: record today's behaviour with a script (3 groups sending 4 requests each, 1 background), restart Oracle on
  the new version, and run it again. Uses the GPU for about 10 minutes each time.
- To undo: check out the previous version and run `stack oracle`.
- Check: with the queue, no group is served twice while another waits in the same class; the background request
  runs last; one request on an idle model starts within 50 ms of the time without the queue; every app answers.
- Needs: S-2, and the owner's go-ahead.

### Phase B: the apps

### [ ] S-4: narrative_engine labels its requests and passes on the place in line
- Files (narrative_engine): `services/kobold.py`, `campaign/api.py` (`turn_stream`), `campaign/jobs.py`, `chat/api.py`,
  `openapi/v1.json`.
- Interfaces: a new SSE event, `queued` `{"ahead", "eta_s"}`, before the first `text`, sent when the place changes and
  asked for every 2 s. Players who aren't the author get it too; it holds nothing about the story.
- Values: D-5, D-7, D-13. The class, group and ticket travel in a context variable, as the caller's token does
  (`campaign/auth_context.py`). Memory jobs set `background`. Continuation rounds send `Continue`.
- Check: against a fake Oracle, each route sends the class D-5 gives it; `queued` arrives while waiting and stops at
  the first token; with `queue` false or missing nothing is asked and the stream is as today.
- Needs: S-2. Delivers narrative_engine#11.

### [ ] S-5: Whimsy shows the place in line
- Files (whimsy): `services/campaign_view.py`, `appcode/ui/chat.py`, `appcode/ui/campaign.py`.
- Values: in the waiting bubble, "2 ahead of you · about 40 s", "You're next", or "2 ahead of you" with no estimate.
  Stop leaves the line.
- Check: in the browser, two accounts sending together: the second sees its place, then its reply; Stop while waiting
  gives the text back and the other's reply is untouched.
- Needs: S-4.

### [ ] S-6: MythWarden shows the table its place in line
- Files (mythwarden): `play.py` (a new kind of feed item, named in the player's projection), `appcode/ui/`.
- Values: the same words for the GM and every player at the table, "Waiting for another scene: 1 ahead, about 25 s".
- Check: two campaigns closing a round together; both tables see it, and R-44's two-scene targets are measured again.
- Needs: S-4.

### [ ] S-7: The other apps are labelled
- What: Whimsy's Create with AI, npc_maker and World Builder send `waiting` and a group; Cantinero as Q-4 is
  answered. All of them work unlabelled, so each can be done when its repo is next touched.
- Check: Oracle's log shows no unlabelled requests over an evening of normal use.
- Needs: S-3.

## Likely failures

1. **A slot is never given back** (an exception between entering and releasing) → every app hangs → S-1: an engine
   that dies, a caller that leaves and a bad reply each leave the queue empty.
2. **KoboldCPP itself hangs** → the slot is held until the caller gives up, as today, but now everyone sees a line
   that doesn't move → S-2: `eta_s` becomes `null` once the running reply has taken 3 times the median.
3. **Switching between tables makes the model re-read each prompt** → fairness costs speed → KoboldCPP keeps
   10 snapshots (`--smartcache 10`); S-3 compares prompt reading time before and after.
4. **Something reads KoboldCPP's own queue count,** which will now stay at 0 or 1 (MythWarden's S0 measurements
   did) → S-6 measures from Oracle instead.
5. **Oracle restarts with people in line** → their requests fail as a dropped connection does today → S-4: the turn
   reports an error, saves nothing and can be sent again.

## Not doing

- Making the model faster, or running two replies at once.
- Sharing the GPU between text and pictures. That is jp-parent#34, and portraits will still slow replies.
- Sending overflow to a hosted provider when the line is long. Text must not leave the machine because of load
  (TEXT_SERVICE_PLAN.md D-40, in the same spirit); it would be a decision of its own, and MythWarden's R-41 forbids it.
- A line that survives an Oracle restart.
- Limits per person, or a paid or favoured place.

## Decided while building
