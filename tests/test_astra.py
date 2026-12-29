import contextlib
import io
import json
import os
import pty
import select
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "astra"))
import common as c
import guard
import main
import network
import packages as pk
import snapshots as snap
import stack
import system


class Manager(unittest.TestCase):
    def setUp(self):
        c.LANG = "en"

    def test_distributions(self):
        for d, versions in pk.SYSTEMS.items():
            for version in versions:
                for channel in ("v1", "v2", "beta"):
                    a = main.parse(["install", "--channel", channel])
                    p = pk.Plan(a, (d, version))
                    self.assertEqual(
                        p.components,
                        set(
                            "wings docker tools panel php redis nginx mariadb certbot".split()
                        ),
                    )
                    self.assertEqual(
                        any(x.endswith("-intl") for x in p.packages), channel != "v1"
                    )
                    self.assertEqual(p.apt, d in ["debian", "ubuntu"])
        with self.assertRaises(c.Stop):
            pk.Plan(a, ("ubuntu", "20.04"))

    def test_subset(self):
        self.assertEqual(
            pk.Plan(main.parse(["install", "wings"])).components, {"docker", "wings"}
        )
        self.assertEqual(pk.Plan(main.parse(["install", "nginx"])).packages, ["nginx"])
        self.assertNotIn(
            "certbot",
            pk.Plan(main.parse(["install", "panel", "--tls", "http"])).components,
        )

    def test_release_pins(self):
        for name, (tag, sha) in pk.RELEASE.items():
            self.assertTrue(tag)
            for value in sha.values() if isinstance(sha, dict) else [sha]:
                self.assertRegex(value, "^[0-9a-f]{64}$")

    def test_cached_corruption(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(c, "HOME", Path(tmp)):
            sha = "0" * 64
            (Path(tmp) / (sha + "-file")).write_text("corrupt")
            with self.assertRaises(c.Stop):
                c.asset("repo", "tag", "file", sha)

    def test_help(self):
        for lang, label in [
            ("ru", "Установка"),
            ("uk", "Встановлення"),
            ("en", "Install"),
        ]:
            result = subprocess.check_output(
                [ROOT / "astrastack", "--lang", lang, "--help"], text=True
            )
            self.assertIn(label, result)
            self.assertIn("astrastack guard", result)

    def test_arrows(self):
        master, slave = pty.openpty()
        with subprocess.Popen(
            [ROOT / "astrastack", "--lang", "ru"],
            stdin=slave,
            stdout=slave,
            stderr=slave,
            env={**os.environ, "TERM": "xterm"},
        ) as proc:

            def waitfor(word):
                output = b""
                while word.encode() not in output:
                    self.assertTrue(select.select([master], [], [], 5)[0], output)
                    output += os.read(master, 8192)

            try:
                waitfor("Управление")
                import time

                time.sleep(0.08)
                os.write(master, b"\x1b[B")
                waitfor("›  2 Обновление")
                time.sleep(0.08)
                os.write(master, b"q")
                self.assertEqual(proc.wait(5), 0)
            finally:
                if proc.poll() is None:
                    proc.kill()
                os.close(master)
                os.close(slave)

    def test_first_run(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(main, "LANGFILE", Path(tmp) / "language"),
            patch("builtins.input", side_effect=["2", "17"]),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(main.parse([]).action, "exit")
            self.assertEqual(main.LANGFILE.read_text().strip(), "uk")
            self.assertEqual(c.LANG, "uk")

    def test_v2_nginx(self):
        a = main.parse(
            ["install", "panel", "--channel", "v2", "--domain", "panel.example.org"]
        )
        cfg = stack.nginx(a, pk.Plan(a))
        self.assertIn("location ^~ /assets/", cfg)
        self.assertIn("location = /index.php", cfg)
        self.assertIn("ssl_certificate", cfg)
        for name in ["a;deny.com", "../../x.org", "a.com\n", "test .org"]:
            with self.assertRaises(c.Stop):
                c.validate_domain(name)

    def test_broken_nginx(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(stack, "SITE", Path(tmp) / "site"),
            patch.object(stack, "run", side_effect=c.Stop()),
        ):
            stack.SITE.write_text("prior")
            with self.assertRaises(c.Stop):
                stack.publish_site("invalid")
            self.assertEqual(stack.SITE.read_text(), "prior")

    def test_minor_and_major(self):
        with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as s:
            for name in ["PANEL", "QUEUE", "SITE", "CRON", "STATE"]:
                s.enter_context(patch.object(stack, name, Path(tmp) / name))
            stack.PANEL.mkdir()
            (stack.PANEL / ".env").write_text("example")
            files = {}
            for path in [stack.QUEUE, stack.SITE, stack.CRON]:
                path.write_text("owned")
                files[str(path)] = c.digest(path)
            stack.STATE.write_text(
                json.dumps(
                    dict(
                        managed=files,
                        domain="panel.example.org",
                        tls="http",
                        cert="",
                        key="",
                        channel="v1",
                        version=pk.RELEASE["v1"][0],
                    )
                )
            )
            a = main.parse(["update", "panel", "--channel", "v2"])
            with self.assertRaises(c.Stop):
                stack.validate(a, pk.Plan(a))
            a.major = "UPGRADE-2"
            stack.validate(a, pk.Plan(a))
            stack.SITE.write_text("admin edit")
            with self.assertRaises(c.Stop):
                stack.validate(a, pk.Plan(a))

    def test_game_scope(self):
        a = main.parse(["guard", "--interface", "eno1", "--deny", "192.0.2.1"])
        h, nft = guard.policy(a)
        self.assertIn("FILTERING 0", h)
        self.assertNotIn("drop", nft)
        a.mode = "filter"
        with self.assertRaises(c.Stop):
            guard.policy(a)
        a.enable_filter = True
        self.assertIn("udp dport", guard.policy(a)[1])
        a.interface = "eth0;exit"
        with self.assertRaises(c.Stop):
            guard.policy(a)

    def test_resolver_and_ssh(self):
        a = main.parse(["system", "dns,ssh,firewall"])
        with patch.dict(os.environ, SSH_CONNECTION="192.0.2.1 1000 192.0.2.2 2222"):
            with self.assertRaises(c.Stop):
                system.settings(a)
            a.ssh_port = 2222
            result = system.settings(a)
            self.assertIn("77.88.8.8", result["dns"])
            self.assertIn("2222", result["firewall"])
            self.assertNotIn("flush", result["firewall"])
            self.assertNotIn("forward", result["firewall"])

    def test_tuning_rollback(self):
        with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as s:
            for name in ("BIN", "JOURNAL", "HOME"):
                s.enter_context(patch.object(system, name, Path(tmp) / name))
            system.BIN.touch()
            path = Path(tmp) / "tune"
            path.write_text("before")
            s.enter_context(patch.dict(system.FILES, tuning=path))

            def mock(*args, **kw):
                if args[:2] == ("sysctl", "-p"):
                    raise c.Stop("failure")
                return "1024"

            s.enter_context(patch.object(system, "run", side_effect=mock))
            with self.assertRaises(c.Stop):
                system.apply(main.parse(["system", "tuning"]))
            self.assertEqual(path.read_text(), "before")
            self.assertEqual(c.config(system.JOURNAL), {})

    def test_snapshot(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(snap, "secure"),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            root = Path(tmp)
            games = root / "volumes"
            games.mkdir()
            (games / "game").write_text("content")
            backup = snap.snapshot(root / "backup", ["games"], games=games)
            self.assertEqual(backup.stat().st_mode & 0o777, 0o700)
            snap.restore(backup, root / "restored", None)
            self.assertEqual((root / "restored/games/game").read_text(), "content")
            with self.assertRaises(c.Stop):
                snap.restore(backup, games, None)
            (backup / "games/game").write_text("tampered")
            with self.assertRaises(c.Stop):
                snap.verify(backup)
            self.assertEqual((games / "game").read_text(), "content")

    def test_reject_paths(self):
        with self.assertRaises(c.Stop):
            snap.secure(Path("/tmp/unsafe"))
        with self.assertRaises(c.Stop):
            snap.dbname("panel; drop")

    def test_zapret_scope(self):
        with patch.object(
            network.socket,
            "getaddrinfo",
            return_value=[(0, 0, 0, 0, ("93.184.216.34", 443))],
        ):
            rule = network.zap_nft(["example.org"])
            self.assertIn("tcp dport 443", rule)
            self.assertIn("output", rule)
            self.assertNotIn("forward", rule)
            self.assertNotIn("udp", rule)

    def test_telegram(self):
        a = main.parse(
            ["connect", "--services", "telegram", "--telegram-ip", "192.0.2.1"]
        )
        with (
            patch.object(network, "active", return_value=False),
            patch.object(
                network,
                "run",
                side_effect=["302", "192.0.2.0/24", '{"ok":false,"error_code":404}'],
            ) as mock,
            contextlib.redirect_stdout(io.StringIO()),
        ):
            network.probe(a)
            args = mock.call_args.args
            self.assertIn("api.telegram.org:443:192.0.2.1", args)
            self.assertNotIn("-k", args)


if __name__ == "__main__":
    unittest.main()
