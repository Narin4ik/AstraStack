import os
import platform
import shutil
import tempfile
from pathlib import Path

from common import BASE, check, config, run, write

RELEASE = config(BASE / "releases.json")
FULL = "panel,wings,tools"
SYSTEMS = {
    "debian": ["12", "13"],
    "ubuntu": ["22.04", "24.04", "26.04"],
    "rocky": ["8", "9", "10"],
    "almalinux": ["8", "9", "10"],
}
ARCH = {"x86_64": "amd64", "aarch64": "arm64"}
OPTIONS = "nginx mariadb redis php docker certbot panel wings tools netdata fail2ban nftables zapret2 xdp".split()


def detect():
    info = dict(
        line.split("=", 1)
        for line in Path("/etc/os-release").read_text().splitlines()
        if "=" in line
    )
    distro, version = [info[k].strip('"') for k in ["ID", "VERSION_ID"]]
    return distro, version if distro == "ubuntu" else version.split(".")[0]


class Plan:
    def __init__(self, a, osinfo=None):
        self.distro, self.version = osinfo or detect()
        d, v = self.distro, self.version
        check(v in SYSTEMS.get(d, []), f"{d} {v}")
        self.apt = d in ("debian", "ubuntu")
        self.arch = ARCH.get(platform.machine())
        check(self.arch, "amd64 / arm64")
        self.php = "8.4" if d == "debian" and v == "13" and a.channel != "v1" else "8.3"
        self.bin = "/usr/bin/php" + (self.php if self.apt else "")
        self.sock = (
            f"/run/php/php{self.php}-fpm.sock"
            if self.apt
            else "/run/php-fpm/astrastack.sock"
        )
        self.user = "www-data" if self.apt else "nginx"
        cache = "redis-server" if self.apt else ("valkey" if v == "10" else "redis")
        self.units = {
            "php": "php" + self.php + "-fpm" if self.apt else "php-fpm",
            "redis": cache,
            "nginx": "nginx",
            "mariadb": "mariadb",
            "docker": "docker",
            "netdata": "netdata",
            "fail2ban": "fail2ban",
            "wings": "wings",
            "panel": "pteroq",
            "certbot": "certbot.timer" if self.apt else "certbot-renew.timer",
            "xdp": "astrastack-xdp",
            "zapret2": "astrastack-zapret2",
        }
        self.action = a.action
        self.components = set(
            (FULL if a.components == "full" else a.components).split(",")
        )
        check(self.components <= set(OPTIONS), "--components")
        if a.components == "full" and a.action in ("status", "diagnostics"):
            self.components = set(OPTIONS)
        if a.action == "install":
            if "panel" in self.components:
                self.components.update(["nginx", "php", "mariadb", "redis"])
                if a.tls == "le":
                    self.components.add("certbot")
            if "wings" in self.components:
                self.components.add("docker")
        self.sources = []
        if "php" in self.components:
            if self.apt:
                if (d == "debian" and self.php == "8.3") or v == "26.04":
                    self.sources.append("sury")
                if v == "22.04":
                    self.sources.append("ppa:ondrej/php")
            elif v != "10":
                self.sources.append("remi-8.3")
        if not self.apt:
            if self.components.intersection(
                {"php", "netdata", "certbot", "fail2ban", "xdp"}
            ):
                self.sources.insert(0, "epel")
            if "docker" in self.components:
                self.sources.append("docker-ce")
        if "netdata" in self.components:
            self.sources.append("netdata")
        if v == "22.04" and "mariadb" in self.components and a.channel != "v1":
            self.sources.append("mariadb-10.11")
        php_ext = "cli common fpm gd mbstring bcmath xml curl zip".split() + (
            ["mysql"] if self.apt else ["mysqlnd", "process", "pdo"]
        )
        if not self.apt:
            php_ext.extend(["sodium", "opcache"])
        if a.channel != "v1":
            php_ext.append("intl")
        self.mapping = {
            "php": [
                "php" + (self.php if self.apt else "") + "-" + item for item in php_ext
            ],
            "redis": [cache],
            "nginx": ["nginx"],
            "certbot": ["certbot"],
            "mariadb": ["mariadb-server", "mariadb-client" if self.apt else "mariadb"],
            "panel": [
                "unzip",
                "tar",
                "curl",
                "ca-certificates",
                "cron" if self.apt else "cronie",
            ],
            "docker": ["docker.io"]
            + (["docker-cli"] if d == "debian" and v == "13" else [])
            if self.apt
            else ["docker-ce", "docker-ce-cli", "containerd.io"],
            "wings": ["curl", "ca-certificates"],
            "netdata": ["netdata"],
            "fail2ban": ["fail2ban"],
            "nftables": ["nftables"],
            "tools": [
                "curl",
                "bind9-dnsutils" if self.apt else "bind-utils",
                "iproute2" if self.apt else "iproute",
                "ethtool",
                "mtr-tiny" if self.apt else "mtr",
                "sysstat",
            ],
            "xdp": [
                "clang",
                "libc6-dev" if self.apt else "glibc-devel",
                "libbpf-dev" if self.apt else "libbpf-devel",
                "linux-libc-dev" if self.apt else "kernel-headers",
                "bpftool" if d != "ubuntu" else "linux-tools-common",
                "nftables",
                "iproute2" if self.apt else "iproute",
            ],
            "zapret2": ["curl", "ca-certificates", "nftables", "tar"],
        }
        if d == "ubuntu":
            self.mapping["xdp"].append("linux-tools-" + platform.release())
        if not self.apt:
            self.mapping["panel"].extend(
                ["policycoreutils-python-utils", "selinux-policy-targeted"]
            )
        self.packages = sorted(
            set(
                p
                for c in self.components
                for p in self.mapping[c]
                if a.action == "install" or c not in ("panel", "wings", "zapret2")
            )
        )
        self.selected = [c for c in OPTIONS if c in self.components]

    def installed(self, pkg):
        if self.apt:
            return (
                run("dpkg-query", "-W", "-f=${db:Status-Status}", pkg, ok=(0, 1))
                == "installed"
            )
        return bool(run("rpm", "-q", "--qf", "%{NAME}", pkg, ok=(0, 1)) == pkg)

    def packages_apply(self):
        packages = self.packages
        if self.action == "install":
            if (
                "docker" in self.components
                and shutil.which("dockerd")
                and shutil.which("docker")
            ):
                packages = [x for x in packages if x not in self.mapping["docker"]]
            packages = [p for p in packages if not self.installed(p)]
        if not packages:
            return
        if self.action == "update":
            check(all(self.installed(p) for p in packages), "install")
        if self.apt:
            os.environ["DEBIAN_FRONTEND"] = "noninteractive"
            run("apt-get", "-o", "APT::Update::Error-Mode=any", "update")
            sources = [
                source
                for source in self.sources
                if any(
                    pkg.startswith(
                        {"mariadb-10.11": "mariadb", "netdata": "netdata"}.get(
                            source, "php"
                        )
                    )
                    for pkg in packages
                )
            ]
            if sources and self.action != "update":
                run(
                    "apt-get",
                    "install",
                    "--no-install-recommends",
                    "--no-remove",
                    "-y",
                    "curl",
                    "ca-certificates",
                    "gnupg",
                )
                for source in sources:
                    self.source(source)
                run("apt-get", "-o", "APT::Update::Error-Mode=any", "update")
            args = {
                "install": ["--no-upgrade"],
                "update": ["--only-upgrade"],
                "repair": ["--reinstall"],
            }[self.action]
            run(
                "apt-get",
                "-y",
                "--no-remove",
                "--no-install-recommends",
                "install",
                *args,
                *packages,
            )
        else:
            if self.action != "update":
                for source in self.sources:
                    self.source(source)
                if (
                    "mariadb" in self.components
                    and self.version != "10"
                    and not shutil.which("mariadbd")
                ):
                    run("dnf", "-y", "module", "enable", "mariadb:10.11")
            run(
                "dnf",
                "-y",
                {"install": "install", "update": "upgrade", "repair": "reinstall"}[
                    self.action
                ],
                *packages,
            )

    def source(self, name):
        if name == "netdata":
            if not self.apt:
                run("dnf", "install", "-y", "gnupg2", "curl", "ca-certificates")
            self.netdata()
        elif name == "ppa:ondrej/php":
            run("apt-get", "-y", "--no-remove", "install", "software-properties-common")
            run("add-apt-repository", "-y", name)
        elif name in ("sury", "mariadb-10.11"):
            url, repo, suite = (
                (
                    "https://packages.sury.org/php/apt.gpg",
                    "https://packages.sury.org/php/",
                    {"12": "bookworm", "13": "trixie", "26.04": "resolute"}[
                        self.version
                    ],
                )
                if name == "sury"
                else (
                    "https://mariadb.org/mariadb_release_signing_key.pgp",
                    "https://dlm.mariadb.com/repo/mariadb-server/10.11/repo/ubuntu",
                    "jammy",
                )
            )
            key = Path("/etc/apt/keyrings") / ("astrastack-" + name + ".gpg")
            key.parent.mkdir(mode=0o755, exist_ok=True)
            temp = key.with_suffix(".tmp")
            run(
                "curl",
                "-fsSL",
                "--proto",
                "=https",
                "--proto-redir",
                "=https",
                "-o",
                temp,
                url,
            )
            run("gpg", "--batch", "--yes", "--dearmor", "-o", key, temp)
            key.chmod(0o644)
            temp.unlink()
            write(
                Path("/etc/apt/sources.list.d") / ("astrastack-" + name + ".list"),
                f"deb [signed-by={key}] {repo} {suite} main\n",
                0o644,
            )
        elif name == "epel":
            run("dnf", "install", "-y", "epel-release")
        elif name == "remi-8.3":
            if not self.installed("remi-release"):
                run(
                    "dnf",
                    "-y",
                    "install",
                    f"https://rpms.remirepo.net/enterprise/remi-release-{self.version}.rpm",
                )
            run("dnf", "module", "enable", "-y", "php:remi-8.3")
        elif name == "docker-ce":
            run("dnf", "-y", "install", "dnf-plugins-core")
            run(
                "dnf",
                "config-manager",
                "--add-repo",
                "https://download.docker.com/linux/rhel/docker-ce.repo",
            )

    def netdata(self):
        base = "https://repository.netdata.cloud"
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "netdatabot.key"
            run(
                "curl",
                "-fsSL",
                "--proto",
                "=https",
                "--proto-redir",
                "=https",
                "-o",
                path,
                base + "/netdatabot.gpg.key",
            )
            records = run(
                "gpg",
                "--homedir",
                folder,
                "--batch",
                "--with-colons",
                "--show-keys",
                path,
            )
            ids = [
                line.split(":")[9]
                for line in records.splitlines()
                if line.startswith("fpr:")
            ]
            check(
                ids
                and ids[0] == "6E155DC153906B73765A74A99DD4A74CECFA8F4F"
                and records.count("pub:") == 1,
                "Netdatabot",
            )
            if self.apt:
                key = Path("/etc/apt/keyrings/astrastack-netdata.gpg")
                key.parent.mkdir(mode=0o755, exist_ok=True)
                run("gpg", "--batch", "--yes", "--dearmor", "-o", key, path)
                key.chmod(0o644)
                suite = {
                    "12": "bookworm",
                    "13": "trixie",
                    "22.04": "jammy",
                    "24.04": "noble",
                    "26.04": "resolute",
                }[self.version]
                write(
                    Path("/etc/apt/sources.list.d/astrastack-netdata.list"),
                    f"deb [signed-by={key} by-hash=yes] {base}/repos/stable/{self.distro}/ {suite}/\n",
                    0o644,
                )
            else:
                key = Path("/etc/pki/rpm-gpg/astrastack-netdata")
                write(key, path.read_text(), 0o644)
                write(
                    Path("/etc/yum.repos.d/astrastack-netdata.repo"),
                    f"""[astrastack-netdata]
name=Netdata Stable
baseurl={base}/repos/stable/el/{self.version}/$basearch/
enabled=1
gpgcheck=1
repo_gpgcheck=1
gpgkey=file://{key}
""",
                    0o644,
                )
