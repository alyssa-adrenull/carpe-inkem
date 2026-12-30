#!/usr/bin/env bash
# Installs or updates Carpe Inkem, the calendar site, on an Ubuntu or Debian server.
#
#   sudo ./deploy/install.sh calendar.example.com
#
# It adds a user, a service, /opt/carpeinkem, /etc/carpeinkem.env and /var/lib/carpeinkem, and the
# carpeinkem-backup command, which does nothing until you set it up.
# If another web server is already running, it leaves it alone and prints the
# few lines to add to it. Run it again after an update; everyone's data and passwords stay.
set -euo pipefail

domain="${1:-}"
port="${CARPEINKEM_PORT:-8090}"
here="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

say() { printf '\n%s\n' "$*"; }
stop() { printf 'Stopped: %s\n' "$*" >&2; exit 1; }

[[ $EUID -eq 0 ]] || stop "run this with sudo."
[[ $domain =~ ^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$ && ! $domain =~ ^[0-9.]+$ ]] ||
  stop "give the site's web address in lower case, for example: sudo $0 calendar.example.com"
[[ $port =~ ^[0-9]+$ ]] || stop "CARPEINKEM_PORT must be a number."
command -v apt-get >/dev/null || stop "this script is for Ubuntu and Debian."

# Keep the port from an earlier install, and never take one another program uses.
if [[ -f /etc/carpeinkem.env ]]; then
  port="$(sed -n 's/^CARPEINKEM_PORT=//p' /etc/carpeinkem.env)"
elif [[ -n "$(ss -Hltn "sport = :$port")" ]]; then
  stop "port $port is in use. Pick another: sudo CARPEINKEM_PORT=8191 $0 $domain"
fi

say "Installing Python"
apt-get update -q
python=""
for version in 3.14 3.13 3.12 3.11; do
  if command -v "python$version" >/dev/null || apt-cache show "python$version-venv" >/dev/null 2>&1; then
    apt-get install -y -q curl ca-certificates "python$version" "python$version-venv"
    python="python$version"
    break
  fi
done
[[ -n $python ]] || stop "Python 3.11 or newer isn't available here."

say "Installing the calendar"
id carpeinkem >/dev/null 2>&1 || useradd --system --home-dir /var/lib/carpeinkem --shell /usr/sbin/nologin carpeinkem
install -d -m 755 /opt/carpeinkem /opt/carpeinkem/app
rm -rf /opt/carpeinkem/app/carpeinkem
cp -r "$here/carpeinkem" /opt/carpeinkem/app/carpeinkem
"$python" -m venv --clear /opt/carpeinkem/venv
/opt/carpeinkem/venv/bin/pip install -q --disable-pip-version-check -r "$here/requirements.txt"
chmod -R u=rwX,go=rX /opt/carpeinkem

new_password=""
if [[ ! -f /etc/carpeinkem.env ]]; then
  new_password="$(/opt/carpeinkem/venv/bin/python -c 'import secrets; print(secrets.token_urlsafe(15))')"
  (umask 077 && cat > /etc/carpeinkem.env <<ENV
CARPEINKEM_PASSWORD=$new_password
CARPEINKEM_DATA=/var/lib/carpeinkem
CARPEINKEM_HOST=127.0.0.1
CARPEINKEM_PORT=$port
CARPEINKEM_HTTPS=1
ENV
  )
fi

install -m 644 "$here/deploy/carpeinkem.service" /etc/systemd/system/carpeinkem.service
systemctl daemon-reload
systemctl enable -q carpeinkem
systemctl restart carpeinkem
for _ in $(seq 20); do
  curl -fsS -o /dev/null "http://127.0.0.1:$port/login" 2>/dev/null && ready=1 && break
  sleep 1
done
[[ ${ready:-} ]] || stop "the site didn't start. See: journalctl -u carpeinkem -n 50"

# Backups stay off until someone runs: sudo carpeinkem-backup setup
install -m 644 "$here/deploy/carpeinkem-backup.service" "$here/deploy/carpeinkem-backup.timer" /etc/systemd/system/
install -d -m 755 /var/lib/carpeinkem-backup
cat > /usr/local/bin/carpeinkem-backup <<'RUN'
#!/bin/sh
cd /opt/carpeinkem/app && exec /opt/carpeinkem/venv/bin/python -m carpeinkem.backup "$@"
RUN
chmod 755 /usr/local/bin/carpeinkem-backup
systemctl daemon-reload

block="$domain {
	reverse_proxy 127.0.0.1:$port
}"
web="$(ss -Hltnp '( sport = :80 or sport = :443 )' | grep -oP '\(\("\K[^"]+' | sort -u | tr '\n' ' ' || true)"
if [[ -z $web ]] && ! command -v caddy >/dev/null; then
  say "Installing Caddy, which handles HTTPS and renews the certificate"
  apt-get install -y -q debian-keyring debian-archive-keyring apt-transport-https curl gnupg
  curl -1fsSL https://dl.cloudsmith.io/public/caddy/stable/gpg.key |
    gpg --dearmor --yes -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
  curl -1fsSL https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt > /etc/apt/sources.list.d/caddy-stable.list
  chmod o+r /usr/share/keyrings/caddy-stable-archive-keyring.gpg /etc/apt/sources.list.d/caddy-stable.list
  apt-get update -q
  apt-get install -y -q caddy
  # Caddy was not here before, so this only replaces its welcome page.
  printf '%s\n' "$block" > /etc/caddy/Caddyfile
  systemctl reload-or-restart caddy
  say "Open https://$domain (its address must point at this server, with ports 80 and 443 open)."
elif [[ -f /etc/caddy/Caddyfile ]] && grep -qF "$domain" /etc/caddy/Caddyfile; then
  say "Updated. Open https://$domain"
elif [[ $web == *nginx* ]]; then
  sed "s/calendar.example.com/$domain/; s/127.0.0.1:8090/127.0.0.1:$port/" "$here/deploy/nginx.conf" > /opt/carpeinkem/nginx.conf
  if [[ -f /etc/nginx/sites-available/carpeinkem ]]; then
    say "Updated. Open https://$domain"
  else
    say "nginx is already running here, so I left it alone. To finish, run:

  sudo cp /opt/carpeinkem/nginx.conf /etc/nginx/sites-available/carpeinkem
  sudo ln -s /etc/nginx/sites-available/carpeinkem /etc/nginx/sites-enabled/carpeinkem
  sudo nginx -t && sudo systemctl reload nginx
  sudo certbot --nginx -d $domain"
  fi
else
  say "A web server is already here (${web:-caddy}), so I left it alone.
Point $domain at 127.0.0.1:$port in its settings. For Caddy, add this to /etc/caddy/Caddyfile:

$block"
fi
if [[ -n $new_password ]]; then
  say "Your password for the site: $new_password
It works the first time you sign in. Change it on the site's Account page whenever you like."
fi
