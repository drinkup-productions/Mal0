#!/usr/bin/env bash
# mcinput — SINGLE entry point for ALL Minecraft input (MalO quest).
# Retires raw ydotool in ad-hoc jobs: auto `--` guard for negative args,
# paired key release, verify-then-move (face aborts before any walk on
# mismatch), full logging to /tmp/malo_input.log.
# NEVER call ydotool directly from play scripts — use this instead.
set -u
export XDG_RUNTIME_DIR=/run/user/1000 WAYLAND_DISPLAY=wayland-1 DISPLAY=:0
cd /home/labs/Documents/Mal0 2>/dev/null || true
LOG=${MCINPUT_LOG:-/tmp/malo_input.log}
PX_PER_DEG=6.67
log(){ printf '%s %s\n' "$(date +%H:%M:%S)" "$*" >> "$LOG"; }

# rot <dx_deg> [dy_deg]  relative; +x=yaw+, +y=PITCH UP (verified convention)
rot(){ local dx dy=0
  dx=$(awk "BEGIN{printf \"%d\", $1*$PX_PER_DEG}")
  if [ $# -ge 2 ]; then dy=$(awk "BEGIN{printf \"%d\", $2*$PX_PER_DEG}"); fi
  log "rot ${dx}px ${dy}px (from deg: $*)"
  ydotool mousemove -- "$dx" "$dy"; sleep .9; }

facing_line(){ spectacle -b -n -o /tmp/mc_face.png 2>/dev/null
  python3 scripts/file_ocr.py /tmp/mc_face.png 60,140,900,275 --scale 4 | grep -iE 'Towards'; }

# face <S|SE|E|NE|N|NW|W|SW>  absolute yaw; VERIFIES after rotating and
# ABORTS (rc=3) if the re-read is off by >12 deg — callers must check rc
# before walking. Yaw convention: S=0, E=-90, N=±180, W=+90 (+ = right turn).
face(){ local want=$1; shift || true; local yaw
  case $want in
    S) yaw=0;; SE) yaw=-45;; E) yaw=-90;; NE) yaw=-135;;
    N) yaw=180;; NW) yaw=135;; W) yaw=90;; SW) yaw=45;;
    *) echo "face: bad dir '$want' (S SE E NE N NW W SW)"; return 2;; esac
  local cur
  cur=$(facing_line | grep -oE '\-?[0-9]+\.[0-9]+' | head -1)
  if [ -z "$cur" ]; then log "face $want ABORT (no yaw read — MC not front?)";
    echo "ABORT: no yaw read (is Minecraft front?)"; return 3; fi
  local dpx
  dpx=$(awk "BEGIN{d=($yaw)-$cur; while(d>180)d-=360; while(d<-180)d+=360; printf \"%d\", d*6.67}")
  log "face $want: cur=$cur target=$yaw delta=${dpx}px"
  rot "$dpx" 0
  sleep .4
  local chk
  chk=$(facing_line | grep -oE '\-?[0-9]+\.[0-9]+' | head -1)
  if [ -n "$chk" ] && awk "BEGIN{d=$chk-$yaw; if(d>180)d-=360; if(d<-180)d+=360; exit !(d>-12 && d<12)}"; then
    log "face $want OK (verified yaw $chk)"; echo "OK facing $want ($chk)"; return 0
  fi
  log "face $want FAIL want=$yaw got=${chk:-unreadable} — ABORT before walk"
  echo "ABORT: re-read ${chk:-failed}, expected ~$yaw. Do NOT walk."; return 3; }

# burst  W + 2 jumps (~8-12 blocks flat, climbs gentle lips)
burst(){ log "burst"
  ydotool key 17:1
  local h
  for h in 1 2; do ydotool key 57:1; sleep .8; ydotool key 57:0; sleep .7; done
  ydotool key 17:0; sleep .4; }

# punch <ms>  sustained left click at screen center via uiclick fifo
punch(){ local ms=${1:-2000}
  log "punch ${ms}ms"
  echo "960 540 0 $ms" >> /tmp/uiclick.fifo; }

# state  shot + OCR -> /tmp/malo_state.json (served by malolink GET /state)
state(){ spectacle -b -n -o /tmp/mc_state.png 2>/dev/null
  python3 scripts/file_ocr.py /tmp/mc_state.png 60,140,900,275 --scale 4 | head -4 > /tmp/_mcstate.txt
  python3 - <<'EOF'
import json, re
txt = open('/tmp/_mcstate.txt').read()
dec = [n for n in re.findall(r'-?\d+\.\d+', txt)][:4]
st = {"raw": txt.strip().replace('\n', ' | ')[:200]}
if len(dec) >= 3: st["xyz_ocr"] = dec[:3]   # X Y Z (OCR often drops leading minus)
json.dump(st, open('/tmp/malo_state.json', 'w'))
EOF
  log "state $(head -c 80 /tmp/_mcstate.txt | tr '\n' ' ')"; }

# mcfront  prints MC_FRONT: <line> or NOT_MC_FRONT (no input issued)
mcfront(){ local L; L=$(facing_line)
  if [ -n "$L" ]; then echo "MC_FRONT: $L"; else echo "NOT_MC_FRONT"; fi; }

case ${1:-help} in
  rot) shift; rot "$@";;
  face) shift; face "$@";;
  burst) burst;;
  punch) shift; punch "${1:-2000}";;
  state) state;;
  mcfront) mcfront;;
  help|*) sed -n '2,9p' "$0";;
esac
