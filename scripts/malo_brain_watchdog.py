#!/usr/bin/env python3
"""Brain failover watchdog - keeps MalO thinking on the best available LLM.

Primary = strata-local (ara's own box). Fallback = the borrowed Mac fleet.
OMP has no native fallback chain, so this script IS the chain:

  * probe primary /v1/models (2s timeout)
  * healthy + default != primary   -> restore primary
  * dead    + default == primary   -> rewrite default to fallback and restart my
                                      worker process (the app respawns it; a few
                                      seconds of pause beats no brain at all)

State changes are journaled. Runs as systemd user service malo-brain-watchdog.timer
(every minute). models.yml is rewritten with a precise single-line regex - the file
is small, ours, and this is the only line we touch.
"""
import json, os, re, subprocess, time, urllib.request

CONFIG = os.path.expanduser("~/.omp/agent/config.yml")   # OMP reads `default:` HERE, not models.yml
PRIMARY_DEFAULT = "strata-local/inkling-2-mini-sq-15"
FALLBACK_DEFAULT = "m3-ultra-mac-studio/qwen3.8-flash-next:high"
PRIMARY_PROBE = "http://127.0.0.1:8080/v1/models"


def log(msg):
    print(time.strftime("%Y-%m-%d %H:%M:%S ") + msg, flush=True)


def current_default():
    try:
        txt = open(CONFIG).read()
    except OSError:
        return None
    # format A: standalone default line (older OMP)
    m = re.search(r"^\s*default:\s*([^\s#]+)", txt, re.M)
    if m:
        return m.group(1)
    # format B: flow mapping on one line, e.g. modelRoles: { default: X }
    m = re.search(r"default:\s*([^,}\s]+)", txt)
    if m:
        return m.group(1)
    return None


def set_default(val):
    txt = open(CONFIG).read()
    # format A: standalone default line
    new, n = re.subn(r"(?m)^(\s*default:\s*)[^\s#]+.*$", rf"\g<1>{val}", txt, count=1)
    if n == 1:
        tmp = CONFIG + ".tmp"
        with open(tmp, "w") as f:
            f.write(new)
        os.replace(tmp, CONFIG)
        return True
    # format B: flow mapping on one line
    new, n = re.subn(r"default:\s*[^,}\s]+", f"default: {val}", txt, count=1)
    if n != 1:
        log(f"ERROR: could not rewrite default in {CONFIG}")
        return False
    tmp = CONFIG + ".tmp"
    with open(tmp, "w") as f:
        f.write(new)
    os.replace(tmp, CONFIG)
    return True


def primary_up():
    try:
        with urllib.request.urlopen(PRIMARY_PROBE, timeout=2) as r:
            data = json.load(r)
        return any(m.get("id", "").startswith("inkling") for m in data.get("data", []))
    except Exception:
        return False


def restart_worker():
    """kill the omp rpc worker; the MalO app supervises and respawns it with new config.
    Pattern is the EXACT worker signature verified in ps (1405934): 'omp --mode rpc-ui'.
    Daemon/shell/eval children are deliberately NOT matched."""
    r = subprocess.run(["pkill", "-f", "omp --mode rpc-ui"], capture_output=True, text=True)
    log(f"worker restarted (pkill rc={r.returncode})")


def main():
    cur = current_default()
    up = primary_up()
    if up and cur != PRIMARY_DEFAULT:
        log(f"primary back UP -> default {PRIMARY_DEFAULT}")
        if set_default(PRIMARY_DEFAULT):
            restart_worker()
    elif not up and cur == PRIMARY_DEFAULT:
        log(f"primary DOWN -> failover to {FALLBACK_DEFAULT}")
        if set_default(FALLBACK_DEFAULT):
            restart_worker()
    # else: steady state, stay silent (timer logs every run; noise is the enemy)


if __name__ == "__main__":
    main()
