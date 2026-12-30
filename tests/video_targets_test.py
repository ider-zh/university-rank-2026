"""Offline routing regression. All transports and deployment values are synthetic."""
import ast
import contextlib
import io
import ipaddress
import os
import sqlite3
import stat
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import httpx

from backend.pipelines.video import __main__ as cli, quota


class VideoTargets(unittest.TestCase):
    def test_private_literals_removed(self):
        for name in ("__main__.py", "quota.py", "targets.py"):
            tree = ast.parse(Path(quota.__file__).with_name(name).read_text("utf8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Constant) and isinstance(node.value, str):
                    try:
                        parsed = ipaddress.ip_address(node.value)
                    except ValueError:
                        continue
                    self.assertFalse(parsed.is_private, "deployment address in " + name)

    def setUp(self):
        self.host = str(ipaddress.IPv4Address((10 << 24) + 7))
        self.other = str(ipaddress.IPv4Address((10 << 24) + 8))
        self.url = f"https://{self.host}:8443/v1"
        self.proxy = f"http://user:dummy@{self.host}:8181"
        self.config = dict(host=self.host, gateway_url=self.url, proxy_port=8181, youtube_route="fallback")
        self.directory = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, clear=True, STATUS_ENABLED="0",
                                     UNIRANK_DATA_ROOT=self.directory, VIDEO_220_PROXY="1",
                                     HARNESS_GATEWAY_HOST=self.host, HARNESS_GATEWAY_URL=self.url,
                                     RESEARCH_PROXY_HOST=self.host))
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.now = quota.utc()
        bucket = quota.Bucket(limit=8, other_used=0, allocation=8)
        grant = quota.Grant(project="offline", day_pt=self.now.astimezone(quota.PT).date().isoformat(),
                            expires_at=self.now + timedelta(hours=1), read=bucket, search=bucket)
        self.ledger = quota.Ledger(self.db, grant, clock=lambda: self.now)
        self.send = self.enterContext(patch.object(quota, "fetch", return_value=httpx.Response(200, json={"items": []})))
        self.key = self.enterContext(patch.object(quota, "credential", return_value="synthetic"))
        self.resolve = self.enterContext(patch("backend.agents.research.remote_web.proxy_environment",
                                               return_value={"https_proxy": self.proxy}))

    def test_live_cli_and_restore(self):
        with patch("backend.pipelines.video.targets.policy", return_value=self.config), \
                patch.object(cli, "run", return_value={"state": "ok"}) as execute, \
                patch("sys.argv", ["video", "--accounts", "sample", "--live"]), \
                contextlib.redirect_stderr(io.StringIO()) as errors, contextlib.redirect_stdout(io.StringIO()):
            for env in (dict(HARNESS_GATEWAY_HOST=""), dict(HARNESS_GATEWAY_URL=self.url + "?q"),
                        dict(HARNESS_GATEWAY_HOST=self.other, HARNESS_GATEWAY_URL=self.url.replace(self.host, self.other)),
                        dict(HARNESS_GATEWAY_URL=self.url.replace("8443", "8444"))):
                with patch.dict(os.environ, env), self.assertRaises(SystemExit):
                    cli.main()
            self.assertFalse(execute.called)
            self.assertFalse(self.host in errors.getvalue() or self.other in errors.getvalue())
            self.assertEqual(cli.main(), 0)
            self.assertEqual(execute.call_count, 1)

    def test_file_rejection_and_offline(self):
        from backend.pipelines.video import targets
        with patch.object(targets, "policy", side_effect=targets.RouteError), \
                patch.object(cli, "run", return_value={"state": "ok"}), \
                patch("sys.argv", ["video", "--accounts", "sample"]), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(), 0)
            with self.assertRaises(targets.RouteError):
                targets.require_gateway()
            with self.assertRaises(quota.Deferred):
                self.ledger.get("videos")
        self.assertFalse(self.key.called or self.send.called)

    def test_policy_parser(self):
        from backend.pipelines.video import targets
        for payload in (b"", b"bad toml", b"host=1", b"host='localhost'", b"host='host.invalid'",
                        b"host='::1'", b"host=''", b"host='a'\nhost='b'", b"x" * 5000):
            with patch.object(targets, "read_policy", return_value=payload), self.assertRaises(targets.RouteError):
                targets.policy()
        with patch.object(targets, "read_policy", return_value=f"host='{self.host}'".encode()):
            self.assertTrue(targets.policy()["host"] == self.host)

    def test_deployment_ownership_and_mode(self):
        from backend.pipelines.video import targets
        directory = SimpleNamespace(st_uid=0, st_mode=stat.S_IFDIR | 0o755)
        file = SimpleNamespace(st_uid=0, st_mode=stat.S_IFREG | 0o640)
        with patch.object(targets, "os") as system, patch.object(targets, "Path") as path:
            system.name = "posix"
            system.O_RDONLY, system.O_NOFOLLOW, system.O_NONBLOCK = 1, 2, 4
            path.return_value.parents = [path.return_value]
            path.return_value.lstat.return_value = directory
            system.fstat.return_value = file
            handle = system.fdopen.return_value.__enter__.return_value
            handle.read.return_value = b"synthetic"
            for obj, field, value in ((directory, "st_uid", 1), (directory, "st_mode", stat.S_IFLNK),
                                      (directory, "st_mode", stat.S_IFDIR | 0o775), (file, "st_uid", 1),
                                      (file, "st_mode", stat.S_IFREG | 0o666), (file, "st_mode", stat.S_IFIFO)):
                with patch.object(obj, field, value), self.assertRaises(targets.RouteError):
                    targets.read_policy()
            self.assertFalse(handle.read.called)
            self.assertEqual(targets.read_policy(), b"synthetic")
            self.assertEqual(system.open.call_args.args[1], 7)

    def test_gateway_pin_rejects_untrusted_url(self):
        from backend.pipelines.video import targets
        for url in (self.url.replace(self.host, self.other), self.url.replace(self.host, "user@" + self.host),
                    self.url + "#fragment", self.url.replace("8443", "0"), self.url.replace("https", "file")):
            with patch.object(targets, "policy", return_value=dict(self.config, gateway_url=url)), \
                    patch.dict(os.environ, HARNESS_GATEWAY_URL=url), self.assertRaises(targets.RouteError):
                targets.require_gateway()

    def test_programmatic_live_assessment_checks_pin(self):
        from backend.pipelines.video import ownership, targets
        sample = ownership.Account(qid="Q1", platform="youtube", account_id="sample", name="Sample",
                                   status="candidate", evidence_refs=["legacy"], url="sample", is_primary=False)
        with patch("backend.harness.jobs.run_model") as call, patch("backend.harness.jobs.lookup", return_value=None), \
                patch.object(targets, "policy", return_value=self.config), \
                patch.dict(os.environ, HARNESS_GATEWAY_HOST=self.other), self.assertRaises(targets.RouteError):
            ownership.assess(Path(self.directory), sample, live=True)
        self.assertFalse(call.called)

    def test_fallback_never_silently_direct(self):
        with patch("backend.pipelines.video.targets.policy", return_value=self.config):
            for env in (dict(VIDEO_220_PROXY=""), dict(VIDEO_220_PROXY="0"), dict(VIDEO_220_PROXY="yes"),
                        dict(RESEARCH_PROXY_HOST=self.other)):
                with patch.dict(os.environ, env), self.assertRaises(quota.Deferred):
                    self.ledger.get("videos")
            for proxy in (None, self.proxy.replace(self.host, self.other), self.proxy.replace("8181", "8182"),
                          self.proxy + "/extra", self.proxy.replace("user:dummy@", "")):
                self.resolve.return_value = {"https_proxy": proxy}
                with self.assertRaises(quota.Deferred):
                    self.ledger.get("videos")
            self.assertFalse(self.send.called or self.key.called)
            self.assertEqual(self.ledger.metrics()["read_used"], 0)
            self.resolve.return_value = {"https_proxy": self.proxy}
            self.send.side_effect = [httpx.ConnectError("offline"), httpx.Response(200, json={"items": []})]
            self.ledger.get("videos")
            self.ledger.get("videos")
            self.assertEqual(self.send.call_count, 2)
            self.assertIsNone(self.send.call_args_list[0].args[2])
            self.assertTrue(self.send.call_args_list[1].args[2] == self.proxy)
            self.assertEqual(self.ledger.metrics()["read_used"], 2)

    def test_direct_requires_explicit_policy(self):
        with patch("backend.pipelines.video.targets.policy", return_value=dict(host=self.host, youtube_route="direct")):
            with self.assertRaises(quota.Deferred):
                self.ledger.get("videos")
            with patch.dict(os.environ, VIDEO_220_PROXY="0"):
                self.ledger.get("videos")
            self.assertEqual(self.send.call_count, 1)
            self.assertIsNone(self.send.call_args.args[2])
            self.assertFalse(self.resolve.called)
