#!/usr/bin/env bash
# Looks at the server and says whether the calendar can be installed. Changes nothing.
#
#   sudo ./deploy/check.sh calendar.example.com
set -u
domain="${1:-}"
[[ $EUID -eq 0 ]] || { echo "Run this with sudo, so it can see which programs use which ports."; exit 1; }

. /etc/os-release
echo "System:       $PRETTY_NAME"
echo "Free memory:  $(free -m | awk '/^Mem/ {print $7}') MB (the calendar wants about 200)"
echo "Free disk:    $(df -h --output=avail / | tail -1 | tr -d ' ') (it wants about 300M)"

best=""
for v in 3.14 3.13 3.12 3.11; do
  if command -v "python$v" >/dev/null || apt-cache show "python$v-venv" >/dev/null 2>&1; then best=$v; break; fi
done
echo "Python:       ${best:-3.11 or newer NOT available}"

web="$(ss -Hltnp '( sport = :80 or sport = :443 )' | grep -oP '\(\("\K[^"]+' | sort -u | paste -sd ' ')"
echo "Web server:   ${web:-none running}"
other="$(ss -Hltnp 'sport = :8090' | grep -oP '\(\("\K[^"]+' | sort -u | tr '\n' ' ')"
echo "Port 8090:    ${other:-free}"
if command -v ufw >/dev/null && ufw status | grep -q '^Status: active'; then
  echo "Firewall:     on. Ports 80 and 443 must be allowed:"
  ufw status | grep -E '^(80|443|Nginx|WWW|Apache|Caddy)' | sed 's/^/              /'
else
  echo "Firewall:     none on this server (DigitalOcean may have its own, in its control panel)"
fi
if [[ -n $domain ]]; then
  points="$(getent ahosts "$domain" | awk '{print $1}' | sort -u | tr '\n' ' ')"
  echo "$domain points to: ${points:-nothing yet}"
  echo "This server's addresses: $(hostname -I)"
fi

echo
if [[ -z $best ]]; then echo "Not ready: it needs Python 3.11 or newer."
elif [[ -z $web ]] && command -v caddy >/dev/null; then echo "Ready. Caddy is installed but not running; the installer will print the lines to add to it."
elif [[ -n $web ]]; then echo "Ready. The installer will leave $web alone and print the lines to add to it."
else echo "Ready. The installer will also set up Caddy, for HTTPS."; fi
