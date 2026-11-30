#!/usr/bin/env python3
"""mcbatch — low-latency batched driver for the mcpfabric bridge.

One process, one HTTP connection (reused via urllib opener), N RPC calls per launch.
Cuts interpreter+handshake startup per action, which is what made single-shot
scripts feel slow. Reads ops as JSON lines on stdin:
    {"method":"player.getState"}                -> result printed compactly
    {"method":"control.look","params":{...}}     -> params merged/overridden
Flags:  --sleep MS   pause between ops (default 120)
        --compact    single-line results only (for fast scripts)

Exit: non-zero if any RPC errored. Results go to stdout as JSON lines {"ok":true,"result":…}.
"""
import json, os, sys, time, urllib.request

BRIDGE_FILE = os.environ.get("MALO_BRIDGE_FILE", os.path.expanduser("~/.mcpfabric/bridge.json"))


def discover():
    with open(BRIDGE_FILE) as f:
        d = json.load(f)
    if "url" in d:  # {"url":"http://host:port","token":...}
        return str(d["url"]), str(d.get("token", ""))
    return "http://%s:%d" % (d["host"], int(d["port"])), str(d.get("token", ""))


class Bridge:
    def __init__(self, base, token):
        self.base = base
        req_headers = {"Authorization": "Bearer %s" % token}
        # opener reuses the underlying connection across calls in this process
        self.opener = urllib.request.build_opener()
        for name in ("User-Agent", "Content-Type"):
            req_headers.setdefault(name, {})
        self.headers = {"Authorization": req_headers["Authorization"],
                        "Content-Type": "application/json"}

    def rpc(self, method, params=None):
        body = json.dumps({"method": method, "params": params or {}}).encode()
        req = urllib.request.Request(self.base + "/rpc", data=body,
                                     headers=self.headers, method="POST")
        with self.opener.open(req, timeout=30) as r:
            return json.load(r)


def main():
    sleep_ms = 120
    args = sys.argv[1:]
    if "--sleep" in args:
        i = args.index("--sleep"); sleep_ms = int(args[i + 1])
        del args[i:i + 2]
    base, token = discover()
    b = Bridge(base, token)
    failed = False
    for line in sys.stdin:
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        op = json.loads(line)
        try:
            out = b.rpc(op["method"], op.get("params"))
            print(json.dumps({"ok": True, "result": out}, default=str))
        except Exception as e:
            failed = True
            print(json.dumps({"ok": False, "error": str(e)}))
            break
        if sleep_ms:
            time.sleep(sleep_ms / 1000.0)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
