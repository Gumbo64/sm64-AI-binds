"""Dashboard regressions. No ROM, browser, or live dashboard required."""

import base64
import gzip
import hashlib
import json
import os
import struct
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import Mock, patch

if __package__:
    from . import agent_dashboard as dashboard
else:
    import agent_dashboard as dashboard


def portable(code=2):
    # One variable and one heap block with a relocation. A short write can
    # retain the magic and exceed the old 1 KiB cache threshold.
    header = struct.pack("<8sII20sIII", b"SM64PORT", 1, code, dashboard.PORT_IDS[code], 0, 1, 1)
    return header + struct.pack("<II", 1024, 0) + bytes(1024) + struct.pack("<IIII", 4, 1, 0, 0)


def write_movie(path, frames, power_on=True, *, last_input=0):
    data = bytearray(1024 + 4 * frames)
    data[:4] = b"M64\x1a"
    struct.pack_into("<IH", data, 0x18, frames, 2 if power_on else 1)
    data[-1] = last_input
    path.write_bytes(data)


class DashboardTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.enterContext(patch.object(dashboard, "ST_CACHE_DIR", self.root))
        self.enterContext(patch.object(dashboard, "VIEWER_DIST", self.root))
        self.enterContext(patch.object(dashboard, "_m64_registry", {}))
        self.enterContext(patch.object(dashboard, "_st_registry", {}))
        self.enterContext(patch.object(dashboard, "_native_pairs", set()))
        for key in ("PROC_ROOT", "CLAUDE_PROJECTS", "CODEX_SESSIONS", "AGY_BRAIN", "W6_LOGS",
                    "OPENCODE_DB", "QUEUE_STATUS", "ASTRA_PROGRESS"):
            self.enterContext(patch.object(dashboard, key, self.root / key))
        self.enterContext(patch.object(dashboard, "_git_worktree_info",
                                       return_value={"commits": [], "dirty": [], "new_commit_count": 0}))

    def process(self, pid, argv, cwd="/tmp/w6_workspace", log=None, parent=None):
        proc = dashboard.PROC_ROOT / str(pid)
        (proc / "fd").mkdir(parents=True)
        (proc / "cmdline").write_bytes(("\0".join(argv) + "\0").encode())
        (proc / "cwd").symlink_to(cwd)
        (proc / "fd/1").symlink_to(log or "pipe:[100]")
        if parent:
            (proc / "status").write_text(f"PPid:\t{parent}\n")
        return proc

    def events(self, path, items, age=0):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps(e) + "\n" for e in items))
        os.utime(path, (time.time() - age,) * 2)
        return path

    def rollout(self, key, prompt, items=(), cwd="/tmp/w6_workspace", age=0):
        path = dashboard.CODEX_SESSIONS / "2026/12/17" / f"rollout-test-{key}.jsonl"
        return self.events(path, [
            {"type": "session_meta", "payload": {"cwd": cwd, "id": key}},
            {"type": "turn_context", "payload": {"model": "gpt-6.3-astra"}},
            {"type": "response_item", "payload": {"role": "user", "type": "message", "content": [
                {"type": "input_text", "text": "# AGENTS.md instructions for test"},
                {"type": "input_text", "text": "<environment_context>"}]}},
            {"type": "response_item", "payload": {"role": "user", "type": "message", "content": [
                {"type": "input_text", "text": prompt}]}},
            *items,
        ], age)

    def neon(self, key, prompt, age=0, items=()):
        path = dashboard.AGY_BRAIN / key / ".system_generated/logs/transcript.jsonl"
        return self.events(path, [
            {"type": "USER_INPUT", "created_at": "2026-12-18T11:11:11Z",
             "content": f"<USER_REQUEST>\n{prompt}\n</USER_REQUEST>\n<ADDITIONAL_METADATA>private"},
            *items,
        ], age)

    def serve(self):
        server = dashboard.DashboardServer(("127.0.0.1", 0), dashboard.DashboardHandler)
        self.addCleanup(server.server_close)
        thread = threading.Thread(target=server.serve_forever, args=(0.02,))
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        return server

    def use_w6_sources(self):
        sources = [(group, pattern.replace("/tmp/w6_out", str(self.root)))
                   for group, pattern in dashboard.DEMO_SCAN_SOURCES if pattern.startswith("/tmp/w6_out/")]
        self.enterContext(patch.object(dashboard, "DEMO_SCAN_SOURCES", sources))

    def test_queue_ticks_logs_and_live_sessions(self):
        now = 1798108200  # 10:30 UTC
        log = dashboard.W6_LOGS / "astra72.log"
        log.parent.mkdir()
        log.write_text("GPU finish\n")
        other = log.with_name("astra73.log")
        other.write_text("Latest probe\n")
        os.utime(other, (now-20, now-20))
        dashboard.QUEUE_STATUS.write_text(json.dumps({
            "state": "running", "updated_at": "2026-12-24T10:30:00+00:00",
            "current_job": {"name": "bitfs", "started_at": "2026-12-24T10:28:00+00:00"},
            "queued": ["next.json"],
            "completed": [{"name": "pss", "log": str(log), "elapsed_s": 25,
                           "finished_at": "2026-12-24T10:12:00+00:00", "returncode": 0}],
            "failed": [{"name": "timeout", "finished_at": "2026-12-24T10:10:00+00:00", "returncode": 1}],
        }))
        dashboard.ASTRA_PROGRESS.write_text("## 2026-12-24 10:26 UTC — tick 73: PSS\nProbe passed\n")
        db = dashboard.sqlite3.connect(dashboard.OPENCODE_DB)
        db.execute("CREATE TABLE session_v2(id,title,model,time_busy,time_idle,idle_outcome,time_updated,directory,time_archived)")
        db.execute("INSERT INTO session_v2 VALUES ('s','Astra review','{}',?,NULL,NULL,?,?,NULL)",
                   ((now-61)*1000, (now-1)*1000, str(Path(dashboard.__file__).resolve().parents[3])))
        db.commit()
        db.close()
        with patch.object(dashboard.time, "time", return_value=now), patch.object(dashboard, "WAVE6_WINNERS", ()):
            cards = dashboard._read_agents()
        self.assertEqual([a["status"] for a in cards], ["running", "running", "queued", "done", "done", "done", "failed"])
        self.assertEqual([a["elapsed_s"] for a in cards[:2]], [120, 61])
        self.assertEqual([a["age_s"] for a in cards[3:6]], [20, 240, 1080])
        self.assertEqual([a["tail"] for a in cards[3:6]], [["Latest probe"], ["Probe passed"], ["GPU finish"]])

    def test_st_for_replaces_stale_build_and_skips_stale_prefix(self):
        movie = self.root / "demo.m64"
        write_movie(movie, 7100)
        dashboard._m64_registry["demo"] = movie
        stale = portable()[:16] + bytes.fromhex("4691edd2797d6d962fbf0d958eebdfe9af6511f5") + portable()[36:]
        out = dashboard._portable_st_path(movie, 6000, "jp")
        self.assertIn("57b74718", out.name)
        out.write_bytes(stale)
        out.with_suffix(".meta.json").write_text(json.dumps({
            "rom": "jp", "frame": 6000, "prefix_sha256": dashboard._m64_prefix_sha(movie, 6000)}))
        fresh = portable()[:8] + struct.pack("<I", 2) + portable()[12:48] + bytes(4) + portable()[48:]
        def export(cmd, **kwargs):
            Path(cmd[5]).write_bytes(fresh)
            return Mock(stdout=b"")
        conn = HTTPConnection(*self.serve().server_address, timeout=5)
        self.addCleanup(conn.close)
        with patch.object(dashboard.subprocess, "run", side_effect=export) as run:
            for _ in range(2):
                conn.request("GET", "/api/st-for/demo?frame=6000")
                res = conn.getresponse()
                self.assertEqual(res.status, 200)
                self.assertEqual(res.read(), fresh)
            run.assert_called_once()
            self.assertEqual(len(run.call_args.args[0]), 6)
        self.assertFalse(dashboard._cached_portable(out, "us"))
        self.assertEqual(out.read_bytes(), fresh)

    def test_stale_sibling_and_static_routes_never_serve_old_id(self):
        movie = self.root / "demo.m64"
        write_movie(movie, 100)
        state = movie.with_suffix(".st")
        state.write_bytes(portable()[:16] + bytes(20) + portable()[36:])
        dashboard._st_registry["pair"] = state
        fresh = self.root / "fresh.st"
        fresh.write_bytes(portable())
        conn = HTTPConnection(*self.serve().server_address, timeout=5)
        self.addCleanup(conn.close)
        with patch.object(dashboard, "_ensure_portable_st", return_value=fresh):
            for route in ("/st/pair", "/sm64-viewer/demo.st"):
                conn.request("GET", route)
                res = conn.getresponse()
                self.assertEqual(res.status, 200)
                self.assertEqual(res.read(), portable())

    def test_gpu_meter_uses_utilization(self):
        sample = "NVIDIA GeForce RTX 4080, 48, 42, 4198, 16376, 125.5"
        with patch.object(dashboard, "_run_cmd", side_effect=[(0, sample), (0, "")]):
            gpu = dashboard._read_system_metrics()["gpu"]
        self.assertEqual((gpu["util_pct"], gpu["temp_c"]), (42, 48))
        self.assertIn("g.util_pct+'%'", dashboard.INDEX_HTML)
        self.assertNotIn("°C", dashboard.INDEX_HTML)

    def test_scripts_and_html(self):
        (self.root / "index.html").write_text("<!doctype html>★")
        (self.root / "assets").mkdir()
        # Cross two 64 KiB write boundaries and include multi-byte text.
        script = ("const label = '★';\n//" + "a" * 149660).encode()
        server = self.serve()

        def get(path, mime, status=200, immutable=False):
            cache = "public, max-age=31536000, immutable" if immutable else "no-store, no-cache, must-revalidate"
            for method in ("GET", "HEAD"):
                conn = HTTPConnection(*server.server_address, timeout=5)
                try:
                    conn.request(method, path)
                    response = conn.getresponse()
                    data = response.read()
                    self.assertEqual(response.status, status)
                    self.assertEqual(response.getheader("Content-Type"), mime)
                    self.assertEqual(response.getheader("Cache-Control"), cache)
                    self.assertIsNone(response.getheader("Transfer-Encoding"))
                    if method == "GET":
                        body = data
                    else:
                        self.assertEqual(data, b"")
                    self.assertEqual(int(response.getheader("Content-Length")), len(body))
                finally:
                    conn.close()
            return body

        for path in ("/", "/index.html", "/sm64-viewer", "/sm64-viewer/", "/sm64-viewer/index.html",
                     "/sm64-viewer/?embed=1&_viewerRetry=123", "/sm64-viewer/deep-link"):
            self.assertIn(b"<!doctype html>", get(path, "text/html; charset=utf-8"))
        js = "application/javascript; charset=utf-8"
        for name, mime, immutable in (
            ("assets/sm64.jp-12345678.js", js, True),
            ("assets/sm64.us-Dw-Op_ej.js", js, True),
            ("assets/index-1b3D5678.css", "text/css; charset=utf-8", True),
            ("assets/engine-B4Fc1mnw.wasm", "application/wasm", True),
            ("assets/sm64.jp.wasm.zip.xor-3V6VqXwU.png", "image/png", True),
            ("assets/plain.js", js, False), ("assets/foo-123.js", js, False),
            ("assets/page-12345678.html", "text/html; charset=utf-8", False),
            ("elsewhere-12345678.js", js, False),
        ):
            with self.subTest(name=name):
                (self.root / name).write_bytes(script)
                self.assertEqual(get("/sm64-viewer/" + name + "?v=2", mime, immutable=immutable), script)
        for name in ("old.js", "missing", "stale.css", "missing-12345678.wasm"):
            self.assertNotIn(b"<!doctype html>", get("/sm64-viewer/assets/" + name, "text/plain", 404))

    def test_viz_navigation_and_static_assets(self):
        self.enterContext(patch.object(dashboard, "VIZ_ROOT", self.root))
        server = self.serve()
        conn = HTTPConnection(*server.server_address, timeout=5)
        self.addCleanup(conn.close)
        conn.request("GET", "/")
        html = conn.getresponse().read().decode()
        self.assertIn('<a href="/viz/bitfs.html">BitFS 3D</a>', html)
        self.assertIn('<a href="/viz/pss.html">PSS 3D</a>', html)
        for path in ("/viz", "/viz/"):
            conn.request("GET", path)
            res = conn.getresponse()
            self.assertEqual(res.status, 302)
            self.assertEqual(res.getheader("Location"), "/viz/bitfs.html")
            self.assertEqual(res.read(), b"")
        for name, mime in (
            ("bitfs.html", "text/html; charset=utf-8"), ("pss.html", "text/html; charset=utf-8"),
            ("viewer.js", "application/javascript; charset=utf-8"),
            ("vendor/OrbitControls.js", "application/javascript; charset=utf-8"),
            ("style.css", "text/css; charset=utf-8"), ("data/pss_scene.json", "application/json"),
            ("vendor/mono.woff2", "font/woff2"),
        ):
            payload = ("★ " + name).encode() * 5000
            target = self.root / name
            target.parent.mkdir(exist_ok=True)
            target.write_bytes(payload)
            for method in ("GET", "HEAD"):
                with self.subTest(name=name, method=method):
                    conn.request(method, "/viz/" + name + "?v=2")
                    res = conn.getresponse()
                    self.assertEqual(res.status, 200)
                    self.assertEqual(res.getheader("Content-Type"), mime)
                    self.assertEqual(res.getheader("X-Content-Type-Options"), "nosniff")
                    self.assertEqual(int(res.getheader("Content-Length")), len(payload))
                    self.assertEqual(res.read(), payload if method == "GET" else b"")

    def test_viz_stays_inside_asset_directory(self):
        viz = self.root / "viz"
        viz.mkdir()
        self.enterContext(patch.object(dashboard, "VIZ_ROOT", viz))
        other = self.root / "outside.json"
        other.write_bytes(b"outside")
        (viz / "link.json").symlink_to(other)
        (viz / "external").symlink_to(self.root, target_is_directory=True)
        (viz / "loop.js").symlink_to(viz / "loop.js")
        (viz / "private.py").write_text("private")
        server = self.serve()
        conn = HTTPConnection(*server.server_address, timeout=5)
        self.addCleanup(conn.close)
        for rel in ("../outside.json", "%2e%2e%2foutside.json", "..%5Coutside.json",
                    "link.json", "external/outside.json", "loop.js", "private.py", "missing.js",
                    "external/", "/outside.json", "x%00.js", "%ff.json"):
            for method in ("GET", "HEAD"):
                with self.subTest(path=rel, method=method):
                    conn.request(method, "/viz/" + rel)
                    res = conn.getresponse()
                    self.assertEqual(res.status, 404)
                    self.assertEqual(res.read(), b"Not Found" if method == "GET" else b"")
        conn.request("POST", "/viz/new.json", body=b"{}")
        self.assertIn(conn.getresponse().status, (405, 501))
        self.assertFalse((viz / "new.json").exists())

    def mupen_client(self):
        movie = self.root / "demo.m64"
        write_movie(movie, 80, last_input=123)
        dashboard._m64_registry["demo"] = movie
        server = self.serve()

        def request(url, body=None, headers=None):
            conn = HTTPConnection(*server.server_address, timeout=15)
            try:
                conn.request("GET" if body is None else "POST", url, body, headers or {})
                response = conn.getresponse()
                return response.status, response.headers, response.read()
            finally:
                conn.close()

        return movie, request

    def test_mupen_downloads_and_content_cache(self):
        movie, request = self.mupen_client()
        rr = gzip.compress(b"0" * 32 + bytes(0xA02BB4))

        def generate(cmd, **kwargs):
            self.assertEqual(cmd[2], "make-st")
            self.assertLessEqual(kwargs["timeout"], 180)
            source = Path(cmd[cmd.index("--m64") + 1]).read_bytes()
            self.assertEqual(source[1024:1028], bytes(4))
            frame = int(cmd[cmd.index("--frame") + 1])
            clip = bytearray(source[:1024] + source[1024 + frame * 4:])
            struct.pack_into("<IH", clip, 0x18, (len(clip) - 1024) // 4, 1)
            Path(cmd[cmd.index("--out-m64") + 1]).write_bytes(clip)
            Path(cmd[cmd.index("--out-rr-st") + 1]).write_bytes(rr)

        run = self.enterContext(patch.object(dashboard.subprocess, "run", side_effect=generate))
        self.assertEqual(json.loads(request("/api/mupen-export")[2]), {"available": True})
        status, headers, full = request("/api/mupen-m64/demo?frame=0")
        self.assertEqual(status, 200)
        self.assertEqual(full[:8], b"M64\x1a\x03\0\0\0")
        self.assertEqual(struct.unpack_from("<IH", full, 0x18), (80, 2))
        self.assertEqual(full[1024:], movie.read_bytes()[1024:])
        run.assert_not_called()
        with ThreadPoolExecutor(2) as pool:
            state, clip = pool.map(request, [f"/api/mupen-{ext}/demo?frame=40" for ext in ("st", "m64")])
        self.assertEqual((state[0], state[2]), (200, rr))
        self.assertEqual(state[1]["X-State-Format"], "mupen64-rr")
        for result, ext in ((state, "st"), (clip, "m64")):
            self.assertEqual(result[1]["Content-Disposition"], f'attachment; filename="demo_f40.{ext}"')
        self.assertEqual(clip[2][1024:], full[1024 + 160:])
        self.assertEqual(struct.unpack_from("<IH", clip[2], 0x18), (40, 1))
        url = "/api/mupen-export?frame=40&rom=jp"
        for suffix, expected in (("", rr), ("&format=st", rr), ("&format=m64", clip[2])):
            self.assertEqual(request(url + suffix, movie.read_bytes())[2], expected)
        payload = json.loads(request(url + "&format=json", movie.read_bytes())[2])
        self.assertEqual(base64.b64decode(payload.pop("st_b64")), rr)
        self.assertEqual(base64.b64decode(payload.pop("m64_b64")), clip[2])
        self.assertEqual(payload, {"format": "mupen64-rr", "frame": 40, "rom": "jp",
                                   "st_name": "sm64_jp_f40.st", "m64_name": "sm64_jp_f40.m64"})
        run.assert_called_once()
        self.assertEqual(request(url.replace("jp", "us"), movie.read_bytes())[0], 200)
        self.assertEqual(request("/api/mupen-st/demo?frame=80")[0], 200)
        write_movie(movie, 80, last_input=55)
        self.assertEqual(request(url, movie.read_bytes())[0], 200)
        self.assertEqual(run.call_count, 4)

    def test_mupen_native_pair_and_portable_separation(self):
        movie, request = self.mupen_client()
        write_movie(movie, 80, power_on=False)
        sibling = movie.with_suffix(".st")
        rr = gzip.compress(b"a" * 32 + bytes(0xA02BB4))
        sibling.write_bytes(rr)
        with patch.object(dashboard.subprocess, "run") as run:
            self.assertEqual(request("/api/mupen-st/demo")[2], rr)
            self.assertEqual(request("/api/mupen-m64/demo")[2][28:30], b"\x01\0")
            self.assertEqual(request("/api/mupen-st/demo?frame=1")[0], 400)
            sibling.write_bytes(portable())
            self.assertEqual(request("/api/mupen-st/demo")[0], 400)
            run.assert_not_called()
        plus = bytearray(b"M64+SAVE" + bytes(4) + b"a" * 32 + bytes(0x1004000))
        struct.pack_into("<I", plus, 0x1BC + 0x308, 0xB0000000)
        sibling.write_bytes(gzip.compress(plus))
        status, _, data = request("/api/mupen-st/demo")
        self.assertEqual(status, 200, data[:200])
        self.assertEqual(gzip.decompress(data)[:32], b"a" * 32)
        # Native pairs with misleading power-on headers belong to downloads
        # only; they must never become WASM viewer launch states.
        write_movie(movie, 80)
        sibling.write_bytes(rr)
        with patch.object(dashboard, "DEMO_SCAN_SOURCES", [("W6", str(self.root / "*.m64"))]):
            demo, = dashboard._scan_m64_demos()
        self.assertTrue(demo["native_pair"])
        self.assertFalse(demo["playable"])
        self.assertNotIn("paired_st", demo)
        self.assertEqual(request("/api/mupen-m64/" + demo["token"])[2][28:30], b"\x01\0")
        self.assertEqual(request("/api/mupen-st/" + demo["token"])[2], rr)

    def test_mupen_invalid_requests_and_failed_exports(self):
        movie, request = self.mupen_client()
        raw = movie.read_bytes()
        url = "/api/mupen-export"
        run = self.enterContext(patch.object(dashboard.subprocess, "run"))
        self.enterContext(patch.object(dashboard, "_scan_m64_demos"))
        self.enterContext(patch.object(dashboard, "_discover_agents"))
        for route, body, status in (
            ("/api/mupen-st/%2e%2e%2fdemo", None, 400),
            ("/api/mupen-m64/unknown", None, 404),
            ("/api/mupen-m64/demo?frame=81", None, 400),
            (url + "?rom=../../jp", raw, 400), (url + "?format=bad", raw, 400),
            (url + "?frame=-1", raw, 400), (url + "?frame=1&frame=2", raw, 400),
            (url, b"fake", 400), (url, raw[:-4], 400), (url, raw[:-1], 400),
        ):
            with self.subTest(route=route):
                code, _, data = request(route, body)
                self.assertEqual(code, status)
                self.assertIn("error", json.loads(data))
        self.assertEqual(request(url, b"", {"Content-Length": str(16 * 1024**2 + 1)})[0], 413)
        self.assertEqual(request(url, b"", {"Transfer-Encoding": "chunked"})[0], 400)
        run.assert_not_called()
        for error, status in ((dashboard.subprocess.TimeoutExpired("make-st", 180), 504),
                              (dashboard.subprocess.CalledProcessError(1, "private path"), 500)):
            run.side_effect = error
            code, _, data = request(url, raw)
            self.assertEqual(code, status)
            self.assertIn("error", json.loads(data))
            self.assertNotIn(b"private path", data)
            self.assertFalse(list((self.root / "mupen-rr-v1").iterdir()))

    def test_mupen_links_leave_instant_watch_portable(self):
        html = dashboard.INDEX_HTML
        for button, ext in (("dl-btn", "m64"), ("dl-st-btn", "st")):
            self.assertIn(f"$('{button}').href = '/api/mupen-{ext}/'+download", html)
        self.assertIn("encodeURIComponent(d.token)+'?frame='+(d.paired_st ? 0 : start)", html)
        self.assertIn("'/api/st-for/'+encodeURIComponent(d.token)", html)

    def test_reused_socket_and_close_serve_exact_live_bytes(self):
        movie = self.root / "demo.m64"
        write_movie(movie, 125000)
        state = self.root / "demo.st"
        state.write_bytes(portable())
        dashboard._m64_registry["demo"] = movie
        dashboard._st_registry["snap"] = state
        self.enterContext(patch.object(dashboard, "_ensure_portable_st", return_value=state))
        server = self.serve()
        conn = HTTPConnection(*server.server_address, timeout=5)
        self.addCleanup(conn.close)
        conn.connect()
        sock = conn.sock
        for url, expected, status in (
            ("/st/snap", state.read_bytes(), 200),
            ("/m64/demo", movie.read_bytes(), 200),
            ("/api/st-for/demo?frame=25", state.read_bytes(), 200),
            ("/api/st-for/demo?frame=bad", b"Invalid frame", 400),
            ("/api/log/unknown", b"Unknown agent", 404),
        ):
            with self.subTest(url=url):
                conn.request("GET", url)
                res = conn.getresponse()
                self.assertEqual(res.status, status)
                self.assertFalse(res.will_close)
                self.assertEqual(res.getheader("Cache-Control"), "no-store, no-cache, must-revalidate")
                self.assertIsNone(res.getheader("Transfer-Encoding"))
                self.assertEqual(res.getheader("Content-Length"), str(len(expected)))
                self.assertEqual(res.read(), expected)
                self.assertIs(conn.sock, sock)
        state.unlink()
        conn.request("GET", "/st/snap")
        res = conn.getresponse()
        self.assertEqual((res.status, res.read()), (404, b"Savestate not found"))
        # A replacement with a different size must not reuse the old length.
        write_movie(movie, 130001)
        expected = movie.read_bytes()
        conn.request("GET", "/m64/demo", headers={"Connection": "close"})
        res = conn.getresponse()
        self.assertTrue(res.will_close)
        self.assertEqual(res.getheader("Content-Length"), str(len(expected)))
        self.assertEqual(res.read(), expected)
        self.assertIsNone(conn.sock)

    def test_interrupted_write_is_logged_and_never_reused(self):
        handler = object.__new__(dashboard.DashboardHandler)
        handler.request_version = "HTTP/1.1"
        handler.requestline = "GET /m64/demo HTTP/1.1"
        handler.command = "GET"
        handler.path = "/m64/demo"
        handler.connection = Mock()
        handler.close_connection = False
        handler.wfile = Mock()
        handler.wfile.write.side_effect = [None, BrokenPipeError("client dropped")]
        with self.assertLogs(level="WARNING") as logs:
            handler._send_bytes(b"data", "application/octet-stream")
        self.assertIn("/m64/demo (4 bytes)", logs.output[0])
        self.assertTrue(handler.close_connection)
        self.assertEqual(handler.connection.settimeout.call_args_list[0].args, (None,))

    def test_short_movie_stream_closes_connection_after_headers(self):
        movie = self.root / "live.m64"
        write_movie(movie, 1000)
        handler = object.__new__(dashboard.DashboardHandler)
        handler.request_version = "HTTP/1.1"
        handler.requestline = "GET /api/pads-for/demo?frame=750 HTTP/1.1"
        handler.command = "GET"
        handler.path = "/api/pads-for/demo?frame=750"
        handler.connection = Mock()
        handler.connection.sendfile.return_value = 999
        handler.close_connection = False
        handler.wfile = Mock()
        with movie.open("rb") as stream, self.assertLogs(level="WARNING"):
            stream.seek(4024)
            handler._send_bytes(stream, "application/octet-stream", count=1000)
            handler.connection.sendfile.assert_called_once_with(stream, offset=4024, count=1000)
        self.assertTrue(handler.close_connection)

    def test_live_worktrees_and_cli_arguments(self):
        expected = {
            "w6_opus_hoverpin_c5c6": "Opus-HoverPin-C5C6",
            "w6_opus_c4_orbit": "Opus-OrbitLadder",
            "w6_out/gpu_drypocket": "Opus-Seam1-PreTilt",
        }
        for pid, (folder, label) in enumerate(expected.items(), 10):
            cwd = "/tmp/" + folder
            self.process(pid, ["/bin/claude", "-p", "--model", "opus"], cwd)
            project = dashboard.CLAUDE_PROJECTS / cwd.replace("/", "-").replace("_", "-")
            self.events(project / "quiet.jsonl", [{"type": "assistant", "message": {"content": label}}], 30_000)
        for pid, argv in enumerate((["claude"], ["claude", "say -p"], ["codex"], ["codex", "app-server"],
                                    ["opencode"], ["opencode", "serve"], ["sh", "-c", "codex exec"],
                                    ["env", "claude", "-p"], []), 20):
            self.process(pid, argv)
        self.process(30, ["claude", "--model=sonnet", "-p"], "/tmp/w6_new_project")
        self.process(31, ["claude", "-p"], "/tmp/w6_new_project")
        # A stale JSONL is live while the PID is busy. Two processes in one cwd stay distinct.
        cards = dashboard._read_agents()
        self.assertEqual(len(cards), 5)  # Historical wins must not pad the live count.
        live = [c for c in cards if c["status"] == "running"]
        self.assertEqual([a["name"] for a in live[:3]], list(expected.values()))
        self.assertEqual([a["model"] for a in live], ["opus"] * 3 + ["sonnet", "claude"])
        self.assertTrue(all(a["worker"] == "claude" for a in live))
        for a in live[:3]:
            self.assertEqual(a["tail"], ["[assistant] " + a["name"]])
        self.assertEqual(len({a["id"] for a in live}), 5)

    def test_six_live_astra_opus_before_three_idle_neons_in_every_snapshot(self):
        self.enterContext(patch.object(dashboard, "_read_system_metrics", return_value={}))
        self.enterContext(patch.object(dashboard, "DEMO_SCAN_SOURCES", []))
        jobs = {
            "pareto_bully": "Astra-ParetoBullySpeed",
            "bitfs_polefix": "Astra-BitFS-PoleFix",
            "reverse_v2": "Astra-ReverseDirectives-v2",
            "slbb_directive": "Astra-SLBB-ChargeDirective",
        }
        for pid, (folder, role) in enumerate(jobs.items(), 10):
            cwd = "/tmp/w6_astra_" + folder
            log = self.root / ("astra_" + folder + ".log")
            log.touch()
            proc = self.process(pid, ["codex", "exec", "-m", "gpt-6.3-astra"], cwd, log)
            rollout = self.rollout(folder, f"You are **{role}**, private details", cwd=cwd, age=300)
            (proc / "fd/4").symlink_to(rollout)
        for pid in (20, 21):
            self.process(pid, ["claude", "-p", "--model", "opus"], f"/tmp/w6_opus_job_{pid}")
        for n in range(3):
            self.neon(str(n), f"You are **Neon-{n}**", age=130+n)

        server = self.serve()
        conn = HTTPConnection(*server.server_address, timeout=5)
        self.addCleanup(conn.close)
        for route in ("/api/state", "/api/status", "/api/agents"):
            with self.subTest(route=route):
                conn.request("GET", route)
                response = conn.getresponse()
                self.assertEqual(response.status, 200)
                data = json.loads(response.read())
                self.assertEqual(data["agent_counts"], {"active": 6, "total": 9})
                cards = data["agents"]
                self.assertEqual(len({a["id"] for a in cards}), 9)
                self.assertEqual([a["status"] for a in cards], ["running"] * 6 + ["idle"] * 3)
                self.assertEqual({a["name"] for a in cards[:6]}, {*jobs.values(), "Opus-Job-20", "Opus-Job-21"})
                self.assertEqual([a["name"] for a in cards[6:]], ["Neon-0", "Neon-1", "Neon-2"])

    def test_codex_names_before_rollout_and_disambiguation_in_shared_cwd(self):
        log = self.root / "stdout.log"
        log.touch()
        self.process(1, ["codex", "exec", "You are **Astra-Dashboard-Pass12**, private task"], log=log)
        self.process(2, ["codex", "exec", "You are **Astra**"], "/tmp/w6_astra_bitfs_polefix/venturi", log)
        for pid in (3, 4):
            self.process(pid, ["codex", "exec"], "/tmp/w6_astra_shared", log)
        cards = dashboard._read_agents()
        self.assertEqual([a["name"] for a in cards],
                         ["Astra-Dashboard-Pass12", "Astra-BitFS-PoleFix", "Astra-Shared · 3", "Astra-Shared · 4"])
        self.assertEqual(len({a["id"] for a in cards}), 4)
        self.assertNotIn("private", json.dumps(cards))

    def test_shared_cwd_matches_named_launchers_to_their_own_rollouts(self):
        log = self.root / "stdout.log"
        log.write_text("user\nYou are **Astra-First**, private instructions\ncodex\nStarting\n")
        self.process(1, ["codex", "exec"], log=log)
        self.process(2, ["codex", "exec", "You are **Astra-Second**"])
        first, second = dashboard._read_agents()
        self.assertEqual((first["name"], first["tail"]), ("Astra-First", ["Starting"]))
        self.assertEqual(second["name"], "Astra-Second")
        # The later PID writes most recently. A greedy cwd match swaps these logs.
        for index, name in enumerate(("First", "Second")):
            self.rollout(name, f"You are **Astra-{name}**", [
                {"type": "event_msg", "payload": {"type": "agent_message", "message": name}},
            ], age=20-index)
        cards = dashboard._read_agents()
        self.assertEqual([(a["id"], a["name"], a["tail"]) for a in cards], [
            ("codex-1", "Astra-First", ["[assistant] First"]),
            ("codex-2", "Astra-Second", ["[assistant] Second"]),
        ])

    def test_stopped_process_follows_live_opus_even_with_fresh_log(self):
        stopped = self.process(1, ["codex", "exec"], "/tmp/w6_astra_old")
        (stopped / "status").write_text("State:\tT (stopped)\n")
        self.rollout("old", "You are **Astra-Old**", cwd="/tmp/w6_astra_old")
        self.process(2, ["claude", "-p", "--model", "opus"])
        self.events(dashboard.CLAUDE_PROJECTS / "-tmp-w6-workspace" / "new.jsonl", [
            {"type": "user", "message": {"content": "You are **Opus-LongCharge**, private"}},
        ])
        cards = dashboard._read_agents()
        self.assertEqual([(a["name"], a["status"]) for a in cards],
                         [("Opus-LongCharge", "running"), ("Astra-Old", "stopped")])

    def test_all_live_neons_and_recent_codex_history_survive_large_roster(self):
        for n in range(5):
            self.neon(f"live-{n}", f"You are **Neon-{n}**", age=n)
            self.process(n, ["opencode", "run"], f"/tmp/w6_project_{n}")
        for n in range(10):
            self.rollout(f"job-{n}", f"You are **Astra-{n}**", age=500+n)
        self.rollout("earlier", "You are **Astra-0**", age=1000)
        cards = dashboard._read_agents()
        self.assertEqual([a["status"] for a in cards], ["running"] * 10 + ["done"] * 10)
        self.assertEqual([a["name"] for a in cards[10:]], [f"Astra-{n}" for n in range(10)])
        self.assertTrue(cards[10]["id"].endswith("job-0"))

    def test_uncapped_workers_and_no_fallback_for_full_grid(self):
        for pid in range(9):
            self.process(pid, ["opencode", "run"], f"/tmp/w6_project_{pid}")
        cards = dashboard._read_agents()
        self.assertEqual(len(cards), 9)
        self.assertTrue(all(c["status"] == "running" for c in cards))

    def test_opencode_run_stdout_and_json_events(self):
        log = self.root / "opencode_fresh_task.log"
        self.events(log, [
            {"type": "text", "timestamp": 1_700_000_000_000, "part": {"text": "Investigating"}},
            {"type": "tool_use", "part": {"tool": "bash", "state": {"input": {"command": "date"},
                                                                      "output": "PASS"}}},
        ])
        self.process(4, ["/bin/opencode", "run", "-m", "provider/model", "--format", "json"], log=log)
        self.process(5, ["opencode", "run", "check status"], log=self.root / "missing.log")
        plain = self.root / "quick.log"
        plain.write_text("\x1b[32mhello\x1b[0m\n")
        self.process(6, ["opencode", "run"], log=plain)
        workers = {a["id"]: a for a in dashboard._read_agents()}
        a = workers["opencode-4"]
        self.assertEqual((a["worker"], a["model"], a["name"]), ("opencode", "provider/model", "OpenCode-Fresh-Task"))
        self.assertEqual(a["tail"], ["22:13:20 [assistant] Investigating", "[tool] bash date", "[result] PASS"])
        self.assertEqual(workers["opencode-5"]["tail"], [])
        self.assertEqual(workers["opencode-6"]["tail"], ["hello"])

    def test_claude_session_rotation_and_log_fallback_on_both_endpoints(self):
        project = dashboard.CLAUDE_PROJECTS / "-tmp-w6-workspace"
        log = self.root / "worker.log"
        log.write_text("launcher output\n")
        proc = self.process(11, ["claude", "-p", "--model", "opus"], log=log)
        self.enterContext(patch.object(dashboard, "WAVE6_WINNERS", ()))
        self.enterContext(patch.object(dashboard, "_read_system_metrics", return_value={}))
        self.enterContext(patch.object(dashboard, "DEMO_SCAN_SOURCES", []))
        server = self.serve()
        conn = HTTPConnection(*server.server_address, timeout=5)
        self.addCleanup(conn.close)

        def get(path):
            conn.request("GET", path)
            res = conn.getresponse()
            self.assertEqual(res.status, 200)
            return res.read().decode()

        def check(source, lines):
            card, = json.loads(get("/api/state"))["agents"]
            self.assertEqual((card["status"], card["log_bytes"]), ("running", source.stat().st_size))
            self.assertEqual(card["tail"], lines[-25:])
            self.assertEqual(get("/api/log/" + card["id"]).splitlines(), lines[-250:])

        check(log, ["launcher output"])
        project.mkdir(parents=True)
        old = project / "z.jsonl"
        old.write_text('{"type":"assistant","message":{"content":"Previous"}}\n')
        os.utime(old, (1, 1))
        check(old, ["[assistant] Previous"])
        current = project / "a.jsonl"
        current.write_text('{"type":"user","message":{"content":"private"}}\n')
        check(log, ["launcher output"])
        events = [
            {"type": "assistant", "message": {"content": [
                {"type": "thinking", "thinking": "private"}, {"type": "text", "text": "Checking"},
                {"type": "tool_use", "name": "Bash", "input": {"command": "date -u"}}]}},
            {"type": "user", "message": {"content": [{"type": "tool_result", "content": "PASS"}]}},
        ]
        with current.open("a") as f:
            for event in events:
                f.write(json.dumps(event) + "\n")
            f.write('{"type":')
        (project / "linked.jsonl").symlink_to(old)
        (project / "subagents").mkdir()
        (project / "subagents" / "child.jsonl").write_text(old.read_text())
        check(current, ["[assistant] Checking", "[tool] Bash date -u", "[result] PASS"])
        lines = [str(i) for i in range(270)]
        old.write_text(json.dumps({"type": "assistant", "message": {"content": "\n".join(lines)}}))
        os.utime(current, (2, 2))
        check(old, ["[assistant] " + line for line in lines])
        current.unlink()
        old.unlink()
        check(log, ["launcher output"])
        (proc / "cmdline").unlink()
        self.assertEqual(json.loads(get("/api/state"))["agents"], [])

    def test_codex_exec_matches_rollouts_once_even_in_shared_cwd(self):
        a = self.rollout("aaaaaaaa", "You are **Astra-Dashboard (Pass #11)**.", [
            {"type": "response_item", "payload": {"type": "reasoning", "summary": "private"}},
            {"type": "response_item", "timestamp": "2026-12-17T01:02:03.001Z", "payload": {
                "type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "Checking"}]}},
            {"type": "response_item", "payload": {"type": "function_call", "name": "shell",
                "arguments": json.dumps({"cmd": "date -u", "other": "private"})}},
            {"type": "response_item", "payload": {"type": "function_call_output",
                "output": "Process exited with code 0\nOutput:\n" + ("huge\n" * 18000)}},
            {"type": "response_item", "payload": {"type": "custom_tool_call", "name": "exec",
                "input": 'await tools.exec_command({cmd: "pwd"})'}},
            {"type": "response_item", "payload": {"type": "custom_tool_call_output",
                "output": [{"type": "input_text", "text": "Output:\nPASS"}]}},
        ], age=300)
        self.rollout("bbbbbbbb", "You are **Astra-GPU-Rim**.", [
            {"type": "event_msg", "payload": {"type": "agent_message", "message": "GPU update"}},
        ])
        log = self.root / "astra_dash_v11.log"
        log.write_text("launcher output")
        self.process(13, ["node", "/cli/codex.js", "exec"], log=log)
        proc = self.process(14, ["codex", "exec", "-m", "gpt-6.3-astra"], log=log, parent=13)
        (proc / "fd/9").symlink_to(a)
        other = self.root / "astra_gpu_speed.log"
        other.write_text("session id: bbbbbbbb\n")
        self.process(15, ["codex", "exec", "-m", "gpt-custom"], log=other)
        cards = [a for a in dashboard._read_agents() if a["status"] == "running"]
        self.assertEqual(len(cards), 2)
        self.assertEqual({a["id"] for a in cards}, {"codex-14", "codex-15"})
        front = next(c for c in cards if c["id"] == "codex-14")
        self.assertEqual((front["name"], front["model"]), ("Astra-Dashboard-v11", "gpt-6.3-astra"))
        self.assertEqual(front["tail"], ["01:02:03 [assistant] Checking", "[tool] shell date -u",
                                        "[result] OK · 18,000 lines", "[tool] exec pwd", "[result] PASS"])
        gpu = next(c for c in cards if c["id"] == "codex-15")
        self.assertEqual((gpu["name"], gpu["model"]), ("Astra-GPU-Speed", "gpt-custom"))
        self.assertEqual(gpu["tail"], ["[assistant] GPU update"])

    def test_codex_session_only_recent_completed_and_initial_stdout(self):
        self.enterContext(patch.object(dashboard, "WAVE6_WINNERS", ()))
        self.rollout("stale", "You are **Astra-Old**", age=21601)
        self.rollout("live", "You are **Astra-Dashboard (Pass #11)** checking...", age=30)
        done = [{"type": "event_msg", "payload": {"type": "task_complete"}}]
        self.rollout("recent", "You are **Astra-GPU-DryPocket** running", done, age=10)
        self.rollout("prior", "You are **Astra-GPU-DryPocket** running", done, age=400)
        self.rollout("fallback", "Please review", cwd="/tmp/w6_astra_new_job", age=2000)
        cards = dashboard._read_agents()
        self.assertEqual([(a["name"], a["status"]) for a in cards], [
            ("Astra-Dashboard", "running"), ("Astra-GPU-DryPocket", "done"), ("Astra-New-Job", "done")])
        self.assertTrue(cards[1]["id"].endswith("recent"))
        self.process(7, ["codex", "exec"])
        cards = dashboard._read_agents()
        self.assertEqual(len(cards), 3)
        self.assertEqual((cards[0]["id"], cards[0]["name"]), ("codex-7", "Astra-Dashboard"))
        log = self.root / "astra_new_worker.log"
        log.write_text("user\nprivate\ncodex\nStarting\n" + json.dumps({"unknown": "x"*2000})
                       + "\nusage limit reached\n")
        self.process(8, ["codex", "exec", "--model=gpt-6.3-astra"], "/another", log)
        card = next(c for c in dashboard._read_agents() if c["id"] == "codex-8")
        self.assertEqual((card["tail"], card["status"], card["flagged"]),
                         (["Starting", "usage limit reached"], "running", False))

    def test_neon_boundaries_subagents_and_concise_events(self):
        self.enterContext(patch.object(dashboard, "WAVE6_WINNERS", ()))
        clock = self.enterContext(patch.object(time, "time", return_value=1_800_000_000))
        self.neon("coordinator", "Status update?\nprivate", 120, [
            {"type": "PLANNER_RESPONSE", "created_at": "2026-12-18T11:11:12Z", "thinking": "private",
             "content": "Checking", "toolCalls": [{"name": "run_command", "args": {"toolSummary": '"Check frames"'}}]},
            {"type": "GENERIC", "exit_code": 0, "content": "Command output:\nPASS 100f"},
            {"type": "GENERIC", "content": "Created At: 11:11:15\nCompleted At: 11:11:16\nApplied 1 edit"},
            {"type": "CHECKPOINT", "content": "private"},
        ])
        self.neon("worker", "You are **Neon-GPU-Runner** working here.", 121)
        self.neon("boundary", "You are **DeepSeek-Neon31-Stitcher** continuing", 21600)
        self.neon("stale", "You are **Neon-Expired**", 21601)
        cards = dashboard._read_agents()
        self.assertEqual([(a["name"], a["status"]) for a in cards],
                         [("Neon-Coordinator", "running"), ("Neon-GPU-Runner", "idle"),
                          ("DeepSeek-Neon31-Stitcher", "idle")])
        self.assertEqual(cards[0]["tail"], ["11:11:11 [user] Status update?", "11:11:12 [assistant] Checking",
                                            "11:11:12 [tool] run_command Check frames",
                                            "[result] PASS 100f", "[result] Applied 1 edit"])
        self.neon("newer", "You are **Neon-Fresh**", 5)
        self.assertEqual([a["name"] for a in dashboard._read_agents()],
                         ["Neon-Fresh", "Neon-Coordinator", "Neon-GPU-Runner", "DeepSeek-Neon31-Stitcher"])
        clock.return_value += 1
        self.assertEqual([a["status"] for a in dashboard._read_agents()], ["running", "idle", "idle"])

    def test_codex_json_stdout_and_incomplete_rollout(self):
        self.enterContext(patch.object(dashboard, "WAVE6_WINNERS", ()))
        log = self.events(self.root / "astra_gpu_recovery.log", [
            {"type": "item.started", "item": {"type": "command_execution", "command": "date -u"}},
            {"type": "item.completed", "item": {"type": "command_execution", "exit_code": 1,
                                                "aggregated_output": "check failed"}},
            {"type": "item.completed", "item": {"type": "reasoning", "text": "private"}},
            {"type": "item.completed", "item": {"type": "agent_message", "text": "Retrying"}},
        ])
        proc = self.process(19, ["codex", "exec", "--json", "-m", "gpt-6.3-astra"], log=log)
        partial = dashboard.CODEX_SESSIONS / "2026/12/18/rollout-partial.jsonl"
        partial.parent.mkdir(parents=True)
        partial.write_text('{"type":"session_meta",')
        card, = dashboard._read_agents()
        self.assertEqual(card["name"], "Astra-GPU-Recovery")
        self.assertEqual(card["tail"], ["[tool] shell date -u", "[result] ERROR exit 1 · check failed",
                                        "[assistant] Retrying"])
        self.assertEqual(card["status"], "running")
        (proc / "cmdline").write_bytes(b"codex\0app-server\0")
        self.assertEqual(dashboard._read_agents(), [])

    def test_merged_neon_conversation_does_not_reappear_as_static_winner(self):
        aid, _, _, _, conversation = dashboard.WAVE6_WINNERS[0]
        self.neon(conversation, "Review latest results", 35)
        cards = dashboard._read_agents()
        self.assertEqual(cards[0]["status"], "running")
        self.assertEqual(cards[0]["id"], "neon-" + conversation)
        self.assertNotIn(aid, [a["id"] for a in cards])
        self.assertEqual(len(cards), 1)

    def test_all_live_providers_precede_recent_without_archived_fillers(self):
        self.process(10, ["claude", "-p", "--model", "opus"])
        self.process(11, ["opencode", "run"])
        self.neon("primary", "Review the latest results", 10)
        self.rollout("live", "You are **Astra-Dashboard**", age=20)
        self.rollout("previous", "You are **Astra-Previous**", age=245)
        self.neon("last", "You are **Neon-Prior**", 300)
        cards = dashboard._read_agents()
        self.assertEqual(len(cards), 6)
        self.assertEqual({a["worker"] for a in cards[:4]}, set(dashboard.PROVIDERS))
        self.assertEqual([a["status"] for a in cards], ["running"] * 4 + ["done", "idle"])
        self.assertEqual([a["name"] for a in cards[-2:]], ["Astra-Previous", "Neon-Prior"])

    def test_completed_winners_supersede_stale_flags_and_reused_worktrees(self):
        log = self.root / "worker.log"
        log.write_text("ERROR: flagged for possible cybersecurity risk\ntokens used\n530,192")
        winners = dashboard._discover_agents()
        self.assertEqual(len(winners), len(dashboard.WAVE6_WINNERS))
        winners[-1]["log"] = log
        dashboard._git_worktree_info.return_value = {"commits": ["2b98d0c v6 lenses"], "dirty": [], "new_commit_count": 1}
        with patch.object(dashboard, "_discover_agents", return_value=winners):
            cards = dashboard._read_agents()
            for card in cards:
                self.assertEqual((card["status"], card["flagged"]), ("done", False))
                self.assertRegex(card["tail"][0], r"^(Merged|Completed) ")
            self.assertEqual(cards[-1]["tail"], ["Merged 2b98d0c v6 lenses"])
            self.assertIn("flagged", dashboard._agent_log(winners[-1], 250)[0][0])
        self.process(42, ["codex", "exec"], winners[0]["worktree"])
        self.assertNotIn(winners[0]["id"], [a["id"] for a in dashboard._discover_agents()])

    def test_usage_limit_is_distinct_from_completion(self):
        log = self.root / "worker.log"
        agent = {"worker": "codex", "log": str(log)}
        log.write_text("Error: Workspace usage limit reached. Model use is paused until the limit resets.")
        self.assertEqual(dashboard._agent_log(agent, 24)[-1], "limited")
        log.write_text("Error: limit is used up. Add balance at https://opencode.ai/console/org_private/billing?credits=1")
        lines, _, _, status = dashboard._agent_log(agent, 24)
        self.assertEqual(status, "limited")
        self.assertNotIn("org_private", lines[-1])

    def test_spot_meter_excludes_stopped_and_on_demand_vms(self):
        def vm(machine="n2-highcpu-32", status="RUNNING", model="SPOT"):
            return {"machineType": "machineTypes/" + machine, "status": status,
                    "scheduling": {"provisioningModel": model}}

        fleet = dashboard._spot_fleet([vm(), vm(), vm("c2d-highcpu-32"), vm("c2d-highcpu-32"),
                                       vm(status="TERMINATED"), vm(model="STANDARD"), vm(status="STAGING")])
        self.assertEqual(len(fleet["vms"]), 4)
        self.assertEqual(fleet["total_vcpus"], 128)
        self.assertAlmostEqual(fleet["est_usd_hr"], 1.216)
        self.assertEqual(dashboard._spot_fleet([]), {"vms": [], "total_vcpus": 0, "est_usd_hr": 0})

    def test_latest_replay_uses_each_workers_workspace_before_track_and_global(self):
        self.use_w6_sources()
        self.enterContext(patch.object(dashboard, "_read_system_metrics", return_value={}))
        self.events(dashboard.AGY_BRAIN / "sub/.system_generated/logs/transcript.jsonl", [{
            "type": "SYSTEM_MESSAGE",
            "content": "Read /tmp/w6_out/other/. Work in `/tmp/w6_out/neon_pss_closer/`.",
        }])
        self.events(dashboard.AGY_BRAIN / "role-only/.system_generated/logs/transcript.jsonl", [{
            "type": "SYSTEM_MESSAGE", "content": "<SYSTEM_MESSAGE>\nYou are **PSS-Closer**",
        }])
        self.neon("waiting", "You are **Neon-BitFS-Final-Lift**")
        self.neon("coordinator", "Update?")
        self.process(4, ["codex", "exec", "You are Astra-Stage0-9500"], "/tmp/w6_out/astra_stage0_6800")
        self.process(5, ["claude", "-p", "You are Opus-PSS-Builder"], "/tmp/w6_out")
        log = self.root / "astra_pss_logs.log"
        log.touch()
        self.process(6, ["codex", "exec"], "/tmp/w6_out", log)
        paths = ["neon_pss_closer/link1/first.m64", "neon_pss_closer/link2/newest.m64",
                 "astra_stage0_6800/wins/bitfs.m64", "claude_pss_builder/project/export.m64",
                 "astra_pss_logs/candidates/result.m64", "bitfs_frame0_milestones/latest_bitfs.m64",
                 "other/global.m64"]
        for i, name in enumerate(paths):
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            write_movie(path, 6000, last_input=i)
            os.utime(path, (100 + i,) * 2)
        server = self.serve()
        conn = HTTPConnection(*server.server_address, timeout=5)
        self.addCleanup(conn.close)
        conn.request("GET", "/api/state")
        response = conn.getresponse()
        self.assertEqual(response.status, 200)
        cards = {a["id"]: a for a in json.loads(response.read())["agents"]}
        expected = {"neon-sub": 1, "neon-role-only": 1, "codex-4": 2, "claude-5": 3, "codex-6": 4,
                    "neon-waiting": 5, "neon-coordinator": 6}
        self.assertEqual(cards.keys(), expected.keys())
        for aid, i in expected.items():
            with self.subTest(agent=aid):
                card = cards[aid]
                latest = card["latest_replay"]
                self.assertEqual(latest["path"], str(self.root / paths[i]))
                self.assertEqual(latest["mtime"], 100 + i)
                self.assertEqual(card["demos"][0]["token"], latest["token"])
                self.assertNotIn("_log_stem", card)
                params = latest["viewer_params"]
                self.assertEqual(params["m64"], "/m64/" + latest["token"])
                self.assertEqual(params["version"], latest["rom"])
                self.assertEqual(params["start"], latest["start"])
                self.assertEqual(params.get("obj"), "27" if i in (2, 5) else None)
                conn.request("GET", params["m64"])
                self.assertEqual(conn.getresponse().read(), (self.root / paths[i]).read_bytes())

    def test_latest_preserves_newest_copy_and_ignores_partial_writes(self):
        self.use_w6_sources()
        self.enterContext(patch.object(dashboard, "W6_ROOT", self.root))
        canonical = self.root / "opus_slbb_longcharge/frame0_published.m64"
        own = self.root / "astra_stage0/wins/own.m64"
        canonical.parent.mkdir()
        own.parent.mkdir(parents=True)
        write_movie(canonical, 7000)
        own.write_bytes(canonical.read_bytes())
        pending = own.with_name("pending.m64")
        pending.write_bytes(own.read_bytes()[:-4])
        for i, path in enumerate((canonical, own, pending)):
            os.utime(path, (101 + i,) * 2)
        agents = [{"worktree": str(own.parent.parent)}]
        gallery = dashboard._scan_m64_demos(agents)
        self.assertEqual([d["name"] for d in gallery if d["playable"]], [canonical.name])
        latest = agents[0]["latest_replay"]
        self.assertEqual((latest["matched_by"], latest["name"]), ("workspace", own.name))
        self.assertEqual(latest["viewer_params"]["state"], "/api/st-for/" + latest["token"] + "?frame=6750")
        write_movie(pending, 7000, last_input=1)
        dashboard._scan_m64_demos(agents)
        self.assertEqual(agents[0]["latest_replay"]["name"], pending.name)

    def test_latest_prefers_movie_time_over_series_rank_and_state_touch(self):
        self.use_w6_sources()
        self.enterContext(patch.object(dashboard, "W6_ROOT", self.root))
        folder = self.root / "neon_pss_closer"
        folder.mkdir()
        best, newest = (folder / name for name in ("run_200fv.m64", "run_100fv.m64"))
        for i, movie in enumerate((best, newest)):
            write_movie(movie, 100, power_on=False, last_input=i)
            movie.with_suffix(".st").write_bytes(portable())
            os.utime(movie, (120 + i,) * 2)
        os.utime(best.with_suffix(".st"), (300, 300))
        agents = [{"worktree": str(folder)}]
        demos = dashboard._scan_m64_demos(agents)
        self.assertEqual([d["name"] for d in demos if d["group"] != dashboard.SCRATCH_GROUP], [best.name])
        latest = agents[0]["latest_replay"]
        self.assertEqual(latest["name"], newest.name)
        self.assertEqual(latest["viewer_params"]["state"], latest["paired_st"])
        self.assertNotIn("obj", latest["viewer_params"])

    def test_latest_external_worktree_and_no_playable_movies(self):
        self.enterContext(patch.object(dashboard, "DEMO_SCAN_SOURCES", []))
        workspace = self.root / "w6_astra_pss"
        movie = workspace / "project/results/sub/job.m64"
        movie.parent.mkdir(parents=True)
        agents = [{"worktree": str(workspace / "venturi")}]
        dashboard._scan_m64_demos(agents)
        self.assertIsNone(agents[0]["latest_replay"])
        write_movie(movie, 6000)
        dashboard._scan_m64_demos(agents)
        latest = agents[0]["latest_replay"]
        self.assertEqual(dashboard._m64_registry[latest["token"]], movie)
        self.assertNotIn("obj", latest["viewer_params"])
        wr = self.root / "us120_candidate.m64"
        write_movie(wr, 6000)
        self.assertNotEqual(dashboard._parse_m64_header(wr)["track"], "bitfs")

    def test_bitfs_start_frames(self):
        movie = self.root / "bitfs.m64"
        for frames, start in ((6, 0), (3100, 0), (3101, 3100), (5000, 3100),
                              (5001, 4751), (6950, 6700), (29758, 29508), (33405, 33155)):
            with self.subTest(frames=frames):
                write_movie(movie, frames)
                self.assertEqual(dashboard._parse_m64_header(movie)["start"], start)
        write_movie(movie, 7000, power_on=False)
        self.assertEqual(dashboard._parse_m64_header(movie)["start"], 0)
        other = self.root / "other.m64"
        write_movie(other, 7000)
        self.assertEqual(dashboard._parse_m64_header(other)["start"], 0)

    def test_long_replay_starts_and_absolute_pad_offsets(self):
        # Sparse synthetic movies exercise large offsets without large test fixtures.
        movie = self.root / "bitfs.m64"
        dashboard._m64_registry["demo"] = movie
        state = self.root / "cached.st"
        state.write_bytes(portable())
        export = self.enterContext(patch.object(dashboard, "_ensure_portable_st", return_value=state))
        server = self.serve()
        conn = HTTPConnection(*server.server_address, timeout=5)
        self.addCleanup(conn.close)

        def get(route, frame):
            conn.request("GET", f"/api/{route}/demo?frame={frame}")
            res = conn.getresponse()
            return res.status, res.read()

        for frames in (23_346_885, 60_000_000, 100_000_000, 200_000_250):
            with self.subTest(frames=frames):
                start = frames - 250
                write_movie(movie, 1)
                tail = b"\x80\x01\x7f\x80" + bytes(248 * 4) + b"\x40\x02\xff\x01"
                with movie.open("r+b") as f:
                    f.seek(0x18)
                    f.write(struct.pack("<I", frames))
                    f.seek(1024 + start * 4)
                    f.write(tail + b"padding!")
                info = dashboard._parse_m64_header(movie)
                self.assertEqual((info["start"], info["inputs"]), (start, frames))
                params = dashboard._viewer_params(dict(info, token="demo"))
                self.assertEqual(params["start"], start)
                self.assertEqual(params["state"], f"/api/st-for/demo?frame={start}")
                self.assertEqual(get("st-for", start), (200, portable()))
                export.assert_called_with(movie, start, "jp")
                self.assertEqual(get("pads-for", start), (200, tail))
                if frames <= dashboard.MAX_START_FRAME:
                    self.assertEqual(get("st-for", frames), (200, portable()))
                    self.assertEqual(get("pads-for", frames), (400, b"Invalid frame"))
                export.reset_mock()
                for invalid in (-1, "", "1.5", frames + 1, 200_000_001, 2**53):
                    for route in ("st-for", "pads-for"):
                        self.assertEqual(get(route, invalid), (400, b"Invalid frame"))
                export.assert_not_called()

    def test_work_files_are_excluded_before_gallery_and_picker_discovery(self):
        self.use_w6_sources()
        rejected = [
            *(f"astra_dry_seam1/{name}.m64" for name in ("v1-heart", "v3-heart", "v5-heart", "v3-dry9", "v5-dry9")),
            "opus_neon31_stitch/v12-other.m64", "opus_slbb_longcharge/ckpt/ck1.m64",
            "w10_inspect/dry7_exit3_f6603.m64", "other/w11_inspect/sub/frame0_test.m64",
            "live/demo_live.m64", "neon_seam1/heart-live/spot_c1.m64", "smoke/best.m64",
            "astra_reverse_v2/smoke-final/run/route.m64", "smoke-v4/frame0_cancel.m64",
            "opus_lowdry_c1c4/census/demo_probe.m64", "astra_reverse_directives/snapshots/frame0_old.m64",
            "astra_reverse_v2/dry7-brake/best.m64", "gpu_bitfs/data/diag_test.m64",
            "gcp/unreached/best.m64", "astra_dry_seam1/probe-heart-bump.m64",
            "opus_neon31_stitch/probe-fast-6162.m64",
        ]
        # Distinct, complete movies with playable states would otherwise appear
        # even if deduplication and the power-on check were already in place.
        for i, name in enumerate(rejected, 1):
            movie = self.root / name
            movie.parent.mkdir(parents=True, exist_ok=True)
            write_movie(movie, 300, last_input=i)
            movie.with_suffix(".st").write_bytes(portable())
        self.assertEqual(dashboard._scan_m64_demos(), [])
        self.assertEqual(dashboard._m64_registry, {})
        self.assertEqual(dashboard._st_registry, {})

        published = self.root / "funnel_demos/v3-published.m64"
        frontier = self.root / "v8_frontier_exports/v10-frontier.m64"
        for i, movie in enumerate((published, frontier)):
            movie.parent.mkdir()
            write_movie(movie, 400, last_input=i)
        published.with_suffix(".st").write_bytes(portable())
        demos = dashboard._scan_m64_demos()
        self.assertEqual([d["path"] for d in demos], [str(published), str(frontier)])
        self.assertEqual(demos[0]["group"], dashboard.FUNNEL_GROUP)

    def test_w6_work_rules_and_publication_folders_are_scoped_to_the_scan_root(self):
        root = self.root / "live/w6_out"
        earlier = self.root / "smoke-archive"
        self.enterContext(patch.object(dashboard, "DEMO_SCAN_SOURCES", [
            ("W6", str(root / "**/*.m64")), ("BitFS 0xA Earlier", str(earlier / "*.m64")),
        ]))
        exports = {
            root / "v8_frontier_exports/frame0_delivery.m64": dashboard.MILESTONE_GROUP,
            root / "astra_dry_seam1/v8_frontier_exports/frame0_other.m64": "W6",
            root / "other/funnel_demos/demo_working.m64": "W6",
            earlier / "v14-archived.m64": "BitFS 0xA Earlier",
        }
        for i, path in enumerate(exports):
            path.parent.mkdir(parents=True, exist_ok=True)
            write_movie(path, 45, last_input=i)
        demos = dashboard._scan_m64_demos()
        self.assertEqual({Path(d["path"]): d["group"] for d in demos}, exports)

    def test_sha256_prefers_canonical_exports_across_tabs_and_keeps_distinct_inputs(self):
        self.use_w6_sources()
        heart = "frame0_bitfs_0xa_heart_hp_f5960_jp.m64"
        originals = {
            "heart_hp_seed/" + heart: ["astra_dry_seam1/" + heart, "gcp/dry7/best.m64", "other/renamed.m64"],
            "opus_slbb_longcharge/frame0_bitfs_0xa_slbb_193fv_f41961_jp.m64": ["neon_seam1/drysq_c12.m64"],
            "opus_slbb_longcharge/frame0_bitfs_0xa_slbb_188fv_f36219_jp.m64": ["other/frame0_alias.m64"],
            "v8_frontier_exports/frame0_bitfs_0xa_drydeliver_f6054_jp.m64": ["gpu_drypocket/frame0_copy.m64"],
            "opus_inverse_tyler_seam1/frame0_heart_reenter_tyler0214_squishpose_jp.m64": ["astra_other/frame0_copy.m64"],
            "funnel_demos/demo_named.m64": ["opus_neon31_stitch/demo_working.m64"],
            "neon_seam1/spot_c12.m64": ["neon_seam1/spot_c13.m64"],
        }
        for i, (name, copies) in enumerate(originals.items()):
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            write_movie(path, 5960, last_input=i)
            if path.parent.name == "funnel_demos":
                path.with_suffix(".st").write_bytes(portable())
            for alias in copies:
                copy = self.root / alias
                copy.parent.mkdir(parents=True, exist_ok=True)
                copy.write_bytes(path.read_bytes())
                os.utime(copy, (time.time() + 3600,) * 2)
                if path.with_suffix(".st").exists():
                    copy.with_suffix(".st").write_bytes(portable())
        demos = dashboard._scan_m64_demos()
        self.assertCountEqual([d["path"] for d in demos], [str(self.root / name) for name in originals])
        self.assertEqual(len({hashlib.sha256(Path(d["path"]).read_bytes()).digest() for d in demos}), len(demos))
        self.assertEqual([d["name"] for d in demos if d["group"] == dashboard.SCRATCH_GROUP], ["spot_c12.m64"])
        self.assertEqual(demos[0]["group"], dashboard.FUNNEL_GROUP)
        self.assertEqual(dashboard._st_registry[demos[0]["paired_st"].split("/")[-1]],
                         self.root / "funnel_demos/demo_named.st")
        milestones = [d for d in demos if d["group"] in (dashboard.HEART_GROUP, dashboard.MILESTONE_GROUP)]
        self.assertEqual(len(milestones), 5)
        self.assertTrue(all(d["provenance"] == "frame0" and d["playable"] for d in milestones))
        paths = [str(p) for p in self.root.rglob("*.m64")]
        with patch.object(Path, "rglob", return_value=reversed(paths)):
            self.assertCountEqual(dashboard._scan_m64_demos(), demos)

        # Replacing a copied movie in place must take effect on the next poll.
        changed = self.root / "other/renamed.m64"
        write_movie(changed, 5960, last_input=255)
        self.assertIn(str(changed), [d["path"] for d in dashboard._scan_m64_demos()])
        changed.write_bytes((self.root / "heart_hp_seed" / heart).read_bytes())
        self.assertEqual(dashboard._scan_m64_demos(), demos)

    def test_curated_path_does_not_override_diagnostic_or_edited_provenance(self):
        self.use_w6_sources()
        folder = self.root / "opus_inverse_tyler_seam1"
        folder.mkdir()
        pose = folder / "frame0_heart_reenter_tyler0214_squishpose_jp.m64"
        write_movie(pose, 6439)
        write_movie(folder / "frame0_0214_probe.m64", 6440)
        pose.with_suffix(".meta.json").write_text('{"diagnostic_only":true}')
        self.assertTrue(all(d["provenance"] == "edited" for d in dashboard._scan_m64_demos()))
        pose.with_suffix(".meta.json").unlink()
        pose.with_suffix(".st").write_bytes(portable())
        self.assertTrue(all(d["provenance"] == "edited" for d in dashboard._scan_m64_demos()))

    def test_funnel_sources_and_versions(self):
        self.use_w6_sources()
        mouths = self.root / "funnel_demos"
        mouths.mkdir()
        home = self.root / "astra_puspeed_home"
        home.mkdir()
        movies = {home / dashboard.PU_RETURN: 144, mouths / dashboard.KB_BRIDGE: 131, mouths / dashboard.UPPER_PIPE: 100,
                  mouths / "mouth_01_sublava_dry_jp.m64": 1}
        for movie, frames in movies.items():
            write_movie(movie, frames)  # Even a misleading power-on flag must stay edited.
            write_movie(movie.with_suffix(".from_power_on.m64"), 5001)
            movie.with_suffix(".st").write_bytes(portable())
        demos = dashboard._scan_m64_demos()
        self.assertEqual([d["inputs"] for d in demos], [1, 131, 100, 144])
        self.assertEqual(len(dashboard._m64_registry), 4)
        self.assertEqual(dashboard.FEATURED_TILES, ["bitfs_0xa_puspeed_return_to_bowser2_jp.m64",
                                                    "mouth_06_upper_to_pipe_jp.m64"])
        for d in demos:
            self.assertNotIn("is_new", d)
            self.assertEqual(d["group"], "W6" if d["name"] == dashboard.PU_RETURN else "Funnel Mouths")
            self.assertTrue(d["title"].startswith("Funnel Mouth "))
            self.assertEqual((d["provenance_label"], d["start"]), ("EDITED SAVE STATE", 0))
            self.assertEqual(dashboard._st_registry[d["paired_st"].split("/")[-1]], Path(d["path"]).with_suffix(".st"))
        for name in dashboard.FEATURED_TILES:
            self.assertIn(name, [d["name"] for d in dashboard._agent_demos("new_worker", demos)])

        movie = home / dashboard.PU_RETURN
        state = movie.with_suffix(".st")
        for path in (movie, state):
            old = demos[-1]
            os.utime(path, (old["mtime"] + 0.1,) * 2)
            demos = dashboard._scan_m64_demos()
            self.assertEqual(demos[-1]["token"], old["token"])
            self.assertGreater(demos[-1]["mtime"], old["mtime"])
        for data in (portable()[:-1], None):
            if data is None:
                state.unlink()
            else:
                state.write_bytes(data)
            broken = dashboard._scan_m64_demos()[-1]
            self.assertEqual(broken["provenance_label"], "EDITED SAVE STATE")
            self.assertFalse(broken["playable"])
            self.assertNotIn("paired_st", broken)
            self.assertNotIn(state, dashboard._st_registry.values())
        # A newly published funnel only appears when both files are usable.
        state = (mouths / dashboard.KB_BRIDGE).with_suffix(".st")
        for data in (portable()[:-1], None, portable()):
            if data is None:
                state.unlink()
            else:
                state.write_bytes(data)
            funnels = [d for d in dashboard._scan_m64_demos() if d["group"] == dashboard.FUNNEL_GROUP]
            self.assertEqual(dashboard.KB_BRIDGE in [d["name"] for d in funnels], data == portable())
            self.assertTrue(all(d["playable"] and d["paired_st"] for d in funnels))

    def test_live_opus_exports_surface_once_and_recheck_provenance(self):
        self.use_w6_sources()
        cancel = self.root / "gpu_drypocket/frame0_cancel_jp.m64"
        stitch = self.root / "opus_neon31_stitch/stitch_jp.m64"
        for movie in (cancel, stitch):
            movie.parent.mkdir()
        write_movie(self.root / "baseline.m64", 25)
        self.assertEqual([d["name"] for d in dashboard._scan_m64_demos()], ["baseline.m64"])
        write_movie(cancel, 100)
        write_movie(stitch, 200)
        state = stitch.with_suffix(".st")
        state.write_bytes(portable()[:-1])
        frame0, pending, baseline = dashboard._scan_m64_demos()
        self.assertEqual((frame0["name"], frame0["provenance_label"], frame0["preferred"]),
                         (cancel.name, "FRAME-0", True))
        self.assertEqual((pending["name"], pending["provenance_label"], pending["playable"]),
                         (stitch.name, "EDITED SAVE STATE", False))
        self.assertEqual(baseline["name"], "baseline.m64")
        self.assertEqual(len(dashboard._m64_registry), 3)
        state.write_bytes(portable())
        os.utime(state, (frame0["mtime"] + 1,) * 2)
        edited, frame0, _ = dashboard._scan_m64_demos()
        self.assertEqual(edited["token"], pending["token"])
        self.assertEqual((edited["provenance_label"], edited["preferred"]), ("EDITED SAVE STATE", True))
        self.assertEqual(dashboard._st_registry[edited["paired_st"].split("/")[-1]], state)
        for demo, folder in ((frame0, "gpu_drypocket"), (edited, "opus_neon31_stitch")):
            self.assertEqual(demo["group"], dashboard.OPUS_GROUP)
            demo["path"] = demo["path"].replace(str(self.root), "/tmp/w6_out")
            self.assertEqual(dashboard._agent_demos(folder, [frame0, edited]), [demo])
        state.unlink()
        write_movie(stitch, 200, power_on=False)
        for metadata in ({"legality": "DIAGNOSTIC_ONLY"}, {"diagnostic_only": True}):
            cancel.with_suffix(".m64.meta.json").write_text(json.dumps(metadata))
            for demo in dashboard._scan_m64_demos()[:2]:
                self.assertEqual((demo["provenance_label"], demo["playable"]), ("EDITED SAVE STATE", False))
                self.assertNotIn("preferred", demo)

    def test_heart_seed_appears_once_and_respects_provenance(self):
        self.use_w6_sources()
        folder = self.root / "heart_hp_seed"
        folder.mkdir()
        movie = folder / dashboard.HEART_SEED
        movie.write_bytes(b"M64")
        self.assertEqual(dashboard._scan_m64_demos(), [])
        write_movie(movie, 6000)
        complete = movie.read_bytes()
        movie.write_bytes(complete[:-4])
        partial = dashboard._scan_m64_demos()[0]
        self.assertNotEqual(partial["provenance_label"], "FRAME-0")
        self.assertFalse(partial["playable"])
        self.assertNotIn("preferred", partial)
        movie.write_bytes(complete)
        cached = dashboard._portable_st_path(movie, 3800, "jp")
        cached.write_bytes(portable())
        dashboard._portable_st_path(movie, 5750, "jp").write_bytes(portable())
        (folder / "arrival.st").write_bytes(portable())
        write_movie(folder / "later.m64", 6001)
        demos = dashboard._scan_m64_demos()
        self.assertEqual([d["name"] for d in demos], [movie.name, "later.m64"])
        self.assertEqual(dashboard._st_registry, {})
        self.assertEqual(dashboard._ensure_portable_st(movie, 3800, "jp"), cached)
        self.assertEqual((demos[0]["title"], demos[0]["provenance_label"]), ("Spinning Heart 8w", "FRAME-0"))
        self.assertEqual((demos[0]["inputs"], demos[0]["start"]), (6000, 3800))
        self.assertTrue(demos[0]["playable"])
        self.assertTrue(demos[0]["preferred"])
        movie.with_suffix(".meta.json").write_text('{"edited":true}')
        for paired in (False, True):
            if paired:
                movie.with_suffix(".meta.json").unlink()
                movie.with_suffix(".st").write_bytes(portable())
            item = next(d for d in dashboard._scan_m64_demos() if d["name"] == movie.name)
            self.assertEqual(item["provenance_label"], "EDITED SAVE STATE")
            self.assertEqual(item["start"], 0)
            self.assertEqual(item["playable"], paired)
            self.assertNotIn("preferred", item)

    def test_state_requires_complete_matching_inputs(self):
        self.enterContext(patch.object(dashboard, "DEMO_SCAN_SOURCES", [("W6", str(self.root / "*.m64"))]))
        movie = self.root / "arrival.m64"
        state = movie.with_suffix(".st")
        state.write_bytes(portable())
        self.assertEqual(dashboard._scan_m64_demos(), [])
        write_movie(movie, 40, power_on=False)
        complete = movie.read_bytes()
        for data in (bytes(len(complete)), complete[:-4], complete):
            movie.write_bytes(data)
            item, = dashboard._scan_m64_demos()
            self.assertEqual(item["playable"], data == complete)
            self.assertEqual("paired_st" in item, data == complete)
        movie.unlink()
        self.assertEqual(dashboard._scan_m64_demos(), [])
        self.assertEqual(dashboard._st_registry, {})

    def test_funnel_progression_and_sidecars(self):
        names = ["mouth_01_a.m64", "mouth_01b_wide.m64", "mouth_02_b.m64", "mouth_03_c.m64",
                 "mouth_04_d.m64", dashboard.KB_BRIDGE, "demo_c4_to_c5_m0.m64", "demo_c4_to_c5_m1.m64",
                 "mouth_06_pipe.m64", "mouth_07_lowspeed_3m_bowser2_jp.m64", dashboard.PU_RETURN, "other_demo.m64"]
        self.enterContext(patch.object(dashboard, "DEMO_SCAN_SOURCES", [
            (dashboard.FUNNEL_GROUP, str(self.root / "*.m64")),
        ]))
        for i, name in enumerate(reversed(names)):
            movie = self.root / name
            write_movie(movie, 144, last_input=i)
            movie.with_suffix(".st").write_bytes(portable())
            movie.with_suffix(".json").write_text(json.dumps({
                "funnel_title": f"Entry → {movie.stem}", "funnel_what": "3× speed jump",
                "phases": {"before_end": 10 if name == dashboard.PU_RETURN else 0,
                           "inside_end": 85, "after_end": 144, "extra": True},
                "provenance": "frame0", "token": "ignored", "unrelated": True,
            }))
        demos = dashboard._scan_m64_demos()
        self.assertEqual([d["name"] for d in demos], names)
        chains = [d for d in demos if d.get("credit") == "Neon #2"]
        self.assertEqual([d["name"] for d in chains], names[6:8])
        self.assertEqual(dashboard._agent_demos("neon_crosschain", demos)[:2], chains)
        for d in demos:
            self.assertEqual(d["provenance_label"], "EDITED SAVE STATE")
            self.assertNotEqual(d["token"], "ignored")
            self.assertNotIn("unrelated", d)
            self.assertEqual(d["title"], d["funnel_title"])
            self.assertEqual(d["title"], "Entry → " + Path(d["name"]).stem)
            self.assertEqual(d["desc"], d["funnel_what"])
            self.assertEqual(d["desc"], "3× speed jump")
            self.assertEqual(d["phases"], {"before_end": 10 if d["name"] == dashboard.PU_RETURN else 0,
                                           "inside_end": 85, "after_end": 144})

    def test_scratch_is_separate_even_in_funnel_folder_and_cached_states(self):
        self.enterContext(patch.object(dashboard, "DEMO_SCAN_SOURCES", [
            (dashboard.FUNNEL_GROUP, str(self.root / "spot*.m64")),
            ("W6", str(self.root / "*.m64")),
        ]))
        for i, name in enumerate(("drysq_c001.m64", "spot_c5.m64", "dry_seed.m64")):
            write_movie(self.root / name, 5000, last_input=i)
        (self.root / "drysq_c001_123456789abc_f4000.st").write_bytes(portable())
        demos = dashboard._scan_m64_demos()
        self.assertEqual([d["name"] for d in demos if d["group"] != "Scratch"], ["dry_seed.m64"])
        self.assertFalse(any(d["group"] == dashboard.FUNNEL_GROUP for d in demos))
        for d in demos:
            d["path"] = "/tmp/w6_out/neon_seam1/" + d["name"]
        self.assertEqual(dashboard._agent_demos("neon_seam1", demos), demos[:1])
        scratch = demos[1:]
        self.assertEqual({d["name"] for d in scratch}, {"drysq_c001.m64", "spot_c5.m64"})
        self.assertEqual(dashboard._agent_demos("neon_seam1", scratch), [])
        baseline = dict(demos[0], group=dashboard.FUNNEL_GROUP, name=dashboard._MOUTH1, path="/another/path")
        self.assertEqual(dashboard._agent_demos("neon_seam1", scratch + [baseline]), [baseline])

    def test_c5_safe_curated_metadata_and_scratch_classification(self):
        self.use_w6_sources()
        published = self.root / "funnel_demos" / dashboard.C5_SAFE
        work = self.root / "opus_neon31_stitch"
        for i, p in enumerate((published, work / dashboard.C5_SAFE, work / dashboard.C5_FATAL[0],
                               published.parent / dashboard.C5_FATAL[1], published.parent / dashboard.KB_BRIDGE)):
            p.parent.mkdir(exist_ok=True)
            write_movie(p, 460, last_input=0 if p.name == dashboard.C5_SAFE else i)
            p.with_suffix(".st").write_bytes(portable())
        published.with_suffix(".json").write_text(json.dumps({
            "title": "C5 Dry Rim-Pinned Safe Exit", "in_funnel_start": 0, "in_funnel_end": 52,
            "total_frames": 460, "provenance": "FRAME-0", "notes": "Original notes"}))
        phases = {"before_end": 0, "inside_end": 52, "after_end": 460}
        self.assertEqual(dashboard._demo_sidecar(published)["phases"], phases)
        for folder in ("gcp/one", "gcp/two", "opencode"):
            (self.root / folder).mkdir(parents=True)
            write_movie(self.root / folder / "best.m64", 100)
        demos = dashboard._scan_m64_demos()
        safe, = [d for d in demos if d["name"] == dashboard.C5_SAFE]
        self.assertEqual(demos[0], safe)
        self.assertEqual(safe["path"], str(published))
        self.assertEqual(safe["group"], dashboard.FUNNEL_GROUP)
        self.assertEqual(safe["title"], "C5 Dry Safe Exit (18.45k → 55.1k, 2176 HP)")
        self.assertEqual(safe["phases"], phases)
        self.assertEqual((safe["inputs"], safe["start"], safe["provenance_label"]), (460, 0, "EDITED SAVE STATE"))
        self.assertTrue(safe["playable"])
        self.assertEqual(dashboard._st_registry[safe["paired_st"].split("/")[-1]], published.with_suffix(".st"))
        self.assertIn(work / dashboard.C5_SAFE, dashboard._m64_registry.values())
        self.assertEqual(dashboard._agent_demos("opus_neon31_stitch", demos)[0], safe)
        self.assertFalse(any(d["group"] == "Opus" for d in demos))
        self.assertEqual([d["path"] for d in demos if d["group"] == "W6"], [str(self.root / "opencode/best.m64")])
        scratch = [d for d in demos if d["group"] == "Scratch"]
        self.assertCountEqual([d["title"] for d in scratch], ["Diagnostic: Fatal C5 Exit (Lava Death Proof)"] * 2)
        self.assertFalse(any("/gcp/" in d["path"] for d in demos))
        for d in scratch:
            if d["name"] in dashboard.C5_FATAL:
                self.assertEqual(d["provenance_label"], "EDITED SAVE STATE")
                self.assertTrue(d["playable"])
        published.with_suffix(".st").write_bytes(b"incomplete")
        fallback = next(d for d in dashboard._scan_m64_demos() if d["group"] == "Opus")
        self.assertEqual((fallback["name"], fallback["playable"]), (dashboard.C5_SAFE, True))

    def test_curated_neon_pair_replaces_only_the_working_copy(self):
        for folder in ("funnel_demos", "neon_crosschain"):
            path = self.root / folder
            path.mkdir()
            movie = path / "demo_c4_to_c5_m0.m64"
            write_movie(movie, 841)
            movie.with_suffix(".st").write_bytes(portable())
        self.enterContext(patch.object(dashboard, "DEMO_SCAN_SOURCES", [
            (dashboard.FUNNEL_GROUP, str(self.root / "funnel_demos/*.m64")),
            ("W6", str(self.root / "**/*.m64")),
        ]))
        pair, = dashboard._scan_m64_demos()
        self.assertEqual((pair["group"], pair["inputs"]), ("Funnel Mouths", 841))
        self.assertEqual(pair["provenance_label"], "EDITED SAVE STATE")
        self.assertEqual(len(dashboard._m64_registry), 2)
        self.assertEqual(len(dashboard._st_registry), 2)

    def test_optional_demo_metadata_is_safe_during_live_writes(self):
        movie = self.root / "regular.m64"
        write_movie(movie, 100)
        original = dashboard._parse_m64_header(movie)
        sidecar = movie.with_suffix(".json")
        for raw in ('{', 'null', '[]', '{"funnel_what": {}, "funnel_title": "  ", "phases": 1}'):
            sidecar.write_text(raw)
            self.assertEqual(dashboard._parse_m64_header(movie), original)
        for p0, p1, total in ((-1, 2, 3), (True, 2, 3), (0, "2", 3), (5, 4, 6), (1, 3, 2), (0, 2, None)):
            sidecar.write_text(json.dumps({"funnel_what": "Coast", "phases": {
                "before_end": p0, "inside_end": p1, "after_end": total}}))
            demo = dashboard._parse_m64_header(movie)
            self.assertNotIn("phases", demo)
            self.assertEqual(demo["funnel_what"], "Coast")
            self.assertEqual(demo["provenance_label"], "FRAME-0")

    def test_short_latest_can_start_during_a_long_export(self):
        movie = self.root / "latest.m64"
        write_movie(movie, 100)
        started, release = threading.Event(), threading.Event()

        def export(cmd, **kwargs):
            if int(cmd[3]) == 2_000_000:
                started.set()
                self.assertTrue(release.wait(5))
            Path(cmd[5]).write_bytes(portable())

        with patch.object(dashboard.subprocess, "run", side_effect=export) as run, ThreadPoolExecutor(2) as pool:
            long = pool.submit(dashboard._ensure_portable_st, movie, 2_000_000, "jp")
            try:
                self.assertTrue(started.wait(2))
                short = pool.submit(dashboard._ensure_portable_st, movie, 90, "jp")
                self.assertTrue(short.result(timeout=2).is_file())
                self.assertFalse(long.done())
            finally:
                release.set()
            self.assertTrue(long.result(timeout=2).is_file())
            self.assertEqual(run.call_count, 2)

    def test_prefix_resume_checks_rom_and_inputs(self):
        movie = self.root / "latest.m64"
        write_movie(movie, 7100)
        base = self.root / "base.st"
        base.write_bytes(portable())
        digest = dashboard._m64_prefix_sha(movie, 5000)
        self.assertEqual(dashboard._m64_prefix_hashes(movie, {7101, 0, 5000, 6500}), {
            n: hashlib.sha256(bytes(4 * n)).hexdigest() for n in (5000, 6500)
        })
        base.with_suffix(".meta.json").write_text(json.dumps(
            {"frame": 5000, "prefix_sha256": digest, "rom": "jp"}))
        later = self.root / "later.st"
        later.write_bytes(portable())
        later.with_suffix(".meta.json").write_text(json.dumps(
            {"frame": 6000, "prefix_sha256": dashboard._m64_prefix_sha(movie, 6000), "rom": "jp"}))
        self.assertIsNone(dashboard._find_prefix_st(movie, 6100, "us"))
        self.assertEqual(dashboard._find_prefix_st(movie, 6100, "jp"), (later, 6000))
        with patch.object(dashboard.subprocess, "run") as export:
            resumed = dashboard._ensure_portable_st(movie, 6000, "jp")
            self.assertEqual(resumed.read_bytes(), later.read_bytes())
            export.assert_not_called()
        with movie.open("r+b") as stream:
            stream.seek(1024 + 4 * 5000)
            stream.write(b"\x02")
        self.assertEqual(dashboard._find_prefix_st(movie, 6100, "jp"), (base, 5000))
        with movie.open("r+b") as stream:
            stream.seek(1024)
            stream.write(b"\x01")
        self.assertIsNone(dashboard._find_prefix_st(movie, 6100, "jp"))

    def test_replaced_movie_cannot_publish_old_state_for_a_new_prefix(self):
        movie = self.root / "live.m64"
        write_movie(movie, 6000)

        def export(cmd, **kwargs):
            Path(cmd[5]).write_bytes(portable())
            write_movie(movie, 6001)

        with patch.object(dashboard.subprocess, "run", side_effect=export):
            with self.assertRaisesRegex(ValueError, "Movie changed"):
                dashboard._ensure_portable_st(movie, 5500, "jp")
        self.assertEqual(list(self.root.iterdir()), [movie])

    def test_concurrent_requests_replace_short_cache_once(self):
        movie = self.root / "demo.m64"
        movie.touch()
        path = dashboard._portable_st_path(movie, 100, "jp")
        data = portable()
        path.write_bytes(data[:-1])

        def export(cmd, **kwargs):
            tmp = Path(cmd[-1])
            self.assertNotEqual(path, tmp)
            tmp.write_bytes(data)
            self.assertEqual(path.read_bytes(), data[:-1])

        with patch.object(dashboard.subprocess, "run", side_effect=export) as run:
            with ThreadPoolExecutor(4) as pool:
                results = list(pool.map(lambda _: dashboard._ensure_portable_st(movie, 100, "jp"), range(8)))
        self.assertEqual(results, [path] * 8)
        run.assert_called_once()
        self.assertEqual(path.read_bytes(), data)
        self.assertFalse(list(self.root.glob("*.tmp.*")))

    def test_bad_export_never_published(self):
        movie = self.root / "demo.m64"
        movie.touch()
        with patch.object(dashboard.subprocess, "run", side_effect=lambda cmd, **kw: Path(cmd[-1]).write_bytes(portable()[:-1])):
            with self.assertRaises(ValueError):
                dashboard._ensure_portable_st(movie, 10, "jp")
        self.assertEqual(list(self.root.iterdir()), [movie])

    def test_no_unsupported_autoplay_feature_policy(self):
        self.assertNotIn('allow="autoplay"', dashboard.INDEX_HTML)
        self.assertNotIn("frame.allow = 'autoplay'", dashboard.INDEX_HTML)

    def test_prefix_resume_failure_falls_back_to_frame0_and_reports_stderr(self):
        movie = self.root / "meadow.m64"
        write_movie(movie, 7000)
        base = self.root / "base.st"
        base.write_bytes(portable(0))
        base.with_suffix(".meta.json").write_text(json.dumps({
            "frame": 5000,
            "state_frame": 5000,
            "prefix_sha256": dashboard._m64_prefix_sha(movie, 5000),
            "rom": "us",
        }))
        calls = []

        def export(cmd, **kwargs):
            calls.append(cmd)
            if len(cmd) > 6:
                raise dashboard.subprocess.CalledProcessError(1, cmd, stderr=b"Error: corrupt chunk at 0xcca9e0\n")
            Path(cmd[5]).write_bytes(portable(0))
            return Mock(stdout=json.dumps({"ok": True, "frame": 6500, "state_frame": 6500}).encode())

        with patch.object(dashboard.subprocess, "run", side_effect=export), self.assertLogs(level="WARNING") as logs:
            out = dashboard._ensure_portable_st(movie, 6500, "us")
        self.assertTrue(out.is_file())
        self.assertEqual(len(calls), 2)
        self.assertGreater(len(calls[0]), 6)
        self.assertEqual(len(calls[1]), 6)
        self.assertIn("corrupt chunk", logs.output[0])

        # If Frame-0 itself fails, include the captured stderr detail.
        movie2 = self.root / "broken.m64"
        write_movie(movie2, 100)
        with patch.object(
            dashboard.subprocess,
            "run",
            side_effect=dashboard.subprocess.CalledProcessError(1, ["node"], stderr=b"RuntimeError: unreachable\n"),
        ):
            with self.assertRaisesRegex(RuntimeError, "RuntimeError: unreachable"):
                dashboard._ensure_portable_st(movie2, 50, "us")

    def test_safe_land_state_frame_header_and_prefix_index(self):
        movie = self.root / "load_ssl1.m64"
        write_movie(movie, 7000)
        dashboard._m64_registry["ssl1"] = movie
        seen_envs = []

        def export(cmd, **kwargs):
            seen_envs.append(kwargs.get("env", {}).get("SM64_SAFE_LAND"))
            Path(cmd[5]).write_bytes(portable())
            return Mock(stdout=json.dumps({"ok": True, "frame": 6800, "state_frame": 6300}).encode())

        server = self.serve()
        conn = HTTPConnection(*server.server_address, timeout=5)
        self.addCleanup(conn.close)
        with patch.object(dashboard.subprocess, "run", side_effect=export):
            conn.request("GET", "/api/st-for/ssl1?frame=6800")
            res = conn.getresponse()
            self.assertEqual(res.status, 200)
            self.assertEqual(res.getheader("X-SM64-State"), "playable")
            self.assertEqual(res.getheader("X-SM64-Frame"), "6300")
            self.assertIn("X-SM64-Frame", res.getheader("Access-Control-Expose-Headers") or "")
            res.read()

            # Prefix lookup must index by actual state_frame (6300), not requested frame (6800).
            found = dashboard._find_prefix_st(movie, 6500, "jp")
            self.assertIsNotNone(found)
            self.assertEqual(found[1], 6300)

            conn.request("GET", "/api/st-for/ssl1?frame=6800&safe=1")
            res2 = conn.getresponse()
            self.assertEqual(res2.status, 200)
            self.assertEqual(res2.getheader("X-SM64-Frame"), "6300")
            res2.read()
        self.assertEqual(seen_envs, [None, "1"])

    def test_m64_download_normalizes_mupen64rr_header_fields(self):
        # Frame-0 JP movie with swapped CRC, vis_per_second=0, uid=0, blank plugins.
        hdr = bytearray(0x400)
        hdr[0:4] = b"M64\x1a"
        struct.pack_into("<I", hdr, 4, 3)
        struct.pack_into("<I", hdr, 0x0C, 260)
        hdr[0x15] = 1
        struct.pack_into("<I", hdr, 0x18, 130)
        struct.pack_into("<H", hdr, 0x1C, 2)
        struct.pack_into("<I", hdr, 0x20, 1)
        hdr[0xC4:0xC4 + 14] = b"SUPER MARIO 64"
        hdr[0xE4:0xE8] = b"\x0e\x3d\xaa\x4e"  # swapped JP CRC
        struct.pack_into("<H", hdr, 0xE8, 0x004A)

        frame0 = self.root / "frame0_jp.m64"
        frame0.write_bytes(bytes(hdr) + bytes(130 * 4))
        edited = self.root / "edited_jp.m64"
        edited.write_bytes(bytes(hdr) + bytes(130 * 4))
        edited_st = edited.with_suffix(".st")
        edited_st.write_bytes(portable())

        dashboard._m64_registry["f0"] = frame0
        dashboard._m64_registry["ed"] = edited
        dashboard._st_registry["ed_st"] = edited_st

        server = self.serve()
        conn = HTTPConnection(*server.server_address, timeout=5)
        self.addCleanup(conn.close)

        conn.request("GET", "/m64/f0")
        b0 = conn.getresponse().read()
        self.assertEqual(b0[0xE4:0xE8], b"\x4e\xaa\x3d\x0e")
        self.assertEqual(b0[0x14], 60)
        self.assertNotEqual(struct.unpack_from("<I", b0, 0x08)[0], 0)
        self.assertGreater(struct.unpack_from("<I", b0, 0x0C)[0], 260)
        self.assertEqual(struct.unpack_from("<H", b0, 0x1C)[0], 2)
        self.assertTrue(b0[0x122:0x162].startswith(b"TAS Video"))

        conn.request("GET", "/m64/ed")
        b1 = conn.getresponse().read()
        self.assertEqual(b1[0xE4:0xE8], b"\x4e\xaa\x3d\x0e")
        self.assertEqual(b1[0x14], 60)
        self.assertEqual(struct.unpack_from("<H", b1, 0x1C)[0], 1)  # paired .st -> start_type=1

    def test_charts_endpoint_security_and_state_payload(self):
        charts_dir = self.root / "dashboard_charts"
        charts_dir.mkdir()
        self.enterContext(patch.object(dashboard, "CHARTS_DIR", charts_dir))
        self.use_w6_sources()
        png_bytes = b"\x89PNG\r\n\x1a\n" + b"chartdata" * 32
        for name, _, _ in dashboard.DASHBOARD_CHARTS:
            (charts_dir / name).write_bytes(png_bytes)
        outside = self.root / "secret.png"
        outside.write_bytes(png_bytes)
        (charts_dir / "escape.png").symlink_to(outside)
        (charts_dir / "note.txt").write_text("not a png")

        server = self.serve()
        conn = HTTPConnection(*server.server_address, timeout=5)
        self.addCleanup(conn.close)

        conn.request("GET", "/api/state")
        res = conn.getresponse()
        self.assertEqual(res.status, 200)
        state = json.loads(res.read().decode())
        self.assertEqual([c["file"] for c in state["charts"]], [name for name, _, _ in dashboard.DASHBOARD_CHARTS])
        first_file, first_title, _ = dashboard.DASHBOARD_CHARTS[0]
        self.assertEqual(state["charts"][0]["title"], first_title)
        self.assertEqual(state["charts"][0]["url"], f"/charts/{first_file}")
        by_file = {c["file"]: c for c in state["charts"]}
        self.assertEqual(by_file["pss_8h_summary_map.png"]["title"], "PSS 8-Hour Summary Map")
        self.assertEqual(by_file["pss_8h_summary_map.png"]["url"], "/charts/pss_8h_summary_map.png")

        for name, _, _ in dashboard.DASHBOARD_CHARTS:
            for method in ("GET", "HEAD"):
                conn.request(method, f"/charts/{name}")
                r = conn.getresponse()
                body = r.read()
                self.assertEqual(r.status, 200)
                self.assertEqual(r.getheader("Content-Type"), "image/png")
                self.assertEqual(r.getheader("X-Content-Type-Options"), "nosniff")
                self.assertEqual(int(r.getheader("Content-Length")), len(png_bytes))
                self.assertEqual(body, png_bytes if method == "GET" else b"")

        for bad in ("../secret.png", "%2e%2e%2fsecret.png", "escape.png", "note.txt", "missing.png", ".hidden.png"):
            conn.request("GET", f"/charts/{bad}")
            r = conn.getresponse()
            self.assertEqual(r.status, 404, bad)
            r.read()

    def test_curated_today_demos_promoted_typed_and_deduplicated(self):
        self.use_w6_sources()
        pss_dir = self.root / "neon_pss_05xa_closer"
        bitfs_l4 = self.root / "neon_bitfs_link4"
        bitfs_l6 = self.root / "neon_bitfs_link6"
        funnel_dir = self.root / "funnel_demos"
        mupen_dup = pss_dir / "mupen64rr_ready"
        for d in (pss_dir, bitfs_l4, bitfs_l6, funnel_dir, mupen_dup):
            d.mkdir(parents=True, exist_ok=True)

        # Put a Funnel Mouths clip alongside curated demos to verify promotion order.
        c5 = funnel_dir / dashboard.C5_SAFE
        write_movie(c5, 460, power_on=False, last_input=1)
        c5.with_suffix(".st").write_bytes(portable())

        base_ts = time.time() - 500
        for idx, (name, _, _, start) in enumerate(dashboard.CURATED_TODAY_DEMOS, start=2):
            if name == dashboard.BITFS_LINK4D_SW_GOLDEN:
                folder = bitfs_l4
            elif name.startswith(("chain_frame0_real_", "demo_bitfs_frame0_real_")):
                folder = bitfs_l6
            else:
                folder = pss_dir
            fp = folder / name
            ts = base_ts - idx * 10
            if start > 0:
                write_movie(fp, start + 120, power_on=True, last_input=idx)
                os.utime(fp, (ts, ts))
            else:
                write_movie(fp, 200 + idx, power_on=False, last_input=idx)
                st = fp.with_suffix(".st")
                st.write_bytes(portable())
                os.utime(fp, (ts, ts))
                os.utime(st, (ts, ts))

        # A brand-new auto-discovered future milestone (e.g. C4) must sort ABOVE older pinned demos!
        future_c4 = bitfs_l6 / "chain_frame0_real_full_C4_v350000.m64"
        write_movie(future_c4, 3000, power_on=False, last_input=77)
        future_c4_st = future_c4.with_suffix(".st")
        future_c4_st.write_bytes(portable())
        newest_ts = time.time() - 5
        os.utime(future_c4, (newest_ts, newest_ts))
        os.utime(future_c4_st, (newest_ts, newest_ts))

        # Duplicate Mupen64-rr copy with distinct bytes must be ignored by _w6_group.
        dup_m64 = mupen_dup / "demo_vbounce_southbend_w154_tunnel_EDITED_SAVE_STATE_jp.m64"
        write_movie(dup_m64, 130, power_on=False, last_input=99)
        dup_m64.with_suffix(".st").write_bytes(b"\x1f\x8bnot-sm64port")

        demos = dashboard._scan_m64_demos()
        expected_names = ["chain_frame0_real_full_C4_v350000.m64"] + [
            name for name, _, _, _ in dashboard.CURATED_TODAY_DEMOS
        ]
        self.assertEqual([d["name"] for d in demos[:len(expected_names)]], expected_names)
        self.assertEqual(demos[len(expected_names)]["name"], dashboard.C5_SAFE)
        self.assertEqual(
            sum(1 for d in demos if d["name"] == "demo_vbounce_southbend_w154_tunnel_EDITED_SAVE_STATE_jp.m64"),
            1,
        )

        by_name = {d["name"]: d for d in demos}
        c4 = by_name["chain_frame0_real_full_C4_v350000.m64"]
        self.assertEqual(c4["track"], "bitfs")
        self.assertEqual(dashboard._viewer_params(c4).get("obj"), "27")
        self.assertEqual(c4["provenance_label"], "FRAME-0 .ST · 0 RAM EDITS")

        for name, title, sub, start in dashboard.CURATED_TODAY_DEMOS:
            d = by_name[name]
            self.assertEqual(d["title"], title)
            self.assertEqual(d["funnel_what"], sub)
            self.assertEqual(d["start"], start)
            self.assertTrue(d["playable"])
            vp = dashboard._viewer_params(d)
            if name == dashboard.BITFS_LINK4D_SW_GOLDEN:
                self.assertEqual(d["track"], "bitfs")
                self.assertEqual(vp.get("obj"), "27")
                self.assertEqual(d["provenance_label"], "LINK 4D .ST · 0 RAM EDITS")
                self.assertTrue(d.get("paired_st"))
            elif name.startswith(("chain_frame0_real_", "demo_bitfs_frame0_real_")):
                self.assertEqual(d["track"], "bitfs")
                self.assertEqual(vp.get("obj"), "27")
                self.assertEqual(d["provenance_label"], "FRAME-0 .ST · 0 RAM EDITS")
                self.assertTrue(d.get("paired_st"))
            else:
                self.assertEqual(d["track"], "pss")
                self.assertNotIn("obj", vp)
                if start > 0:
                    self.assertEqual(d["provenance_label"], "FRAME-0")
                    self.assertIn(f"?frame={start}", vp["state"])
                else:
                    self.assertEqual(d["provenance_label"], "EDITED SAVE STATE")
                    self.assertTrue(d.get("paired_st"))

    def test_mobile_layout_rules_preserve_demo_gallery_height(self):
        html = dashboard.INDEX_HTML
        self.assertIn("@media(max-width:900px)", html)
        self.assertIn("aspect-ratio:4/3;height:auto;max-height:55vh", html)
        self.assertIn("#demo-list {flex:none;min-height:360px", html)

    def test_route_lab_auto_sync_fingerprint_and_non_overlapping_lock(self):
        pss_dir = self.root / "neon_pss_05xa_closer"
        (pss_dir / "seeds").mkdir(parents=True)
        fake_script = self.root / "extract_pss.py"
        fake_script.write_text("# stub\n")
        write_movie(pss_dir / "demo_new_jp.m64", 120)
        write_movie(pss_dir / "tmp_ignore.m64", 120)
        write_movie(pss_dir / "diag_ignore.m64", 120)

        self.enterContext(patch.object(dashboard, "ROUTE_LAB_PSS_DIR", pss_dir))
        self.enterContext(patch.object(dashboard, "ROUTE_LAB_EXTRACT_PSS", fake_script))
        self.enterContext(patch.object(dashboard, "_route_lab_last_fp", None))

        fp1 = dashboard._route_lab_fingerprint()
        self.assertEqual([name for name, _, _ in fp1], ["demo_new_jp.m64"])

        calls = []
        def fake_run(cmd, **kwargs):
            calls.append((cmd, kwargs.get("env", {}).get("OMP_NUM_THREADS")))
            return Mock(returncode=0, stdout="ok", stderr="")

        with patch.object(dashboard.subprocess, "run", side_effect=fake_run):
            self.assertTrue(dashboard._sync_route_lab_once())
            # Unchanged fingerprint must skip spawning another subprocess.
            self.assertFalse(dashboard._sync_route_lab_once())
            # Adding a new replay triggers an incremental sync.
            write_movie(pss_dir / "frame0_added.m64", 200)
            self.assertTrue(dashboard._sync_route_lab_once())
            # When the sync lock is already held, concurrent calls return False immediately.
            write_movie(pss_dir / "frame0_while_busy.m64", 200)
            with dashboard._route_lab_sync_lock:
                self.assertFalse(dashboard._sync_route_lab_once())

        self.assertEqual(len(calls), 2)
        for cmd, omp in calls:
            self.assertEqual(cmd[-1], "--auto")
            self.assertEqual(cmd[:3], ["nice", "-n", "15"])
            self.assertEqual(omp, "1")


if __name__ == "__main__":
    unittest.main()
