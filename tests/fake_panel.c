// A pretend IT8951 and panel, strict about the order of things. test_device.py draws on it.
#include "../device/main/panel.h"
#include "../device/main/picture.h"

#include <stdio.h>
#include <string.h>

uint8_t glass[PANEL_W * PANEL_H];  // as someone looking at it sees it, 0 to 15
char trouble[200];
int clears, draws, asleep, vcom_way = 1, dead;

static uint8_t ram[PANEL_W * PANEL_H];
static int selected, in_reset, booted, running, packed, temperature, vcom, fast, busy_reads;
static int kind, count, code, args, loading, reading, loaded;
static uint16_t arg[16], out[20], address[2], reg;
static uint8_t half;

#define CHECK(ok, what) do { if (!(ok) && !trouble[0]) snprintf(trouble, sizeof trouble, "%s", what); } while (0)

void fake_start(int way, int is_dead) {
    memset(glass, 7, sizeof glass);  // whatever was on it before
    memset(trouble, 0, sizeof trouble);
    clears = draws = asleep = selected = booted = running = packed = temperature = busy_reads = loading = 0;
    vcom = 2300, vcom_way = way, dead = is_dead;
}

void panel_reset(bool on) {
    if (in_reset && !on) booted = 1;
    in_reset = on;
}
bool panel_ready(void) { return !dead && booted; }
void panel_speed(bool is_fast) { CHECK(!selected, "speed changed in the middle of a transfer"); fast = is_fast; }
void panel_wait(int ms) { (void)ms; }

void panel_select(bool on) {
    if (on) CHECK(!selected, "selected twice");
    selected = on;
    count = 0;
}

static void display(void) {
    CHECK(!loading, "displayed while loading");
    CHECK(running && packed && temperature == 25 && vcom == 1400, "displayed before it was set up");
    CHECK(arg[0] == 0 && arg[1] == 0 && arg[2] == PANEL_W && arg[3] == PANEL_H, "wrong area");
    busy_reads = 3;
    if (arg[4] == 0) {
        memset(glass, 15, sizeof glass);
        clears++;
    } else {
        CHECK(arg[4] == 2, "not the 16 gray mode");
        CHECK(clears == 1, "drew over the old picture");
        for (int y = 0; y < PANEL_H; y++)  // its columns run right to left
            for (int x = 0; x < PANEL_W; x++) glass[y * PANEL_W + PANEL_W - 1 - x] = ram[y * PANEL_W + x];
        draws++;
    }
}

static void word(uint16_t w) {
    if (count++ == 0) {
        kind = w;
        CHECK(kind == 0x6000 || kind == 0 || kind == 0x1000, "unknown kind of transfer");
        return;
    }
    if (kind == 0x1000) return;  // the dummy
    if (kind == 0x6000) {
        CHECK(count == 2, "two commands in one transfer");
        code = w, args = 0, reading = 0;
        if (code == 0x0001) running = 1;
        if (code == 0x0003) asleep = 1;
        if (code == 0x0022) {
            CHECK(loaded == PANEL_W * PANEL_H, "picture not completely loaded");
            loading = 0;
        }
        if (code == 0x0302) {
            memset(out, 0, sizeof out);
            out[0] = PANEL_W, out[1] = PANEL_H, out[2] = 0x36e0, out[3] = 0x0012;
        }
        return;
    }
    CHECK(args < 16, "too many arguments");
    arg[args++ & 15] = w;
    if (code == 0x0011 && args == 2) {
        if (arg[0] == 0x0004) packed = arg[1];
        else if (arg[0] == 0x0208) address[0] = arg[1];
        else if (arg[0] == 0x020a) address[1] = arg[1];
        else CHECK(0, "unknown register");
    } else if (code == 0x0010 && args == 1) {
        reg = arg[0];
        CHECK(reg == 0x1224, "read an unknown register");
        out[0] = busy_reads > 0 ? (uint16_t)busy_reads-- : 0;
    } else if (code == 0x0039 && args == 1 && arg[0] == 0) {
        out[0] = (uint16_t)vcom;
    } else if (code == 0x0039 && args == 2 && arg[0] == vcom_way) {
        vcom = arg[1];
    } else if (code == 0x0040 && args == 2 && arg[0] == 1) {
        temperature = arg[1];
    } else if (code == 0x0034 && args == 5) {
        display();
    } else if (code == 0x0021 && args == 5) {
        CHECK(arg[0] == 0x0120 && !arg[1] && !arg[2] && arg[3] == PANEL_W && arg[4] == PANEL_H, "wrong load");
        CHECK(address[0] == 0x36e0 && address[1] == 0x0012, "loaded to the wrong memory");
        CHECK(!busy_reads, "loaded while drawing");
        loading = 1, loaded = 0;
    }
}

void panel_send(const uint8_t *data, size_t length) {
    CHECK(selected && booted && !asleep, "sent to a chip that isn't listening");
    for (size_t i = 0; i < length; i++) {
        if (loading && kind == 0 && count > 0) {
            CHECK(fast && loaded + 2 <= PANEL_W * PANEL_H, "too much picture");
            if (loaded + 2 > PANEL_W * PANEL_H) return;
            ram[loaded++] = data[i] >> 4;
            ram[loaded++] = data[i] & 15;
        } else if (i % 2 == 0) {
            half = data[i];
        } else {
            word((uint16_t)(half << 8 | data[i]));
        }
    }
}

void panel_receive(uint8_t *data, size_t length) {
    CHECK(selected && kind == 0x1000 && count == 2 && !fast && length == 2, "wrong read");
    CHECK(reading < 20, "read too much");
    data[0] = (uint8_t)(out[reading % 20] >> 8), data[1] = (uint8_t)out[reading % 20];
    reading++;
}
