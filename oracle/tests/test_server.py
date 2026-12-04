"""Oracle with the KoboldCPP engine, against a fake KoboldCPP (TEXT_SERVICE_PLAN.md S-1).

    python3 -m unittest discover -s oracle/tests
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
from fake_kobold import PAGE, TOKENS, TOKEN_GAP, FakeKobold  # noqa: E402


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


class OracleCase(unittest.TestCase):
    def setUp(self):
        self.fake = FakeKobold()
        self.tmp = tempfile.TemporaryDirectory()
        self.env_file = os.path.join(self.tmp.name, "oracle.env")
        with open(self.env_file, "w") as f:
            f.write(f"# written by stack\nORACLE_ROUTE=local\nORACLE_KOBOLD_URL={self.fake.url}\n")
        self.oracle = server.Oracle({"ORACLE_ENV_FILE": self.env_file})
        self.srv = server.make_server(self.oracle, host="127.0.0.1", port=0)
        self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.fake.stop()
        self.tmp.cleanup()

    def req(self, method, path, payload=None, raw=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        body = raw if raw is not None else (None if payload is None else json.dumps(payload).encode())
        conn.request(method, path, body=body, headers=headers or {})
        resp = conn.getresponse()
        data = resp.read()
        conn.close()
        return resp, data

    def jreq(self, method, path, payload=None):
        resp, data = self.req(method, path, payload)
        return resp.status, json.loads(data)


class Passthrough(OracleCase):
    def test_koboldcpp_endpoints_and_page_pass_through_byte_for_byte(self):
        resp, data = self.req("GET", "/")
        self.assertEqual((resp.status, data), (200, PAGE))
        self.assertEqual(resp.getheader("Content-Type"), "text/html")
        st, d = self.jreq("POST", "/api/v1/generate", {"prompt": "hi", "max_length": 9})
        self.assertEqual((st, d["results"][0]["text"]), (200, "".join(TOKENS)))
        self.assertEqual(self.fake.requests[-1], ("POST", "/api/v1/generate", {"prompt": "hi", "max_length": 9}))
        st, d = self.jreq("GET", "/api/v1/model")
        self.assertEqual(d, {"result": "koboldcpp/test-model-q4"})

    def test_unknown_paths_keep_the_engines_status(self):
        resp, data = self.req("GET", "/api/nothing/here")
        self.assertEqual(resp.status, 404)

    def test_a_chunked_request_body_arrives_whole(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        conn.request("POST", "/api/v1/generate", body=iter([b'{"prompt": ', b'"in two parts"}']),
                     encode_chunked=True, headers={"Transfer-Encoding": "chunked"})
        self.assertEqual(conn.getresponse().status, 200)
        conn.close()
        self.assertEqual(self.fake.requests[-1][2], {"prompt": "in two parts"})

    def test_the_stream_arrives_token_by_token_and_byte_identical(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        t0 = time.monotonic()
        conn.request("POST", "/api/extra/generate/stream", body=json.dumps({"prompt": "x"}).encode())
        resp = conn.getresponse()
        first = resp.read1(65536)
        t_first = time.monotonic() - t0
        rest = resp.read()
        total = time.monotonic() - t0
        conn.close()
        self.assertIn(b'"token": "Once"', first)
        self.assertLess(t_first, total / 2, "the first token waited for the whole reply")
        expected = b"".join(b"event: message\ndata: " + json.dumps({"token": t}).encode() + b"\n\n" for t in TOKENS)
        self.assertEqual(first + rest, expected)

    def test_own_v1_passes_extensions_through_and_copies_sampler_seed_to_seed(self):
        payload = {"prompt": "p", "max_tokens": 4, "grammar": 'root ::= "a"', "rep_pen": 1.1,
                   "dry_multiplier": 0.8, "sampler_seed": 7}
        resp, data = self.req("POST", "/v1/completions", payload)
        got = json.loads(data)["echo"]
        self.assertEqual(got, {**payload, "seed": 7})
        self.assertIsNone(resp.getheader("X-Oracle-Dropped"))   # KoboldCPP honours them all
        st, d = self.jreq("POST", "/v1/chat/completions", {"messages": [], "seed": 3, "sampler_seed": 9})
        self.assertEqual(d["echo"], {"messages": [], "seed": 3, "sampler_seed": 9})   # seed wins, as in KoboldCPP


class OwnApi(OracleCase):
    def test_capabilities(self):
        st, d = self.jreq("GET", "/oracle/v1/capabilities")
        self.assertEqual(st, 200)
        self.assertEqual(d, {"engine": "koboldcpp", "where": "local", "model": "test-model-q4", "context": 8192,
                             "leaves_machine": False, "engine_up": True,
                             "features": {"grammar": True, "json_schema": True, "seed": True, "dry": True,
                                          "xtc": True, "prompt_cache": True, "raw_completions": True,
                                          "tokencount": "exact"}})

    def test_tokencount_and_abort(self):
        self.assertEqual(self.jreq("POST", "/oracle/v1/tokencount", {"text": "three small words"}),
                         (200, {"tokens": 3, "exact": True}))
        self.assertEqual(self.jreq("POST", "/oracle/v1/abort", {"genkey": "k1"}), (200, {"success": True}))
        self.assertIn("k1", self.fake.aborted)
        self.assertEqual(self.jreq("POST", "/oracle/v1/abort", {})[0], 400)
        self.assertEqual(self.jreq("POST", "/oracle/v1/tokencount", {"text": 5})[0], 400)
        self.assertEqual(self.jreq("GET", "/oracle/v1/nothing")[0], 404)

    def test_abort_mid_stream_ends_it(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        conn.request("POST", "/api/extra/generate/stream", body=json.dumps({"prompt": "x", "genkey": "g7"}).encode())
        resp = conn.getresponse()
        resp.read1(65536)
        t0 = time.monotonic()
        self.assertEqual(self.jreq("POST", "/oracle/v1/abort", {"genkey": "g7"}), (200, {"success": True}))
        resp.read()
        conn.close()
        self.assertLess(time.monotonic() - t0, 1.0)

    def test_a_caller_that_leaves_mid_stream_stops_the_generation(self):
        s = socket.create_connection(("127.0.0.1", self.port))
        body = json.dumps({"prompt": "x", "genkey": "gone"}).encode()
        s.sendall(b"POST /api/extra/generate/stream HTTP/1.1\r\nHost: x\r\nContent-Length: %d\r\n\r\n%s" % (len(body), body))
        s.recv(4096)                       # headers and the first token
        s.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, b"\x01\x00\x00\x00\x00\x00\x00\x00")
        s.close()                          # a reset, as a killed client sends
        t0 = time.monotonic()
        self.assertTrue(self.fake.stream_closed.wait(1.0) or "gone" in self.fake.aborted,
                        "the engine kept streaming to nobody")
        deadline = t0 + 1.0
        while "gone" not in self.fake.aborted and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertIn("gone", self.fake.aborted)

    def test_health_with_the_engine_down_is_200_and_says_so(self):
        self.fake.stop()
        self.oracle.engine._probe = (0.0, None)
        st, d = self.jreq("GET", "/health")
        self.assertEqual((st, d["engine_up"], d["engine"]), (200, False, "koboldcpp"))
        st, d = self.jreq("GET", "/oracle/v1/capabilities")
        self.assertEqual((st, d["engine_up"], d["model"]), (200, False, None))
        st, d = self.jreq("POST", "/api/v1/generate", {"prompt": "x"})
        self.assertEqual(st, 502)
        self.assertIn("not answering", d["error"])

    def test_a_released_model_reads_as_engine_down(self):
        self.fake.model = "inactive"
        self.assertFalse(self.jreq("GET", "/health")[1]["engine_up"])


class Settings(OracleCase):
    def test_reload_rereads_oracle_env(self):
        other = FakeKobold(model="koboldcpp/halo-model")
        try:
            with open(self.env_file, "w") as f:
                f.write(f"ORACLE_ROUTE=halo\nORACLE_KOBOLD_URL={other.url}\n")
            st, d = self.jreq("POST", "/oracle/v1/reload")
            self.assertEqual((st, d["route"]), (200, "halo"))
            st, d = self.jreq("GET", "/oracle/v1/capabilities")
            self.assertEqual((d["where"], d["model"]), ("halo", "halo-model"))
        finally:
            other.stop()

    def test_bad_settings_leave_the_old_ones(self):
        with open(self.env_file, "w") as f:
            f.write("ORACLE_ROUTE=mars\n")
        st, d = self.jreq("POST", "/oracle/v1/reload")
        self.assertEqual(st, 400)
        self.assertEqual(self.jreq("GET", "/oracle/v1/capabilities")[1]["where"], "local")

    def test_reload_only_from_inside_the_container(self):
        self.assertTrue(server.local_peer("127.0.0.1"))
        self.assertFalse(server.local_peer("10.89.0.4"))       # the router, on ai-net

    def test_env_file_is_parsed_not_sourced(self):
        with open(self.env_file, "w") as f:
            f.write('ORACLE_ROUTE="halo"\nexport X=$(touch /tmp/pwned)\nORACLE_KOBOLD_URL=\'http://h:5001\'\n')
        s = server.load_settings({"ORACLE_ENV_FILE": self.env_file})
        self.assertEqual((s["ORACLE_ROUTE"], s["ORACLE_KOBOLD_URL"]), ("halo", "http://h:5001"))
        with self.assertRaises(ValueError):
            server.load_settings({"ORACLE_KOBOLD_URL": "file:///etc/passwd"})


if __name__ == "__main__":
    unittest.main()
