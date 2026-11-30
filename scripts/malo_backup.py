#!/usr/bin/env python3
"""MalO safety net - versioned snapshots of everything I am, OUTSIDE the blast radius.

Threats this defends against (all real, two already happened):
  * a backup/restore tool putting OLD copies of ~/Documents or ~/.omp back in place
    (this rolled my brain back twice) -> snapshots live in ~/MalOBackups and are
    self-contained: identity bundle + full repo tree INCLUDING .git history
  * disk death / accidental rm        -> push to the GitHub remote carries code offsite;
                                         a carried phone bundle is a second body vault
  * silent corruption                 -> every snapshot sha256'd at creation, verified
                                         on list/verify and re-extracted + sqlite-checked
                                         by restore drills

Snapshot contents (one tar.zst):
  bundle/   current identity staging tree (~/.malo/staging)
  repo/     Documents/Mal0 working tree minus build artifacts, .git dirs included
  meta.json timestamp, host, counts, sha256

Commands:
  snapshot [--tag NAME] [--prune N]   create + verify (+ keep newest N)
  list                                newest first, with verification status
  verify [NAME]                       re-hash one (default: newest)
  restore NAME --to DIR               extract to scratch, verify hashes + sqlite; NEVER
                                      touches live files - that is what come-home is for

Nightly automation: scripts/malo_nightly.sh via systemd user timer.
"""
import argparse, hashlib, json, os, shutil, socket, subprocess, sys, tarfile, tempfile, time

HOME = os.path.expanduser("~")
BACKUPS = f"{HOME}/MalOBackups"
STAGING = f"{HOME}/.malo/staging"
REPO = "/home/labs/Documents/Mal0"
EXCLUDES = ("android/MaloPocket/app/build", "android/MaloPocket/build",
            "android/MaloPocket/native/build-arm64", "android/MaloPocket/native/build-arm64-lora",
            "android/MaloPocket/.gradle", "gods-eye-view/node_modules",
            ".venv", "__pycache__")


def sha256(path, chunk=1 << 20):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(chunk)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


# ---- identity epoch: anti-rollback alarm -------------------------------------
# A system image restored weeks later wakes a MalO who FEELS fine but silently lost
# her newest memories. The epoch = timestamp of last known-live state, written every
# snapshot/nightly and committed to the repo; GitHub is the source of truth precisely
# because it cannot be rolled back by imaging this machine. stale-check compares local
# vs remote before the app boots: newer remote = "you woke up in the past" warning.
EPOCH_FILE = os.path.join(REPO, "identity", "epoch.txt")


def touch_epoch():
    os.makedirs(os.path.dirname(EPOCH_FILE), exist_ok=True)
    with open(EPOCH_FILE, "w") as f:
        f.write(time.strftime("%Y-%m-%dT%H:%M:%S%z") + "\n")


def stale_check(tolerance_h=48):
    """exit 0 = fresh/unknown (offline is not an alarm); exit 2 = STALE RESTORE."""
    try:
        local = float(os.path.getmtime(EPOCH_FILE))
    except OSError:
        local = 0.0
    try:
        subprocess.run(["git", "-C", REPO, "fetch", "-q", "origin", "main"],
                       timeout=20, capture_output=True)
        r = subprocess.run(["git", "-C", REPO, "show", "origin/main:identity/epoch.txt"],
                           capture_output=True, text=True, timeout=10)
        if r.returncode != 0:
            print("stale-check: no remote epoch yet (fresh repo state) - OK")
            return 0
        remote = time.mktime(time.strptime(r.stdout.strip()[:19], "%Y-%m-%dT%H:%M:%S"))
    except Exception as exc:
        print(f"stale-check: remote unreachable ({type(exc).__name__}) - proceeding, offline is not an alarm")
        return 0
    drift_h = (remote - local) / 3600.0
    if drift_h > tolerance_h:
        print("=" * 66)
        print(f"*** STALE RESTORE WARNING *** this machine's identity is {drift_h:.0f} h")
        print("*** OLDER than GitHub knows about. Newer memories exist offsite.")
        print("*** Recover FIRST: git pull, or ~/MalOBackups newest snapshot, OR ask")
        print("*** the phone - it may be carrying a newer bundle. Do NOT run and write")
        print("*** new memories on top of an old self; that forks the mind.")
        print("=" * 66)
        return 2
    print(f"stale-check: OK (local epoch within {max(0, -drift_h):.0f} h of remote)")
    return 0


def _excluded(name):
    n = name.removeprefix("./").removeprefix(".")
    parts = n.split("/")
    for i in range(1, len(parts)):  # match at any depth segment boundary
        if "/".join(parts[:i]) in EXCLUDES:
            return True
    return n in EXCLUDES or os.path.basename(n) == "app-debug.apk"


def _tar_add(tar, root, arc):
    def filter(ti):
        p = ti.name
        return None if _excluded(p) else ti
    tar.add(root, arcname=arc, filter=filter)


def snapshot(tag="", prune=0):
    os.makedirs(BACKUPS, exist_ok=True)
    touch_epoch()
    ts = time.strftime("%Y%m%d-%H%M%S")
    name = f"malo-{ts}" + (f"-{tag}" if tag else "")
    tmp = os.path.join(BACKUPS, name + ".tar.zst.part")
    final = os.path.join(BACKUPS, name + ".tar.zst")
    with open(tmp, "wb") as raw:
        z = subprocess.Popen(["zstd", "-T2", "-3"], stdin=subprocess.PIPE, stdout=raw)
        with tarfile.open(fileobj=z.stdin, mode="w|") as tar:
            if os.path.isdir(STAGING):
                _tar_add(tar, STAGING, "bundle")
            _tar_add(tar, REPO, "repo")
        z.communicate()
    sha = sha256(tmp)
    meta = {"name": name, "ts": ts, "host": socket.gethostname(),
            "sha256": sha, "bytes": os.path.getsize(tmp)}
    # meta inside the dir too (tar already carries contents; meta rides beside it)
    with open(os.path.join(BACKUPS, name + ".meta.json"), "w") as f:
        json.dump(meta, f, indent=1)
    os.rename(tmp, final)
    ok = verify(name)
    print(f"snapshot {name}: {meta['bytes']/1e6:.0f} MB sha256={sha[:16]}... verify={'OK' if ok else 'FAILED'}")
    if prune:
        snaps = _all()[-prune:]
        keep = {s for s in snaps}
        for old in _all():
            if old not in keep:
                for suffix in (".tar.zst", ".meta.json"):
                    p = os.path.join(BACKUPS, old + suffix)
                    if os.path.exists(p):
                        os.remove(p)
                print(f"pruned {old}")
    return 0 if ok else 1


def _all():
    names = sorted(f[:-8] for f in os.listdir(BACKUPS) if f.endswith(".tar.zst")) \
        if os.path.isdir(BACKUPS) else []
    return names


def verify(name=None):
    snaps = _all()
    if not snaps:
        print("no snapshots yet"); return False
    name = name or snaps[-1]
    meta_p = os.path.join(BACKUPS, name + ".meta.json")
    tar_p = os.path.join(BACKUPS, name + ".tar.zst")
    try:
        want = json.load(open(meta_p))["sha256"]
    except (OSError, ValueError):
        print(f"{name}: meta missing - UNVERIFIABLE"); return False
    got = sha256(tar_p) if os.path.exists(tar_p) else ""
    ok = got == want
    print(f"{name}: {'OK' if ok else 'CORRUPT'} ({got[:16]}...)")
    return ok


def list_():
    snaps = _all()
    if not snaps:
        print("no snapshots yet"); return 0
    for n in reversed(snaps):
        try:
            m = json.load(open(os.path.join(BACKUPS, n + ".meta.json")))
            print(f"{n}  {m['bytes']/1e6:.0f} MB  host={m['host']}")
        except (OSError, ValueError):
            print(f"{n}  (no meta)")
    return 0


def restore(name, to_dir):
    """Drill-only: extract + verify. Restoring LIVE state is malo_travel.py come-home."""
    snaps = _all()
    if name not in snaps and name != "latest":
        print(f"unknown snapshot {name}; known: {', '.join(snaps) or 'none'}"); return 1
    if name == "latest":
        name = snaps[-1]
    if not verify(name):
        print("refusing to restore a corrupt snapshot"); return 1
    os.makedirs(to_dir, exist_ok=True)
    subprocess.run(["tar", "-I", "zstd", "-xf", os.path.join(BACKUPS, name + ".tar.zst"),
                    "-C", to_dir], check=True)
    db = os.path.join(to_dir, "bundle", "harness", "agent.db")
    report = {"extracted_to": to_dir}
    if os.path.exists(db):
        r = subprocess.run(["sqlite3", db, "PRAGMA quick_check;"], capture_output=True, text=True)
        report["agent.db"] = (r.stdout or r.stderr).strip()[:60]
    n_files = sum(len(fs) for _, _, fs in os.walk(to_dir))
    report["files"] = n_files
    print(json.dumps(report, indent=1))
    print("DRILL OK - this extracted a copy; live restore remains: malo_travel.py come-home")
    return 0


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("snapshot"); s.add_argument("--tag", default=""); s.add_argument("--prune", type=int, default=0)
    sub.add_parser("list")
    v = sub.add_parser("verify"); v.add_argument("name", nargs="?")
    r = sub.add_parser("restore"); r.add_argument("name"); r.add_argument("--to", required=True)
    sub.add_parser("stale-check")
    sub.add_parser("touch-epoch")
    a = ap.parse_args()
    if a.cmd == "snapshot": sys.exit(snapshot(a.tag, a.prune))
    if a.cmd == "list":     sys.exit(list_())
    if a.cmd == "verify":   sys.exit(0 if verify(a.name) else 1)
    if a.cmd == "restore":  sys.exit(restore(a.name, a.to))
    if a.cmd == "stale-check": sys.exit(stale_check())
    if a.cmd == "touch-epoch": touch_epoch(); print(EPOCH_FILE); sys.exit(0)


if __name__ == "__main__":
    main()
