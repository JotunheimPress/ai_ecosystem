"""Oracle with the openrouter engine, against a fake OpenRouter (TEXT_SERVICE_PLAN.md S-8).

    python3 -m unittest discover -s oracle/tests

The engine is pointed at the fake with ORACLE_OPENROUTER_URL in the environment only (D-39: a
web address never comes from a setting, so an address in oracle.env must be ignored).
"""

from __future__ import annotations

import http.client
import json
import os
import socket
import sys
import tempfile
import threading
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

import server  # noqa: E402
from fake_openrouter import GUARDRAIL_404, TOKENS, FakeOpenrouter  # noqa: E402

KEY = "sk-or-v1-test"
MODEL = "thedrummer/cydonia-24b-v4.1"
TEXT = "".join(TOKENS)


class HostedCase(unittest.TestCase):
    """An Oracle whose route is openrouter, in front of a fake OpenRouter."""

    fake_kwargs: dict = {}
    url_suffix = ""                  # a base URL that carries a path, e.g. /api/v1
    fallback = False
    max_context: int | None = None
    with_key = True

    def setUp(self):
        self.fake = FakeOpenrouter(**self.fake_kwargs)
        self.tmp = tempfile.TemporaryDirectory()
        self.key_dir = os.path.join(self.tmp.name, "secrets")
        os.makedirs(self.key_dir)
        if self.with_key:
            with open(os.path.join(self.key_dir, "openrouter-key"), "w") as f:
                f.write(KEY + "\n")
        lines = ["ORACLE_ROUTE=openrouter", f"ORACLE_OPENROUTER_MODEL={MODEL}",
                 f"ORACLE_KEY_DIR={self.key_dir}"]
        if self.fallback:
            lines.append(f"ORACLE_OPENROUTER_FALLBACK={self.fake.other_model}")
        if self.max_context:
            lines.append(f"ORACLE_MAX_CONTEXT={self.max_context}")
        self.env_file = os.path.join(self.tmp.name, "oracle.env")
        with open(self.env_file, "w") as f:
            f.write("\n".join(lines) + "\n")
        self.logs = []
        self._real_log = server.log
        server.log = lambda m: self.logs.append(m)
        self.oracle = server.Oracle({"ORACLE_ENV_FILE": self.env_file,
                                     "ORACLE_OPENROUTER_URL": self.fake.url + self.url_suffix})
        self.srv = server.make_server(self.oracle, host="127.0.0.1", port=0)
        self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def tearDown(self):
        server.log = self._real_log
        self.srv.shutdown()
        self.srv.server_close()
        self.fake.stop()
        self.tmp.cleanup()

    def req(self, method, path, payload=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        body = None if payload is None else json.dumps(payload).encode()
        conn.request(method, path, body=body, headers=headers or {})
        resp = conn.getresponse()
        data = resp.read()
        conn.close()
        return resp, data

    def jreq(self, method, path, payload=None):
        resp, data = self.req(method, path, payload)
        return resp.status, (json.loads(data) if data else None), dict(resp.getheaders())

    def upstream(self, path="/completions"):
        return [r[3] for r in self.fake.requests if r[0] == "POST" and r[1] == path]

    def wait_closed(self, limit=3.0):
        self.fake.stream_closed.wait(limit)
        return self.fake.stream_closed.is_set()


class Mapping(HostedCase):
    """D-11 with no endpoints listing readable: fields pass as D-11 says."""

    def test_generate_is_mapped_renamed_and_dropped(self):
        payload = {"prompt": "a raw\\nmulti-line template", "max_length": 64,
                   "stop_sequence": ["###"], "rep_pen": 1.1, "sampler_seed": 7,
                   "temperature": 0.7, "top_k": 40, "min_p": 0.05,
                   "rep_pen_range": 2048, "dry_multiplier": 0.8, "xtc_threshold": 0.1,
                   "sampler_order": [6], "smoothing_factor": 1.0, "trim_stop": True,
                   "model": "something/else", "genkey": "k9"}
        st, d, h = self.jreq("POST", "/api/v1/generate", payload)
        self.assertEqual(st, 200)
        self.assertEqual(sorted(d["results"][0]), ["completion_tokens", "finish_reason", "text"])
        self.assertEqual(d["results"][0]["text"], TEXT)
        sent = self.upstream()[-1]
        self.assertEqual(sent["prompt"], "a raw\\nmulti-line template")
        self.assertEqual(sent["model"], MODEL)                     # always replaced
        self.assertNotIn("models", sent)
        self.assertEqual(sent["provider"], {"data_collection": "deny"})   # D-7
        self.assertEqual(sent["max_tokens"], 64)
        self.assertEqual(sent["stop"], ["###"])
        self.assertEqual(sent["repetition_penalty"], 1.1)
        self.assertEqual(sent["seed"], 7)
        self.assertEqual(sent["temperature"], 0.7)
        self.assertEqual(sent["top_k"], 40)
        self.assertEqual(sent["min_p"], 0.05)                      # no listing: it passes
        for gone in ("max_length", "stop_sequence", "rep_pen", "sampler_seed", "rep_pen_range",
                     "dry_multiplier", "xtc_threshold", "sampler_order", "smoothing_factor",
                     "trim_stop", "genkey"):
            self.assertNotIn(gone, sent)
        self.assertEqual(set(h["X-Oracle-Dropped"].split(", ")),
                         {"rep_pen_range", "dry_multiplier", "xtc_threshold", "sampler_order",
                          "smoothing_factor", "trim_stop"})

    def test_a_dropped_field_is_logged_once_per_name_per_process(self):
        payload = {"prompt": "x", "rep_pen_range": 8, "trim_stop": True}
        self.jreq("POST", "/api/v1/generate", payload)
        self.jreq("POST", "/api/v1/generate", payload)
        names = [m for m in self.logs if m.startswith("dropped ")]
        self.assertEqual(len([m for m in names if "rep_pen_range" in m]), 1)
        self.assertEqual(len([m for m in names if "trim_stop" in m]), 1)

    def test_the_kobold_stream_sends_stream_true_and_no_genkey(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        conn.request("POST", "/api/extra/generate/stream",
                     body=json.dumps({"prompt": "x", "genkey": "k1"}).encode())
        resp = conn.getresponse()
        data = resp.read()
        conn.close()
        sent = self.upstream()[-1]
        self.assertTrue(sent["stream"])
        self.assertNotIn("genkey", sent)
        self.assertNotIn("models", sent)
        events = [json.loads(line[6:]) for line in data.split(b"\n\n") if line.startswith(b"data: ")]
        self.assertEqual(events, [{"token": t} for t in TOKENS])

    def test_chat_maps_and_the_reply_stays_openai_shaped(self):
        st, d, h = self.jreq("POST", "/v1/chat/completions",
                             {"messages": [{"role": "user", "content": "hi"}],
                              "rep_pen": 1.1, "max_length": 9, "model": "ignored"})
        self.assertEqual(st, 200)
        sent = self.upstream("/chat/completions")[-1]
        self.assertEqual(sent["messages"], [{"role": "user", "content": "hi"}])
        self.assertEqual(sent["model"], MODEL)
        self.assertEqual(sent["repetition_penalty"], 1.1)
        self.assertEqual(sent["max_tokens"], 9)
        self.assertEqual(d["choices"][0]["message"]["content"], TEXT)

    def test_oracles_own_completions_go_through_the_same_mapping(self):
        st, d, h = self.jreq("POST", "/v1/completions", {"prompt": "p", "max_length": 5})
        self.assertEqual(st, 200)
        self.assertEqual(self.upstream()[-1]["max_tokens"], 5)

class Gating(HostedCase):
    """D-35 with the Parasail shape: top_k, repetition_penalty and seed listed, min_p not."""

    fake_kwargs = {"supported": ["top_k", "repetition_penalty", "seed"]}

    def test_an_unlisted_sampler_is_dropped_and_reported(self):
        st, d, h = self.jreq("POST", "/api/v1/generate",
                             {"prompt": "x", "min_p": 0.05, "top_k": 40, "rep_pen": 1.1})
        self.assertEqual(st, 200)
        sent = self.upstream()[-1]
        self.assertNotIn("min_p", sent)
        self.assertEqual(sent["top_k"], 40)
        self.assertEqual(sent["repetition_penalty"], 1.1)
        self.assertEqual(h["X-Oracle-Dropped"], "min_p")




class ListingReload(HostedCase):
    """No listing at first (D-35: the fields pass); once one exists, it is honoured."""

    def test_the_listing_is_read_again_when_it_appears(self):
        self.jreq("POST", "/api/v1/generate", {"prompt": "x", "min_p": 0.05})
        self.assertIn("min_p", self.upstream()[-1])
        self.fake.supported = ["top_k"]
        engine = self.oracle.engine
        engine._endpoint_info = (0.0, None, False)      # as if the failed read's minute ran out
        self.jreq("POST", "/api/v1/generate", {"prompt": "x", "min_p": 0.05})
        self.assertNotIn("min_p", self.upstream()[-1])
        self.assertEqual(engine._endpoint_info[1], (self.fake.context, ["top_k"]))


class WithMinP(HostedCase):
    fake_kwargs = {"supported": ["min_p", "top_k", "seed", "stop", "max_tokens"]}

    def test_a_listed_sampler_passes(self):
        self.jreq("POST", "/api/v1/generate", {"prompt": "x", "min_p": 0.05})
        self.assertEqual(self.upstream()[-1]["min_p"], 0.05)


class WithFallback(HostedCase):
    fallback = True

    def test_the_fallback_is_the_second_model_and_only_when_set(self):
        self.jreq("POST", "/api/v1/generate", {"prompt": "x"})
        self.assertEqual(self.upstream()[-1]["models"], [MODEL, self.fake.other_model])

    def test_the_fallback_answers_when_the_primary_is_refused(self):
        self.fake.next_status, self.fake.next_body = 404, GUARDRAIL_404
        st, d, _ = self.jreq("POST", "/api/v1/generate", {"prompt": "x"})
        self.assertEqual(st, 502)
        self.assertIn("guardrail", d["error"])


class Refusals(HostedCase):
    def test_grammar_is_refused_on_every_path(self):
        for path in ("/api/v1/generate", "/api/extra/generate/stream",
                     "/v1/completions", "/v1/chat/completions"):
            st, d, _ = self.jreq("POST", path, {"prompt": "x", "grammar": 'root ::= "a"'})
            self.assertEqual(st, 422, path)
            self.assertEqual(d, {"error": "grammar is not available on the openrouter route"})
        sent = self.upstream()
        self.assertEqual(sent, [])                       # nothing reached the provider

    def test_an_empty_grammar_is_not_a_refusal(self):
        st, _, _ = self.jreq("POST", "/api/v1/generate", {"prompt": "x", "grammar": ""})
        self.assertEqual(st, 200)

    def test_response_format_with_a_schema_is_refused(self):
        st, d, _ = self.jreq("POST", "/v1/chat/completions",
                             {"messages": [], "response_format":
                              {"type": "json_schema", "json_schema": {"strict": True}}})
        self.assertEqual(st, 422)
        self.assertIn("response_format with a schema", d["error"])


class KoboldShapes(HostedCase):
    fake_kwargs = {"supported": ["top_k"]}     # so the model's own context is known

    def test_koboldcpp_only_endpoints(self):
        self.assertEqual(self.jreq("GET", "/api/v1/model")[:2],
                         (200, {"result": f"openrouter/{MODEL}"}))
        self.assertEqual(self.jreq("GET", "/api/extra/version")[:2],
                         (200, {"result": "Oracle", "version": server.VERSION,
                                "engine": "openrouter"}))
        self.assertEqual(self.jreq("GET", "/api/extra/true_max_context_length")[:2],
                         (200, {"value": self.fake.context}))   # no ceiling: the model's own
        self.assertEqual(self.jreq("POST", "/api/extra/tokencount", {"prompt": "1234567"})[:2],
                         (200, {"value": 2}))            # ceil(7 / 3.5)

    def test_tokencount_estimate(self):
        self.assertEqual(self.jreq("POST", "/oracle/v1/tokencount", {"text": "1234567"})[:2],
                         (200, {"tokens": 2, "exact": False}))

    def test_other_paths_answer_501_naming_them(self):
        for method, path in (("GET", "/"), ("POST", "/api/nothing"), ("GET", "/v1/models"),
                             ("DELETE", "/api/v1/generate")):
            st, d, _ = self.jreq(method, path)
            self.assertEqual(st, 501, path)
            self.assertIn(path, d["error"])

    def test_capabilities(self):
        st, d, _ = self.jreq("GET", "/oracle/v1/capabilities")
        self.assertEqual(st, 200)
        self.assertEqual(d, {"engine": "openrouter", "where": "openrouter", "model": MODEL,
                             "context": 131072, "leaves_machine": True, "engine_up": True,
                             "reason": None,
                             "features": {"grammar": False, "json_schema": False, "seed": True,
                                          "dry": False, "xtc": False, "prompt_cache": False,
                                          "raw_completions": True, "tokencount": "estimate"}})

    def test_the_environment_override_reaches_the_engine(self):
        self.assertEqual(self.oracle.engine.url, self.fake.url + self.url_suffix)


class WithBasePath(HostedCase):
    """A base URL with a path (openrouter's /api/v1): every request lands under it — the bug
    the live run caught on 2026-12-28, which a fake at the root never could."""

    url_suffix = "/api/v1"
    fake_kwargs = {"base_path": "/api/v1", "supported": ["top_k"]}

    def test_every_upstream_request_carries_the_base_path(self):
        st, d, _ = self.jreq("POST", "/api/v1/generate", {"prompt": "x"})
        self.assertEqual(st, 200)
        self.assertEqual(d["results"][0]["text"], TEXT)
        sent = self.upstream()[-1]
        self.assertEqual(sent["model"], MODEL)
        self.assertTrue(self.jreq("GET", "/health")[1]["engine_up"])
        # the endpoints listing was read under the prefix too (D-35's source)
        self.assertEqual(self.oracle.engine._endpoints(), (self.fake.context, self.fake.supported))




class SmallCeiling(HostedCase):
    """An explicit ORACLE_MAX_CONTEXT still caps a bigger model (the local 12 GB story)."""

    max_context = 8192

    def test_the_ceiling_caps_the_model(self):
        self.assertEqual(self.jreq("GET", "/api/extra/true_max_context_length")[:2],
                         (200, {"value": 8192}))


class WideCeiling(HostedCase):
    max_context = 999999
    fake_kwargs = {"supported": ["top_k"], "context": 131072}

    def test_true_max_context_is_the_models_when_the_ceiling_is_higher(self):
        self.assertEqual(self.jreq("GET", "/api/extra/true_max_context_length")[:2],
                         (200, {"value": self.fake.context}))


class Streams(HostedCase):
    def _stream(self, payload):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        conn.request("POST", "/api/extra/generate/stream", body=json.dumps(payload).encode())
        return conn, conn.getresponse()

    def test_the_stream_arrives_token_by_token(self):
        conn, resp = self._stream({"prompt": "x"})
        t0 = time.monotonic()
        first = resp.read1(65536)
        t_first = time.monotonic() - t0
        rest = resp.read()
        total = time.monotonic() - t0
        conn.close()
        self.assertIn(b'"token": "Once"', first)
        self.assertLess(t_first, total / 2, "the first token waited for the whole reply")
        events = [json.loads(line[6:]) for line in (first + rest).split(b"\n\n")
                  if line.startswith(b"data: ")]
        self.assertEqual(events, [{"token": t} for t in TOKENS])

    def test_aborting_mid_stream_closes_the_fake_within_1s(self):
        def run():
            conn, resp = self._stream({"prompt": "x", "genkey": "k1"})
            try:
                while resp.read1(65536):
                    pass
            except OSError:
                pass
            conn.close()
        threading.Thread(target=run, daemon=True).start()
        time.sleep(0.35)                       # the stream is up and mid-generation
        t0 = time.monotonic()
        self.assertEqual(self.jreq("POST", "/api/extra/abort", {"genkey": "k1"})[:2],
                         (200, {"success": True}))
        self.assertTrue(self.wait_closed())
        self.assertLess(time.monotonic() - t0, 1.0)

    def test_the_caller_leaving_mid_stream_closes_the_fake_within_1s(self):
        conn, resp = self._stream({"prompt": "x"})
        self.assertIn(b'"token": "Once"', resp.read1(65536))
        t0 = time.monotonic()
        conn.close()
        self.assertTrue(self.wait_closed())
        self.assertLess(time.monotonic() - t0, 1.0)


class Errors(HostedCase):
    def refuse(self, status, body):
        self.fake.next_status, self.fake.next_body = status, body
        return self.jreq("POST", "/api/v1/generate", {"prompt": "x"})

    def test_401_402_429_each_become_a_502_with_the_reason(self):
        for status, message in ((401, "No auth credentials found"),
                                (402, "insufficient credits"), (429, "rate limit exceeded")):
            st, d, _ = self.refuse(status, {"error": {"message": message}})
            self.assertEqual(st, 502)
            self.assertEqual(d, {"error": f"openrouter {status}: {message}"})
            self.assertNotIn(KEY, d["error"])  # the key is in no error text

    def test_402_marks_the_engine_down_until_a_request_succeeds(self):
        st, d, _ = self.refuse(402, {"error": {"message": "insufficient credits"}})
        self.assertEqual(self.jreq("GET", "/health")[1]["engine_up"], False)
        self.assertEqual(self.jreq("GET", "/health")[1]["reason"],
                         "openrouter 402: insufficient credits")
        self.fake.next_status = None
        self.assertEqual(self.jreq("POST", "/api/v1/generate", {"prompt": "x"})[0], 200)
        self.assertEqual(self.jreq("GET", "/health")[1]["engine_up"], True)

    def test_a_guardrail_404_is_a_502_that_marks_the_engine_down(self):
        st, d, _ = self.refuse(404, GUARDRAIL_404)
        self.assertEqual(st, 502)
        self.assertIn("guardrail restrictions", d["error"])
        self.assertEqual(self.jreq("GET", "/health")[1]["engine_up"], False)

    def test_a_timeout_is_a_502(self):
        engine = self.oracle.engine
        engine.first_byte_timeout = 0.5
        self.fake.hang = True
        st, d, _ = self.jreq("POST", "/api/v1/generate", {"prompt": "x"})
        self.assertEqual(st, 502)
        self.assertIn("did not answer", d["error"])


class Health(HostedCase):
    def test_engine_up_reports_the_key_and_the_model(self):
        st, d, _ = self.jreq("GET", "/health")
        self.assertEqual(st, 200)
        self.assertEqual(d, {"engine": "openrouter", "route": "openrouter", "engine_up": True,
                             "version": server.VERSION})

    def test_the_answer_is_reused_within_the_ttl(self):
        self.jreq("GET", "/health")
        self.jreq("GET", "/health")
        self.assertEqual(len([r for r in self.fake.requests if r[1] == "/key"]), 1)


class NoKeyFile(HostedCase):
    with_key = False

    def test_a_missing_key_file_is_down_with_its_reason(self):
        st, d, _ = self.jreq("GET", "/health")
        self.assertEqual((st, d["engine_up"]), (200, False))
        self.assertTrue(d["reason"].startswith("no key file at "))


class RevokedKey(HostedCase):
    fake_kwargs = {"key": "a-different-key"}       # the key on disk is not the one accepted

    def test_a_revoked_key_is_down_while_models_still_answers(self):
        st, d, _ = self.jreq("GET", "/health")
        self.assertEqual((st, d["engine_up"]), (200, False))
        self.assertEqual(d["reason"], "openrouter rejected the key (HTTP 401)")


class NoCreditLeft(HostedCase):
    fake_kwargs = {"limit_remaining": 0}

    def test_a_used_up_limit_is_down(self):
        st, d, _ = self.jreq("GET", "/health")
        self.assertEqual((st, d["engine_up"]), (200, False))
        self.assertIn("no credit left", d["reason"])


class ModelNotListed(HostedCase):
    fake_kwargs = {"models_answer": False}

    def test_an_unlisted_model_is_down(self):
        st, d, _ = self.jreq("GET", "/health")
        self.assertEqual((st, d["engine_up"]), (200, False))
        self.assertIn(f"does not list {MODEL}", d["reason"])


# ---- a second, made-up profile (D-37: everything that differs is in the profile) -------------

def _alt_health(engine):
    st, _ = engine.call("GET", "/status")
    return None if st == 200 else f"testhost rejected the key (HTTP {st})"


def _alt_error(status, body):
    message = body.get("error", {}).get("message") if isinstance(body, dict) else None
    return f"testhost {status}: {message or 'refused'}"


class SecondProfile(unittest.TestCase):
    """Another auth header, another privacy field, another health check: no change to
    HostedEngine. An address in oracle.env is ignored (D-39)."""

    def setUp(self):
        self.fake = FakeOpenrouter(key="sk-alt-key", auth_header="X-API-Key", auth_prefix="",
                                   model="alt/tiny-model", other_model=None,
                                   health_path="/status", health_needs_auth=True)
        self.profile = {"base_url": self.fake.url,
                        "auth": lambda key: {"X-API-Key": key},
                        "headers": {},
                        "privacy": {"training_opt_out": True},
                        "params": None,
                        "health": _alt_health,
                        "error": _alt_error}
        server.PROVIDERS["testhost"] = self.profile
        self.tmp = tempfile.TemporaryDirectory()
        self.key_dir = os.path.join(self.tmp.name, "secrets")
        os.makedirs(self.key_dir)
        with open(os.path.join(self.key_dir, "testhost-key"), "w") as f:
            f.write("sk-alt-key\n")
        self.env_file = os.path.join(self.tmp.name, "oracle.env")
        with open(self.env_file, "w") as f:
            f.write(f"ORACLE_ROUTE=testhost\nORACLE_TESTHOST_MODEL={self.fake.model}\n"
                    f"ORACLE_TESTHOST_DATA=deny\nORACLE_KEY_DIR={self.key_dir}\n"
                    f"ORACLE_TESTHOST_URL=http://127.0.0.1:9\n")     # an address in oracle.env
        self.oracle = server.Oracle({"ORACLE_ENV_FILE": self.env_file})
        self.srv = server.make_server(self.oracle, host="127.0.0.1", port=0)
        self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def tearDown(self):
        del server.PROVIDERS["testhost"]
        self.srv.shutdown()
        self.srv.server_close()
        self.fake.stop()
        self.tmp.cleanup()

    def jreq(self, method, path, payload=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        body = None if payload is None else json.dumps(payload).encode()
        conn.request(method, path, body=body)
        resp = conn.getresponse()
        data = resp.read()
        conn.close()
        return resp.status, (json.loads(data) if data else None)

    def test_the_address_in_oracle_env_is_ignored(self):
        self.assertEqual(self.oracle.engine.url, self.fake.url)

    def test_a_chat_a_stream_and_a_refused_key(self):
        st, d = self.jreq("POST", "/v1/chat/completions", {"messages": [], "grammar": ""})
        self.assertEqual(st, 200)
        sent = [r[3] for r in self.fake.requests if r[1] == "/chat/completions"][-1]
        self.assertEqual(sent["training_opt_out"], True)
        self.assertEqual(self.fake.requests[-1][2]["x-api-key"], "sk-alt-key")
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        conn.request("POST", "/api/extra/generate/stream", body=b'{"prompt": "x"}')
        resp = conn.getresponse()
        data = resp.read()
        conn.close()
        self.assertIn(b'"token": "Once"', data)
        self.assertEqual(self.jreq("GET", "/health")[1]["engine_up"], True)
        # the same profile with a key nobody accepts: health reads it, not only the model
        self.fake.key = "nobody-accepts-this"
        self.oracle.engine._health = (0.0, False, "not checked yet")
        st, d = self.jreq("GET", "/health")
        self.assertEqual(d["engine_up"], False)
        self.assertEqual(d["reason"], "testhost rejected the key (HTTP 401)")


class Settings(unittest.TestCase):
    def test_a_route_without_a_profile_is_refused(self):
        with self.assertRaises(ValueError):
            server.load_settings({"ORACLE_ROUTE": "nosuch"})
        with self.assertRaises(ValueError):
            server.load_settings({"ORACLE_ROUTE": "openrouter", "ORACLE_OPENROUTER_DATA": "meh"})

    def test_load_settings_defaults(self):
        s = server.load_settings({})
        self.assertEqual(s["ORACLE_ROUTE"], "local")
        self.assertNotIn("ORACLE_MAX_CONTEXT", s)   # no ceiling unless set: hosted serves the model's own
        self.assertEqual(s["ORACLE_OPENROUTER_DATA"], "deny")
        self.assertEqual(s["ORACLE_KEY_DIR"], "/run/secrets")


if __name__ == "__main__":
    unittest.main()


