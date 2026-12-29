import json
import os
import re
import shutil
import stat
import tempfile
import time
from pathlib import Path

from common import BIN, PANEL, UNITS, check, config, digest, private, run, tr, write

DEFAULT = Path("/var/backups/astrastack")
DATA = Path("/var/lib/pterodactyl/volumes")
NODE = Path("/etc/pterodactyl")
DB = "panel"


def detect_parts(games):
    parts = []
    if PANEL.is_dir():
        parts.extend(["panel", "db"])
    if NODE.is_dir():
        parts.append("node")
    if games.is_dir():
        parts.append("games")
    return ",".join(parts) or "panel,db,node,games"


def dbname(name):
    check(re.fullmatch("[A-Za-z][A-Za-z0-9_]{0,47}", name), "--db")
    return name


def secure(path):
    check(path.is_absolute() and path.resolve() == path, path)
    for p in [path, *path.parents]:
        if p.exists():
            check(p.stat().st_uid == os.geteuid() and not p.stat().st_mode & 0o022, p)


def manifest(folder):
    result = {}

    def fail(error):
        raise error

    for root, dirs, files in os.walk(folder, onerror=fail):
        for n in sorted(dirs + files):
            p = Path(root) / n
            key = str(p.relative_to(folder))
            if key == "manifest.json":
                continue
            st = p.lstat()
            if p.is_symlink():
                v = os.readlink(p)
            elif p.is_dir():
                v = None
            else:
                check(stat.S_ISREG(st.st_mode), key)
                v = digest(p)
            result[key] = [st.st_mode, st.st_uid, st.st_gid, v]
    return result


def verify(folder):
    secure(folder)
    private(folder)
    meta = folder / "manifest.json"
    check(meta.is_file() and not meta.is_symlink(), meta)
    m = config(meta)
    check(
        m.get("format") == 1 and m.get("files") and m["files"] == manifest(folder),
        "SHA256",
    )
    check(
        set(x.name for x in folder.iterdir())
        <= set(["manifest.json", "panel", "node", "games", "db.sql"]),
        "manifest",
    )
    return m


def snapshot(dest, parts, db=DB, games=DATA, keep=7):
    check(set(parts) <= {"panel", "node", "games", "db"} and parts, "--parts")
    secure(dest)
    sources = {"panel": PANEL, "node": NODE, "games": games}
    for name, p in sources.items():
        if name in parts:
            check(
                p.is_dir()
                and p.resolve() == p
                and p != Path("/")
                and dest != p
                and p not in dest.parents
                and dest not in p.parents,
                p,
            )
    dest.mkdir(mode=0o700, parents=True, exist_ok=True)
    private(dest)
    tmp = Path(tempfile.mkdtemp(prefix=".partial-", dir=dest))
    if "db" in parts:
        with (tmp / "db.sql").open("x") as f:
            os.fchmod(f.fileno(), 0o600)
            run(
                "mariadb-dump" if shutil.which("mariadb-dump") else "mysqldump",
                "--single-transaction",
                "--routines",
                "--triggers",
                "--hex-blob",
                dbname(db),
                out=f,
            )
        check((tmp / "db.sql").stat().st_size, "SQL")
    for name, p in sources.items():
        if name in parts:
            run("cp", "-a", "--reflink=auto", "--", p, tmp / name)
    name = time.strftime("%Y%m%d-%H%M%S", time.gmtime()) + "-" + tmp.name[-6:]
    write(
        tmp / "manifest.json",
        json.dumps({"format": 1, "db": db, "files": manifest(tmp)}, sort_keys=True),
    )
    verify(tmp)
    final = tmp.rename(dest / name)
    print(final)
    for old in sorted(dest.glob("20??????-??????-*"), reverse=True)[keep:]:
        print(
            tr(
                "Review retention",
                "Проверить срок хранения",
                "Перевірити термін зберігання",
            ),
            old,
        )
    return final


def restore(folder, target, newdb):
    m = verify(folder)
    if newdb:
        check(
            dbname(newdb) != m["db"]
            and (folder / "db.sql").is_file()
            and not (folder / "db.sql").is_symlink(),
            "--new-db",
        )
    if target:
        check(
            any(
                (folder / n).is_dir() and not (folder / n).is_symlink()
                for n in ("panel", "node", "games")
            ),
            "--target",
        )
        secure(target)
        check(not target.exists() and folder not in target.parents, target)
        target.mkdir(mode=0o700)
        for n in ("panel", "node", "games"):
            if (folder / n).exists():
                check((folder / n).is_dir() and not (folder / n).is_symlink(), n)
                run("cp", "-a", "--reflink=auto", "--", folder / n, target / n)
    if newdb:
        run("mariadb", data=f"CREATE DATABASE `{dbname(newdb)}`;")
        with (folder / "db.sql").open() as sql:
            import subprocess

            p = subprocess.run(
                ["mariadb", "--binary-mode", newdb],
                stdin=sql,
                check=False,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            check(p.returncode == 0, "SQL")


def schedule(a):
    check(BIN.exists(), BIN)
    for suffix in ["timer", "service"]:
        path = UNITS / ("astrastack-backup." + suffix)
        check(
            not path.exists() or "Description=AstraStack backup" in path.read_text(),
            path,
        )
    if a.period == "off":
        run("systemctl", "disable", "--now", "astrastack-backup.timer")
        return
    for path in [a.dest, a.games]:
        check(re.fullmatch("/[A-Za-z0-9_./-]+", str(path)), path)
    secure(a.dest)
    check(set(a.parts.split(",")) <= {"panel", "node", "games", "db"}, "--parts")
    name = "astrastack-backup"
    write(
        UNITS / (name + ".service"),
        f"""[Unit]
Description=AstraStack backup
[Service]
Type=oneshot
UMask=0077
ExecStart={BIN} backup --dest {a.dest} --parts {a.parts} --db {dbname(a.db)} --games {a.games} --keep {a.keep} --apply --yes
""",
        0o644,
    )
    write(
        UNITS / (name + ".timer"),
        f"""[Unit]
Description=AstraStack backup
[Timer]
OnCalendar={a.period}
Persistent=true
[Install]
WantedBy=timers.target
""",
        0o644,
    )
    run("systemctl", "daemon-reload")
    run("systemctl", "enable", "--now", name + ".timer")
    run("systemctl", "restart", name + ".timer")
