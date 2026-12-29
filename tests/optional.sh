#!/usr/bin/env bash
set -euo pipefail
[[ -f /.dockerenv && ! -e /run/systemd/system && ! -e /usr/local/bin/systemctl && ! -e /var/lib/astrastack ]]
export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get install -y --no-remove --no-install-recommends python3 ca-certificates curl
printf '#!/bin/sh\nexit 0\n' >/usr/local/bin/systemctl
chmod +x /usr/local/bin/systemctl
./astrastack setup --apply --yes
astrastack install netdata,zapret2,fail2ban --apply --yes
dpkg-query -W netdata fail2ban
test -x /opt/astrastack-zapret2/nfqws2
astrastack install netdata,zapret2,fail2ban --apply --yes
astrastack zapret --mode enable --dry-run
