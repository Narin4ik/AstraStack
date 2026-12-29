"""Run only under unshare --mount --net on a disposable Linux CI runner."""

import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "astra"))
import guard
import hooks
import main
import network
import system


def cmd(*args, data=None):
    return subprocess.run(
        args, check=True, text=True, input=data, stdout=subprocess.PIPE
    ).stdout.strip()


if (
    Path("/proc/self/ns/net").stat().st_ino == Path("/proc/1/ns/net").stat().st_ino
    or Path("/proc/self/ns/mnt").stat().st_ino == Path("/proc/1/ns/mnt").stat().st_ino
):
    sys.exit("isolation required")
if [dev["ifname"] for dev in json.loads(cmd("ip", "-j", "link"))] != ["lo"]:
    sys.exit("expected only loopback")
hooks.run = cmd
cmd("ip", "link", "add", "game0", "type", "dummy")
cmd("ip", "link", "set", "game0", "up")
cmd(
    "nft",
    "--check",
    "-f",
    "-",
    data=system.settings(main.parse(["system", "firewall"]))["firewall"],
)
cmd("nft", "--check", "-f", "-", data=network.zap_nft(["93.184.216.34"]))
with TemporaryDirectory() as tmp:
    guard.DIR = Path(tmp)
    fs = guard.DIR / "bpffs"
    fs.mkdir()
    guard.PIN = fs / "private"
    cmd("mount", "-t", "bpf", "bpf", fs)
    try:
        for mode in ("monitor", "filter"):
            args = main.parse(
                [
                    "guard",
                    "--mode",
                    mode,
                    "--interface",
                    "game0",
                    "--ports",
                    "7777,7778",
                    "--deny",
                    "192.0.2.3",
                    "--enable-filter",
                ]
            )
            header, nft = guard.policy(args)
            guard.compile_program(guard.DIR, header)
            (guard.DIR / "game.nft").write_text(nft)
            hooks.ingress("start", "game0")
            try:
                assert "xdp" in json.loads(cmd("ip", "-j", "link", "show", "game0"))[0]
                guard.stats()
            finally:
                hooks.ingress("stop", "game0")
            assert "xdp" not in json.loads(cmd("ip", "-j", "link", "show", "game0"))[0]
            assert guard.TABLE not in cmd("nft", "list", "tables")
            print("isolated", mode, "attach, counters and detach OK")
    finally:
        cmd("umount", fs)
