#!/bin/bash
# Sets up a Raspberry Pi to show a Carpe Inkem calendar on its monitor.
# Run it again to get the newest version or to change the address. Add --remove to undo it.
set -euo pipefail

FROM="${CARPEINKEM_FROM:-https://raw.githubusercontent.com/alyssa-adrenull/carpeinkem/main}"
APP=/opt/carpeinkem-monitor
SAVED=/etc/carpeinkem-monitor/address
UNIT=carpeinkem-monitor.service

stop() { echo "$*" >&2; exit 1; }

remove() {
    systemctl disable --now "$UNIT" 2>/dev/null || true
    rm -rf "$APP" /etc/carpeinkem-monitor "/etc/systemd/system/$UNIT"
    systemctl daemon-reload
    systemctl enable --now getty@tty1.service
    echo "Removed. The monitor shows the usual sign-in prompt again."
}

main() {
    [ "$(id -u)" = 0 ] || stop "Run this with sudo."
    command -v apt-get >/dev/null && command -v systemctl >/dev/null || stop "This needs Raspberry Pi OS."
    if [ "${1:-}" = "--remove" ]; then remove; return; fi

    echo "Installing. This can take a few minutes on a small Pi."
    apt-get -qq update
    DEBIAN_FRONTEND=noninteractive apt-get -qq install -y python3-pil ca-certificates curl >/dev/null

    new="$(mktemp -d)"
    trap 'rm -rf "$new"' EXIT
    curl -fsSL "$FROM/monitor/display.py" -o "$new/display.py"
    curl -fsSL "$FROM/monitor/$UNIT" -o "$new/$UNIT"
    curl -fsSL "$FROM/carpeinkem/fonts/Inter-SemiBold.otf" -o "$new/Inter-SemiBold.otf"
    curl -fsSL "$FROM/carpeinkem/fonts/LICENSE-Inter.txt" -o "$new/LICENSE-Inter.txt"

    # The keyboard is read directly, because this script itself may be coming in through a pipe.
    echo
    echo "On your calendar site, open Screen, pick \"Tablet, monitor or TV\", then \"Connect a Raspberry Pi\" near the bottom, and make its address."
    while true; do
        if [ -s "$SAVED" ]; then
            read -rp "Paste the address, or press Enter to keep the one you have: " address </dev/tty
            [ -n "$address" ] || address="$(cat "$SAVED")"
        else
            read -rp "Paste the address and press Enter: " address </dev/tty
        fi
        if python3 -I "$new/display.py" --check <<<"$address"; then break; fi
    done

    install -d -m 755 "$APP"
    install -m 644 "$new/display.py" "$new/Inter-SemiBold.otf" "$new/LICENSE-Inter.txt" "$APP"
    install -d -m 700 "$(dirname "$SAVED")"
    (umask 077 && printf '%s\n' "$address" >"$SAVED")
    install -m 644 "$new/$UNIT" "/etc/systemd/system/$UNIT"
    systemctl daemon-reload
    systemctl disable getty@tty1.service 2>/dev/null || true
    systemctl enable "$UNIT" 2>/dev/null
    systemctl restart "$UNIT"
    echo
    echo "Done. The calendar shows on the monitor in a few seconds, and by itself whenever the Pi is plugged in."
}

main "$@"
