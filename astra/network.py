import ipaddress
import re
import socket
import sys
import tempfile
import time
from pathlib import Path

import guard
import system
from common import (
    BIN,
    UNITS,
    Stop,
    active,
    asset,
    check,
    run,
    tr,
    validate_domain,
    write,
)
from packages import RELEASE, Plan

HOSTS = {
    "discord": ["discord.com", "gateway.discord.gg", "cdn.discordapp.com"],
    "telegram": ["api.telegram.org"],
    "github": [
        "github.com",
        "api.github.com",
        "codeload.github.com",
        "raw.githubusercontent.com",
    ],
    "docker": ["registry-1.docker.io", "auth.docker.io", "hub.docker.com"],
}
ZUNIT = UNITS / "astrastack-zapret2.service"
ZDIR = Path("/opt/astrastack-zapret2")


def hosts(a):
    result = []
    for name in a.services.split(","):
        check(name in HOSTS, "--services")
        result.extend(HOSTS[name])
    if a.extra:
        result.extend(validate_domain(d) for d in a.extra.split(","))
    check(len(result) <= 64, "--extra")
    return sorted(set(result))


def probe(a):
    check(
        not active(ZUNIT.name) if Path("/run/systemd/system").exists() else True,
        "zapret --mode disable",
    )
    targets = [[]]
    if a.container:
        check(re.fullmatch("[a-zA-Z0-9][a-zA-Z0-9_.-]*", a.container), "--container")
        targets.append(["docker", "exec", a.container])
    for prefix in targets:
        base = [
            *prefix,
            "curl",
            "-q",
            "--noproxy",
            "*",
            "--proto",
            "=https",
            "--max-time",
            "8",
            "-sS",
        ]
        for domain in hosts(a):
            label = (a.container if prefix else "host") + " / " + domain
            try:
                code = run(
                    *base,
                    "-o",
                    "/dev/null",
                    "-w",
                    "%{http_code}",
                    "https://" + domain + "/",
                )
                print(label, "TLS · HTTP", code)
            except (Stop, OSError) as e:
                print(label, "×", e)
            if domain == "api.telegram.org" and a.telegram_ip:
                addr = ipaddress.IPv4Address(a.telegram_ip)
                ranges = run(
                    *base, "-f", "https://core.telegram.org/resources/cidr.txt"
                )
                check(
                    any(addr in ipaddress.ip_network(r) for r in ranges.split()),
                    "Telegram CIDR",
                )
                body = run(
                    *base,
                    "--resolve",
                    f"{domain}:443:{addr}",
                    "https://api.telegram.org/bot0:invalid/getMe",
                )
                import json

                payload = json.loads(body)
                check(
                    payload.get("ok") is False
                    and payload.get("error_code") in (401, 404),
                    "Telegram TLS/API",
                )
                print(label, addr, "✓ TLS/API · --resolve")
    print(
        tr(
            "HTTP status cannot identify DPI or routing blocks.",
            "Код HTTP не определяет DPI или блокировку маршрута.",
            "Код HTTP не визначає DPI чи блокування маршруту.",
        )
    )


def zap_args(a):
    check(a.strategy in ("split", "disorder"), "--strategy")
    action = "multisplit" if a.strategy == "split" else "multidisorder"
    return [
        str(ZDIR / "nfqws2"),
        "--qnum=24761",
        "--user=nobody",
        "--fwmark=0x40000000",
        "--lua-init=@" + str(ZDIR / "lua/zapret-lib.lua"),
        "--lua-init=@" + str(ZDIR / "lua/zapret-antidpi.lua"),
        "--filter-tcp=443",
        "--filter-l7=tls",
        "--hostlist=" + str(ZDIR / "hosts"),
        "--payload=tls_client_hello",
        "--lua-desync=" + action + ":pos=1,midsld",
    ]


def zap_nft(domains):
    ips = sorted(
        {
            v[4][0]
            for name in domains
            for v in socket.getaddrinfo(name, 443, socket.AF_INET, socket.SOCK_STREAM)
            if ipaddress.ip_address(v[4][0]).is_global
        }
    )
    check(ips, "DNS")
    return f"""create table inet astrastack_web
add chain inet astrastack_web output {{ type filter hook output priority -145; policy accept; }}
add rule inet astrastack_web output meta mark & 0x40000000 == 0 ip daddr {{ {", ".join(ips)} }} tcp dport 443 ct original packets 1-12 counter queue num 24761 bypass
"""


def install_zap(a, p):
    tag, sha = RELEASE["zapret2"]
    src = asset("bol-van/zapret2", tag, "zapret2-" + tag + ".tar.gz", sha)
    if ZDIR.exists():
        check((ZDIR / "release").read_text() == sha, ZDIR)
        return
    arch = "x86_64" if p.arch == "amd64" else "arm64"
    root = "zapret2-" + tag
    ZDIR.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ZDIR.parent) as tmp:
        run(
            "tar",
            "--no-same-owner",
            "-xzf",
            src,
            "-C",
            tmp,
            f"{root}/binaries/linux-{arch}/nfqws2",
            root + "/lua",
        )
        srcdir = Path(tmp) / root
        (srcdir / "binaries" / ("linux-" + arch) / "nfqws2").rename(srcdir / "nfqws2")
        srcdir.chmod(0o755)
        (srcdir / "nfqws2").chmod(0o755)
        (srcdir / "lua").chmod(0o755)
        for lua in (srcdir / "lua").glob("*.lua"):
            lua.chmod(0o644)
        write(srcdir / "release", sha)
        srcdir.rename(ZDIR)


def zap(a):
    if a.mode == "disable":
        check(ZUNIT.exists() and "AstraStack HTTPS" in ZUNIT.read_text(), ZUNIT)
        run("systemctl", "disable", "--now", ZUNIT.name)
        return
    check(
        not ZUNIT.exists()
        or ("AstraStack HTTPS" in ZUNIT.read_text() and not active(ZUNIT.name)),
        ZUNIT,
    )
    hook = BIN.resolve().parent / "astra/hooks.py"
    check(hook.is_file(), "astrastack setup")
    a.action, a.components = "install", "zapret2"
    p = Plan(a)
    p.packages_apply()
    install_zap(a, p)
    args = zap_args(a)
    domains = hosts(a)
    write(ZDIR / "hosts", "\n".join(domains) + "\n", 0o644)
    run(*args, "--dry-run")
    rules = zap_nft(domains)
    run("nft", "-c", "-f", "-", data=rules)

    write(
        ZUNIT,
        f"""[Unit]
Description=AstraStack HTTPS
After=network-online.target
Wants=network-online.target
[Service]
Type=simple
ExecStart={" ".join(args)}
RuntimeDirectory=astrastack-web
ExecStartPost={sys.executable} -IB {hook} web start
ExecStopPost={sys.executable} -IB {hook} web stop
NoNewPrivileges=yes
ProtectHome=yes
ProtectSystem=strict
[Install]
WantedBy=multi-user.target
""",
        0o644,
    )
    run("systemctl", "daemon-reload")
    run("systemctl", "start", ZUNIT.name)
    run("systemctl", "enable", ZUNIT.name)


def cache_files():
    return sorted(
        p
        for root, pattern in [
            (Path("/var/cache/apt/archives"), "*.deb"),
            (Path("/var/cache/dnf"), "*/packages/*.rpm"),
        ]
        for p in root.glob(pattern)
        if p.resolve() == p
        if p.is_file()
        and not p.is_symlink()
        and p.stat().st_mtime < time.time() - 30 * 86400
    )


def clean(files):
    for path in set(files) & set(cache_files()):
        path.unlink()


def plan(a):
    if a.action == "guard":
        if a.mode == "stats":
            guard.stats()
            return
        if a.mode != "detach":
            print(*guard.policy(a))
        else:
            print(guard.UNIT, "→ off")
        return lambda: guard.guard(a)
    if a.action == "connect":
        print(*hosts(a))
        if not a.dry_run:
            probe(a)
        return
    if a.action == "zapret":
        check(a.mode in ("enable", "disable"), "--mode")
        if a.mode == "enable":
            print(*hosts(a), *zap_args(a))
        else:
            print(ZUNIT, "→ off")
        return lambda: zap(a)
    if a.action == "system":
        for k, v in system.settings(a).items():
            print(k, v)
        return lambda: system.apply(a)
    if a.action == "rollback":
        print(system.JOURNAL)
        return system.rollback
    if a.action == "clean":
        files = cache_files()
        print(len(files), "*.deb / *.rpm > 30d", *files, sep="\n")
        return lambda: clean(files)
    raise Stop(a.action)
