"""Exercise both HTTP profiles in-process. No live listings or model calls."""
import secrets
import threading
import time
import unittest
from unittest.mock import patch

from zhunaer import server

LOCAL = "http://127.0.0.1:8765"
PLATFORM = "https://workspace.openagent.org"
TEXT = {"text": "深圳南山租房，月租5000元以内"}
REPLY = {"items": [], "query": {"mode": "rent"}}


class Client:
    def __init__(self, app, origin=LOCAL):
        self.http = app.test_client()
        self.origin = origin
        self.start = self.http.get("/api/session", base_url=origin)
        self.token = self.start.json["csrf"]

    def post(self, payload=TEXT, route="search", **headers):
        defaults = {"Origin": self.origin, "X-CSRF-Token": self.token,
                    "X-Request-ID": secrets.token_hex(16)}
        return self.http.post("/api/" + route, base_url=self.origin,
                              headers=defaults | headers, json=payload)


class ServerTests(unittest.TestCase):
    def setUp(self):
        self.app = server.create_app()
        self.client = Client(self.app)
        lookup = patch("zhunaer.server._lookup", return_value=REPLY)
        self.lookup = lookup.start()
        self.addCleanup(lookup.stop)

    def test_local_static_headers_and_no_history(self):
        headers = self.client.start.headers
        self.assertIn("HttpOnly", headers["Set-Cookie"])
        self.assertIn("SameSite=Strict", headers["Set-Cookie"])
        self.assertNotIn("Expires=", headers["Set-Cookie"])
        self.assertNotIn("Access-Control-Allow-Origin", headers)
        self.assertEqual(set(self.client.start.json), {"csrf", "platform"})
        self.assertFalse(self.client.start.json["platform"])
        for path in ("/", "/index.html", "/app.js", "/style.css", "/healthz"):
            with self.client.http.get(path, base_url=LOCAL) as page:
                self.assertEqual(page.status_code, 200)
                self.assertIn("no-store", page.headers["Cache-Control"])
                csp = page.headers["Content-Security-Policy"]
                self.assertNotIn("unsafe-", csp)
                self.assertIn("frame-ancestors 'none'", csp)
                self.assertIn("script-src 'self'", csp)
        for path in ("/server.py", "/static/index.html", "/../requirements.txt"):
            self.assertEqual(self.client.http.get(path, base_url=LOCAL).status_code, 404)

    def test_host_peer_and_origin(self):
        for host in ("http://127.0.0.1:9999", "http://another.invalid:8765", "http://localhost:8765"):
            response = self.client.http.get("/api/session", base_url=host)
            self.assertEqual(response.status_code, 403)
        response = self.client.http.get("/api/session", base_url=LOCAL,
                                        environ_overrides={"REMOTE_ADDR": "192.168.1.55"})
        self.assertEqual(response.status_code, 403)
        for headers in ({"Origin": "null"}, {"Origin": "https://other.invalid"},
                        {"Sec-Fetch-Site": "same-site"}, {"Sec-Fetch-Site": "cross-site"}):
            self.assertEqual(self.client.post(**headers).status_code, 403)
        self.assertEqual(self.client.http.post("/api/search", base_url=LOCAL, json=TEXT).status_code, 403)
        self.lookup.assert_not_called()

    def test_embedded_profile(self):
        app = server.create_app(platform=True)
        client = Client(app, PLATFORM)
        cookie = client.start.headers["Set-Cookie"]
        for attr in ("Secure", "HttpOnly", "SameSite=None", "Partitioned"):
            self.assertIn(attr, cookie)
        self.assertIn("https://*.openagent.org", client.start.headers["Content-Security-Policy"])
        self.assertEqual(client.post().json, REPLY)
        foreign = "https://work.example.org"
        self.assertEqual(client.post(Origin=foreign).status_code, 403)
        proxy = Client(app, "http://127.0.0.1:8091")
        self.assertEqual(proxy.post(Origin=foreign, **{"Sec-Fetch-Site": "same-origin"}).status_code, 200)
        self.assertEqual(proxy.post(Origin="http://work.example.org",
                                    **{"Sec-Fetch-Site": "same-origin"}).status_code, 403)
        direct = client.http.get("/api/session", base_url=PLATFORM,
                                 environ_overrides={"REMOTE_ADDR": "198.51.100.5"},
                                 headers={"X-Forwarded-For": "127.0.0.1"})
        self.assertEqual(direct.status_code, 403)

    def test_session_isolation_csrf_and_replay(self):
        self.assertEqual(self.app.test_client().post("/api/search", base_url=LOCAL, json=TEXT,
                                                     headers={"Origin": LOCAL}).status_code, 401)
        other = Client(self.app)
        self.assertNotEqual(other.token, self.client.token)
        self.assertEqual(other.post(**{"X-CSRF-Token": self.client.token}).status_code, 403)
        self.assertEqual(other.post(**{"X-CSRF-Token": ""}).status_code, 403)
        self.assertEqual(other.post(**{"X-Request-ID": "bad"}).status_code, 400)
        rid = {"X-Request-ID": secrets.token_hex(16)}
        self.assertEqual(self.client.post(**rid).json, REPLY)
        self.assertEqual(self.client.post(**rid).status_code, 409)
        self.lookup.assert_called_once_with(TEXT["text"], None)

    def test_format_and_size(self):
        for obj in ([], {"text": None}, {"text": " "}, {"text": "a" * 601},
                    {"text": "a\x00"}, TEXT | {"url": "https://m.fang.com/esf/dg/3_1.html"},
                    TEXT | {"model": "mock"}, TEXT | {"key": "private"}):
            self.assertEqual(self.client.post(obj).status_code, 400)
        self.assertEqual(self.client.post({"text": "x" * 8500}).status_code, 413)
        self.assertEqual(self.client.post(route="search?info=private").status_code, 400)
        for content, expected in (("text/plain", 415), ("application/json", 400)):
            res = self.client.http.post("/api/search", base_url=LOCAL, content_type=content,
                                        data='{"text":"a","text":"b"}', headers={"Origin": LOCAL})
            self.assertEqual(res.status_code, expected)
        self.lookup.assert_not_called()

    def test_only_canonical_listing_urls(self):
        base = "https://m.fang.com/esf/dg/3_1.html"
        for url in (base + "?x=1", base + "#test", base + "\n", base.replace("dg", "../dg"),
                    base.replace("3_", "３_"), base.replace("https", "http"),
                    "https://m.fang.com.other.invalid/esf/dg/3_1.html", [], None):
            self.assertEqual(self.client.post(TEXT | {"url": url}, "inspect").status_code, 400)
        self.lookup.assert_not_called()
        for url in (base, "https://m.fang.com/zf/sz/8_345.html"):
            self.assertEqual(self.client.post(TEXT | {"url": url}, "inspect").json, REPLY)
            self.lookup.assert_called_with(TEXT["text"], url)

    def test_engine_failure_redacted_slot_released(self):
        self.lookup.side_effect = [ValueError("private-key"), OSError("private-key"), REPLY]
        for code in (400, 500):
            response = self.client.post()
            self.assertEqual(response.status_code, code)
            self.assertNotIn(b"private-key", response.data)
        self.assertEqual(self.client.post().json, REPLY)

    def test_expiry_and_rate_limit(self):
        for _ in range(12):
            self.assertEqual(self.client.post().status_code, 200)
        self.assertEqual(self.client.post().status_code, 429)
        now = time.monotonic()
        with patch.object(server.time, "monotonic", return_value=now + 61):
            self.assertEqual(self.client.post().status_code, 200)
        with patch.object(server.time, "monotonic", return_value=now + 1801):
            self.assertEqual(self.client.post().status_code, 401)

    @patch.object(server, "_SYNC_WAIT", .01)
    def test_delayed_jobs_and_concurrency(self):
        stop = threading.Event()
        self.addCleanup(stop.set)
        self.lookup.side_effect = lambda *_: (stop.wait(3), REPLY)[1]
        clients = [self.client, Client(self.app), Client(self.app)]
        jobs = []
        for client in clients:
            response = client.post()
            self.assertEqual(response.status_code, 202)
            jobs.append({"job": response.json["job"]})
        self.assertEqual(Client(self.app).post().status_code, 429)
        self.assertEqual(self.client.post().status_code, 409)
        self.assertEqual(clients[1].post(jobs[0], "result").status_code, 404)
        self.assertEqual(self.client.post(jobs[0], "result").status_code, 202)
        stop.set()
        for client, job in zip(clients, jobs):
            for _ in range(100):
                result = client.post(job, "result")
                if result.status_code != 202:
                    break
                time.sleep(.005)
            self.assertEqual(result.json, REPLY)
            self.assertEqual(client.post(job, "result").status_code, 404)
        self.assertEqual(self.lookup.call_count, 3)

    @patch.object(server, "_SYNC_WAIT", 0.005)
    @patch.object(server, "_RETENTION", 0.02)
    def test_unclaimed_reply_expires(self):
        release = threading.Event()
        self.addCleanup(release.set)
        self.lookup.side_effect = lambda *_: (release.wait(3), REPLY)[1]
        job = self.client.post().json["job"]
        release.set()
        for _ in range(50):
            time.sleep(.01)
            result = self.client.post()
            if result.status_code != 409:
                break
        self.assertIn(result.status_code, (200, 202))
        self.assertEqual(self.client.post({"job": job}, "result").status_code, 404)

    @patch("waitress.serve")
    def test_entrypoint_listener_profiles(self, serve):
        for flags, host, port in (([], "127.0.0.1", 8765), (["--platform"], "0.0.0.0", 8091)):
            with patch("sys.argv", ["zhunaer.server", *flags]):
                server.main()
            arguments = serve.call_args.kwargs
            self.assertEqual((arguments["host"], arguments["port"]), (host, port))
            self.assertFalse(arguments["expose_tracebacks"])
            self.assertTrue(arguments["clear_untrusted_proxy_headers"])
