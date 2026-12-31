# The e-ink screen

The program for a [reTerminal E1003](https://wiki.seeedstudio.com/getting_started_with_reterminal_e1003/),
a 10.3 inch gray e-ink screen with Wi-Fi and a battery. It wakes up on a schedule, asks your
calendar site whether the picture changed, draws it only if it did, and goes back to sleep.

> **Not tried on a real screen yet.** It builds, and its picture, panel and scheduling code passes
> tests against a pretend panel. The pins and power settings come from Seeed's documentation and
> other people's projects. The list at the end says what to check first.

## Install it from a Windows laptop

You need the screen, a USB-C cable that carries data (some only charge), and Chrome or Edge.

1. Download `carpe-inkem-screen.bin` from the [screen release](https://github.com/alyssa-adrenull/carpeinkem/releases/tag/screen).
2. Turn the screen on with the switch on its back, plug it into the laptop, and press its green button to wake it.
3. Open [Espressif's installer](https://espressif.github.io/esptool-js/). Espressif makes the screen's
   processor, and this page runs in your browser. In the **Program** part, set the baud rate to
   **115200**, press **Connect** and pick the port that appears, often called "USB Serial" or "CH340".
4. Set the flash address to **0x0**, choose the file, and press **Program**. It takes a few minutes.
5. When it says it's done, close the page, then turn the screen off and on with its switch.

If no port appears, try another cable first, then press the green button and look again. Windows
normally installs the driver by itself. If it doesn't, get "CH341SER" from the chip's maker, WCH.

This replaces the program the screen came with. To go back, use Seeed's own
[installer](https://wiki.seeedstudio.com/getting_started_with_reterminal_e1003/), linked from that page.

## Set it up

1. On your calendar site, open **Screen**. Under Settings, set Screen to **10.3 inch gray, wide
   (reTerminal E1003)**, or the tall one. Near the bottom, under **Connect an e-ink screen**, press **Make its address** and copy it. It's only shown once.
2. The screen shows a Wi-Fi name, "Carpe Inkem", and an 8 digit password. Join it from your phone or laptop.
3. A setup page opens. If it doesn't, go to http://192.168.4.1. Pick your Wi-Fi, type its password,
   paste the address and press **Save**.

The calendar appears about a minute later. If something's wrong, the screen says what.

Your Wi-Fi password and the address are saved only on the screen itself, never in this repository.
They aren't encrypted there, so set the screen up again with other details, or erase it, before you give it away.

## Use it

- **Press any button** to check for changes right away. The small light blinks once, and three more times if it couldn't.
- **Hold any button for 5 seconds,** until the light comes on, to change the Wi-Fi, address, how often it checks, or to turn the picture upside down.
- **Hung on its side?** Pick the tall screen on the Screen page. If it's upside down then, use the setting above.
- **Leave the memory card slot empty.** The card isn't used.

A sleeping screen can't hear from the site, so a change shows up at the next check: every 30 minutes
unless you pick something else. When nothing changed, it doesn't redraw. If it can't get through, it
waits longer between tries, up to 2 hours, and leaves the calendar up for a day before saying so.

## Install a new version

Hold a button for 5 seconds so that it stays awake, then follow the install steps again. Your
settings stay, unless you choose "erase".

## First time on a real screen

Nobody has done these yet. If one goes wrong, the log helps: open a serial terminal such as PuTTY on the same port, at 115200.

- [ ] The setup picture appears, black on white, the right way round and not mirrored.
- [ ] The setup page opens on a phone, and the calendar appears after saving.
- [ ] Grays look right, and the old picture doesn't show through.
- [ ] A press checks for changes, and a 5 second hold opens setup.
- [ ] Battery: it drops no more than about 1% on a night with few checks. More than that means something stays on while it sleeps.

## Build it

With [ESP-IDF](https://docs.espressif.com/projects/esp-idf/) 5.5, in this folder:

    idf.py build
    idf.py merge-bin -o carpe-inkem-screen.bin

GitHub also builds it for every change. The tests run on any computer with a C compiler and zlib,
from the repository's main folder: `python -m pytest tests/test_device.py`. After changing the
messages in `tools/draw_messages.py`, run it to draw them again.
