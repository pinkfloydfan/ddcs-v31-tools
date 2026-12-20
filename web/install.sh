#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Installs the CNC job page on Ubuntu 24.04 / Debian 13. Run from the repository root:
#   sudo sh web/install.sh BIND_ADDRESS:PORT [BRIDGE]      e.g. sudo sh web/install.sh 100.64.0.10:8080
# Then: sudo cnc-web-passwd, and add the printed key to the bridge (see README).
# Undo: systemctl disable --now cnc-web; rm -r /opt/cnc-web /etc/cnc-web /var/lib/cnc-web /usr/local/sbin/cnc-web-passwd \
#       /etc/systemd/system/cnc-web.service; userdel cnc-web
set -e
BIND=${1:?usage: sudo sh web/install.sh ADDRESS:PORT [BRIDGE]}
BRIDGE=${2:-cnc@cnc-bridge.local}
[ -f tools/cncjob.py ] && [ -f web/cnc_web.py ] || { echo "run from the repository root" >&2; exit 1; }
command -v python3 >/dev/null && command -v ssh >/dev/null || { echo "needs python3 and ssh" >&2; exit 1; }

id cnc-web >/dev/null 2>&1 || useradd --system --home-dir /var/lib/cnc-web --shell /usr/sbin/nologin cnc-web
install -d -m 755 /opt/cnc-web /opt/cnc-web/tools /opt/cnc-web/web
install -m 644 tools/cncjob.py tools/preview.html /opt/cnc-web/tools/
install -m 644 machine.json /opt/cnc-web/
install -m 644 web/cnc_web.py /opt/cnc-web/web/
install -d -m 750 -o cnc-web -g cnc-web /var/lib/cnc-web /var/lib/cnc-web/.ssh
install -d -m 750 -o root -g cnc-web /etc/cnc-web
printf 'CNC_WEB_BIND=%s\nCNC_WEB_BRIDGE=%s\n' "$BIND" "$BRIDGE" > /etc/cnc-web/config
printf '#!/bin/sh\nexec /usr/bin/python3 -I /opt/cnc-web/web/cnc_web.py passwd\n' > /usr/local/sbin/cnc-web-passwd
chmod 755 /usr/local/sbin/cnc-web-passwd
K=/var/lib/cnc-web/.ssh/id_ed25519
[ -f $K ] || sudo -u cnc-web ssh-keygen -q -t ed25519 -N '' -C "cnc-web@$(hostname)" -f $K
install -m 644 web/cnc-web.service /etc/systemd/system/cnc-web.service
systemctl daemon-reload
systemctl enable cnc-web
systemctl restart cnc-web
echo "INSTALLED. Bridge key for authorized_keys:"
printf 'restrict,command="/usr/local/sbin/cnc-gate" %s\n' "$(cat $K.pub)"
