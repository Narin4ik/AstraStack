# AstraStack · руководство администратора

## Подготовка

Работайте на тестовой машине с консолью провайдера и отдельной проверенной копией. Не запускайте менеджер от root из каталога, доступного для записи другим пользователям. На минимальной системе установите Git, Bash, системный Python ≥ 3.9 и сертификаты CA через пакетный менеджер ОС. На EL8 может потребоваться пакет `python39`. Для работы служб нужен systemd. Поддерживаются процессоры amd64 и arm64.

| Семейство | Варианты | Источники |
| --- | --- | --- |
| Debian | 12, 13 | системные пакеты, Sury для PHP 8.3, штатный PHP 8.4 на Debian 13 для 2.x |
| Ubuntu | 22.04, 24.04, 26.04 | PHP 8.3 из Ondřej PPA, архива ОС или Sury соответственно. Для 22.04 с 2.x требуется MariaDB 10.11 |
| Rocky Linux / AlmaLinux | 8, 9, 10 | пути upstream через DNF, EPEL и Remi для PHP на 8/9, Valkey на 10, Docker CE для EL |

Это матрица планировщика. Официальная документация Panel 2.0 для нативной установки охватывает Debian и Ubuntu. Проверенные комбинации перечислены в [журнале испытаний](TESTING.md). На EL проверьте наличие потоков модулей, SELinux, пакетов EPEL и таймера Certbot до установки. Менеджер оставляет SELinux включённым. Вариант с Panel на EL разрешает сетевые подключения процессам httpd и назначает контексты записи для storage и bootstrap/cache.

После [установки команды](../README.md) выберите русский, українську или English. Системный выбор запоминается в `/etc/astrastack/language`, личный в `~/.config/astrastack/language`. Для смены используйте `astrastack language`, для одного запуска — `--lang uk`. Каждая сессия меню выполняет одно действие. Код менеджера находится в `/usr/local/lib/astrastack`. Команда в `/usr/local/bin` указывает на установленную версию. После проверки новой ревизии повторите `sudo ./astrastack setup --apply`.

## Установка

Замените домен и адрес электронной почты. Для Let's Encrypt настройте A и, при наличии, AAAA, откройте входящие TCP 80 и 443. Certbot использует webroot и перезагрузку Nginx после обновления сертификата. Учитывайте совместимость HTTPS между Panel и Wings.

```bash
sudo astrastack install full --domain panel.example.org --email admin@example.org
sudo astrastack install full --domain panel.example.org --email admin@example.org --apply
sudo astrastack status
sudo astrastack diagnostics
```

`full` устанавливает Panel, PHP-FPM, Nginx, MariaDB, Redis, планировщик, очередь, Wings, Docker, инструменты диагностики и при необходимости Certbot. Для точечного выбора укажите имена через запятую. Следующие примеры относятся к разным чистым машинам.

```bash
sudo astrastack install panel --channel v2 --domain panel.example.org --tls custom --cert /etc/ssl/panel/fullchain.pem --key /etc/ssl/panel/key.pem
sudo astrastack install panel --channel beta --domain panel.lab.example --tls http
sudo astrastack install wings
sudo astrastack install nginx,php,redis
sudo astrastack install tools,netdata
sudo astrastack install fail2ban
```

Укажите `--apply` после проверки плана, `--yes` пропускает общее подтверждение. Режим HTTP оставьте для изолированного стенда. При собственном сертификате проверьте соответствие домену, закрытому ключу, цепочку и права. Выдача Let's Encrypt подразумевает согласие с условиями сервиса. Ограничьте доступ к Netdata на TCP 19999 до установки. Не выставляйте MariaDB и Redis в интернет.

Установщик генерирует пароль локального пользователя БД и ключ только на новой Panel. Сохраните `/var/www/pterodactyl/.env` с ключом APP_KEY в защищённом месте. После установки выполните напечатанную команду `p:user:make` для создания администратора. Для v1 на Debian это выглядит так.

```bash
sudo runuser -u www-data -- /usr/bin/php8.3 /var/www/pterodactyl/artisan p:user:make
```

Настройте SMTP через Panel. Если Wings ещё не настроен, создайте узел в Panel, сохраните конфигурацию в `/etc/pterodactyl/config.yml` с правами 0600 и повторите `sudo astrastack install wings --apply`. При HTTPS добавьте в конфигурацию Wings сертификат узла и проверьте доступность API и SFTP. Привязка узла требует настоящих данных из Panel. Не публикуйте токены. Открывайте только нужные порты и проверьте правила провайдера и Docker.

## Обновление и ремонт

```bash
sudo astrastack update panel --channel v1
sudo astrastack repair panel
sudo astrastack update wings
sudo astrastack status nginx,mariadb,redis,php,docker,certbot
```

AstraStack обслуживает собственную Panel и Wings. При обнаружении чужой установки или изменённого управляемого файла операция останавливается. Сверьте состояние по `/var/lib/astrastack/panel.json` и локальным файлам. Установленные из репозитория ОС пакеты обновляются через APT или DNF и могут перезапускать службы. Для них заранее согласуйте окно работ, сохраните конфигурацию и снимок VM. Ремонт Panel повторно разворачивает фиксированный архив, переносит `.env` и `storage`, сохраняет прежний каталог и пропускает миграции. Пользовательские правки кода, темы и расширения проверяйте отдельно.

Перед переходом с 1.x проверьте [официальную процедуру](https://docs.pterodactyl.io/v2/upgrading/upgrading-from-v1), совместимость биллинга, расширений, объём диска и восстановление. Нужны текущая закреплённая 1.x, PHP 8.3/8.4 с intl и MariaDB 10.11 или 11. Для изменения основной версии БД подготовьте её отдельно. Во время перехода остановите изменения данных и дождитесь завершения задач очереди.

```bash
sudo astrastack backup --parts panel,db --apply
sudo astrastack install php --channel v2 --apply
sudo astrastack update panel --channel v2 --major UPGRADE-2 --dest /var/backups/astrastack --apply
```

Перед миграцией менеджер подготавливает отдельное дерево, проверяет Composer, переводит Panel в обслуживание, останавливает очередь и создаёт ещё одну копию Panel и БД. Переход на 2.0 сохраняет APP_KEY и выполняет миграции без принудительного повторного заполнения шаблонов. После переключения проверьте вход, фоновые задачи, яйца, расширения и доступ к узлам. После ошибки миграции оставьте сервис в обслуживании. Для возврата восстановите согласованную пару каталога и БД из копии, проверьте настройки PHP, Nginx и `.env`, затем вручную переключите каталог и подключение к БД в окно работ. Не применяйте `migrate:rollback` для смены основной версии.

## Копии

```bash
sudo astrastack backup --dest /srv/backups/astrastack --parts panel,db,node,games --games /var/lib/pterodactyl/volumes --keep 7 --apply
sudo astrastack schedule --period daily --dest /srv/backups/astrastack --apply
sudo astrastack schedule --period off --apply
sudo astrastack restore --source /srv/backups/astrastack/ID
sudo astrastack restore --source /srv/backups/astrastack/ID --target /root/recovery --new-db panel_check --confirm RESTORE --apply
```

Замените ID именем созданного каталога. Без `--parts` менеджер предлагает найденные каталоги, включая локальную БД при наличии Panel. Включайте только существующие компоненты. `node` сохраняет `/etc/pterodactyl`, `games` — указанный каталог, `db` — локальную БД `panel` или имя из `--db`. Для файлов игр сначала сохраните миры и остановите запись. Дамп использует одну транзакцию MariaDB, копирование каталогов выполняется отдельно. Для строго согласованной копии остановите пишущие процессы.

Используйте выделенный каталог root с режимом 0700 без символических ссылок и доступных для записи другим пользователям родительских каталогов. Содержимое копий конфиденциально и хранится без шифрования. `manifest.json` фиксирует контрольные суммы SHA-256, режимы, владельцев и цели ссылок. Он проверяет целостность, но не подлинность. Импортируйте только собственные доверенные дампы. Неполные операции остаются в `.partial-*`. `--keep` выводит список старых снимков для ручного разбора. Автоматического удаления резервных копий нет.

Проверка читает только файлы. Восстановление пишет в новый каталог и/или создаёт новую базу, отказывается заменять существующие. Путь в восстановленном `.env` и DB_DATABASE по-прежнему указывают на прежнюю установку. До запуска тестовой копии измените имя БД, права пользователя, URL и изолируйте Redis, планировщик и очередь. Рабочее переключение выполняет администратор.

## Настройка системы

```bash
sudo astrastack system timezone --zone Europe/Kyiv
sudo astrastack system swap --swap 2
sudo astrastack system tuning,updates
sudo astrastack system dns --resolver yandex
sudo astrastack system ssh,firewall,fail2ban --ssh-port 22
sudo astrastack rollback
sudo astrastack clean
```

Добавляйте `--apply` к выбранному плану. Для SSH, Fail2Ban, DNS и firewall требуется терминал, установленная команда и резервный доступ. Оставьте исходное соединение открытым. Проверьте второй вход и DNS, введите `KEEP` за 90 секунд. При отказе менеджер откатывает изменения, при обрыве сессии назначен дополнительный таймер через 180 секунд. Для ручного возврата последней операции `system` используйте `sudo astrastack rollback --apply`. Предыдущие журналы сохраняются в `/var/lib/astrastack`. Это не откат пакетов или Panel.

- SSH сохраняет текущие порты и способы входа. Проверяет конфигурацию перед reload, ограничивает время авторизации и отключает X11. Проверьте, что sshd подключает каталог sshd_config.d.
- Для Fail2Ban нужна активная служба с поддержкой systemd. Сверьте переданный порт с реальным. Для firewall нужен пакет nftables. Установите его через `sudo astrastack install nftables --apply`. Менеджер не включает глобальное восстановление правил nftables. Таблица inet astrastack_host ограничивает входящие подключения к БД, Redis и Netdata. Цепочки FORWARD, NAT и правила Docker сохраняются. Для опубликованных контейнерных портов нужна отдельная политика доступа.
- DNS по умолчанию Yandex (77.88.8.8 и 77.88.8.1), варианты Quad9 и Google. Применение предусмотрено для systemd-resolved с локальным stub. На системах с другим владельцем resolv.conf операция безопасно останавливается. Сверьте результат через `resolvectl status`.
- Подкачка создаётся отдельным файлом на совместимой ФС. Откат отключает её и оставляет файл для проверки. Изменения лимитов сетевых буферов повышают только низкие значения. Сравните `ss -s`, `nstat -az`, потери, нагрузку и задержки до и после. `updates` включает обновление индекса пакетов. `clean` предлагает только файлы .deb и .rpm старше 30 дней из кэша APT и DNF.

## Защита игровых портов

Исходный фильтр BTF получить не удалось. Это самостоятельная реализация. Она работает в режиме XDP generic и создаёт собственную таблицу nftables до DNAT. Мониторинг показывает, какие пакеты попали бы под фильтр. IPv4-адреса в примере зарезервированы для документации.

```bash
sudo astrastack guard --interface enp1s0 --ports 7777,7778 --mode monitor --pps 1000 --handshakes 60 --apply
sudo astrastack guard --mode stats
sudo astrastack guard --mode detach --apply
sudo astrastack guard --interface enp1s0 --ports 7777,7778 --mode filter --enable-filter --allow 192.0.2.1 --deny 192.0.2.2 --pps 1000 --handshakes 60 --apply
sudo astrastack guard --mode detach --apply
```

Подставьте реальный входящий интерфейс из `ip -br link` и опубликованные UDP-порты хоста. Условия включения — поддержка BPF ядром, смонтированный bpffs, права root, libbpf, Clang, bpftool и nftables. Менеджер устанавливает зависимости. Не используйте поверх действующего фильтра провайдера или другой XDP-программы. Перед сменой режима снимите только свой экземпляр. Служба `astrastack-xdp` восстанавливает выбранный режим после перезагрузки. Мониторинг и фильтрация сохраняют TCP, включая SSH. Отсоединение сверяет дескриптор старой программы.

- XDP рассматривает IPv4/UDP без VLAN, IP-опций и фрагментации. Прочее пропускается. Дополнительное правило nftables блокирует указанные IPv4-адреса на выбранных портах только в режиме filter.
- Подсчёт по адресу использует приблизительные секундные окна и ограниченную LRU-карту. `--pps` задаёт общий предел, `--handshakes` — предел похожих на подключение пакетов. Признак `--property 6` основан на младших пяти битах заголовка [LiteNetLib](https://github.com/RevenantX/LiteNetLib/blob/master/LiteNetLib/NetPacket.cs). Конкретная сборка SCP:SL может иметь другую схему. Проверьте её и ложные срабатывания в режиме monitor с учётом NAT.
- Смотрите `seen`, `allow`, `deny`, `rate`, `connect`, `would_drop`, `dropped`. Счётчики nftables видят только пакеты, дошедшие после XDP. Снятие программы сбрасывает её карты. Местный фильтр не защищает от насыщения внешнего канала. Сохраните защиту провайдера.

## Связность и Zapret2

```bash
sudo astrastack connect --services discord,telegram,github,docker
sudo astrastack connect --services telegram,github --container bot01
sudo astrastack install zapret2 --apply
sudo astrastack zapret --mode enable --services discord,github --extra service.example.org --strategy split --apply
sudo astrastack zapret --mode disable --apply
```

Прямая проверка выполняет запросы HTTPS к выбранным хостам с проверкой TLS, без прокси. В контейнере требуется curl и CA. Активную службу AstraStack Zapret2 перед проверкой отключите. HTTP 401 от реестра может означать исправный канал до сервиса, а не ошибку сети. При ошибке отдельно проверяйте DNS, маршрут, соединение TCP и сертификат. Проблема может быть связана с DPI, блокировкой IP, политикой приложения или сетью провайдера. Гарантированного обхода нет.

Дополнительный параметр `--telegram-ip` принимает проверяемый IPv4 от администратора. Его принадлежность сравнивается с [опубликованными диапазонами Telegram](https://core.telegram.org/resources/cidr.txt). Одноразовый curl --resolve сохраняет SNI и проверку сертификата api.telegram.org. Тест использует заведомо недействительный идентификатор и ожидает JSON с отказом API. Это проверка доступности маршрута, а не полноценная проверка API вашего бота. Реальный токен не вводится. Исторические адреса не закреплены. Менеджер не меняет hosts, DNS и адреса ботов по результатам пробы.

Используется архив [bol-van/zapret2](https://github.com/bol-van/zapret2/releases/tag/v1.0.9) с закреплённой SHA-256. Установка файлов и запуск разделены. На старте служба заново разрешает домены в публичные IPv4 и ограничивает обработку исходящим TCP 443 хоста и выбранными TLS-доменами. UDP, цепочка FORWARD и игровой трафик контейнеров не перенаправляются. Варианты стратегии — `split` и `disorder`. Требуются поддержка NFQUEUE, отслеживание соединений со счётчиками, доступ к DNS при старте и свободная очередь 24761. Отключение убирает собственную таблицу `astrastack_web`. После смены IP сервиса обновите список перезапуском. Для доступа через другие маршруты сначала согласуйте сетевые правила со своим провайдером.

## Источники и диагностика

Записи об операциях сохраняются в закрытом `/var/lib/astrastack/actions.log` без командных строк, секретов или ответов внешних программ. При сбоях проверьте `systemctl status`, локальные журналы соответствующей службы, доступность репозиториев, свободное место и `nginx -t`. Не отправляйте в отчётах конфигурации узлов, .env, SQL-дампы и необработанные логи.

- [Требования Panel 1.x](https://docs.pterodactyl.io/v1/panel/getting-started) и [Panel 2.x](https://docs.pterodactyl.io/v2/panel/requirements)
- [Установка Wings](https://docs.pterodactyl.io/v2/wings/installing) и [настройка Nginx](https://docs.pterodactyl.io/v2/panel/webserver-configuration)
- [Подписи репозиториев Netdata](https://learn.netdata.cloud/docs/netdata-agent/installation/linux/native-linux-distribution-packages)
- [Яндекс DNS](https://dns.yandex.com/) и [Telegram Bot API](https://core.telegram.org/bots/api)
