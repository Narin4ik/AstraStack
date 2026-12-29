import json
import os
import re
import secrets
import shutil
import tempfile
import time
from pathlib import Path

import snapshots
from common import (
    HOME,
    PANEL,
    UNITS,
    WINGS,
    active,
    asset,
    check,
    config,
    digest,
    run,
    tr,
    validate_domain,
    write,
)
from packages import RELEASE

STATE = HOME / "panel.json"
SITE = Path("/etc/nginx/conf.d/astrastack.conf")
ACME = Path("/var/www/astrastack-acme")
QUEUE = UNITS / "pteroq.service"
CRON = Path("/etc/cron.d/astrastack")
NODE = Path("/etc/pterodactyl/config.yml")
WUNIT = UNITS / "wings.service"


def nginx(a, p, challenge=False):
    domain = validate_domain(a.domain)
    acme = f"location ^~ /.well-known/acme-challenge/ {{ root {ACME}; }}"
    prefix = ""
    listen = "listen 80; listen [::]:80;"
    if challenge:
        return f"server {{ {listen} server_name {domain}; {acme} location / {{ return 404; }} }}\n"
    if a.tls != "http":
        cert, key = a.cert, a.key
        if a.tls == "le":
            base = Path("/etc/letsencrypt/live") / domain
            cert, key = base / "fullchain.pem", base / "privkey.pem"
        for path in [cert, key]:
            check(re.fullmatch("/[A-Za-z0-9_./-]+", str(path)), "--cert / --key")
        prefix = f"server {{ {listen} server_name {domain}; {acme} location / {{ return 301 https://{domain}$request_uri; }} }}\n"
        listen = f"listen 443 ssl; listen [::]:443 ssl; ssl_certificate {cert}; ssl_certificate_key {key}; ssl_protocols TLSv1.2 TLSv1.3;"
    return (
        prefix
        + f"""server {{
    {listen}
    server_name {domain};
    root {PANEL}/public;
    index index.php;
    client_max_body_size 100m;
    add_header X-Content-Type-Options nosniff;
    add_header Referrer-Policy same-origin;
    {acme}
    location / {{ try_files $uri $uri/ /index.php?$query_string; }}
    location ^~ /assets/ {{
        location ~ /\\. {{ deny all; }}
        location ~* \\.php {{ deny all; }}
        try_files $uri =404;
    }}
    location = /index.php {{
        include fastcgi_params;
        fastcgi_param SCRIPT_FILENAME $document_root/index.php;
        fastcgi_param HTTP_PROXY "";
        fastcgi_param PHP_VALUE "upload_max_filesize=100M\\npost_max_size=100M";
        fastcgi_pass unix:{p.sock};
        fastcgi_read_timeout 300;
        fastcgi_buffers 4 16k;
        fastcgi_buffer_size 16k;
    }}
    location ~* (?:/\\.|\\.php) {{ deny all; }}
}}
"""
    )


def publish_site(text):
    previous = SITE.read_text() if SITE.exists() else None
    write(SITE, text, 0o644)
    try:
        run("nginx", "-t")
        run("systemctl", "reload", "nginx")
    except BaseException:
        if previous is None:
            SITE.unlink()
        else:
            write(SITE, previous, 0o644)
        raise


def certificate(a, p):
    if a.tls == "le":
        check(re.fullmatch(r"[A-Za-z0-9._+-]+@[A-Za-z0-9.-]+", a.email), "--email")
        ACME.mkdir(mode=0o755, parents=True, exist_ok=True)
        if not SITE.exists():
            publish_site(nginx(a, p, True))
        try:
            run(
                "certbot",
                "certonly",
                "--webroot",
                "-w",
                ACME,
                "-d",
                a.domain,
                "--non-interactive",
                "--agree-tos",
                "--email",
                a.email,
                "--keep-until-expiring",
                "--deploy-hook",
                "systemctl reload nginx",
            )
        except BaseException:
            if SITE.read_text() == nginx(a, p, True):
                SITE.unlink()
                run("systemctl", "reload", "nginx")
            raise
    elif a.tls == "custom":
        check(
            Path(a.key).is_file()
            and Path(a.cert).is_file()
            and not Path(a.key).stat().st_mode & 7,
            "--cert / --key",
        )
        run("openssl", "x509", "-in", a.cert, "-noout", "-checkend", "0")
        check(
            "does match"
            in run("openssl", "x509", "-in", a.cert, "-noout", "-checkhost", a.domain),
            a.domain,
        )


def worker(p):
    return f"""[Unit]
Description=Pterodactyl Queue
After={p.units["redis"]}.service mariadb.service
[Service]
User={p.user}
Group={p.user}
Restart=always
RestartSec=5
ExecStart={p.bin} {PANEL}/artisan queue:work --queue=high,standard,low --sleep=3 --tries=3
[Install]
WantedBy=multi-user.target
"""


def validate(a, p):
    if "wings" in p.components and a.action != "install":
        check((HOME / "wings.sha").is_file(), WINGS)
    if "wings" in p.components and (
        WINGS.exists() or WUNIT.exists() or WINGS.is_symlink() or WUNIT.is_symlink()
    ):
        check(
            not WUNIT.is_symlink()
            and (
                not WUNIT.exists()
                or "ExecStart=/usr/local/bin/wings\n" in WUNIT.read_text()
            ),
            WUNIT,
        )
        check(
            (HOME / "wings.sha").exists()
            and (WUNIT.exists() or a.action == "repair")
            and not WINGS.is_symlink(),
            WINGS,
        )
        if WINGS.exists() and a.action != "repair":
            check(digest(WINGS) == (HOME / "wings.sha").read_text(), WINGS)
    if "panel" not in p.components:
        return
    old = config(STATE)
    if old:
        check(
            PANEL.is_dir()
            and not PANEL.is_symlink()
            and (PANEL / ".env").is_file()
            and not (PANEL / ".env").is_symlink(),
            PANEL,
        )
        for k in ["domain", "tls", "cert", "key"]:
            setattr(a, k, old[k])
        for path in (SITE, QUEUE, CRON):
            check(
                not path.is_symlink()
                and (
                    (path.exists() and digest(path) == old["managed"][str(path)])
                    or (a.action == "repair" and not path.exists())
                ),
                path,
            )
        if a.action in ("install", "repair"):
            check(
                old["channel"] == a.channel and old["version"] == RELEASE[a.channel][0],
                "update panel",
            )
        if a.channel != old["channel"]:
            check(
                a.action == "update"
                and a.channel == "v2"
                and old["channel"] in ("beta", "v1")
                and a.major == "UPGRADE-2",
                "--major UPGRADE-2",
            )
            if old["channel"] == "v1":
                check(old["version"] == RELEASE["v1"][0], "update --channel v1")
        if (
            a.action == "update"
            and old["channel"] == a.channel
            and old["version"] != RELEASE[a.channel][0]
        ):
            check(a.channel in ("v1", "v2"), "beta")
            check(re.fullmatch(r"v[12][.]\d+[.]\d+", old["version"]), "version")

            def numbers(tag):
                return tuple(map(int, tag[1:].split(".")))

            check(
                numbers(old["version"]) < numbers(RELEASE[a.channel][0]), old["version"]
            )
    else:
        check(a.action == "install", "install")
        for path in [
            PANEL,
            QUEUE,
            SITE,
            CRON,
            Path("/etc/nginx/sites-enabled/pterodactyl.conf"),
            Path("/etc/nginx/conf.d/pterodactyl.conf"),
        ]:
            check(not path.exists() and not path.is_symlink(), path)
        if a.tls == "le":
            check(re.fullmatch(r"[A-Za-z0-9._+-]+@[A-Za-z0-9.-]+", a.email), "--email")
    nginx(a, p)


def panel(a, p):
    old = config(STATE)
    tag, sha = RELEASE[a.channel]
    if old and old["version"] == tag and a.action != "repair":
        return
    check(
        run(p.bin, "-r", 'echo PHP_MAJOR_VERSION.".".PHP_MINOR_VERSION;') == p.php,
        p.bin,
    )
    dbver = run("mariadb", "-Nse", "SELECT VERSION()")
    if a.channel != "v1":
        check(re.match(r"(10\.11\.|11\.)", dbver), "MariaDB 10.11 / 11")
    if not old:
        check(
            not run(
                "mariadb",
                "-Nse",
                "SELECT SCHEMA_NAME FROM information_schema.schemata WHERE schema_name='panel' UNION SELECT user FROM mysql.user WHERE user='astrapanel'",
            ),
            "panel / astrapanel",
        )
    if not p.apt:
        pool = Path("/etc/php-fpm.d/astrastack.conf")
        text = f"""[astrastack]
user = nginx
group = nginx
listen = {p.sock}
listen.owner = nginx
listen.group = nginx
listen.mode = 0660
pm = ondemand
pm.max_children = 9
pm.process_idle_timeout = 10s
pm.max_requests = 200
"""
        check(not pool.exists() or pool.read_text() == text, pool)
        if not pool.exists():
            write(pool, text, 0o644)
            try:
                run("php-fpm", "-t")
                run("systemctl", "reload", "php-fpm")
            except BaseException:
                pool.unlink()
                raise
    archive = asset("pterodactyl/panel", tag, "panel.tar.gz", sha)
    composer = asset(
        "composer/composer",
        RELEASE["composer"][0],
        "composer.phar",
        RELEASE["composer"][1],
    )
    PANEL.parent.mkdir(parents=True, exist_ok=True, mode=0o755)
    stage = Path(tempfile.mkdtemp(dir=PANEL.parent, prefix=".astra-"))
    shutil.copyfile(composer, stage / "composer.phar")
    run("tar", "--no-same-owner", "-xzf", archive, "-C", stage)
    check(f"'version' => '{tag[1:]}'" in (stage / "config/app.php").read_text(), tag)
    check(not (stage / ".env").exists(), ".env")
    if old:
        check(
            re.search("^APP_KEY=base64:.+", (PANEL / ".env").read_text(), re.M),
            "APP_KEY",
        )
        check(
            re.search("^DB_DATABASE=panel$", (PANEL / ".env").read_text(), re.M),
            "DB_DATABASE",
        )
        write(stage / ".env", (PANEL / ".env").read_text())
    else:
        password = secrets.token_hex(32)
        values = {
            "APP_URL": ("http" if a.tls == "http" else "https") + "://" + a.domain,
            "DB_USERNAME": "astrapanel",
            "DB_PASSWORD": password,
            "CACHE_DRIVER": "redis",
            "SESSION_DRIVER": "redis",
            "LOG_LEVEL": "warning",
            "HASHIDS_SALT": secrets.token_hex(24),
        }
        template = (stage / ".env.example").read_text()
        for k, v in values.items():
            template = re.sub("^" + k + "=.*$", k + "=" + v, template, flags=re.M)
        write(stage / ".env", template + "\nPTERODACTYL_TELEMETRY_ENABLED=false\n")
    run("chown", "-R", p.user + ":" + p.user, stage)

    def php(at, *args):
        return run(
            "runuser",
            "-u",
            p.user,
            "--",
            p.bin,
            *args,
            cwd=at,
            env={
                **{
                    k: v
                    for k, v in os.environ.items()
                    if k.lower()
                    in (
                        "lang",
                        "path",
                        "http_proxy",
                        "https_proxy",
                        "no_proxy",
                        "ssl_cert_file",
                    )
                },
                "COMPOSER_HOME": str(stage / ".composer"),
            },
        )

    php(
        stage,
        "composer.phar",
        "install",
        "--no-dev",
        "--optimize-autoloader",
        "--no-interaction",
        "--no-progress",
    )
    php(stage, "composer.phar", "check-platform-reqs", "--no-dev")
    (stage / "composer.phar").unlink()
    if not old:
        php(stage, "artisan", "key:generate", "--force")
        certificate(a, p)
        run(
            "mariadb",
            data=f"CREATE DATABASE panel; CREATE USER 'astrapanel'@'127.0.0.1' IDENTIFIED BY '{password}'; GRANT ALL ON panel.* TO 'astrapanel'@'127.0.0.1';",
        )
    else:
        php(PANEL, "artisan", "down")
        try:
            run("systemctl", "stop", "pteroq")
            snapshots.snapshot(a.dest, ["panel", "db"])
            check(
                (PANEL / "storage").is_dir() and not (PANEL / "storage").is_symlink(),
                PANEL / "storage",
            )
            run(
                "runuser",
                "-u",
                p.user,
                "--",
                "cp",
                "-a",
                str(PANEL / "storage") + "/.",
                stage / "storage",
            )
            php(stage, "artisan", "down")
        except BaseException:
            php(PANEL, "artisan", "up")
            run("systemctl", "start", "pteroq")
            raise
    migration = ["migrate", "--force"]
    if not old or (old["channel"] == a.channel and a.action == "update"):
        migration.append("--seed")
    if a.action != "repair":
        try:
            php(stage, "artisan", *migration)
        except BaseException:
            print(
                tr(
                    "Migration failed. Check database and recover from the snapshot before serving traffic.",
                    "Ошибка миграции. Проверьте базу и восстановите копию до возобновления работы.",
                    "Помилка міграції. Перевірте базу й відновіть копію перед відновленням роботи.",
                ),
                stage,
            )
            raise
    if old:
        previous = PANEL.rename(
            PANEL.with_name("pterodactyl.previous-" + str(time.time_ns()))
        )
    try:
        stage.rename(PANEL)
    except BaseException:
        if old:
            previous.rename(PANEL)
        raise
    PANEL.chmod(0o755)
    if not p.apt:
        run("restorecon", "-R", PANEL)
        if run("getenforce") != "Disabled":
            run("setsebool", "-P", "httpd_can_network_connect", "on")
            run(
                "chcon",
                "-R",
                "-t",
                "httpd_sys_rw_content_t",
                PANEL / "storage",
                PANEL / "bootstrap/cache",
            )
    write(QUEUE, worker(p), 0o644)
    write(
        CRON,
        f"* * * * * {p.user} {p.bin} {PANEL}/artisan schedule:run >/dev/null 2>&1\n",
        0o644,
    )
    publish_site(nginx(a, p))
    run("systemctl", "daemon-reload")
    run("systemctl", "enable", "--now", "cron" if p.apt else "crond")
    php(
        PANEL,
        "artisan",
        "optimize:clear" if old and a.channel != "v1" else "config:clear",
    )
    run("systemctl", "reload", p.units["php"])
    php(PANEL, "artisan", "up")
    run("systemctl", "enable", "--now", "pteroq")
    state = {k: getattr(a, k) for k in ("domain", "tls", "cert", "key", "channel")}
    state.update(version=tag, managed={str(x): digest(x) for x in (QUEUE, SITE, CRON)})
    write(STATE, json.dumps(state))
    if not old:
        print(f"runuser -u {p.user} -- {p.bin} {PANEL}/artisan p:user:make")


def wings(a, p):
    tag, hashes = RELEASE["wings"]
    sha = hashes[p.arch]
    if not WINGS.exists() or digest(WINGS) != sha:
        src = asset("pterodactyl/wings", tag, "wings_linux_" + p.arch, sha)
        WINGS.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
        tmp = WINGS.with_name(".wings-" + secrets.token_hex(8))
        shutil.copyfile(src, tmp)
        tmp.chmod(0o755)
        old = None
        if WINGS.exists():
            check(a.action != "install" or not active("wings"), "update wings")
            old = HOME / ("wings-" + str(time.time_ns()))
            shutil.copy2(WINGS, old)
        tmp.replace(WINGS)
        try:
            if active("wings"):
                run("systemctl", "restart", "wings")
        except BaseException:
            if old:
                shutil.copy2(old, WINGS)
                run("systemctl", "restart", "wings")
            raise
        write(HOME / "wings.sha", sha)
    NODE.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not WUNIT.exists():
        write(
            WUNIT,
            """[Unit]
Description=Pterodactyl Wings
After=docker.service network-online.target
Requires=docker.service
[Service]
WorkingDirectory=/etc/pterodactyl
ExecStart=/usr/local/bin/wings
Restart=on-failure
RestartSec=5
LimitNOFILE=4096
[Install]
WantedBy=multi-user.target
""",
            0o644,
        )
        run("systemctl", "daemon-reload")
    if NODE.is_file():
        run("systemctl", "enable", "--now", "wings")
    else:
        print(
            tr(
                "Add node configuration, then run",
                "Добавьте настройки узла и выполните",
                "Додайте налаштування вузла та виконайте",
            ),
            NODE,
            "· astrastack install wings --apply",
        )


def apply(a, p):
    validate(a, p)
    p.packages_apply()
    if "zapret2" in p.components:
        import network

        network.install_zap(a, p)
    for c in p.selected:
        if c in ("panel", "wings", "tools", "nftables", "xdp", "zapret2"):
            continue
        if a.action != "update":
            run("systemctl", "enable", "--now", p.units[c])
    if "panel" in p.components:
        panel(a, p)
    if "wings" in p.components:
        wings(a, p)
