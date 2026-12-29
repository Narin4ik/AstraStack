# AstraStack

[![AstraStack CI](https://github.com/Narin4ik/AstraStack/actions/workflows/astrastack.yml/badge.svg?branch=dev)](https://github.com/Narin4ik/AstraStack/actions/workflows/astrastack.yml)
[![GPL-3.0](https://img.shields.io/badge/license-GPL--3.0-blue)](LICENSE)

Менеджер Pterodactyl и Linux для игровых узлов SCP:SL, сайтов и ботов. Ветка **dev** предназначена для испытаний на отдельной машине. Выберите язык при первом запуске. Стрелки и Enter работают в терминале, номера — в простом режиме, `q` завершает работу.

**[Руководство и восстановление](docs/RU.md)** · [Проверки и ограничения](docs/TESTING.md) · [Українське меню](docs/menu-uk.png) · [English menu](docs/menu-en.png)

![Меню AstraStack, русский язык](docs/menu-ru.png)

## Начало работы

Нужны Linux, Bash и системный Python 3.9 или новее. Для установки служб нужен systemd. Сначала изучите исходный код и план. Установка менеджера копирует файлы из текущего каталога проекта и создаёт команду `astrastack`.

```bash
git clone --branch dev https://github.com/Narin4ik/AstraStack.git
cd AstraStack
./astrastack --lang ru --help
./astrastack install full --domain panel.example.org --email admin@example.org
sudo ./astrastack setup --apply
sudo astrastack
```

Команды изменения без `--apply` показывают план. В интерактивном меню подтверждение запрашивается после просмотра. `status`, `diagnostics`, `connect` и проверка копии выполняются сразу. `--dry-run` отключает применение и сетевые пробы. Секреты не передавайте через аргументы командной строки.

| Канал | Panel | PHP | Веб-сервер |
| --- | --- | --- | --- |
| `v1` по умолчанию | 1.15.3 | 8.3 | Nginx |
| `v2` стабильный | 2.0.0 | 8.3 или 8.4 | Nginx |
| `beta` для проверки старого предварительного выпуска | 2.0.0-beta.4 | 8.3 или 8.4 | Nginx |

Обе ветки используют Wings 1.13.6. [Файл версий и SHA-256](astra/releases.json) фиксирует проверяемый набор. Для обновления набора требуется ревизия проекта с новыми контрольными суммами. Выбор последнего релиза GitHub без учёта основной версии мог бы запустить непреднамеренный переход на 2.x.

## Происхождение

AstraStack is an unofficial GPL-3.0 fork of [pterodactyl-installer/pterodactyl-installer](https://github.com/pterodactyl-installer/pterodactyl-installer), based on [d59653c](https://github.com/pterodactyl-installer/pterodactyl-installer/commit/d59653c86d9061a71f7f6c142bad8df35e3961c6). Copyright remains with the respective contributors. The original [license](LICENSE), notices, [README](UPSTREAM.md), scripts and history are retained. The independent AstraStack entry point, management modules and tests were introduced in December 2026. The legacy `install.sh` downloads upstream components and has its own behavior. Use `./astrastack` for this fork. Neither project is affiliated with Pterodactyl.
