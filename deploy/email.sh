#!/usr/bin/env bash
# Sets up password resets by email, through Postmark. Run it after install.sh.
#
#   sudo ./deploy/email.sh calendar.example.com
#   sudo ./deploy/email.sh off
#
# It asks for the Postmark token, sends you a test email, and saves the settings
# in /etc/carpeinkem.env only if that worked. Run it again to change them.
set -euo pipefail

domain="${1:-}"
settings=/etc/carpeinkem.env
app=/opt/carpeinkem/app

stop() { printf 'Stopped: %s\n' "$*" >&2; exit 1; }

# Replaces the email settings with the lines given, and leaves every other line as it is.
save() {
  local new
  new="$(mktemp "$settings.XXXXXX")"  # only root can read it
  sed -E '/^CARPEINKEM_(POSTMARK_TOKEN|MAIL_FROM|URL)=/d; $a\' "$settings" > "$new"
  if (($#)); then printf '%s\n' "$@" >> "$new"; fi
  mv "$new" "$settings"
  systemctl restart carpeinkem
}

[[ $EUID -eq 0 ]] || stop "run this with sudo."
[[ -f $settings ]] || stop "install the calendar first, with install.sh."
if [[ $domain == off ]]; then
  save
  echo "Email is off."
  exit
fi
[[ $domain =~ ^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$ ]] ||
  stop "give the site's web address, for example: sudo $0 calendar.example.com"
[[ -f $app/carpeinkem/mail.py ]] || stop "the installed version is too old. Run install.sh again first."

echo "Paste the Server API token from Postmark. It won't show as you paste it."
read -rsp "Token: " token; echo
[[ $token =~ ^[A-Za-z0-9-]{20,100}$ ]] || stop "that doesn't look like a Postmark server token."
read -rp "Send from [noreply@$domain]: " from
read -rp "Your own email address, for a test: " to

echo "Sending a test email"
export CARPEINKEM_POSTMARK_TOKEN="$token" CARPEINKEM_MAIL_FROM="${from:-noreply@$domain}" CARPEINKEM_URL="https://$domain"
(cd "$app" && runuser -u carpeinkem -- /opt/carpeinkem/venv/bin/python -m carpeinkem.mail "$to") ||
  stop "nothing was saved. Postmark's answer is above."

save "CARPEINKEM_POSTMARK_TOKEN=$CARPEINKEM_POSTMARK_TOKEN" "CARPEINKEM_MAIL_FROM=$CARPEINKEM_MAIL_FROM" "CARPEINKEM_URL=$CARPEINKEM_URL"
echo "Saved. \"Forgot password?\" is now on the sign-in page. Add your own address on the site's Account page."
