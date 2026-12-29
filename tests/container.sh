#!/usr/bin/env bash
set -euo pipefail
[[ -f /.dockerenv && ! -e /run/systemd/system && ! -e /var/www/pterodactyl && ! -e /usr/local/bin/systemctl && ! -e /var/lib/astrastack ]]
channel=${1:?v1/v2/beta}
selection=${2:-panel}
export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get install -y --no-remove --no-install-recommends python3 ca-certificates systemd curl
cat >/usr/local/bin/systemctl <<'SCRIPT'
#!/bin/sh
set -eu
echo "$@" >>/run/mock-systemctl
case "$*" in
  'enable --now mariadb') service mariadb start ;;
  'enable --now redis-server') service redis-server start ;;
  'enable --now php8.'*-fpm) service "$3" start ;;
  'enable --now nginx') service nginx start ;;
  'reload nginx') nginx -s reload ;;
  'is-active '*) echo inactive; exit 3 ;;
esac
SCRIPT
chmod +x /usr/local/bin/systemctl
./astrastack setup --apply --yes
tls=(--tls http)
url=(http://127.0.0.1/ -H 'Host: panel.example.org')
if grep -q 'VERSION_ID="24.04"' /etc/os-release; then
  openssl req -newkey rsa:2048 -nodes -x509 -days 1 -subj /CN=panel.example.org -addext subjectAltName=DNS:panel.example.org -keyout /root/test.key -out /root/test.pem
  tls=(--tls custom --cert /root/test.pem --key /root/test.key)
  url=(--resolve panel.example.org:443:127.0.0.1 --cacert /root/test.pem https://panel.example.org/)
fi
astrastack --lang ru install "$selection" --domain panel.example.org "${tls[@]}" --channel "$channel" --apply --yes
key=$(sha256sum /var/www/pterodactyl/.env)
astrastack --lang uk install "$selection" --channel "$channel" --apply --yes
[[ $(sha256sum /var/www/pterodactyl/.env) == "$key" ]]
[[ ! -e /usr/bin/certbot ]]
if [[ $selection == full ]]; then
  docker --version
  wings version
  astrastack repair wings --apply --yes
  [[ ! -e /etc/pterodactyl/config.yml ]]
fi
check_panel() {
  nginx -t
  [[ $(curl -qsS --noproxy "*" -o /dev/null -w "%{http_code}" "${url[@]}") == 200 ]]
  mariadb -Nse 'SELECT COUNT(*) FROM panel.migrations'
}
check_panel
if [[ $channel == v1 ]]; then
  astrastack install php --channel v2 --apply --yes
  astrastack update panel --channel v2 --major UPGRADE-2 --apply --yes
  [[ $(sha256sum /var/www/pterodactyl/.env) == "$key" ]]
  check_panel
fi
if [[ $channel == beta ]]; then
  astrastack repair panel --apply --yes
  [[ $(sha256sum /var/www/pterodactyl/.env) == "$key" ]]
  check_panel
fi
mkdir -p /etc/pterodactyl /var/lib/pterodactyl/volumes/game
echo fixture >/var/lib/pterodactyl/volumes/game/save
echo fixture >/etc/pterodactyl/test
astrastack backup --dest /root/backups --apply --yes
astrastack restore --source /root/backups/20*
[[ ! -e /root/restore ]]
if astrastack restore --source /root/backups/20* --new-db testrestore --target /root/restore --apply --yes; then exit 1; fi
[[ ! -e /root/restore ]]
astrastack restore --source /root/backups/20* --new-db testrestore --target /root/restore --confirm RESTORE --apply --yes
cmp /root/restore/games/game/save /var/lib/pterodactyl/volumes/game/save
cmp /root/restore/node/test /etc/pterodactyl/test
cmp /root/restore/panel/.env /var/www/pterodactyl/.env
[[ $(mariadb -Nse 'SELECT COUNT(*) FROM testrestore.migrations') == "$(mariadb -Nse 'SELECT COUNT(*) FROM panel.migrations')" ]]

for save in /root/backups/20*/games/game/save; do echo corruption >>"$save"; done
if astrastack restore --source /root/backups/20*; then exit 1; fi
grep -qx fixture /var/lib/pterodactyl/volumes/game/save
