import os
import shutil
import subprocess
import sys
import tempfile
import time

from .base import Audio, Paths, Platform


class ProcAudio(Audio):
    def __init__(self):
        self._player = ""
        for exe in ("ffplay", "mpv", "afplay", "paplay", "aplay"):
            p = shutil.which(exe)
            if p:
                self._player = p
                break
        self.backend = os.path.basename(self._player) if self._player else "none"

    def play(self, path, volume=80):
        if not self._player:
            return False
        cmd = [self._player]
        if self._player.endswith("ffplay"):
            cmd += ["-nodisp", "-autoexit", "-loglevel", "quiet", "-volume", str(volume)]
        elif self._player.endswith("mpv"):
            cmd += ["--no-video", "--really-quiet", "--volume=%d" % volume]
        cmd.append(path)
        try:
            subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
        except Exception:
            return False


class Posix(Platform):
    name = "posix"

    def paths(self):
        root = os.environ.get("MALO_DATA") or os.path.join(
            os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "MalOAvatar")
        os.makedirs(root, exist_ok=True)
        return Paths(root, os.path.join(root, "config.json"), os.path.join(root, "output"),
                     os.path.join(root, "malo.log"), os.path.join(root, "feedback.jsonl"),
                     os.path.join(root, "personas.json"), os.path.join(root, "personas"),
                     os.path.join(root, "sfx"), os.path.expanduser("~"))

    def asset(self, name):
        here = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        p = os.path.join(here, "assets", name)
        return p if os.path.isfile(p) else None

    def run_shell(self, command, cwd=None, timeout=180):
        r = subprocess.run(["/bin/sh", "-c", command], cwd=cwd, capture_output=True,
                           text=True, timeout=timeout, encoding="utf-8", errors="replace")
        return r.returncode, r.stdout, r.stderr

    def make_audio(self):
        return ProcAudio()

    def open_path(self, path):
        opener = "open" if sys.platform == "darwin" else "xdg-open"
        subprocess.Popen([opener, path])

    # -- desktop control ----------------------------------------------------
    # Wayland and X11 use different tooling; pick what exists at call time so
    # one implementation serves both. Missing tools degrade to False/[] rather
    # than raising, so the tools report failure cleanly instead of crashing.

    def __init__(self):
        self._last_capture_size = None  # (w, h) from the last successful grab
        self._tap_pos = None            # last cursor position; fallback for clicks without coords

    def _tap_fifo(self, x, y, btn_idx):
        """Click through our persistent uinput tap daemon (scripts/uiclick --daemon).

        The installed ydotoold on this host emits NO button events at all —
        verified 2026-11-23 via strace: the daemon performed zero syscalls
        during `ydotool click`. /dev/uinput carries a labs ACL, so we register
        our own pointer and keep it alive as a service (transient devices never
        get a udev node here). The daemon reads 'X Y [0|1|2]' lines from a FIFO.
        O_NONBLOCK open fails immediately when no reader exists = daemon down."""
        fifo = os.environ.get("MALO_TAP_FIFO", "/tmp/uiclick.fifo")
        try:
            fd = os.open(fifo, os.O_WRONLY | os.O_NONBLOCK)
        except OSError:
            return False
        try:
            os.write(fd, ("%d %d %d\n" % (int(x), int(y), btn_idx)).encode())
        except OSError:
            return False
        finally:
            os.close(fd)
        self._tap_pos = (int(x), int(y))
        return True

    def _bin(self, *names):
        for n in names:
            p = shutil.which(n)
            if p:
                return p
        return None

    def _run_cli(self, cmd, timeout=15):
        # rc is checked and failures surfaced: ydotool in particular can exit 0
        # while emitting nothing (its click/wheel paths are dead on some builds),
        # so a bare no-exception check hides real breakage.
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        except Exception:
            return False
        if r.returncode != 0:
            detail = (r.stderr or r.stdout or "").strip().replace("\n", " ")[:200]
            print("[posix] %s failed rc=%d: %s" % (" ".join(cmd)[:80], r.returncode, detail),
                  file=sys.stderr)
            return False
        return True

    def _pick_input(self):
        """(binary, is_wayland_backend), or (None, False). ydotool injects via
        /dev/uinput and works on Wayland; xdotool only reaches X11/XWayland
        clients. Prefer the backend matching the session."""
        if os.environ.get("WAYLAND_DISPLAY"):
            b = self._bin("ydotool")
            if b:
                return b, True
            b = self._bin("xdotool")  # best effort: XWayland clients only
            if b:
                return b, False
        elif os.environ.get("DISPLAY"):
            b = self._bin("xdotool")
            if b:
                return b, False
        return None, False

    # ydotool key codes = linux/input-event-codes.h. Verified on this host
    # 2026-11-20 against the installed header and byte-captured pty output
    # (e.g. ctrl+U via 29:1 22:1 landed as \x15, Delete=111 as ESC[3~).
    _YD_KEYS = {
        "enter": 28, "return": 28, "esc": 1, "escape": 1, "tab": 15,
        "backspace": 14, "delete": 111, "del": 111, "home": 102, "end": 107,
        "up": 103, "down": 108, "left": 105, "right": 106, "pageup": 104,
        "pgup": 104, "pagedown": 109, "pgdn": 109, "insert": 110, "space": 57,
        "ctrl": 29, "control": 29, "leftctrl": 29, "rightctrl": 97,
        "shift": 42, "leftshift": 42, "rightshift": 54, "alt": 56,
        "leftalt": 56, "rightalt": 100, "meta": 125, "win": 125, "super": 125,
    }

    _YD_KEYS.update({d: (int(d) + 1 if d != "0" else 11) for d in "0123456789"})
    _YD_KEYS.update(dict(zip("qwertyuiop", range(16, 26))))   # Q..P
    _YD_KEYS.update(dict(zip("asdfghjkl", range(30, 39))))    # A..L
    _YD_KEYS.update(dict(zip("zxcvbnm", range(44, 51))))      # Z..M

    def _move(self, tool, is_yd, x, y):
        # ydotool's documented absolute form is -a -x N -y M; the undocumented
        # "--absolute X Y" parses (rc=0) but should not be relied on.
        if is_yd:
            cmd = [tool, "mousemove", "-a", "-x", str(int(x)), "-y", str(int(y))]
        else:
            cmd = [tool, "mousemove", str(int(x)), str(int(y))]
        return self._run_cli(cmd)

    def mouse_move(self, x, y):
        tool, is_yd = self._pick_input()
        if not tool:
            return False
        ok = self._move(tool, is_yd, x, y)
        if ok:
            self._tap_pos = (int(x), int(y))
        return ok

    def mouse_click(self, x=None, y=None, button="left", double=False):
        b = str(button or "left").lower()
        idx = {"left": 0, "right": 1, "middle": 2}.get(b)
        if idx is None:
            return False
        px, py = x, y
        # Prefer the tap daemon when a position is known (given or from the
        # last mouse_move): on this host `ydotool click` emits no events at all.
        # Falls through to the CLI click below when the daemon/FIFO is absent,
        # which keeps other hosts working.
        if px is None and py is None and self._tap_pos:
            px, py = self._tap_pos
        if px is not None and py is not None:
            for _ in range(2 if double else 1):
                if not self._tap_fifo(px, py, idx):
                    break
                time.sleep(0.12)
            else:
                return True
        tool, is_yd = self._pick_input()
        if not tool:
            return False
        # v1.0.4 click takes a hex bitmask: low byte = button (L=0x00,
        # R=0x01, M=0x02), 0x40 press + 0x80 release -> left = 0xC0.
        # A bare "1" would parse as RIGHT.
        btn = {"left": "c0", "right": "c1", "middle": "c2"}.get(b, "c0") if is_yd \
            else str({"left": 1, "middle": 2, "right": 3}.get(b, 1))
        ok = True
        if x is not None and y is not None:
            ok = self._move(tool, is_yd, x, y)
        for _ in range(2 if double else 1):
            ok = self._run_cli([tool, "click", str(btn)]) and ok
            time.sleep(0.35)  # back-to-back CLI calls race on the socket
        return ok

    def mouse_scroll(self, amount=3):
        tool, is_yd = self._pick_input()
        if not tool:
            return False
        # v1.0.4 uses buttons 5/6 for wheel up/down (xdotool uses 4/5). Note:
        # the ydotoold 1.0.4 build emits no wheel events at all - kept correct
        # for future builds, see docs/host-control.md.
        if int(amount or 0) > 0:
            btn = "5" if is_yd else "4"
        else:
            btn = "6" if is_yd else "5"
        ok = True
        for _ in range(abs(int(amount or 0))):
            ok = self._run_cli([tool, "click", btn]) and ok
        return ok

    def key_press(self, keys):
        tool, is_yd = self._pick_input()
        if not tool:
            return False
        if not is_yd:  # xdotool understands 'ctrl+s' style combos natively
            return self._run_cli([tool, "key", str(keys or "")])
        # ydotool wants raw input-event codes as CODE:STATE pairs; one CLI call
        # per combo keeps the modifiers held across the key press.
        mods = {"ctrl", "control", "leftctrl", "rightctrl", "shift", "leftshift",
                "rightshift", "alt", "leftalt", "rightalt", "meta", "win", "super"}
        pressed, taps = [], []
        for tok in str(keys or "").replace("+", " ").split():
            code = self._YD_KEYS.get(tok.lower())
            if code is None:
                return False  # unknown name: refuse rather than send garbage
            (pressed if tok.lower() in mods else taps).append(code)
        ev = ["%d:1" % m for m in pressed]
        for k in taps:
            ev += ["%d:1" % k, "%d:0" % k]
        ev += ["%d:0" % m for m in reversed(pressed)]
        if not ev:
            return False
        return self._run_cli([tool, "key"] + ev)

    def type_text(self, text):
        tool, is_yd = self._pick_input()
        if not tool:
            return False
        text = str(text or "")
        if not is_yd:  # xdotool types newlines natively
            return self._run_cli([tool, "type", "--clearmodifiers", "--delay", "20", text])
        # ydotool's type cannot emit a newline (\n in the string produces
        # nothing): split on \n and send Enter (KEY_ENTER=28) between parts.
        segs = text.split("\n")
        ok = True
        for i, seg in enumerate(segs):
            if seg:
                ok = self._run_cli([tool, "type", "-d", "20", seg]) and ok
                time.sleep(0.3)  # back-to-back CLI calls race on the socket
            if i < len(segs) - 1:
                ok = self._run_cli([tool, "key", "28:1", "28:0"]) and ok
                time.sleep(0.3)
        return ok

    def screens(self):
        """[{"index": 0, ...}] sized from the last capture. Wayland compositors
        expose no stable CLI for output geometry."""
        s = self._last_capture_size
        if not s:
            return []
        return [{"index": 0, "left": 0, "top": 0,
                 "width": int(s[0]), "height": int(s[1])}]

    def grab(self, region=None):
        img = self._capture_output()
        if img is None:
            return None
        l, t, r, b = (int(v) for v in (region or (0, 0, img.width, img.height)))
        try:
            img = img.crop((l, t, min(r, img.width), min(b, img.height)))
        except Exception:
            pass
        return img

    def _capture_output(self):
        """Full-output screenshot as a PIL Image, or None. KDE (Wayland or X11)
        via spectacle, wlroots compositors via grim, plain X11 via scrot."""
        try:
            from PIL import Image
        except Exception:
            return None
        fd, tmp = tempfile.mkstemp(suffix=".png")
        os.close(fd)
        if self._bin("spectacle"):
            ok = self._run_cli(["spectacle", "-b", "-n", "-o", tmp])
        elif os.environ.get("WAYLAND_DISPLAY") and self._bin("grim"):
            ok = self._run_cli(["grim", tmp])
        else:
            b = self._bin("scrot")
            ok = self._run_cli([b, tmp]) if b else False
        if not ok or not os.path.exists(tmp):
            try:
                os.unlink(tmp)
            except OSError:
                pass
            return None
        try:
            img = Image.open(tmp).convert("RGB")
            self._last_capture_size = (img.width, img.height)
            return img
        finally:
            try:
                os.unlink(tmp)
            except OSError:
                pass

    def windows(self, limit=60):
        """X11 only (xdotool). No clean CLI lists Wayland windows."""
        tool, is_yd = self._pick_input()
        if not tool or is_yd:
            return []
        try:
            r = subprocess.run([tool, "search", "--onlyvisible", ""],
                               capture_output=True, text=True, timeout=10)
        except Exception:
            return []
        out = []
        for wid in (r.stdout or "").split()[:int(limit or 60)]:
            try:
                t = subprocess.run([tool, "getwindowname", wid],
                                   capture_output=True, text=True, timeout=5)
                title = (t.stdout or "").strip().replace("\n", " ")
            except Exception:
                title = ""
            out.append({"hwnd": int(wid), "title": title, "proc": ""})
        return out

    def focus_window(self, hwnd):
        tool, is_yd = self._pick_input()
        if not tool or is_yd:
            return False
        try:
            return bool(self._run_cli([tool, "windowactivate", str(int(hwnd))]))
        except Exception:
            return False

    def notify(self, title, text):
        if super().notify(title, text):  # prefer the in-app callback first
            return True
        b = self._bin("notify-send")
        if not b:
            return False
        try:
            subprocess.Popen([b, str(title), str(text)], stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
            return True
        except Exception:
            return False