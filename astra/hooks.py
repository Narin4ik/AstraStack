"""systemd helpers. Create isolated state and remove only resources we acquired."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import guard
import network
from common import check, run


def pins():
    for name in ["maps/metrics", "maps/sources", "xdp"]:
        (guard.PIN / name).unlink(missing_ok=True)
    if (guard.PIN / "maps").exists():
        (guard.PIN / "maps").rmdir()
    guard.PIN.rmdir()


def ingress(action, iface):
    obj = guard.PIN / "xdp"
    if action == "start":
        guard.PIN.mkdir()
        try:
            (guard.PIN / "maps").mkdir()
            run(
                "bpftool",
                "prog",
                "load",
                guard.DIR / "ingress.o",
                obj,
                "type",
                "xdp",
                "pinmaps",
                guard.PIN / "maps",
            )
            run("nft", "-f", guard.DIR / "game.nft")
            try:
                run(guard.DIR / "link", "attach", iface, obj)
            except BaseException:
                run("nft", "delete", "table", "inet", guard.TABLE)
                raise
        except BaseException:
            pins()
            raise
    else:
        check(action == "stop", action)
        run(guard.DIR / "link", "detach", iface, obj)
        pins()
        run("nft", "delete", "table", "inet", guard.TABLE)


def web(action):
    acquired = Path("/run/astrastack-web/owned")
    if action == "start":
        domains = (network.ZDIR / "hosts").read_text().splitlines()
        run("nft", "-f", "-", data=network.zap_nft(domains))
        acquired.touch()
    elif action == "stop" and acquired.exists():
        run("nft", "delete", "table", "inet", "astrastack_web")
        acquired.unlink()


if __name__ == "__main__":
    if sys.argv[1] == "web":
        web(sys.argv[2])
    elif sys.argv[1] == "ingress":
        ingress(*sys.argv[2:])
