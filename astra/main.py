import argparse
import os
import shutil
import sys
import termios
import time
import tty
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as c
import packages as pk
import snapshots
import stack
from common import BIN, HOME, Stop, check, numbered, run, tr, write

LANGFILE = (
    Path("/etc/astrastack/language")
    if os.geteuid() == 0
    else Path.home() / ".config/astrastack/language"
)


def labels():
    return dict(
        zip(
            "install update repair status diagnostics backup restore schedule system guard connect zapret rollback clean setup language exit".split(),
            tr(
                "Install|Update|Repair|Status|Diagnostics|Backup|Verify / restore|Schedule backups|System settings|Game protection|Connectivity|Zapret2|Roll back settings|Clean package cache|Install command|Language|Exit",
                "Установка|Обновление|Восстановить компоненты|Статус|Диагностика|Резервная копия|Проверка / восстановление|Расписание копий|Настройка системы|Защита игровых серверов|Проверка связи|Zapret2|Откат настроек|Очистка кэша пакетов|Установить команду|Язык|Выход",
                "Встановлення|Оновлення|Відновити компоненти|Стан|Діагностика|Резервна копія|Перевірка / відновлення|Розклад копій|Налаштування системи|Захист ігрових серверів|Перевірка звʼязку|Zapret2|Відкат налаштувань|Очищення кешу пакунків|Встановити команду|Мова|Вихід",
            ).split("|"),
        )
    )


def options(names, en, ru, uk):
    return dict(zip(names.split(), tr(en, ru, uk).split("|")))


def question(label, default=""):
    return (
        input(label + (" [" + str(default) + "]" if default else "") + " > ").strip()
        or default
    )


def heading(text):
    return (
        "\033[1;38;5;117m" + text + "\033[0m"
        if sys.stdout.isatty() and "NO_COLOR" not in os.environ
        else text
    )


def choose(title, options):
    items = list(options)
    cursor = 0
    interactive = (
        sys.stdin.isatty() and sys.stdout.isatty() and os.getenv("TERM") != "dumb"
    )
    while True:
        print(
            ("\033[2J\033[H" if interactive else "")
            + heading("  AstraStack")
            + "   /   "
            + title
        )
        print("  " + "─" * 48)
        for i, key in enumerate(items):
            row = (
                (" › " if cursor == i else "   ")
                + str(i + 1).rjust(2)
                + " "
                + options[key]
            )
            print(heading(row) if cursor == i else row)
        print("  " + "─" * 48)
        print(
            "  ↑ ↓   Enter   ·   1–"
            + str(len(items))
            + "   ·   q "
            + tr("exit", "выход", "вихід"),
            flush=True,
        )
        if interactive:
            fd = sys.stdin.fileno()
            mode = termios.tcgetattr(fd)
            try:
                tty.setcbreak(fd)
                k = sys.stdin.read(1)
                if k == "\x1b":
                    k = sys.stdin.read(2)
            finally:
                termios.tcsetattr(fd, termios.TCSADRAIN, mode)
            if k in ("[A", "k", "[B", "j"):
                cursor = (cursor + (1 if k in ("[B", "j") else -1)) % len(items)
                continue
            if k in ("\n", "\r"):
                return items[cursor]
            if k.isdigit() and len(items) > 9:
                k += input(k)
        else:
            k = input("> ") or "1"
        if k == "q" or not k:
            raise SystemExit()
        if k.isdigit() and 0 < int(k) <= len(items):
            return items[int(k) - 1]


def language(save=True):
    c.LANG = choose(
        "Язык · Мова · Language", {"ru": "Русский", "uk": "Українська", "en": "English"}
    )
    if save:
        write(LANGFILE, c.LANG + "\n", 0o644)


def menu(a):
    if c.LANG not in c.INDEX:
        language()
    a.action = choose(tr("Management", "Управление", "Керування"), labels())
    if a.action in ("exit", "language"):
        return
    if a.action in ("install", "update", "repair", "status", "diagnostics"):
        a.components = choose(
            labels()[a.action],
            {
                "full": tr("Full stack", "Весь стек", "Весь стек"),
                **{k: k for k in pk.OPTIONS},
            },
        )
        if a.action in ("install", "update", "repair") and a.components in (
            "full",
            "panel",
            "php",
        ):
            a.channel = choose(
                "Panel",
                {
                    "v1": pk.RELEASE["v1"][0]
                    + " · "
                    + tr("Default", "По умолчанию", "Типово"),
                    "v2": pk.RELEASE["v2"][0]
                    + " · "
                    + tr("Stable", "Стабильная", "Стабільна"),
                    "beta": pk.RELEASE["beta"][0]
                    + " · "
                    + tr("Test only", "Только для тестов", "Лише для тестів"),
                },
            )
        if (
            a.action == "install"
            and a.components in ("full", "panel")
            and (os.geteuid() != 0 or not stack.STATE.exists())
        ):
            a.domain = input(tr("Domain", "Домен", "Домен") + " > ")
            a.tls = choose(
                "TLS",
                {
                    "le": "Let's Encrypt",
                    "custom": tr(
                        "Existing certificate", "Свой сертификат", "Власний сертифікат"
                    ),
                    "http": "HTTP",
                },
            )
            if a.tls == "le":
                a.email = input("Email > ")
            if a.tls == "custom":
                a.cert, a.key = input("fullchain.pem > "), input("privkey.pem > ")
        if a.action == "update" and a.channel == "v2":
            a.major = input(
                tr("Major upgrade", "Смена основной версии", "Зміна основної версії")
                + " · UPGRADE-2 > "
            )
    if a.action == "system":
        a.components = choose(
            labels()["system"],
            options(
                "dns timezone ssh swap tuning firewall updates fail2ban",
                "DNS resolver|Time zone|SSH hardening|Swap|Socket buffers|Host firewall|Package index updates|Fail2Ban",
                "DNS-сервер|Часовой пояс|Защита SSH|Подкачка|Сетевые буферы|Межсетевой экран|Обновление индекса пакетов|Fail2Ban",
                "DNS-сервер|Часовий пояс|Захист SSH|Підкачка|Мережеві буфери|Мережевий екран|Оновлення індексу пакунків|Fail2Ban",
            ),
        )
        if a.components == "dns":
            a.resolver = choose(
                "DNS", {"yandex": "Yandex DNS", "quad9": "Quad9", "google": "Google"}
            )
        if a.components == "timezone":
            a.zone = question("Europe/Kyiv · UTC", "UTC")
        if a.components == "swap":
            a.swap = numbered(question("GiB", "2"), 1, 32)
        if a.components in ("firewall", "ssh", "fail2ban"):
            a.ssh_port = numbered(
                question("SSH", os.getenv("SSH_CONNECTION", "22").split()[-1]), 1, 65535
            )
    if a.action == "guard":
        a.mode = choose(
            labels()["guard"],
            options(
                "monitor filter stats detach",
                "Monitor|Filter|Statistics|Detach",
                "Наблюдение|Фильтрация|Статистика|Отключить",
                "Спостереження|Фільтрація|Статистика|Вимкнути",
            ),
        )
        if a.mode in ("filter", "monitor"):
            a.interface = question(tr("Interface", "Интерфейс", "Інтерфейс"))
            a.ports = question("UDP", "7777")
            a.pps = question(
                tr("Packets per IP/s", "Пакетов на IP/с", "Пакетів на IP/с"), "1000"
            )
            a.handshakes = question("LiteNetLib ConnectRequest / IP / s", "60")
            a.allow = question(tr("Allow IPv4", "Разрешить IPv4", "Дозволити IPv4"))
            a.deny = question(tr("Deny IPv4", "Запретить IPv4", "Заборонити IPv4"))
            if a.mode == "filter":
                a.enable_filter = (
                    question(
                        tr(
                            "Enable dropping",
                            "Включить отбрасывание",
                            "Увімкнути відкидання",
                        )
                        + " · FILTER"
                    )
                    == "FILTER"
                )
    if a.action == "zapret":
        a.mode = choose(
            "Zapret2",
            options(
                "disable enable",
                "Disable|Enable",
                "Отключить|Включить",
                "Вимкнути|Увімкнути",
            ),
        )
    if a.action == "connect" or (a.action == "zapret" and a.mode == "enable"):
        a.services = question(tr("Services", "Сервисы", "Сервіси"), a.services)
        a.extra = question(tr("Additional domains", "Другие домены", "Інші домени"))
        if a.action == "connect":
            a.container = question(
                tr(
                    "Optional container",
                    "Контейнер при необходимости",
                    "Контейнер за потреби",
                )
            )
    if a.action == "restore":
        a.source = Path(question(tr("Snapshot path", "Путь к копии", "Шлях до копії")))
        target = choose(
            labels()["restore"],
            options(
                "verify files db both",
                "Verify only|New directory|New database|Both",
                "Только проверка|Новый каталог|Новая база|Каталог и база",
                "Лише перевірка|Новий каталог|Нова база|Каталог і база",
            ),
        )
        if target in ("files", "both"):
            a.target = Path(
                question(tr("New directory", "Новый каталог", "Новий каталог"))
            )
        if target in ("db", "both"):
            a.new_db = question(tr("New database", "Новая база", "Нова база"))
        if target != "verify":
            a.confirm = question("RESTORE")
    if a.action in ("backup", "schedule"):
        a.dest = Path(question(tr("Directory", "Каталог", "Каталог"), a.dest))
        a.parts = question(
            tr("Components", "Компоненты", "Компоненти"),
            snapshots.detect_parts(a.games) if a.parts == "auto" else a.parts,
        )
        if "games" in a.parts:
            a.games = Path(
                question(tr("Game data", "Данные игр", "Дані ігор"), a.games)
            )
        if "db" in a.parts:
            a.db = question("MariaDB", a.db)
        if a.action == "schedule":
            a.period = choose(
                labels()["schedule"],
                options(
                    "daily weekly off",
                    "Daily|Weekly|Off",
                    "Ежедневно|Еженедельно|Отключить",
                    "Щодня|Щотижня|Вимкнути",
                ),
            )
    a.apply = not a.dry_run


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Stop(
            tr("Invalid arguments", "Неверные параметры", "Неправильні параметри")
            + " · astrastack --help"
        )


def parse(argv):
    p = Parser(add_help=False, allow_abbrev=False)
    p.add_argument("action", nargs="?", choices=labels())
    p.add_argument("components", nargs="?", default="full")
    p.add_argument("--lang", choices=c.INDEX)
    p.add_argument("-h", "--help", action="store_true")
    for flag in "apply yes dry-run enable-filter".split():
        p.add_argument("--" + flag, action="store_true")
    p.add_argument("--channel", choices=["v1", "v2", "beta"])
    p.add_argument("--tls", choices=["le", "http", "custom"], default="le")
    for flag, value in dict(
        domain="",
        email="",
        cert="",
        key="",
        major="",
        parts="auto",
        db="panel",
        period="daily",
        mode="monitor",
        interface="",
        ports="7777",
        allow="",
        deny="",
        resolver="yandex",
        zone="UTC",
        services="discord,telegram,github,docker",
        container="",
        extra="",
        strategy="split",
        confirm="",
        **{"new-db": "", "telegram-ip": ""},
    ).items():
        p.add_argument("--" + flag, default=value)
    for flag, value in dict(
        dest=snapshots.DEFAULT, games=snapshots.DATA, source=None, target=None
    ).items():
        p.add_argument("--" + flag, type=Path, default=value)
    for flag, value in dict(
        property=6, keep=7, pps=1000, handshakes=60, swap=2, **{"ssh-port": 22}
    ).items():
        p.add_argument("--" + flag, default=value, type=int)
    if "--lang" in argv:
        i = argv.index("--lang") + 1
        if i < len(argv) and argv[i] in c.INDEX:
            c.LANG = argv[i]
    a = p.parse_intermixed_args(argv)
    if a.lang:
        c.LANG = a.lang
    elif LANGFILE.is_file():
        c.LANG = LANGFILE.read_text().strip()
    if c.LANG not in c.INDEX:
        c.LANG = "en"
    if a.help:
        print(
            tr(
                "Preview by default. Apply with --apply.",
                "По умолчанию показан план. Для выполнения укажите --apply.",
                "Типово показано план. Для виконання вкажіть --apply.",
            )
        )
        for k, v in labels().items():
            print(f"  {k:14} {v}")
        print(
            "astrastack install [full|"
            + ",".join(pk.OPTIONS)
            + "] --channel v1|v2|beta --domain FQDN --tls le|custom|http --email EMAIL [--cert PATH --key PATH]"
        )
        print(
            "astrastack system dns,timezone,ssh,swap,tuning,firewall,updates,fail2ban --resolver yandex|quad9|google --zone UTC --ssh-port 22"
        )
        print(
            "astrastack guard --mode monitor|filter|stats|detach --interface eth0 --ports 7777,7778 --pps 1000 --handshakes 60 --allow IP --deny IP --enable-filter"
        )
        print(
            "astrastack backup|schedule --dest PATH --parts panel,db,node,games --games PATH --db panel --keep 7 --period daily|weekly|off"
        )
        print(
            "astrastack restore --source PATH [--target PATH --new-db NAME --confirm RESTORE]"
        )
        print(
            "astrastack zapret --mode enable|disable --services discord,telegram,github,docker --extra FQDN --strategy split|disorder"
        )
        print(
            "astrastack connect [--container NAME] [--extra FQDN] [--telegram-ip IPv4]\n--lang ru|uk|en   --dry-run   --apply --yes"
        )
        raise SystemExit()
    if not a.action:
        if not a.lang and not LANGFILE.is_file():
            language(not a.dry_run)
        menu(a)
    if (
        os.geteuid() == 0
        and stack.STATE.exists()
        and a.action in ("install", "update", "repair")
        and ("panel" in a.components.split(",") or a.components == "full")
    ):
        state = c.config(stack.STATE)
        a.tls = state["tls"]
        a.domain = state["domain"]
    if not a.channel:
        a.channel = (
            c.config(stack.STATE).get("channel", "v1") if os.geteuid() == 0 else "v1"
        )
    check(a.period in ["daily", "weekly", "off"], "--period")
    numbered(a.keep, 1, 10000)
    return a


def status(a, p):
    for name in p.selected:
        unit = p.units.get(name)
        print(
            name,
            "·",
            run("systemctl", "is-active", unit, ok=(0, 1, 3, 4))
            if unit and Path("/run/systemd/system").exists()
            else ", ".join(
                x + (" ✓" if p.installed(x) else " —") for x in p.mapping[name]
            ),
        )
    if "panel" in p.components and stack.PANEL.exists():
        print(
            stack.PANEL,
            c.config(stack.STATE).get("version", "?") if os.geteuid() == 0 else "",
        )
    if "wings" in p.components:
        print(
            stack.WINGS,
            stack.WINGS.exists(),
            stack.NODE,
            stack.NODE.exists() if os.geteuid() == 0 else "?",
        )
    if a.action == "diagnostics":
        print("GiB", shutil.disk_usage("/").free >> 30, "load", os.getloadavg())
        for cmd in [
            ["nginx", "-t"],
            ["mariadb-admin", "ping"],
            ["redis-cli", "ping"],
            ["docker", "info"],
            [p.bin, "-v"],
        ]:
            if shutil.which(cmd[0]):
                try:
                    run(*cmd)
                    print(cmd[0], "✓")
                except Stop as e:
                    print(e)


def main():
    a = parse(sys.argv[1:])
    op = a.action
    if op == "exit":
        return
    if op == "language":
        if not a.dry_run:
            language()
        return
    print("AstraStack ·", labels()[op], flush=True)
    if op in ("install", "update", "repair", "status", "diagnostics"):
        p = pk.Plan(a)
        if op in ("status", "diagnostics"):
            return status(a, p)
        print(p.distro, p.version, p.arch, "·", ", ".join(p.selected))
        print(*p.sources, *p.packages)
        if "panel" in p.components:
            print(
                "Panel", pk.RELEASE[a.channel][0], p.php, a.domain, a.tls, stack.PANEL
            )
            if op != "install":
                print("→", a.dest)
        if "wings" in p.components:
            print("Wings", pk.RELEASE["wings"][0], stack.WINGS)
        if os.geteuid() == 0 and (
            "panel" not in p.components
            or a.domain
            or stack.STATE.exists()
            or a.apply
            or a.action != "install"
        ):
            stack.validate(a, p)
        elif a.domain:
            c.validate_domain(a.domain)
        task = lambda: stack.apply(a, p)
    elif op == "setup":
        print(BIN)
        task = c.install_cli
    elif op in ("backup", "schedule"):
        if a.parts == "auto" and not (op == "schedule" and a.period == "off"):
            a.parts = snapshots.detect_parts(a.games)
        print(a.parts, "→", a.dest, a.period if op == "schedule" else "", a.keep)
        task = lambda: (
            snapshots.schedule(a)
            if op == "schedule"
            else snapshots.snapshot(a.dest, a.parts.split(","), a.db, a.games, a.keep)
        )
    elif op == "restore":
        check(a.source, "--source")
        snapshots.verify(a.source)
        print("SHA256 ✓", a.source)
        if a.target or a.new_db:
            print("→", a.target or "", a.new_db)
        if not a.target and not a.new_db:
            return
        if a.apply and not a.dry_run:
            check(a.confirm == "RESTORE", "--confirm RESTORE")
        task = lambda: snapshots.restore(a.source, a.target, a.new_db)
    else:
        import network

        task = network.plan(a)
        if not task:
            return
    sys.stdout.flush()
    if a.dry_run or not a.apply:
        print(tr("Preview only", "Только план", "Лише план"), "· --apply")
        return
    if not a.yes:
        check(
            input(
                tr("Apply changes?", "Применить изменения?", "Застосувати зміни?")
                + tr(" [yes/N] ", " [да/Нет] ", " [так/Ні] ")
            ).lower()
            in ("yes", tr("yes", "да", "так")),
            "yes",
        )
    with c.lock():
        audit = HOME / "actions.log"
        with audit.open("a") as f:
            scope = (
                ",".join(p.selected)
                if op in ("install", "update", "repair")
                else (
                    a.components
                    if op == "system"
                    else (a.mode if op in ("guard", "zapret") else "-")
                )
            )
            f.write(f"{int(time.time())} {op} {scope} start\n")
            f.flush()
            try:
                task()
            except BaseException:
                f.write(f"{int(time.time())} {op} failed\n")
                raise
            f.write(f"{int(time.time())} {op} ok\n")
    print("✓", labels()[op])


if __name__ == "__main__":
    try:
        main()
    except (Stop, OSError, ValueError, EOFError, KeyboardInterrupt, KeyError) as e:
        print(
            tr("Stopped", "Остановлено", "Зупинено"),
            "·",
            e if isinstance(e, Stop) else type(e).__name__,
            file=sys.stderr,
        )
        sys.exit(1)
