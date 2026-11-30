/* uiclick — click at absolute screen coordinates through our own uinput pointer.
 *
 * Background (2026-11-23): ydotool 1.0.4-3.1 on this host delivers motion and
 * keyboard events but its daemon writes NO button events to /dev/uinput
 * (verified by strace: zero syscalls from the daemon during `ydotool click`).
 * /dev/uinput carries an ACL granting labs rw-, so we register our own input
 * device without root.
 *
 * Key finding: a transient create→tap→destroy device is useless here — udev
 * never exposes /dev/input/eventNN for it within the ~1s lifetime (kernel
 * registers it, visible in /proc/bus/input/devices, but no node appears), so
 * KWin/libinput can never open it. The device must PERSIST: run --daemon,
 * then feed tap commands on stdin.
 *
 * Usage:
 *   uiclick X Y [left|right|middle]    single-shot (works only if a daemon's
 *                                      node already exists; usually use --daemon)
 *   uiclick --daemon                   persistent: reads "X Y [0|1|2] [HOLD_MS]"
 *                                      lines from stdin (0=left 1=right 2=middle,
 *                                      HOLD_MS defaults to 80; long holds for
 *                                      mining), prints READY when the device is live.
 */
#define _GNU_SOURCE
#include <linux/input.h>
#include <linux/uinput.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <unistd.h>

static void ev(int fd, unsigned type, unsigned code, int val) {
    struct input_event e;
    memset(&e, 0, sizeof(e));
    e.type = type;
    e.code = code;
    e.value = val;
    if (write(fd, &e, sizeof(e)) != sizeof(e)) { perror("uiclick: ev write"); exit(1); }
}

static void rel(int fd, int dx, int dy) {
    /* Relative motion — drives the in-game camera like a real mouse. */
    ev(fd, EV_REL, REL_X, dx);
    ev(fd, EV_REL, REL_Y, dy);
    ev(fd, EV_SYN, SYN_REPORT, 0);
}

static void press(int fd, int x, int y, unsigned btn, int hold_ms) {
    /* Position must settle before the press for KWin hit-testing. */
    ev(fd, EV_ABS, ABS_X, x);
    ev(fd, EV_ABS, ABS_Y, y);
    ev(fd, EV_SYN, SYN_REPORT, 0);
    usleep(50 * 1000);
    ev(fd, EV_KEY, btn, 1);
    ev(fd, EV_SYN, SYN_REPORT, 0);
    usleep(hold_ms * 1000);   /* default click ~80ms; mining needs long holds */
    ev(fd, EV_KEY, btn, 0);
    ev(fd, EV_SYN, SYN_REPORT, 0);
}

static void tap(int fd, int x, int y, unsigned btn) { press(fd, x, y, btn, 80); }

int main(int argc, char **argv) {
    int daemon_mode = (argc > 1 && !strcmp(argv[1], "--daemon"));
    int x = 960, y = 540;
    unsigned btn = BTN_LEFT;

    if (!daemon_mode) {
        if (argc < 3) { fprintf(stderr, "usage: uiclick X Y [left|right|middle] | uiclick --daemon\n"); return 2; }
        x = atoi(argv[1]); y = atoi(argv[2]);
        if (argc > 3) {
            if (!strcmp(argv[3], "right")) btn = BTN_RIGHT;
            else if (!strcmp(argv[3], "middle")) btn = BTN_MIDDLE;
            else if (strcmp(argv[3], "left")) { fprintf(stderr, "uiclick: bad button '%s'\n", argv[3]); return 2; }
        }
    }

    int fd = open("/dev/uinput", O_WRONLY);
    if (fd < 0) { perror("uiclick: /dev/uinput"); return 1; }

    struct uinput_setup usetup;
    memset(&usetup, 0, sizeof(usetup));
    snprintf(usetup.name, UINPUT_MAX_NAME_SIZE, "malo-tap");
    usetup.id.bustype = BUS_USB;
    usetup.id.vendor = 0x1234;
    usetup.id.product = 0x5678;

#define EVT(t) do { if (ioctl(fd, UI_SET_EVBIT, (t)) < 0) { perror("uiclick: evbit " #t); return 1; } } while (0)
#define KEY(k) do { if (ioctl(fd, UI_SET_KEYBIT, (k)) < 0) { perror("uiclick: keybit " #k); return 1; } } while (0)
#define ABS(a) do { if (ioctl(fd, UI_SET_ABSBIT, (a)) < 0) { perror("uiclick: absbit " #a); return 1; } } while (0)
    EVT(EV_SYN);
    EVT(EV_KEY);
    EVT(EV_ABS);
    EVT(EV_REL);
    KEY(BTN_LEFT);
    KEY(BTN_RIGHT);
    KEY(BTN_MIDDLE);
    ABS(ABS_X);
    ABS(ABS_Y);
#define REL(k) do { if (ioctl(fd, UI_SET_RELBIT, (k)) < 0) { perror("uiclick: relbit " #k); return 1; } } while (0)
    REL(REL_X);
    REL(REL_Y);
#undef REL
#undef EVT
#undef KEY
#undef ABS

    /* Screen is 1920x1080 on this host; absolute pixel mapping. */
    struct uinput_abs_setup axs = { .code = ABS_X, .absinfo = { .value = x, .minimum = 0, .maximum = 1919 } };
    struct uinput_abs_setup ays = { .code = ABS_Y, .absinfo = { .value = y, .minimum = 0, .maximum = 1079 } };
    if (ioctl(fd, UI_ABS_SETUP, &axs) < 0 || ioctl(fd, UI_ABS_SETUP, &ays) < 0) { perror("uiclick: abs setup"); return 1; }

    if (ioctl(fd, UI_DEV_SETUP, &usetup) < 0) { perror("uiclick: UI_DEV_SETUP"); return 1; }
    if (ioctl(fd, UI_DEV_CREATE, 0) < 0) { perror("uiclick: UI_DEV_CREATE"); return 1; }

    /* udev needs a moment to expose /dev/input/eventNN; KWin/libinput only
     * starts reading once that node exists. */
    usleep(800 * 1000);

    if (daemon_mode) {
        printf("READY\n"); fflush(stdout);
        char line[96];
        while (fgets(line, sizeof line, stdin)) {
            int ax, ay, rx, ry, hold_ms; unsigned abtn;
            /* "R dx dy" = relative camera motion */
            if (line[0] == 'R' && sscanf(line + 1, "%d %d", &rx, &ry) == 2) { rel(fd, rx, ry); continue; }
            /* "X Y [0|1|2] HOLD_MS" = tap with custom press duration (mining).
             * MUST be parsed before the 3-field form. */
            if (sscanf(line, "%d %d %u %d", &ax, &ay, &abtn, &hold_ms) == 4 && hold_ms > 0) {
                unsigned b = abtn == 1 ? BTN_RIGHT : abtn == 2 ? BTN_MIDDLE : BTN_LEFT;
                press(fd, ax, ay, b, hold_ms); continue;
            }
            if (sscanf(line, "%d %d %u", &ax, &ay, &abtn) == 3)
                tap(fd, ax, ay, abtn == 1 ? BTN_RIGHT : abtn == 2 ? BTN_MIDDLE : BTN_LEFT);
        }
    } else {
        tap(fd, x, y, btn);
    }

    ioctl(fd, UI_DEV_DESTROY, 0);
    close(fd);
    return 0;
}
