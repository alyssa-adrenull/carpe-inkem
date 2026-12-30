"""Draws the pictures the screen shows before it has a calendar. Run from the repository's folder:

    python device/tools/draw_messages.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[2]))
from carpeinkem.canvas import Canvas  # noqa: E402

TO = Path(__file__).parents[1] / "main" / "img"
W, H = 1872, 1404
DIGIT_W, DIGIT_H, PASSWORD_X, PASSWORD_Y = 96, 140, 552, 800  # the same as in main.c
AGAIN = "To change the Wi-Fi or address, hold any button until the small light comes on."

MESSAGES = {
    "no_wifi": ("Can't join your Wi-Fi", [
        "The password may be wrong, or the network is off or out of reach.",
        "The screen needs a 2.4 GHz network.",
        "It keeps trying by itself. Press any button to try right away.", AGAIN]),
    "no_site": ("Can't reach your calendar", [
        "The Wi-Fi works, but the calendar site didn't send a picture.",
        "Check that the site opens on your phone.",
        "The screen keeps trying by itself. Press any button to try right away.", AGAIN]),
    "key_refused": ("This screen needs its new address", [
        "The site doesn't know the address this screen has. It was probably replaced.",
        "Copy the new one from the Screen page of your site.",
        "Then hold any button until the small light comes on, to set up again."]),
    "wrong_size": ("The picture is the wrong size", [
        "On the Screen page of your site, under Settings, set Screen to",
        "“10.3 inch gray, wide (reTerminal E1003)”. The tall one works too.",
        "Then press any button."]),
    "low_battery": ("Time to charge me", [
        "Plug in the USB-C cable.",
        "Your calendar comes back when there's some charge. Press any button to check sooner."]),
}


def save(canvas: Canvas, name: str) -> None:
    canvas.finish().save(TO / f"{name}.png", optimize=True)


def message(title: str, lines: list[str]) -> Canvas:
    c = Canvas(W, H, "gray16", 1)
    c.text(W / 2, 470, title, 100, "bold", anchor="mm")
    for i, line in enumerate(lines):
        c.text(W / 2, 640 + i * 76, line, 42, anchor="mm")
    c.text(W / 2, H - 90, "Carpe Inkem", 34, "semibold", anchor="mm")
    return c


def main() -> None:
    TO.mkdir(exist_ok=True)
    for name, (title, lines) in MESSAGES.items():
        save(message(title, lines), name)

    c = message("", [])
    c.text(W / 2, 220, "Hello! Let's set up your calendar", 92, "bold", anchor="mm")
    c.text(W / 2, 400, "1. On your phone or laptop, copy the screen's address from the Screen page of your site.", 42, anchor="mm")
    c.text(W / 2, 490, "2. Then join this Wi-Fi network:", 42, anchor="mm")
    c.text(W / 2, 610, "Carpe Inkem", 100, "bold", anchor="mm")
    c.text(W / 2, 730, "with this password", 42, anchor="mm")
    c.text(W / 2, 1010, "3. A setup page opens. If it doesn't, go to http://192.168.4.1 in your browser.", 42, anchor="mm")
    c.text(W / 2, 1140, "Can't see the network? It turns off after 10 minutes. Press any button to turn it on again.", 36, anchor="mm")
    save(c, "setup")

    c = Canvas(DIGIT_W * 10, DIGIT_H, "gray16", 1)
    for i in range(10):
        c.text(i * DIGIT_W + DIGIT_W / 2, DIGIT_H / 2, str(i), 120, "bold", anchor="mm")
    save(c, "digits")


if __name__ == "__main__":
    main()
