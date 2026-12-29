import ipaddress
import json
from pathlib import Path
import re
import shutil
import sysconfig

from common import BASE, HOME, UNITS, BIN, check, numbered, run, write
from packages import Plan

DIR = HOME / "guard"
UNIT = UNITS / "astrastack-xdp.service"
PIN = Path("/sys/fs/bpf/astrastack")
TABLE = "astrastack_game"


def policy(a):
    check(re.fullmatch("[A-Za-z0-9][A-Za-z0-9_.-]{0,14}", a.interface), "--interface")
    ports = sorted({numbered(x, 1, 65535) for x in a.ports.split(",")})

    def addresses(s):
        return {int(ipaddress.IPv4Address(ip)) for ip in s.split(",")} if s else set()

    allow, deny = addresses(a.allow), addresses(a.deny)
    check(
        not allow.intersection(deny) and max(len(allow), len(deny), len(ports)) <= 64,
        "--allow / --deny / --ports",
    )
    check(a.mode in ("monitor", "filter"), "--mode")
    check(a.mode != "filter" or a.enable_filter, "--enable-filter")

    def macro(name, values):
        expr = " || ".join(f"(x)=={v}U" for v in sorted(values)) or "0"
        return f"#define {name}(x) ({expr})\n"

    header = macro("GAME", ports) + macro("ALLOW", allow) + macro("DENY", deny)
    header += f"""#define PPS {numbered(a.pps, 1, 10000000)}
#define HPS {numbered(a.handshakes, 1, 1000000)}
#define PROPERTY {numbered(a.property, 0, 31)}
#define FILTERING {int(a.mode == "filter")}
"""
    rule = f'iifname "{a.interface}" meta nfproto ipv4 udp dport {{ {", ".join(map(str, ports))} }}'
    nft = f"""create table inet {TABLE}
add chain inet {TABLE} observe {{ type filter hook prerouting priority -150; policy accept; }}
add rule inet {TABLE} observe {rule} counter
"""
    if deny and a.mode == "filter":
        ips = ", ".join(str(ipaddress.IPv4Address(ip)) for ip in sorted(deny))
        nft += (
            f"add rule inet {TABLE} observe {rule} ip saddr {{ {ips} }} counter drop\n"
        )
    return header, nft


def compile_program(dest, header):
    write(dest / "policy.h", header)
    include = sysconfig.get_config_var("MULTIARCH")
    run(
        "clang",
        "-O2",
        "-g",
        "-target",
        "bpf",
        "-I",
        dest,
        "-I",
        "/usr/include/" + str(include),
        "-c",
        BASE / "ingress.c",
        "-o",
        dest / "ingress.o",
    )
    run("clang", BASE / "link.c", "-lbpf", "-o", dest / "link")


def guard(a):
    if a.mode == "detach":
        check(UNIT.exists() and (DIR / "policy.h").exists(), UNIT)
        run("systemctl", "disable", "--now", UNIT.name)
        check(not PIN.exists(), PIN)
        return
    header, nft = policy(a)
    check(BIN.exists() and (Path("/sys/class/net") / a.interface).exists(), a.interface)
    if UNIT.exists():
        check(not PIN.exists() and "AstraStack ingress" in UNIT.read_text(), UNIT)
    a.action, a.components = "install", "xdp"
    Plan(a).packages_apply()
    DIR.mkdir(mode=0o700, exist_ok=True)
    compile_program(DIR, header)
    write(DIR / "game.nft", nft)
    run("nft", "-c", "-f", DIR / "game.nft")
    bp = shutil.which("bpftool")
    check(bp, "bpftool")
    write(
        UNIT,
        f"""[Unit]
Description=AstraStack ingress
After=network-online.target
Wants=network-online.target
[Service]
Type=oneshot
RemainAfterExit=yes
ExecStartPre=/usr/bin/mkdir {PIN}
ExecStartPre=/usr/bin/mkdir {PIN}/maps
ExecStartPre={bp} prog load {DIR}/ingress.o {PIN}/xdp type xdp pinmaps {PIN}/maps
ExecStartPre=/usr/sbin/nft -f {DIR}/game.nft
ExecStart={DIR}/link attach {a.interface} {PIN}/xdp
ExecStop={DIR}/link detach {a.interface} {PIN}/xdp
ExecStopPost=-/usr/sbin/nft delete table inet {TABLE}
ExecStopPost=-/usr/bin/unlink {PIN}/maps/metrics
ExecStopPost=-/usr/bin/unlink {PIN}/maps/sources
ExecStopPost=-/usr/bin/unlink {PIN}/xdp
ExecStopPost=-/usr/bin/rmdir {PIN}/maps
ExecStopPost=-/usr/bin/rmdir {PIN}
[Install]
WantedBy=multi-user.target
""",
        0o644,
    )
    run("systemctl", "daemon-reload")
    run("systemctl", "start", UNIT.name)
    run("systemctl", "enable", UNIT.name)


def stats():
    values = json.loads(
        run("bpftool", "-j", "map", "dump", "pinned", PIN / "maps/metrics")
    )
    names = ["seen", "allow", "deny", "rate", "connect", "would_drop", "dropped"]

    def number(v):
        if isinstance(v, int):
            return v
        return int.from_bytes(bytes(int(b, 16) for b in v), "little")

    for entry in values:
        print(names[number(entry["key"])], number(entry["value"]))
    print(run("nft", "list", "table", "inet", TABLE))
