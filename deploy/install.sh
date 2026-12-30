#!/usr/bin/env bash
# Installs or updates Carpe Inkem, the calendar site, on an Ubuntu or Debian server.
#
#   sudo ./deploy/install.sh calendar.example.com
#
# It adds a user, a service, /opt/carpeinkem, /etc/carpeinkem.env, /etc/carpeinkem.key and
# /var/lib/carpeinkem, and the carpeinkem-backup command, which does nothing until you set it up.
# If another web server is already running, it leaves it alone and prints the
# few lines to add to it. Run it again after an update; everyone's data and passwords stay.
# If the site doesn't start after an update, the earlier version and its data are put back.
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

key=/etc/carpeinkem.key
data=/var/lib/carpeinkem
if [[ -f /etc/carpeinkem.env ]]; then
  data="$(sed -n 's/^CARPEINKEM_DATA=//p' /etc/carpeinkem.env)"
  other="$(sed -n 's/^CARPEINKEM_KEY_FILE=//p' /etc/carpeinkem.env)"
  key="${other:-$key}"
  [[ $data == /*/* ]] || stop "CARPEINKEM_DATA in /etc/carpeinkem.env should be a folder such as /var/lib/carpeinkem."
fi
# A new key can't open calendars that an earlier one encrypted.
encrypted=""
if [[ -s $data/accounts.db && "$(head -c 15 "$data/accounts.db" | tr -d '\0')" != "SQLite format 3" ]]; then encrypted=1; fi
if [[ $encrypted && ! -e $key ]]; then
  stop "the saved calendars are encrypted and their key, $key, is missing. Put your copy of it back first. Nothing was changed."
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
install -d -m 755 /opt/carpeinkem
# Built next to the version that's running, which carries on until this one is ready.
cd /opt/carpeinkem
rm -rf app.new venv.new
mkdir app.new
cp -r "$here/carpeinkem" app.new/carpeinkem
"$python" -m venv venv.new
venv.new/bin/python -m pip install -q --disable-pip-version-check -r "$here/requirements.txt"
chmod -R u=rwX,go=rX app.new venv.new

new_password=""
if [[ ! -f /etc/carpeinkem.env ]]; then
  new_password="$(venv.new/bin/python -c 'import secrets; print(secrets.token_urlsafe(15))')"
  (umask 077 && cat > /etc/carpeinkem.env <<ENV
CARPEINKEM_PASSWORD=$new_password
CARPEINKEM_DATA=/var/lib/carpeinkem
CARPEINKEM_HOST=127.0.0.1
CARPEINKEM_PORT=$port
CARPEINKEM_HTTPS=1
ENV
  )
fi

if [[ ! -e $key ]]; then
  (umask 077 && venv.new/bin/python -c 'import secrets; print(secrets.token_hex(32))' > "$key.new")
  mv "$key.new" "$key"
fi
chown root:carpeinkem "$key"
chmod 640 "$key"
if ! grep -q '^CARPEINKEM_KEY_FILE=' /etc/carpeinkem.env; then
  [[ -z "$(tail -c 1 /etc/carpeinkem.env)" ]] || echo >> /etc/carpeinkem.env
  echo "CARPEINKEM_KEY_FILE=$key" >> /etc/carpeinkem.env
fi

unit=/etc/systemd/system/carpeinkem.service
before="$data.before"  # the data as it was, until the new version has started

# Runs if anything from here on fails, or the connection to the server drops.
go_back() {
  trap - EXIT
  set +e
  say "That didn't work, so I'm putting the earlier version back."
  systemctl stop carpeinkem
  if [[ -d $before ]]; then
    rm -rf "$data.failed"
    mv "$data" "$data.failed"
    mv "$before" "$data" && rm -rf "$data.failed"
  fi
  if [[ -d app.old ]]; then rm -rf app && mv app.old app; fi
  if [[ -d venv.old ]]; then rm -rf venv && mv venv.old venv; fi
  if [[ -f unit.old ]]; then mv unit.old "$unit"; fi
  systemctl daemon-reload
  systemctl start carpeinkem
  stop "the update didn't start, so the earlier version and its data are back. To see why: journalctl -u carpeinkem -n 50"
}

# Cut off in the middle of going back, an earlier run can have left the data under the other name.
if [[ ! -d $data && -d $before ]]; then mv "$before" "$data"; fi
rm -rf app.old venv.old unit.old "$before" "$before.part"
if [[ -d app && -d venv && -f $unit ]]; then
  say "Switching to the new version"
  trap go_back EXIT
  systemctl stop carpeinkem
  if [[ -d $data ]]; then
    cp -a "$data" "$before.part"
    mv "$before.part" "$before"
  fi
  cp "$unit" unit.old
  mv app app.old
  mv venv venv.old
fi
rm -rf app venv
mv app.new app
mv venv.new venv
install -m 644 "$here/deploy/carpeinkem.service" "$unit"
systemctl daemon-reload
systemctl enable -q carpeinkem
systemctl restart carpeinkem
ready=""
for _ in $(seq 60); do  # the first start after an update can have data to convert
  curl -fsS -o /dev/null "http://127.0.0.1:$port/login" 2>/dev/null && ready=1 && break
  sleep 1
done
[[ $ready ]] || stop "the site didn't start. See: journalctl -u carpeinkem -n 50"
trap - EXIT
rm -rf app.old venv.old unit.old "$before"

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
if [[ ! $encrypted ]]; then  # it is from now on
  say "What people save is now encrypted, and the key is in $key.
If that file is lost, nobody can open the calendars again."
  if systemctl is-enabled -q carpeinkem-backup.timer 2>/dev/null; then
    say "Backups are on, and each new one holds this key. The recovery key you saved for them is enough.
To make one with the key in it right away:

  sudo carpeinkem-backup now"
  else
    say "Keep a copy somewhere other than this server, such as a password manager. This shows it:

  sudo cat $key

Anyone with the key and a copy of the data can read everything. Don't paste it into a chat or an email."
  fi
fi
