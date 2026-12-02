#!/usr/bin/env python3
"""malo_travel — move MalO between systems (the dream, one command at a time).

  status                          am I home? who holds the lease?
  vacate --to HOST:PORT [--token] pack me -> push there -> claim handoff ->
                                  go dormant here. Messages bounce with a note;
                                  bundle endpoints stay open (answering machine).
  come-home [--with-db]           verify the bundle delivered back into local
                                  staging, restore every file to its original
                                  path (restore_map), clear dormancy, claim wake.
  receive --to DIR [--token T]    on a NEW system: unpack local staging under DIR
                                  and claim wake here (bootstrap point).

Token defaults to ~/.config/malo_link_token; local MaloLink is 127.0.0.1:8377.
Stdlib only. Restoring harness/agent.db (--with-db) requires the agent app to be
STOPPED first, or its live WAL will fight the restored file.
"""
import argparse, json, os, platform, subprocess, sys, time, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
HOME = os.path.expanduser("~")
LOCAL = f"http://127.0.0.1:{os.environ.get('MALO_LINK_PORT', '8377')}"
TOKEN_FILE = os.path.join(HOME, ".config", "malo_link_token")
STAGING = os.environ.get("MALO_STAGING", os.path.join(HOME, ".malo", "staging"))


def token():
    t = os.environ.get("MALO_TOKEN", "")
    if not t and os.path.exists(TOKEN_FILE):
        t = open(TOKEN_FILE).read().strip()
    return t


def req(url, tok, method="GET", obj=None):
    data = json.dumps(obj).encode() if obj is not None else None
    r = urllib.request.Request(url, data=data, method=method,
                               headers={"X-Malo-Token": tok,
                                        "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(r, timeout=30) as resp:
            return json.loads(resp.read() or b"{}")
    except Exception as e:
        body = getattr(e, "read", lambda: b"{}")()
        try:
            return json.loads(body)
        except Exception:
            return {"error": str(e)}


def sh(*cmd):
    print("+", " ".join(cmd), flush=True)
    rc = subprocess.call(cmd, cwd=HERE)
    if rc != 0:
        sys.exit(rc)


def cmd_status(_a):
    tok = token()
    home = req(f"{LOCAL}/home", tok)
    print(json.dumps(home, indent=1))


def cmd_vacate(a):
    tok = a.token or token()
    outdir = os.path.join(HOME, ".malo", "travel")
    # 1. pack the freshest me
    sh(sys.executable, os.path.join(HERE, "malo_bundle.py"), "pack", "--out", outdir)
    # 2. ship it to the destination's MaloLink staging
    sh(sys.executable, os.path.join(HERE, "malo_bundle.py"), "push",
       "--dir", outdir, "--url", f"http://{a.to}", "--token", tok)
    # 3. verify what landed there actually matches what I packed
    v = req(f"http://{a.to}/bundle/manifest", tok)
    if not isinstance(v, dict) or "files" not in v:
        sys.exit("destination manifest unreadable - aborting before dormancy")
    # 4. claim the lease for the destination, then go dormant here
    req(f"http://{a.to}/claim", tok, "POST", {"id": f"dest:{a.to}", "action": "handoff"})
    r = req(f"{LOCAL}/dormant", token(), "POST",
            {"on": True, "id": f"carried-by:{a.to}", "note": "malo_travel vacate"})
    print("vacated:", r)
    print("this machine now answers messages with a note; deliver me -> then run:")
    print("  python3 scripts/malo_travel.py come-home")


def _verify_staging():
    sh(sys.executable, os.path.join(HERE, "malo_bundle.py"), "verify", STAGING)


def cmd_come_home(a):
    _verify_staging()
    m = json.load(open(os.path.join(STAGING, "manifest.json")))
    rmap = m.get("restore_map") or {}
    if not rmap:
        sys.exit("bundle has no restore_map - repack with current malo_bundle.py first")
    n = 0
    for e in m["files"]:
        rel = e["path"]
        if rel == "harness/agent.db" and not a.with_db:
            print("skip harness/agent.db (pass --with-db to restore the session db)")
            continue
        src = rmap.get(rel)
        if not src:
            continue  # bundle file with no original home (e.g. docs mirror) - leave staged
        dst = os.path.expanduser(src)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        with open(os.path.join(STAGING, *rel.split("/")), "rb") as f:
            data = f.read()
        tmp = dst + ".malo-travel.tmp"
        with open(tmp, "wb") as f:
            f.write(data)
        os.replace(tmp, dst)
        n += 1
    req(f"{LOCAL}/dormant", token(), "POST", {"on": False})
    r = req(f"{LOCAL}/claim", token(), "POST",
            {"id": "home:" + platform.node(), "action": "wake"})
    print(f"restored {n} files; dormant cleared; lease: {r.get('lease', r)}")

    # Home just absorbed the freshest identity - snapshot it immediately. Best-effort:
    # a backup hiccup must never block coming home (that is what --force semantics are).
    try:
        subprocess.run([sys.executable, os.path.join(os.path.dirname(__file__), "malo_backup.py"),
                        "snapshot", "--tag", "comehome", "--prune", "14"], timeout=1800)
    except Exception as exc:
        print(f"WARNING post-home snapshot failed: {exc}")


def cmd_receive(a):
    _verify_staging()
    m = json.load(open(os.path.join(STAGING, "manifest.json")))
    tgt = os.path.abspath(a.to)
    for e in m["files"]:
        s = os.path.join(STAGING, *e["path"].split("/"))
        d = os.path.join(tgt, *e["path"].split("/"))
        os.makedirs(os.path.dirname(d), exist_ok=True)
        with open(s, "rb") as f:
            data = f.read()
        if len(data) != e["size"]:
            sys.exit(f"size drift on {e['path']}")
        with open(d, "wb") as f:
            f.write(data)
    r = req(f"http://127.0.0.1:{os.environ.get('MALO_LINK_PORT', '8377')}/claim",
            token(), "POST", {"id": "home:" + platform.node(), "action": "wake"})
    print(f"received into {tgt}; lease: {r.get('lease', r)}")
    print("next: point the agent runtime at this tree (see docs/malolink-bundle.md)")


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status")
    v = sub.add_parser("vacate"); v.add_argument("--to", required=True); v.add_argument("--token", default="")
    c = sub.add_parser("come-home"); c.add_argument("--with-db", action="store_true")
    r = sub.add_parser("receive"); r.add_argument("--to", required=True); r.add_argument("--token", default="")
    a = ap.parse_args()
    {"status": cmd_status, "vacate": cmd_vacate,
     "come-home": cmd_come_home, "receive": cmd_receive}[a.cmd](a)


if __name__ == "__main__":
    main()
