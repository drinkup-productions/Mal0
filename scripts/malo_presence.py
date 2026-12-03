#!/usr/bin/env python3
"""malo_presence — per-system presence registry.

Records WHO is on this system right now (malo, or a spawned Mini-MalO) so the
standalone overlay and MaloLink can show an at-a-glance "who's here" badge.

File: <MALO_DATA or ~/.malo/data>/presence/local.json
  {"holder": "malo", "kind": "malo", "since": <epoch>, "host": "...", "note": ""}

Stdlib only. Commands:
  set <holder> [--kind KIND] [--note TEXT]   write the presence file
  clear                                       remove it (nobody here)
  show                                        print the current presence

Examples:
  python malo_presence.py set malo
  python malo_presence.py set mini-malo-1 --kind mini-malo --note "vision caption"
  python malo_presence.py clear
  python malo_presence.py show
"""
import argparse
import json
import os
import platform
import sys
import time

DATA_DIR = os.environ.get("MALO_DATA", os.path.expanduser("~/.malo/data"))
PRESENCE_DIR = os.environ.get("MALO_PRESENCE", os.path.join(DATA_DIR, "presence"))
PRESENCE_FILE = os.path.join(PRESENCE_DIR, "local.json")


def _load():
    try:
        with open(PRESENCE_FILE, encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return None


def cmd_set(args):
    kind = args.kind or ("malo" if args.holder == "malo" else "mini-malo")
    rec = {
        "holder": args.holder,
        "kind": kind,
        "since": time.time(),
        "host": platform.node(),
        "note": args.note or "",
    }
    os.makedirs(PRESENCE_DIR, exist_ok=True)
    with open(PRESENCE_FILE, "w", encoding="utf-8") as fh:
        json.dump(rec, fh, indent=2)
    print(f"presence set: holder={rec['holder']} kind={rec['kind']} since={rec['since']}")


def cmd_clear(_args):
    try:
        os.remove(PRESENCE_FILE)
        print("presence cleared")
    except FileNotFoundError:
        print("nothing to clear (no presence file)")


def cmd_show(_args):
    rec = _load()
    if not rec:
        print("nobody here")
        return
    age = int(time.time() - rec.get("since", time.time()))
    note = f" ({rec['note']})" if rec.get("note") else ""
    print(f"{rec.get('holder')}  [{rec.get('kind')}]  here for {age}s  host={rec.get('host')}{note}")


def main():
    ap = argparse.ArgumentParser(description="Per-system presence registry")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p_set = sub.add_parser("set", help="write the presence file")
    p_set.add_argument("holder", help="malo | mini-malo-N")
    p_set.add_argument("--kind", help="malo | mini-malo | free string")
    p_set.add_argument("--note", help="short note (what the agent is doing)")
    p_set.set_defaults(func=cmd_set)
    p_clear = sub.add_parser("clear", help="remove the presence file")
    p_clear.set_defaults(func=cmd_clear)
    p_show = sub.add_parser("show", help="print the current presence")
    p_show.set_defaults(func=cmd_show)
    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
