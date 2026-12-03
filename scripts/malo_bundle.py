#!/usr/bin/env python3
"""malo_bundle — pack, verify, unpack, push and pull MALO-BUNDLE v1.

A bundle is everything that constitutes MalO between turns: persona files,
memory/notes, session transcripts (sqlite snapshot + jsonl), harness config.
Identity only — never tokens or credentials.

Layout produced by `pack`:
  <out>/manifest.json          version, host, created, file list w/ sha256
  <out>/files/<relpath>        one file per manifest entry

Transport (malo_link.py): PUT /bundle/<relpath> raw bytes + x-sha256 header;
GET /bundle/<relpath> to pull. Lease handshake via POST /claim, GET /lease.

Stdlib only. Commands:
  pack   --out DIR [--no-sessions]     snapshot me into a bundle
  verify      DIR                      check every sha256 against manifest
  unpack --from DIR --to TARGET        verify then restore files under TARGET
  push --dir DIR --url http://HOST:PORT [--token T]
  pull --url http://HOST:PORT --out DIR [--token T]
"""
import argparse, hashlib, json, os, shutil, socket, sqlite3, sys, time
import urllib.request

VERSION = 1
HOME = os.path.expanduser("~")
# The repo is the parent of the scripts dir — scripts ship inside it, so the
# repo location follows wherever the checkout lives (any OS). Override with MALO_REPO.
REPO = os.environ.get(
    "MALO_REPO", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# workspace root that holds .omp/AGENTS.md (persona/harness context)
WORKSPACE = os.environ.get("MALO_WORKSPACE", os.path.expanduser("~/Projects"))
# Avatar/identity assets are a sibling of the harness, not of this repo; override with MALO_AVATAR.
AVATAR = os.environ.get("MALO_AVATAR", os.path.expanduser("~/MalOAvatar"))

# (source abs path, bundle relpath) — identity + memory. Secrets excluded:
# ~/.config/malo_link_token and mcp_servers.json are NEVER bundled.
# Missing sources are skipped gracefully (os.path.exists check in _collect).
SOURCES = [
    (f"{HOME}/.omp/AGENTS.md",          "harness/persona_AGENTS.md"),
    (f"{WORKSPACE}/.omp/AGENTS.md",      "workspace/repo_AGENTS.md"),
    (f"{HOME}/.omp/agent/config.yml",    "harness/config.yml"),
    (f"{AVATAR}/shutdown-notes.md",      "notes/shutdown-notes.md"),
    (f"{REPO}/persona.md",               "project/persona.md"),
    (f"{AVATAR}/presence.json",          "avatar/presence.json"),
    (f"{AVATAR}/personas/malo/base.png",  "avatar/personas_malo_base.png"),
    (f"{AVATAR}/personas/malo/calib.json","avatar/personas_malo_calib.json"),
    # trained voice (LoRA, converted for llama.cpp); mind travels with its body -
    # skipped automatically until training produces it
    (f"{AVATAR}/lora/adapter/malo-lora.gguf", "lora/malo-lora.gguf"),
]
DOCS_DIR = os.path.join(REPO, "docs")     # -> project/docs/<name>
# credentials/data files never ship in a bundle — docs are markdown source
DOCS_EXCLUDE = {"winai-box.txt"}
SCRIPTS_DIR = os.path.join(REPO, "scripts")  # -> workspace/scripts/<name> (source only)
SESSIONS_DIR = f"{HOME}/.omp/agent/sessions"       # -> sessions/<...>
AGENT_DB = f"{HOME}/.omp/agent/agent.db"           # sqlite snapshot -> harness/agent.db


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _collect(with_sessions=True):
    """Yield (src_abs, relpath, snapshot_fn_or_None)."""
    files = []
    for src, rel in SOURCES:
        if os.path.exists(src):
            files.append((src, rel, None))
    if os.path.isdir(DOCS_DIR):
        for name in sorted(os.listdir(DOCS_DIR)):
            if name in DOCS_EXCLUDE:
                continue
            p = os.path.join(DOCS_DIR, name)
            if os.path.isfile(p):
                files.append((p, f"project/docs/{name}", None))
    if os.path.isdir(SCRIPTS_DIR):
        for name in sorted(os.listdir(SCRIPTS_DIR)):
            p = os.path.join(SCRIPTS_DIR, name)
            if os.path.isfile(p) and name.endswith((".py", ".sh", ".c")):
                files.append((p, f"workspace/scripts/{name}", None))
    if with_sessions and os.path.isdir(SESSIONS_DIR):
        for root, _dirs, names in os.walk(SESSIONS_DIR):
            for n in sorted(names):
                p = os.path.join(root, n)
                rel = "sessions/" + os.path.relpath(p, SESSIONS_DIR).replace(os.sep, "/")
                files.append((p, rel, None))
    return files


def cmd_pack(args):
    out = os.path.abspath(args.out)
    froot = os.path.join(out, "files")
    if os.path.exists(out):
        shutil.rmtree(out)
    os.makedirs(froot)
    entries = []
    rmap = {}

    def add(src, rel, data=None):
        dst = os.path.join(froot, rel.replace("/", os.sep))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        if data is not None:
            with open(dst, "wb") as f:
                f.write(data)
        else:
            shutil.copy2(src, dst)
        st = os.stat(dst)
        entries.append({"path": rel, "size": st.st_size, "sha256": sha256_file(dst)})

    for src, rel, _ in _collect(not args.no_sessions):
        add(src, rel)
        rmap[rel] = src

    # sqlite snapshot via backup API (never ship a torn WAL state)
    if os.path.exists(AGENT_DB):
        tmp = os.path.join(out, "_dbtmp")
        src_c = sqlite3.connect(f"file:{AGENT_DB}?mode=ro", uri=True)
        dst_c = sqlite3.connect(tmp)
        with dst_c:
            src_c.backup(dst_c)
        src_c.close(); dst_c.close()
        add(None, "harness/agent.db", open(tmp, "rb").read())
        os.unlink(tmp)
        rmap["harness/agent.db"] = AGENT_DB

    manifest = {"version": VERSION, "created": time.time(),
                "host": socket.gethostname(), "note": "MALO-BUNDLE v1: identity+memory only, no secrets",
                "restore_map": rmap,
                "files": sorted(entries, key=lambda e: e["path"])}
    with open(os.path.join(out, "manifest.json"), "w") as f:
        json.dump(manifest, f, indent=1)
    total = sum(e["size"] for e in entries)
    print(f"PACKED {len(entries)} files {total/1e6:.1f} MB -> {out}")


def cmd_verify(args):
    d = os.path.abspath(args.dir)
    m = json.load(open(os.path.join(d, "manifest.json")))
    froot = os.path.join(d, "files") if os.path.isdir(os.path.join(d, "files")) else d
    bad = 0
    for e in m["files"]:
        p = os.path.join(froot, e["path"].replace("/", os.sep))
        if not os.path.exists(p) or sha256_file(p) != e["sha256"] \
           or os.path.getsize(p) != e["size"]:
            print("MISMATCH", e["path"]); bad += 1
    db = os.path.join(froot, "harness", "agent.db")
    if os.path.exists(db):
        try:
            r = sqlite3.connect(f"file:{db}?mode=ro&immutable=1", uri=True).execute(
                "PRAGMA integrity_check").fetchone()[0]
            print("sqlite:", r)
            if r != "ok": bad += 1
        except Exception as ex:
            print("sqlite FAIL", ex); bad += 1
    print(f"VERIFY {'OK' if bad == 0 else f'{bad} PROBLEMS'} ({len(m['files'])} files, v{m['version']}, host {m['host']})")
    sys.exit(0 if bad == 0 else 1)


def cmd_unpack(args):
    src = os.path.abspath(args.src_dir)
    args.dir = src
    rc_save = sys.argv
    # verify first (reuse logic, tolerate exit)
    try:
        cmd_verify(argparse.Namespace(dir=src))
    except SystemExit as e:
        if e.code not in (0, None): raise
    tgt = os.path.abspath(args.to)
    for e in json.load(open(os.path.join(src, "manifest.json")))["files"]:
        s = os.path.join(src, "files", e["path"].replace("/", os.sep))
        d = os.path.join(tgt, e["path"].replace("/", os.sep))
        os.makedirs(os.path.dirname(d), exist_ok=True)
        shutil.copy2(s, d)
    print(f"UNPACKED -> {tgt}")


def _http(url, token, method="GET", data=None, headers=None):
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"X-Malo-Token": token, **(headers or {})})
    with urllib.request.urlopen(req, timeout=600) as r:
        return r.read()


def cmd_push(args):
    d = os.path.abspath(args.dir)
    m = json.load(open(os.path.join(d, "manifest.json")))
    _http(f"{args.url}/bundle/manifest.json", args.token, "PUT",
          json.dumps(m).encode(), {"Content-Type": "application/json"})
    n = len(m["files"])
    for i, e in enumerate(m["files"], 1):
        p = os.path.join(d, "files", e["path"].replace("/", os.sep))
        _http(f"{args.url}/bundle/{urllib.parse.quote(e['path'])}", args.token,
              "PUT", open(p, "rb").read(), {"x-sha256": e["sha256"]})
        print(f"[{i}/{n}] {e['path']}", flush=True)
    print("PUSHED", n, "files to", args.url)


def cmd_pull(args):
    out = os.path.abspath(args.out)
    raw = _http(f"{args.url}/bundle/manifest", args.token)
    m = json.loads(raw)
    os.makedirs(os.path.join(out, "files"), exist_ok=True)
    with open(os.path.join(out, "manifest.json"), "wb") as f:
        f.write(raw)
    n = len(m["files"])
    for i, e in enumerate(m["files"], 1):
        data = _http(f"{args.url}/bundle/{urllib.parse.quote(e['path'])}", args.token)
        if hashlib.sha256(data).hexdigest() != e["sha256"]:
            print("SHA MISMATCH", e["path"]); sys.exit(1)
        p = os.path.join(out, "files", e["path"].replace("/", os.sep))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(data)
        print(f"[{i}/{n}] {e['path']}", flush=True)
    print("PULLED", n, "files ->", out)


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("pack");   p.add_argument("--out", required=True); p.add_argument("--no-sessions", action="store_true")
    v = sub.add_parser("verify"); v.add_argument("dir")
    u = sub.add_parser("unpack"); u.add_argument("--from", dest="src_dir", required=True); u.add_argument("--to", required=True)
    pu = sub.add_parser("push");  pu.add_argument("--dir", required=True); pu.add_argument("--url", required=True); pu.add_argument("--token", default="")
    pl = sub.add_parser("pull");  pl.add_argument("--url", required=True); pl.add_argument("--out", required=True); pl.add_argument("--token", default="")
    args = ap.parse_args()
    {"pack": cmd_pack, "verify": cmd_verify, "unpack": cmd_unpack,
     "push": cmd_push, "pull": cmd_pull}[args.cmd](args)


if __name__ == "__main__":
    main()
