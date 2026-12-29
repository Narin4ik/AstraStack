import fcntl
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

BASE = Path(__file__).resolve().parent
HOME = Path("/var/lib/astrastack")
BIN = Path("/usr/local/bin/astrastack")
UNITS = Path("/etc/systemd/system")
PANEL = Path("/var/www/pterodactyl")
WINGS = Path("/usr/local/bin/wings")
LANG = "en"
INDEX = {"en": 0, "ru": 1, "uk": 2}


def tr(en, ru, uk):
    return (en, ru, uk)[INDEX[LANG]]


class Stop(Exception):
    pass


def check(condition, detail=""):
    if not condition:
        raise Stop(
            tr("Check failed", "Проверка не пройдена", "Перевірка не пройдена")
            + " · "
            + str(detail)
        )


def lock():
    check(os.geteuid() == 0, "root")
    HOME.mkdir(mode=0o700, parents=True, exist_ok=True)
    private(HOME)
    fd = (HOME / "lock").open("a")
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    return fd


def private(path):
    check(
        not path.is_symlink()
        and path.stat().st_uid == os.geteuid()
        and not path.stat().st_mode & 0o077,
        path,
    )


def run(*argv, data=None, out=subprocess.PIPE, cwd=None, ok=(0,), env=None):
    if argv[0] in ("apt-get", "dnf", "gpg", "add-apt-repository"):
        print(
            argv[0],
            next(
                (
                    arg
                    for arg in argv
                    if arg
                    in (
                        "update",
                        "install",
                        "reinstall",
                        "upgrade",
                        "--dearmor",
                        "--show-keys",
                    )
                ),
                "",
            ),
            flush=True,
        )
    p = subprocess.run(
        argv,
        check=False,
        stdout=out,
        stderr=subprocess.PIPE,
        input=data,
        text=True,
        cwd=cwd,
        env=env,
    )
    if p.returncode not in ok:
        raise Stop(
            f"{tr('Command failed', 'Ошибка команды', 'Помилка команди')} · {Path(argv[0]).name} ({p.returncode})"
        )
    return (p.stdout or "").strip()


def active(unit):
    return (
        shutil.which("systemctl")
        and run("systemctl", "is-active", unit, ok=(0, 1, 3, 4)) == "active"
    )


def write(path, content, mode=0o600):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o755)
    check(not path.is_symlink(), path)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode="w") as tmp:
        tmp.write(content)
    os.chmod(tmp.name, mode)
    os.replace(tmp.name, path)


def config(path):
    return json.loads(path.read_text()) if path.exists() else {}


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def asset(repo, tag, name, sha):
    check(re.fullmatch(r"[a-zA-Z0-9._-]+", name), name)
    target = HOME / (sha + "-" + name)
    if not target.exists():
        temp = target.with_suffix(".part")
        run(
            "curl",
            "-fLsS",
            "--proto",
            "=https",
            "--proto-redir",
            "=https",
            "--max-time",
            "300",
            "--retry",
            "2",
            "-o",
            temp,
            f"https://github.com/{repo}/releases/download/{tag}/{name}",
        )
        check(digest(temp) == sha, "SHA256 " + name)
        temp.replace(target)
    check(digest(target) == sha, "SHA256 " + name)
    return target


def validate_domain(domain):
    check(
        len(domain) < 254
        and "." in domain
        and all(
            re.fullmatch("[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", part)
            for part in domain.split(".")
        ),
        "--domain",
    )
    return domain


def numbered(s, low, high):
    check(
        str(s).isascii() and str(s).isdigit() and low <= int(s) <= high,
        f"{low}..{high}",
    )
    return int(s)


def install_cli():
    import time

    root = Path("/usr/local/lib/astrastack")
    dest = root / str(time.time_ns())
    dest.mkdir(parents=True, mode=0o755)
    (dest / "astra").mkdir(mode=0o755)
    for src in [
        BASE.parent / "astrastack",
        *BASE.glob("*.py"),
        *BASE.glob("*.c"),
        *BASE.glob("*.json"),
    ]:
        target = dest / src.relative_to(BASE.parent)
        shutil.copyfile(src, target)
        target.chmod(0o755 if src.name == "astrastack" else 0o644)
    BIN.parent.mkdir(exist_ok=True, parents=True)
    check(not BIN.exists() or (BIN.is_symlink() and root in BIN.resolve().parents), BIN)
    tmp = BIN.with_name(".astrastack-next")
    tmp.symlink_to(dest / "astrastack")
    tmp.replace(BIN)
