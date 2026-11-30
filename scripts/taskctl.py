#!/usr/bin/env python3
"""taskctl — MalO-side updates for the malolink /tasks feed (Pocket MalO app).

Usage:
  taskctl.py list
  taskctl.py set <id> <queued|running|blocked|done|failed> [note]

Task store: ~/.config/malo/tasks.jsonl (override MALO_TASKS_FILE). One JSON
object per line; `rev` is bumped on every mutation so the app's /tasks poll
sees it. The phone queues tasks via POST /tasks; this tool is how MalO reports
back between polls.
"""
import json, os, sys, time

TASKS_FILE = os.environ.get("MALO_TASKS_FILE",
                            os.path.expanduser("~/.config/malo/tasks.jsonl"))
STATUSES = {"queued", "running", "blocked", "done", "failed"}


def load():
    if not os.path.exists(TASKS_FILE):
        return []
    out = []
    for l in open(TASKS_FILE):
        l = l.strip()
        if l:
            try:
                out.append(json.loads(l))
            except Exception:
                pass
    return out


def save(tasks):
    os.makedirs(os.path.dirname(TASKS_FILE), exist_ok=True)
    tmp = TASKS_FILE + ".tmp"
    with open(tmp, "w") as f:
        for t in tasks:
            f.write(json.dumps(t) + "\n")
    os.replace(tmp, TASKS_FILE)


def main():
    args = sys.argv[1:]
    if not args or args[0] == "list":
        tasks = load()
        if not tasks:
            print("(no tasks)")
            return 0
        for t in tasks:
            notes = t.get("notes") or []
            last = notes[-1].get("text", "") if notes else ""
            print("%-4d %-8s %s | %s" % (t["id"], t.get("status", "?"),
                                         t.get("title", ""), last))
        return 0
    if args[0] == "set":
        if len(args) < 3:
            print(__doc__); return 4
        try:
            tid = int(args[1])
        except ValueError:
            print("bad id"); return 4
        status = args[2]
        if status not in STATUSES:
            print("status must be one of %s" % ",".join(sorted(STATUSES)))
            return 4
        note = " ".join(args[3:]).strip()
        tasks = load()
        t = next((x for x in tasks if x.get("id") == tid), None)
        if t is None:
            print("no task %d; known: %s" % (tid,
                  ",".join(str(x["id"]) for x in tasks)))
            return 2
        now = time.time()
        t["status"] = status
        t["updated"] = now
        t["rev"] = int(t.get("rev", 0)) + 1
        if note:
            t.setdefault("notes", []).append({"ts": now, "text": note})
        save(tasks)
        print("task %d -> %s%s" % (tid, status, (" | " + note) if note else ""))
        return 0
    print(__doc__)
    return 4


if __name__ == "__main__":
    sys.exit(main())
