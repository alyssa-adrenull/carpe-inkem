# A monitor on a Raspberry Pi

Turns a monitor and a small Raspberry Pi into a wall calendar. Plug it in and the calendar comes up by itself.
There's no web browser on the Pi. It downloads the same picture a tablet or TV would show and puts it
straight on the monitor, so a Pi with 512 MB of memory is enough.

> **Not tried on a real Pi yet.** It's been tested on a pretend computer with a 1920x1080 screen.
> The list at the end says what to check first.

## What you need

- **A Raspberry Pi with Wi-Fi and HDMI:** Zero 2 W, 3 A+, 3 B+, 4 or 5.
- **A cable or adapter from the Pi to the monitor.** The Zero 2 W has mini HDMI, the 3 A+ and 3 B+ have full-size HDMI, and the 4 and 5 have micro HDMI.
- **The power supply made for your Pi.** The Zero 2 W and both 3s use micro USB, and the 4 and 5 use USB-C. The monitor needs its own power.
- **A microSD card,** 8 GB or more, and a way to plug it into your computer.

No keyboard or mouse.

## 1. Prepare the card, on a Windows computer

1. Install [Raspberry Pi Imager](https://www.raspberrypi.com/software/), put the card in and open it. **Everything on the card is erased.**
2. **Device:** pick your Pi.
3. **OS:** pick **Raspberry Pi OS Lite (64-bit)**. If it isn't on the first list, look under "Raspberry Pi OS (other)".
4. **Storage:** pick the card.
5. **Customisation:** fill in these, and skip the rest.
   - **Hostname:** `calendar`
   - **Localisation:** the big city nearest to you, for the time zone.
   - **User:** a name and a password. You need both in step 2. The examples below use `aly`.
   - **Wi-Fi:** your network's name and password. The Zero 2 W only sees 2.4 GHz networks.
   - **Remote access:** turn on **Enable SSH**, with password authentication.
6. Press **Write**, and wait until it says it's done.

## 2. Install the calendar

1. Put the card in the Pi, connect the monitor and turn it on. On a Pi 4 or 5, use the HDMI port next to the power plug.
   Then plug in the Pi. The first start takes a few minutes.
2. On your calendar site, open **Screen** and pick **Tablet, monitor or TV**. Near the bottom, open **Connect a Raspberry Pi**, press **Make its address** and copy it. It's only shown once.
3. On your computer, open **Terminal** from the Start menu and connect to the Pi, with the name you chose:

       ssh aly@calendar.local

   Type `yes` if it asks about the connection, then your password. Nothing shows while you type a password.
4. Paste this and press Enter:

       curl -fsSL https://raw.githubusercontent.com/alyssa-adrenull/carpeinkem/main/monitor/install.sh | sudo bash

5. When it asks, paste the address. It checks that the address works, then the calendar appears on the monitor.

If `calendar.local` isn't found, wait a minute and try again. After that, look up the Pi's IP address
in your router's list of devices and use it instead, like `ssh aly@192.168.1.23`.

## Use it

- **Changes show up within about a minute.** The template, colors, text size and night mode are on the site's Screen page.
- **Dark at sunset**, one of the color choices there, works on its own. There's nothing to install again for it.
- **Night mode** makes the picture darker or black. It doesn't turn the monitor's own light off, so in a dark room black can still glow a little.
- **To turn it off,** unplug it. It starts again when the power is back.
- **If the Wi-Fi or the site is down,** the last calendar stays up. After 10 minutes, a note says how old it is.
- **To get a newer version or change the address,** connect and run the command from step 2 again.
- **To change the Wi-Fi,** connect while the old one still works and run `sudo nmtui`. If you can't, prepare the card again.
- **To see what's wrong,** connect and run `journalctl -u carpeinkem-monitor`.
- **To remove it,** run the same command with `-s -- --remove` added after `bash`.

The address and your Wi-Fi password are saved on the card, and aren't encrypted there. Anyone with the
address can see your calendar, and check off to-dos and habits if those widgets are on it, but not change anything else. If the Pi is lost, remove it under **Your screens** on the Screen page.

## First time on a real Pi

- [ ] The calendar fills the monitor, sharp, with no black border and the right colors.
- [ ] No text or blinking cursor shows over it.
- [ ] It comes back by itself after both plugs are pulled and put back.
- [ ] It comes back after only the monitor was turned off and on.
- [ ] A new event shows up within about a minute.
- [ ] Night mode darkens it at the time you set, and it's bright again in the morning.

## Tests

From the repository's main folder: `python -m pytest tests/test_monitor.py`. They run the program against a copy of the site, with a pretend screen.
