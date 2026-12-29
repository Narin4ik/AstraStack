import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "astra"))
import common
import guard
import hooks
import main
import packages


class Ownership(unittest.TestCase):
    def test_foreign_pin_protected(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(guard, "PIN", Path(tmp)),
            patch.object(hooks, "run") as run,
        ):
            with self.assertRaises(FileExistsError):
                hooks.ingress("start", "test0")
            run.assert_not_called()

    def test_reject_foreign_table(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(guard, "PIN", Path(tmp) / "pin"),
            patch.object(hooks, "run", side_effect=[None, common.Stop()]) as run,
        ):
            with self.assertRaises(common.Stop):
                hooks.ingress("start", "test0")
            self.assertFalse(guard.PIN.exists())
            self.assertEqual(run.call_count, 2)

    def test_attach_failure_removes_table(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(guard, "PIN", Path(tmp) / "pin"),
            patch.object(
                hooks, "run", side_effect=[None, None, common.Stop(), None]
            ) as run,
        ):
            with self.assertRaises(common.Stop):
                hooks.ingress("start", "test0")
            self.assertFalse(guard.PIN.exists())
            run.assert_called_with("nft", "delete", "table", "inet", guard.TABLE)

    def test_detach_failure_preserves_state(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(guard, "PIN", Path(tmp)),
            patch.object(hooks, "run", side_effect=common.Stop()),
        ):
            pin = guard.PIN / "xdp"
            pin.touch()
            with self.assertRaises(common.Stop):
                hooks.ingress("stop", "test0")
            self.assertTrue(pin.exists())

    def test_docker_cli(self):
        p = packages.Plan(main.parse(["install", "wings"]), ("debian", "13"))
        self.assertIn("docker-cli", p.packages)
        with (
            patch.object(p, "installed", return_value=True),
            patch.object(packages, "run") as mock,
        ):
            p.packages_apply()
            mock.assert_not_called()

    def test_sensitive_arguments_never_logged(self):
        with self.assertRaises(common.Stop) as err:
            common.run("/bin/false", "secret-password", data="secret-password")
        self.assertNotIn("secret-password", str(err.exception))
