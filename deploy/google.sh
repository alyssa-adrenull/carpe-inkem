#!/usr/bin/env bash
# Lets people change their Google events from the site. Run it after install.sh.
#
#   sudo ./deploy/google.sh calendar.example.com
#   sudo ./deploy/google.sh off
#
# docs/server.md says what to make in Google Cloud first. This asks for the client ID and
# secret from there, checks them with Google, and saves them in /etc/carpeinkem.env only
# if they work. Run it again to change them.
set -euo pipefail

domain="${1:-}"
settings=/etc/carpeinkem.env
app=/opt/carpeinkem/app

stop() { printf 'Stopped: %s\n' "$*" >&2; exit 1; }

# Replaces the Google settings with the lines given, and leaves every other line as it is.
save() {
  local new
  new="$(mktemp "$settings.XXXXXX")"  # only root can read it
  sed -E '/^CARPEINKEM_GOOGLE_(ID|SECRET|SITE)=/d; $a\' "$settings" > "$new"
  if (($#)); then printf '%s\n' "$@" >> "$new"; fi
  mv "$new" "$settings"
  systemctl restart carpeinkem
}

[[ $EUID -eq 0 ]] || stop "run this with sudo."
[[ -f $settings ]] || stop "install the calendar first, with install.sh."
if [[ $domain == off ]]; then
  save
  echo "Connecting Google is off. Calendars linked with a private link still work."
  exit
fi
[[ $domain =~ ^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$ ]] ||
  stop "give the site's web address, for example: sudo $0 calendar.example.com"
[[ -f $app/carpeinkem/google.py ]] || stop "the installed version is too old. Run install.sh again first."

echo "In Google Cloud, the client's authorized redirect URI has to be exactly:"
echo "  https://$domain/google/back"
echo
read -rp "Client ID: " id
[[ $id =~ ^[A-Za-z0-9._-]+\.apps\.googleusercontent\.com$ ]] || stop "a client ID ends in .apps.googleusercontent.com"
echo "Paste the client secret. It won't show as you paste it."
read -rsp "Client secret: " secret; echo
[[ $secret =~ ^[A-Za-z0-9_-]{10,200}$ ]] || stop "that doesn't look like a client secret."

echo "Checking them with Google"
export CARPEINKEM_GOOGLE_ID="$id" CARPEINKEM_GOOGLE_SECRET="$secret" CARPEINKEM_GOOGLE_SITE="https://$domain"
(cd "$app" && runuser -u carpeinkem -- /opt/carpeinkem/venv/bin/python -m carpeinkem.google) ||
  stop "nothing was saved. What went wrong is above."

save "CARPEINKEM_GOOGLE_ID=$id" "CARPEINKEM_GOOGLE_SECRET=$secret" "CARPEINKEM_GOOGLE_SITE=$CARPEINKEM_GOOGLE_SITE"
echo "Saved. \"Connect Google Calendar\" is now on the site's Screen page."
