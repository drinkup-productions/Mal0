#!/usr/bin/env python3
"""mcbridge — thin client for the mcpfabric HTTP bridge embedded in Minecraft.

Discovery: the mod writes host/port/token to ~/.mcpfabric/bridge.json on game start
(override path with MALO_BRIDGE_FILE). Bridge is loopback-only, bearer auth.
Protocol: POST /rpc  {"method":"<group>.<action>","params":{...}} ->
          {"ok":true,"result":...} | {"ok":false,"error":{"code","message"}}

High-frequency wrappers (all verified against the live bridge 2026-11-24):
  status               info.status — side + capabilities; CALL THIS FIRST
  self                 player.getState — feet pos/yaw/health/hunger/air/effects
  inv [substr]         player.getInventory (+counts for items matching substr, e.g. "bamboo";
                       substring matches cross item types: "bamboo" also hits bamboo_planks)
  raycast              world.raycast from the player's eye (origin {x,y,z} + yaw/pitch):
                       hitType/block/distance/face of whatever the crosshair is on
  block X Y Z          world.getBlock at coordinates — single-cell ground truth; ALWAYS
                       re-verify immediately before breakBlock, the world mutates between calls
  shot [FILE]          vision.screenshot {} -> {base64} PNG file (feed to local VLM)
  events [N]           poll_events — damage/death/chat/spawns (default last 20); UNVERIFIED shape
  call TOOL [JSONARGS] generic escape hatch for the other ~65 methods, e.g.
                       control.look {yaw,pitch} / control.setInput {forward:true} / control.stop;
                       interact.breakBlock|placeBlock|stopBreaking {x,y,z[,face]} (survival);
                       nav.pathTo {x,y,z,timeoutSeconds?} + nav.status (A*; dig/pillar moves
                       CONSUME inventory blocks); perception.entities|scan|blocks;
                       container.open|state|click / craft.place / recipes.query;
                       inventory.selectHotbar|dropSlot|swapSlots

Exit codes: 0 ok, 2 bridge down / no discovery file, 3 rpc error, 4 bad usage.
"""
import base64
import json
import os
import sys
import urllib.error
import urllib.request

BRIDGE_FILE = os.environ.get("MALO_BRIDGE_FILE", os.path.expanduser("~/.mcpfabric/bridge.json"))


def die(msg, code):
    print(("MCBRIDGE: " if not msg.startswith(("BRIDGE_", "RPC_")) else "") + msg)
    sys.exit(code)


def discover():
    try:
        with open(BRIDGE_FILE) as f:
            d = json.load(f)
    except Exception as e:
        die("BRIDGE_DOWN: no discovery file %s (%s). "
            "Minecraft must be running — the mcpfabric mod writes it on game start." % (BRIDGE_FILE, e), 2)
    # tolerate flat or nested shapes; prefer full token over readToken
    b = d.get("bridge", d) if isinstance(d, dict) else {}
    if not isinstance(b, dict):
        die("BRIDGE_DOWN: unexpected discovery file shape: %r" % (d,), 2)
    host = str(b.get("host") or "127.0.0.1").strip()
    port = int(b.get("port") or 25599)
    token = b.get("token") or b.get("fullToken") or b.get("readToken") or ""
    if not token:
        die("BRIDGE_DOWN: no token in discovery file", 2)
    return "http://%s:%d" % (host, port), str(token)


def rpc(tool, args=None, timeout=30):
    base, token = discover()
    body = json.dumps({"method": tool, "params": args or {}}).encode()
    req = urllib.request.Request(base + "/rpc", data=body, headers={
        "Content-Type": "application/json",
        "Authorization": "Bearer " + token})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            out = json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        die("BRIDGE_ERROR %s from /rpc: %s" % (e.code,
            e.read()[:300].decode(errors="replace")), 2 if e.code in (401, 403) else 3)
    except Exception as e:
        die("BRIDGE_DOWN: cannot reach %s (%s)" % (base, e), 2)
    # live contract: {"ok":true,"result":...} | {"ok":false,"error":{"code","message"}}
    if isinstance(out, dict) and out.get("ok") is False:
        die("RPC_ERROR %s: %s" % (tool, json.dumps(out.get("error"))[:500]), 3)
    return out.get("result") if isinstance(out, dict) else out


def dump(obj, limit=20000):
    s = obj if isinstance(obj, str) else json.dumps(obj, indent=1, default=str)
    print(s[:limit] + ("\n...[truncated]" if len(s) > limit else ""))


# --- wrappers ----------------------------------------------------------------

def w_status(_a):
    dump(rpc("info.status"))


def w_self(_a):
    dump(rpc("player.getState"))


def w_inv(a):
    inv = rpc("player.getInventory")
    dump(inv, 1200)
    if a:
        sub = a[0].lower()

        def scan(node, path=""):
            hits = []
            if isinstance(node, dict):
                name = str(node.get("name") or node.get("id") or "")
                cnt = node.get("count")
                if sub in name.lower() and cnt is not None:
                    hits.append("%s=%d" % (name, cnt))
                for k, v in node.items():
                    hits += scan(v, path + "/" + str(k))
            elif isinstance(node, list):
                for i, v in enumerate(node):
                    hits += scan(v, path + "[%d]" % i)
            return hits

        found = scan(inv)
        print("MATCHES(%s): %s" % (sub, ", ".join(found) if found else "none"))


def w_raycast(_a):
    s = rpc("player.getState")
    dump(rpc("world.raycast", {
        "origin": {"x": s["x"], "y": s["y"] + 1.62, "z": s["z"]},
        "yaw": s.get("yaw", 0), "pitch": _a[0] if len(_a) == 1 and _a[0].lstrip("-").replace(".", "", 1).isdigit() else 0}))


def w_block(a):
    if len(a) != 3:
        die("usage: mcbridge block X Y Z", 4)
    x, y, z = (int(float(v)) for v in a)
    dump(rpc("world.getBlock", {"x": x, "y": y, "z": z}))


def w_shot(a):
    out = "/tmp/mcbridge_shot.png"
    for t in a:
        if t.endswith(".png") or "/" in t:
            out = t
    res = rpc("vision.screenshot", {}, timeout=60)
    b64 = res.get("base64") if isinstance(res, dict) else None
    if not isinstance(b64, str):
        die("RPC_ERROR vision.screenshot: no base64 in result: %r" % (str(res)[:300],), 3)
    data = base64.b64decode(b64)
    if len(data) < 8 or data[:4] != b"\x89PNG":
        die("RPC_ERROR vision.screenshot: decoded payload is not a PNG (%d bytes)" % len(data), 3)
    with open(out, "wb") as f:
        f.write(data)
    print("SHOT=%s (%d bytes)" % (out, len(data)))


def w_events(a):
    n = int(a[0]) if a and a[0].isdigit() else 20
    dump(rpc("poll_events", {"limit": n}), 6000)


def w_call(a):
    if not a:
        die("usage: mcbridge call TOOL [JSONARGS]", 4)
    tool = a[0]
    args = json.loads(a[1]) if len(a) > 1 else {}
    dump(rpc(tool, args))


HELP = __doc__ + "\nFull tool list (v0.10): see docs/mcpfabric-integration.md in the MalO repo."

WRAPPERS = {
    "status": w_status, "self": w_self, "inv": w_inv, "raycast": w_raycast,
    "block": w_block, "shot": w_shot, "events": w_events, "call": w_call,
}


def main():
    a = sys.argv[1:] or ["help"]
    cmd, rest = a[0], a[1:]
    if cmd in ("help", "--help", "-h") or cmd not in WRAPPERS:
        print(HELP)
        sys.exit(4 if cmd != "help" else 0)
    try:
        WRAPPERS[cmd](rest)
    except SystemExit:
        raise
    except Exception as e:
        die("UNEXPECTED %s: %s" % (type(e).__name__, e), 3)


if __name__ == "__main__":
    main()
