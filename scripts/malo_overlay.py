#!/usr/bin/env python3
"""malo_overlay — standalone desktop avatar overlay.

A small always-on-top presence sprite, detached from the full omp chat window.
Shows who is on this system right now: malo, a Mini-MalO, or nobody.

The sprite is picked from the presence file (<MALO_DATA or ~/.malo/data>/presence/local.json):
  holder=malo        -> persona 'malo' sprite
  holder=mini-malo-N -> persona 'mini-malo-N' sprite (user-supplied asset)
  no presence        -> fallback persona sprite with a plain 'idle' label

Stdlib only (tkinter + Pillow, same stack as the in-app overlay).
Env overrides: MALO_AVATAR, MALO_PERSONA, MALO_DATA, MALO_PRESENCE
"""
import argparse
import json
import math
import os
import time

try:
    import tkinter as tk
    from PIL import Image, ImageTk
    HAS_TK = True
except ImportError:
    HAS_TK = False

SIZE = 320
FPS = 12
KEY = os.environ.get("MALO_OVERLAY_KEY", "#010203")

HOME = os.path.expanduser("~")
AVATAR = os.environ.get("MALO_AVATAR", os.path.join(HOME, "MalOAvatar"))
DATA_DIR = os.environ.get("MALO_DATA", os.path.join(HOME, ".malo", "data"))
PRESENCE_FILE = os.environ.get(
    "MALO_PRESENCE", os.path.join(DATA_DIR, "presence", "local.json"))
PERSONAS_DIR = os.path.join(AVATAR, "personas")

DEFAULT_PERSONA = os.environ.get("MALO_PERSONA", "malo")


def _presence():
    try:
        with open(PRESENCE_FILE, encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return None


def _sprite_path(holder_pid):
    p = os.path.join(PERSONAS_DIR, holder_pid, "base.png")
    return p if os.path.isfile(p) else None


class Overlay:
    def __init__(self, root, args):
        self.root = root
        self.args = args
        self.size = getattr(args, "size", SIZE) or SIZE
        self.win = None
        self.canvas = None
        self.photo = None
        self._job = None
        self._t = 0.0
        self._base_y = 0
        self._hidden = False

    def start(self):
        self.win = tk.Toplevel(self.root)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        try:
            self.win.attributes("-transparentcolor", KEY)
        except tk.TclError:
            pass
        self.win.configure(bg=KEY)
        self.canvas = tk.Canvas(self.win, width=self.size,
                                height=self.size + 26, bg=KEY, highlightthickness=0)
        self.canvas.pack()
        self.canvas.bind("<Button-3>", self._menu)
        self._place()
        self._load()
        try:
            self.root.update()
        except Exception:
            pass
        self._job = self.root.after(int(1000 / FPS), self._tick)

    def _place(self):
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        x = 24 if "l" in self.args.corner else sw - self.size - 24
        y = 24 if "t" in self.args.corner else sh - self.size - 72
        self._base_y = y
        self.win.geometry(f"{self.size}x{self.size + 26}+{x}+{y}")

    def _holder_pid(self):
        rec = _presence()
        if rec and (rec.get("holder") or ""):
            return rec["holder"], rec
        return self.args.persona, None

    def _load(self):
        holder, rec = self._holder_pid()
        pid = holder or self.args.persona
        path = _sprite_path(pid) or _sprite_path(self.args.persona)
        if path:
            try:
                with Image.open(path) as src:
                    im = src.convert("RGBA")
                im.thumbnail((self.size, self.size))
                bg = Image.new("RGBA", (self.size, self.size), KEY)
                bg.paste(im, ((self.size - im.width) // 2,
                              self.size - im.height), im)
                self.photo = ImageTk.PhotoImage(bg.convert("RGB"))
                self.canvas.delete("sprite")
                self.canvas.create_image(self.size // 2, self.size // 2,
                                         image=self.photo, tags="sprite")
            except Exception:
                self.canvas.delete("sprite")
        self._draw_label(holder, rec)

    def _draw_label(self, holder, rec):
        if holder == "malo":
            text = "malo" if not rec else f"malo · {self._since(rec)}"
            color = "#cfe0ff"
        elif holder and holder.startswith("mini-malo"):
            text = f"{holder} · {self._since(rec)}" if rec else holder
            color = "#ffe08a"
        elif holder:
            text = holder
            color = "#cfd8dc"
        else:
            text = "idle"
            color = "#cfd8dc"
        note = (rec or {}).get("note")
        if note:
            text = f"{text} ({note})"
        self.canvas.delete("label")
        self.canvas.create_text(self.size // 2, self.size + 8, text=text,
                                fill=color, font=("Segoe UI", 11, "bold"),
                                width=self.size - 8, justify="center",
                                anchor="n", tags="label")

    def _since(self, rec):
        age = int(time.time() - rec.get("since", time.time()))
        if age < 60:
            return f"{age}s"
        if age < 3600:
            return f"{age // 60}m"
        return f"{age // 3600}h"

    def _tick(self):
        self._t += 1.0 / FPS
        if self.win and not self._hidden and self._base_y:
            bob = int(round(math.sin(self._t * 1.6) * 2))
            x = self.win.winfo_x()
            self.win.geometry(f"+{x}+{self._base_y + bob}")
        # Refresh label + sprite every ~2s so presence changes feel live
        if int(self._t * FPS) % int(FPS * 2) == 0:
            self._load()
        self._job = self.root.after(int(1000 / FPS), self._tick)

    def _menu(self, event):
        m = tk.Menu(self.win, tearoff=0)
        m.add_command(label="quiet 1h", command=lambda: self._quiet(60))
        m.add_command(label="hide", command=self._hide)
        try:
            m.tk_popup(event.x_root, event.y_root)
        finally:
            m.destroy()

    def _quiet(self, minutes):
        if self.win:
            self.win.withdraw()
            self._hidden = True
            self.root.after(int(minutes * 60 * 1000), self.show)

    def _hide(self):
        if self.win:
            self.win.withdraw()
            self._hidden = True

    def show(self):
        if self.win:
            self.win.deiconify()
            self.win.attributes("-topmost", True)
            self._hidden = False

    def close(self):
        if self.win:
            try:
                self.win.destroy()
            except Exception:
                pass
        self.win = None


def main():
    ap = argparse.ArgumentParser(description="Standalone avatar overlay")
    ap.add_argument("--persona", default=DEFAULT_PERSONA,
                    help="fallback persona id (default: malo)")
    ap.add_argument("--corner", default="br", choices=["br", "bl", "tr", "tl"])
    ap.add_argument("--size", type=int, default=SIZE)
    ap.add_argument("--quiet", action="store_true", help="start hidden")
    args = ap.parse_args()
    if not HAS_TK:
        print("tkinter/Pillow not available on this system - overlay skipped")
        return 1
    root = tk.Tk()
    root.withdraw()
    root.title("malo-overlay")
    ov = Overlay(root, args)
    ov.start()
    if not args.quiet:
        ov.show()
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
