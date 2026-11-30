#!/usr/bin/env python3
"""resume_preflight — one-shot bridge resume gate (BAMBOO quest runbook step 1).

Runs the read-only half of the first-live checklist from docs/mcpfabric-integration.md
in one pass and prints a verdict:

  GO          bridge up, start state matches expectations -> follow the continuation runbook
  RE-SURVEY   bridge up but player state drifted (or shapes unconfirmed) -> re-survey before routing
  BRIDGE_DOWN game not running / mod failed to load -> fall back to OCR+ydotool stack (protocol v2 step 1)

Exit codes: 0 GO, 1 RE-SURVEY, 2 BRIDGE_DOWN.
Stdlib only; delegates all bridge I/O to scripts/mcbridge.py (single source of truth).

Usage: python3 scripts/resume_preflight.py [--shot FILE]     (default /tmp/preflight_shot.png)
"""
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
MCBRIDGE = [sys.executable, os.path.join(HERE, "mcbridge.py")]
# player position at BAMBOO-quest session close 2026-11-24 (bridge-verified);
# standing on the leaf ledge above the stone cliff, x[15..21] z[-383..-379], y~70-74.
EXPECTED = {"x": 21.7, "y": 74.0, "z": -378.4}
TOL = {"x": 4.0, "y": 3.0, "z": 4.0}


def run(*args):
    p = subprocess.run(MCBRIDGE + list(args), capture_output=True, text=True, timeout=60)
    return p.returncode, (p.stdout or "").strip(), (p.stderr or "").strip()


def parse_json(raw):
    """mcbridge dump() output is json.dumps(indent=1); tolerate the truncation tail."""
    body = raw.split("\n...[truncated]")[0]
    try:
        return json.loads(body)
    except Exception:
        return None


def find_pos(obj):
    """(x,y,z) extraction. Confirmed 2026-11-24: player.getState returns flat {x,y,z,...};
    the nested/list fallbacks stay for resilience if a wrapper changes shape."""
    if not isinstance(obj, dict):
        return None, None
    candidates = [obj] + [v for v in obj.values() if isinstance(v, dict)]
    for d in candidates:
        try:
            return (float(d["x"]), float(d["y"]), float(d["z"])), "flat"
        except Exception:
            pass
    for k, v in obj.items():
        if isinstance(v, (list, tuple)) and len(v) == 3 and all(isinstance(n, (int, float)) for n in v):
            return (float(v[0]), float(v[1]), float(v[2])), k
    return None, None


def main():
    shot_out = "/tmp/preflight_shot.png"
    a = sys.argv[1:]
    if "--shot" in a:
        i = a.index("--shot")
        shot_out = a[i + 1] if i + 1 < len(a) else shot_out

    # 1. liveness (call FIRST, per runbook)
    rc, out, err = run("status")
    if rc != 0:
        print("[FAIL] status: %s" % ((out or err).splitlines() or ["no output"])[0])
        print("\nVERDICT: BRIDGE_DOWN — game not running or mod failed to load.")
        print("Fall back to OCR+ydotool stack (scripts/mcinput.sh), note it in notes memory. Exit 2.")
        return 2
    st = parse_json(out) or {}
    side = st.get("side", "?") if isinstance(st, dict) else "?"
    # confirmed 2026-11-24: info.status reports the key "capabilities"
    groups = st.get("capabilities") or st.get("groups") or st.get("enabledGroups") or []
    print("[ ok ] status: rc=0 side=%s" % side + ("" if not groups else "  groups: %s" % ",".join(map(str, groups))))

    # 2. self — exact state + drift vs expected start point
    rc, out, err = run("self")
    drifted = False
    if rc != 0:
        print("[FAIL] self: %s" % ((out or err).splitlines() or ["no output"])[0])
    else:
        me = parse_json(out)
        pos, where = find_pos(me)
        if pos is None:
            print("[WARN] self: rc=0 but (x,y,z) shape not found — record the actual keys in the doc checklist.")
            print("       raw head: %s" % out[:200].replace("\n", " "))
            drifted = True
        else:
            dx, dy, dz = pos[0] - EXPECTED["x"], pos[1] - EXPECTED["y"], pos[2] - EXPECTED["z"]
            print("[ ok ] self via %r: x=%.1f y=%.1f z=%.1f  (Δ vs start %.1f/%.1f/%.1f)"
                  % (where, *pos, dx, dy, dz))
            if abs(dx) > TOL["x"] or abs(dy) > TOL["y"] or abs(dz) > TOL["z"]:
                print("[WARN] position DRIFTED beyond tolerance — user may have moved since close; re-survey before routing.")
                drifted = True
        healthish = {k: v for k, v in (me.items() if isinstance(me, dict) else [])
                     if any(s in k.lower() for s in ("health", "food", "hunger", "air")) and not isinstance(v, (dict, list))}
        if healthish:
            print("       vitals (real, HUD is frozen): %s" % ", ".join("%s=%s" % kv for kv in sorted(healthish.items())))

    # 3. inventory — bamboo count + total items
    rc, out, err = run("inv", "bamboo")
    line = next((l for l in out.splitlines() if l.startswith("MATCHES")), None) or (out or err).splitlines()[:1]
    print("[%s ] inv: %s" % ("ok" if rc == 0 else "FAIL", "; ".join(l.strip() for l in line)))

    # 4. raycast — what's under the crosshair (pre-break habit from day one)
    rc, out, err = run("raycast")
    first = ((out or err).splitlines() or ["no output"])[0]
    print("[%s ] raycast: %s" % ("ok" if rc == 0 else "FAIL", first[:160]))

    # 5. screenshot — clean in-game render for VLM, no window changes
    rc, out, err = run("shot", shot_out)
    size = os.path.getsize(shot_out) if os.path.exists(shot_out) else 0
    ok = rc == 0 and size > 10_000
    print("[%s ] shot: %s (%d bytes)%s" % ("ok" if ok else "FAIL", shot_out, size, "" if ok else " — too small / missing?"))
    if not ok:
        drifted = True

    verdict = "RE-SURVEY" if drifted else "GO"
    print("\nVERDICT: %s%s" % (verdict, "" if verdict == "GO" else " — bridge OK; confirm drift before routing."))
    print("Next: docs/mcpfabric-integration.md → 'BAMBOO quest outcome + geography'. Exit 1.")
    return 0 if verdict == "GO" else 1


if __name__ == "__main__":
    sys.exit(main())
