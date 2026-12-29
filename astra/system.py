import ipaddress
import json
import os
import re
import shutil
import sys
import time
from pathlib import Path

from common import BIN, HOME, UNITS, active, check, config, numbered, run, tr, write
from packages import detect

DNS = {
    "yandex": "77.88.8.8 77.88.8.1",
    "quad9": "9.9.9.9 149.112.112.112",
    "google": "8.8.8.8 8.8.4.4",
}
FILES = {
    "ssh": Path("/etc/ssh/sshd_config.d/00-astrastack.conf"),
    "dns": Path("/etc/systemd/resolved.conf.d/90-astrastack.conf"),
    "tuning": Path("/etc/sysctl.d/90-astrastack.conf"),
    "firewall": UNITS / "astrastack-firewall.service",
    "swap": UNITS / "var-lib-astrastack-swap.swap",
    "fail2ban": Path("/etc/fail2ban/jail.d/astrastack.local"),
}
JOURNAL = HOME / "rollback.json"
SWAP = HOME / "swap"
RULES = HOME / "firewall.nft"
TIMER = "astrastack-revert"
KEYS = {
    "net.core.rmem_max": 8388608,
    "net.core.wmem_max": 8388608,
    "net.core.somaxconn": 4096,
}


def settings(a):
    options = a.components.split(",")
    check(
        set(options) <= set(FILES) | {"timezone", "updates"}
        and len(options) == len(set(options)),
        "system",
    )
    numbered(a.swap, 1, 32)
    port = numbered(a.ssh_port, 1, 65535)
    check(a.resolver in DNS, "--resolver")
    check(
        re.fullmatch("[A-Za-z0-9_+/-]+", a.zone)
        and (Path("/usr/share/zoneinfo") / a.zone).is_file()
        and not a.zone.startswith("/"),
        "--zone",
    )
    remote = os.getenv("SSH_CONNECTION", "").split()
    if remote:
        check(
            len(remote) == 4
            and (
                str(port) == remote[3]
                or not set(options) & {"firewall", "ssh", "fail2ban"}
            ),
            "--ssh-port",
        )
    ignore = str(ipaddress.ip_address(remote[0])) if remote else ""
    return {
        k: v
        for k, v in {
            "dns": f"[Resolve]\nDNS=\nDNS={DNS[a.resolver]}\nFallbackDNS=\nDomains=~.\n",
            "timezone": a.zone,
            "updates": "apt-daily.timer"
            if detect()[0] in ("debian", "ubuntu")
            else "dnf-makecache.timer",
            "ssh": "MaxAuthTries 6\nLoginGraceTime 90\nPermitEmptyPasswords no\nX11Forwarding no\n",
            "fail2ban": f"[sshd]\nenabled = true\nport = {port}\nbackend = systemd\nignoreip = 127.0.0.1/8 ::1 {ignore}\nmaxretry = 8\nbantime = 10m\n",
            "tuning": KEYS,
            "swap": f"[Unit]\nDescription=AstraStack {a.swap} GiB\n[Swap]\nWhat={SWAP}\n[Install]\nWantedBy=swap.target\n",
            "firewall": f"""create table inet astrastack_host
add chain inet astrastack_host input {{ type filter hook input priority -5; policy accept; }}
add rule inet astrastack_host input iifname "lo" accept
add rule inet astrastack_host input ct state established,related accept
add rule inet astrastack_host input tcp dport {{ {", ".join(map(str, sorted({port, 80, 443, 8080, 2022})))} }} accept
add rule inet astrastack_host input ct state invalid counter drop
add rule inet astrastack_host input tcp dport {{ 3306, 6379, 19999 }} counter drop
""",
        }.items()
        if k in options
    }


def rollback():
    saved = config(JOURNAL)
    check(saved, JOURNAL)
    for key, old in reversed(list(saved.items())):
        if key == "timezone":
            run("timedatectl", "set-timezone", old)
        elif key == "updates":
            if not old["enabled"]:
                run("systemctl", "disable", "--now", old["unit"])
        else:
            path = FILES[key]
            if key in ("firewall", "swap") and path.exists():
                run("systemctl", "disable", "--now", path.name)
            if old.get("file") is None:
                path.unlink(missing_ok=True)
            else:
                write(path, old["file"], 0o644)
            if key == "ssh":
                run("sshd", "-t")
                run("systemctl", "reload", old["service"])
            if key == "fail2ban":
                run("systemctl", "restart", "fail2ban")
            if key == "dns":
                run("systemctl", "restart", "systemd-resolved")
            if key == "tuning":
                for k, v in old["sysctl"].items():
                    run("sysctl", "-w", f"{k}={v}")
            run("systemctl", "daemon-reload")
        del saved[key]
        write(JOURNAL, json.dumps(saved))


def apply(a):
    changes = settings(a)
    saved = {}
    check(BIN.is_file(), BIN)
    last = config(JOURNAL)
    if last:
        write(HOME / f"rollback-{time.time_ns()}.json", json.dumps(last))
    if "fail2ban" in changes:
        check(active("fail2ban"), "astrastack install fail2ban")
    if "firewall" in changes:
        check(
            shutil.which("nft")
            and "astrastack_host" not in run("nft", "list", "tables"),
            "nft",
        )
    if "dns" in changes:
        check(
            active("systemd-resolved")
            and Path("/etc/resolv.conf").resolve()
            == Path("/run/systemd/resolve/stub-resolv.conf"),
            "systemd-resolved",
        )
    if "ssh" in changes:
        run("sshd", "-t")
    if "swap" in changes:
        check(
            not SWAP.exists() and shutil.disk_usage(HOME).free > (a.swap + 2) * 2**30,
            SWAP,
        )
    risky = bool(set(changes) & {"firewall", "ssh", "dns", "fail2ban"})
    if risky:
        check(not active(TIMER + ".timer"), TIMER)
        check(
            sys.stdin.isatty(),
            tr(
                "Interactive terminal required",
                "Нужен интерактивный терминал",
                "Потрібен інтерактивний термінал",
            ),
        )
        check("swap" not in changes, "system swap")
        write(JOURNAL, "{}")
        run(
            "systemd-run",
            "--unit=" + TIMER,
            "--on-active=180s",
            "--property=Restart=on-failure",
            "--property=RestartSec=15s",
            BIN,
            "rollback",
            "--apply",
            "--yes",
        )
    try:
        for k, v in changes.items():
            old = {}
            if k == "timezone":
                old = run("timedatectl", "show", "-p", "Timezone", "--value")
            elif k == "updates":
                old = {
                    "unit": v,
                    "enabled": run("systemctl", "is-enabled", v, ok=(0, 1))
                    == "enabled",
                }
            else:
                path = FILES[k]
                check(not path.is_symlink(), path)
                if path.exists():
                    if path.read_text() == v:
                        continue
                    check(k not in ("swap", "firewall"), path)
                    old["file"] = path.read_text()
                if k == "ssh":
                    old["service"] = "ssh" if active("ssh") else "sshd"
                if k == "tuning":
                    old["sysctl"] = {key: int(run("sysctl", "-n", key)) for key in KEYS}
                    v = "".join(
                        f"{key} = {max(value, old['sysctl'][key])}\n"
                        for key, value in KEYS.items()
                    )
            saved[k] = old
            write(JOURNAL, json.dumps(saved))
            if k == "updates":
                run("systemctl", "enable", "--now", v)
            elif k == "timezone":
                run("timedatectl", "set-timezone", v)
            else:
                if k == "swap":
                    run(
                        "dd",
                        "if=/dev/zero",
                        "of=" + str(SWAP),
                        "bs=1M",
                        f"count={a.swap * 1024}",
                        "conv=excl",
                    )
                    SWAP.chmod(0o600)
                    run("mkswap", SWAP)
                if k == "firewall":
                    run("nft", "-c", "-f", "-", data=v)
                    write(RULES, v)
                    v = f"""[Unit]
Description=AstraStack host firewall
After=nftables.service
[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/sbin/nft -f {RULES}
ExecStop=/usr/sbin/nft delete table inet astrastack_host
[Install]
WantedBy=multi-user.target
"""
                write(path, v, 0o644)
                if k in ("swap", "firewall"):
                    run("systemctl", "daemon-reload")
                    run("systemctl", "enable", "--now", path.name)
                if k == "ssh":
                    run("sshd", "-t")
                    run("systemctl", "reload", old["service"])
                if k == "dns":
                    run("systemctl", "restart", "systemd-resolved")
                    run("timeout", "15", "resolvectl", "query", "github.com")
                if k == "fail2ban":
                    run("fail2ban-client", "-t")
                    run("systemctl", "restart", "fail2ban")
                if k == "tuning":
                    run("sysctl", "-p", path)
        if risky:
            import select

            print(
                tr(
                    "Verify a second SSH session, type KEEP within 90 s",
                    "Проверьте второе SSH-подключение, введите KEEP за 90 с",
                    "Перевірте друге SSH-з’єднання, введіть KEEP за 90 с",
                ),
                flush=True,
            )
            check(
                select.select([sys.stdin], [], [], 90)[0] and input() == "KEEP", "KEEP"
            )
            run("systemctl", "stop", TIMER + ".timer")
    except BaseException:
        if saved:
            rollback()
        if risky:
            run("systemctl", "stop", TIMER + ".timer")
        raise
