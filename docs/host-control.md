# Host control — desktop input & vision on this machine

Date: 2026-11-20. Sudo was authorized by the user on 2026-11-20 for installing and
configuring anything needed; every sudo operation is listed in §9. The password is
deliberately not recorded here or anywhere else.

Status: **keyboard injection + screen capture work end-to-end.** Pointer targeting via
ydotool does not (upstream/compositor limitation, proven in §5) — but a persistent
self-registered uinput tap device works for both absolute clicks and camera-relative
motion (§14, 2026-11-23). Exposed tools on this host: `screen_shot`, `key`,
`type_text`. Mouse tools stay hidden until the §5 re-enablement test passes.

## 1. What was installed

| Package | Version | Repo | Purpose |
|---|---|---|---|
| ydotool | 1.0.4-3.1 | cachyos-extra-v4 | virtual input daemon + client (Wayland-capable via /dev/uinput) |
| strace | — | core | debugging the event chain (no longer needed routinely) |

## 2. The input daemon (persistent, no root at runtime)

User-level systemd unit: `~/.config/systemd/user/ydotool.service`

```ini
[Unit]
Description=ydotoold virtual input daemon (MalO desktop control)

[Service]
ExecStart=/usr/bin/ydotoold --socket-own=1000:1000
Restart=on-failure
RestartSec=2

[Install]
WantedBy=default.target
```

Installed with `systemctl --user enable --now ydotool` (symlink in
`~/.config/systemd/user/default.target.wants/`). Starts on every login of user 1000,
restarts itself on crash.

Why it runs without root: `/dev/uinput` is `crw-rw----+ root input` — the `+` ACL on
this box grants labs rw access (verified: daemon pid runs as `labs`, events still land).
A `setcap cap_sys_admin+ep /usr/bin/ydotoold` attempt failed ("No such file or
directory" under sudo, cause unknown) but proved unnecessary.

- Socket: `/run/user/1000/.ydotool_socket` (mode 600, owner labs). Client processes
  need `XDG_RUNTIME_DIR=/run/user/1000` in their env (systemd user units set it
  automatically; plain shells as labs already have it).
- uinput device: "ydotoold virtual device", Vendor=2333 Product=6666, appears at some
  `/dev/input/eventNN` per boot. KWin reads it directly (verified by fd inspection +
  strace in prior sessions).

Manual start if the unit ever misbehaves (documented sudo op):
`echo <pw> | sudo -S env XDG_RUNTIME_DIR=/run/user/1000 nohup /usr/bin/ydotoold --socket-own=1000:1000 >/var/log/ydotoold.log 2>&1 &`

Verify health: `pgrep -a ydotoold` (exactly one), `ls -la /run/user/1000/.ydotool_socket`,
then a client round-trip: `ydotool mousemove --absolute 500 400` (rc 0 + echo line).

## 3. Architecture map

```
screen side:  spectacle -b -n  →  PIL Image  →  rapidocr (via xd:// devices screen_look / screen_read)
input side:   ydotool client → unix socket /run/user/1000/.ydotool_socket
              → ydotoold (uid 1000, user systemd unit)
              → /dev/uinput (ACL grants labs)
              → uinput device /dev/input/eventNN ("Vendor=2333 Product=6666")
              → KWin reads events; keyboard injection reaches the focused window
```

## 4. Verified behavior table (ground truth, byte-captured)

Verification method: raw-pty capture (`stty raw; cat > file` in a scratch alacritty,
inspected with `od -c`) plus file-content ground truth after `:wq`. Canonical pty mode
silently mangles control bytes — never use it for input verification.

| Feature | Status | Proof |
|---|---|---|
| `type_text` letters/symbols/shifted | WORKS | byte capture; E2E through shipped code: "E2E" + \n-split produced exactly `E 2 E \r M 2 …` |
| Enter (code 28) | WORKS | `\r` captured |
| Esc (1) | WORKS | `\033` captured |
| Tab (15) | WORKS | `\t` captured |
| BackSpace (14) | WORKS | `\177` (0x7f) captured |
| Delete (111) | WORKS | `\033 [ 3 ~` (CSI 3~) captured |
| Modifier combos, e.g. ctrl+u as ONE multi-pair call `29:1 22:1 22:0 29:0` | WORKS | byte `\025` (0x15) captured |
| Rapid-fire between SEPARATE ydotool CLI calls | RACE — events can be lost | Enter observed lost immediately after a `type` call with no delay. Mitigation built into `posix.type_text`: ≥0.3 s gap between separate calls; combos live in ONE call so are safe |
| Pointer motion (mousemove) | **NOT APPLIED to the global cursor** | see §5 |
| Clicks at coordinates | USABLE ONLY AS "CLICK WHEREVER P IS" | see §5 — not exposed |
| Wheel / scroll (`click 5`/`6`) | NOT IMPLEMENTED in ydotoold 1.0.4 build | zero uinput writes observed (strace) — separate root cause from the pointer issue; code kept correct for future builds |

**Important correction to earlier notes:** a prior session concluded "KWin drops
Tab/Delete/modifier combos". That verdict was an artifact of wrong keycodes — 9 is
KEY_8, 115 is VOLUMEUP (not BackSpace), 119 is PAUSE (not Delete). With the correct
codes from `input-event-codes.h`, everything lands. There is no KWin drop problem for
keyboard events. Upstream ydotool#242 does not apply here.

## 5. Pointer layer: why mouse tools are hidden

Empirical verdict (this session, instrumented tests): **REL motion events reach the
kernel and KWin reads them, but the global cursor never moves; clicks fire at one fixed
physical point P** — the spot where the human user last parked the cursor (empty desktop
area near the taskbar).

Evidence chain:

1. strace on ydotoold + kwin: daemon writes REL deltas for mousemove; KWin's fd reads
   them; no visible pointer movement in any capture.
2. **vim Q-insertion test** (decisive): scratch vim over a 20×"abcdefgh" file, 3-corner
   sync, click aimed at L12C5 → typed `iQ` → `:wq`. File line 1 became `Qabcdefgh`:
   the cursor stayed at L1C1. The click never entered the window, yet every key after it
   reached that vim (focus intact). Aim missed by ~11 lines and ~4 columns.
3. AB focus-trap test: clicks at coordinates inside scratch window A did not steal focus
   from A — consistent with P being empty desktop (a click there changes nothing), NOT
   proof of precision.
4. Earlier stray KDE launcher/settings popups happened before proper sync, when unsynced
   clicks scattered across the taskbar; after Esc they stopped — a single fixed P over
   empty desktop explains both phases.

Consequences: `mouse_move`, `click`, `scroll` are deliberately NOT exposed on this host
(exposing click = guaranteed-to-waste turns plus desktop contamination, which has already
happened once). Re-enable path: first pass a landing test with file ground truth (the vim
Q-insertion recipe above) after any upstream/compositor change.

**SUPERSEDED 2026-11-23 (§14):** the dead-pointer verdict was true *for ydotool's own
device*. A persistent uinput device registered by our own binary ("malo-tap") moves the
KWin cursor via ABS events and its clicks land exactly where aimed — proven through an
entire in-game menu chain. The workaround lives outside ydotool; §5 still documents why
ydotool's pointer path must not be used.

## 6. ydotool 1.0.4 CLI semantics (use verbatim)

- `mousemove --absolute X Y` — positionals, no flags on the coords.
- `type STR…` — delay flag is **`-d N`** (`--delay` does not exist in this build; default 20).
  `\n` inside a type string emits NOTHING. Newline = separate `key 28:1 28:0`.
- `key CODE:STATE …` — raw linux input-event-codes, multiple pairs allowed in ONE call
  (= one round-trip; modifiers held across the key). Unparseable args are a silent no-op
  with rc=0.
- `click BUTTONS…` — buttons are a **HEX BITMASK**: low byte = button (L=0x00, R=0x01,
  M=0x02), 0x40 press + 0x80 release → left click = `c0`, right = `c1`, middle = `c2`.
  GOTCHA: bare `1` parses as hex = **RIGHT** button. Client echoes `<arg> <evcode>`
  ("c0 110" confirmed BTN_LEFT).

## 7. Tool exposure (registry change)

`malo/tools/registry.py`: the flat `DESKTOP_ONLY` filter for non-Windows hosts is now a
capability gate:

```python
POSIX_READY = {"screen_shot", "key", "type_text"}   # verified working on Wayland+ydotool

def _input_backend_ready():
    return current()._pick_input()[0] is not None   # ydotool/xdotool present?
# in all_specs(), non-windows:
ready = POSIX_READY if _input_backend_ready() else set()
specs = [s for s in specs if s["function"]["name"] not in (DESKTOP_ONLY - ready)]
```

Windows and android paths are byte-identical to before. `mouse_move`/`click`/`scroll`/
`list_windows`/`focus_window`/`uia_*` stay hidden on posix: pointer targeting is broken
(§5) and the X11-only window tools are no-ops under Wayland (`windows()` returns []).

## 8. Keycode reference (verified against /usr/include/linux/input-event-codes.h, 2026-11-20)

Header file has CRLF endings — `grep '…$'` fails until you strip them
(`tr -d '\r' < $H > /tmp/iec.h`).

```
ESC=1  ENTER=28  BACKSPACE=14  TAB=15  SPACE=57
digits: KEY_1..KEY_9 = 2..10, KEY_0 = 11
letters (QWERTY rows): Q..P=16..25   A..L=30..38   Z..M=44..50
  (note the real gaps: 39='; ' 40='\' 41=`grave` 42=LEFTSHIFT 43=\backslash)
arrows/nav: UP=103 DOWN=108 LEFT=105 RIGHT=106 HOME=102 END=107 PAGEUP=104 PAGEDOWN=109 INSERT=110 DELETE=111
modifiers: LEFTCTRL=29 RIGHTCTRL=97  LEFTSHIFT=42 RIGHTSHIFT=54  LEFTALT=56 RIGHTALT=100  LEFTMETA=125
```

Empirical confirmations on this machine: ctrl+U (29,22) → byte \x15; D=32 via strace in a
prior session; Delete(111) → CSI 3~.

## 9. Sudo operations log (password authorized by user 2026-11-20, never written to disk)

| # | Op | When | Outcome |
|---|---|---|---|
| 1 | `pacman -S --noconfirm ydotool strace` (cachyos-extra-v4) | 2026-11-20 | installed; daemon binary at /usr/bin/ydotoold |
| 2 | start root ydotoold via nohup, socket owned 1000:1000 | 2026-11-20 | worked; superseded by user unit same day |
| 3 | `setcap cap_sys_admin+ep /usr/bin/ydotoool` | 2026-11-20 | FAILED ("No such file or directory" under sudo); not needed — /dev/uinput ACL grants labs access |
| 4 | `pkill ydotoold` (stop the nohup'd root daemon) | 2026-11-20 | clean stop; user unit took over, pid verified running as labs |
| 5 | `strace -p <jvm>,<malo pids>` during a keypress (focus forensics) | 2026-11-23 | attached fine as root (Yama ptrace_scope=1 blocks non-root); probe inconclusive — see §13.4; switcher peek (§13.3) was the tool that actually answered it |
| 6 | `sudo python3 /tmp/probe_ev.py` × ~5 runs (2 before + 3 after a mid-session handoff): 5 s raw capture of `/dev/input/event23` (struct-unpacked evdev frames), used to confirm ydotool/uiclick events reach the uinput node | 2026-11-23 | per-run output was transient; final surviving capture: `KEY c=272 v=1/0` pair + 4 SYN, `TOTAL EVENTS: 6` — keypress delivered through the device as expected. Script kept at /tmp/probe_ev.py (no secrets inside) |
| 7 | `pacman -S --noconfirm cmake ninja` (TASK 3a toolchain check for the Android native build) | 2026-11-24 | **No-op** — both already present (binary mtimes: cmake 2026-11-19, ninja 2026-02-16). NDK `30.0.16248370` landed in user space via sdkmanager into `~/android-sdk/ndk/` (no sudo needed) |
| 8 | `dmesg` (grep btrfs/nvme/i-o errors) — investigating intermittent visibility of `native/malo_jni.c` | 2026-11-25 | clean: no fs/disk errors, only expected test_brain segfaults. No kernel-level fault found |
| 9 | `btrfs subvolume list [-t|-a] /home /` ×3 + `sh -c 'stat/ls/find'` inside snapshot paths — checking whether btrfs auto-snapshots hold a copy of the "vanished" file | 2026-11-25 | snapshots exist only under `@` (system root); none cover `@home`, so no recovery source. (Moot — see note below) |
| 10 | `sh -c` root-level `/proc` scan (all pids: fds + cwd, looking for a process holding/touching `Mal0/android`) | 2026-11-25 | found user's konsole/fish session with CWD in Mal0 plus the MalO stack processes; nothing held the native dir or its file open. (Moot — see note below) |

> **Resolution of ops #8–#10:** there was no filesystem anomaly. The "intermittently vanishing"
> `mali_jni.c` was a filename typo in my session handoff — the real file has been
> `native/malo_jni.c` (same inode, stable mtime) all along, and every probe this segment
> checked the misspelled name. No files were ever deleted; no external process is involved.

## 10. Repo changes this session (uncommitted, for review — per standing instruction)

Backups of pre-edit files: `/tmp/malo-backup-20261120/` (registry.py, posix.py).

**malo/tools/registry.py**
- added `POSIX_READY` set + `_input_backend_ready()` helper (§7)
- `all_specs()`: DESKTOP_ONLY filter → capability-gated filter

**malo/platform/posix.py**
- `import time`
- new class-level `_YD_KEYS` map (verified codes, §8); built from literals + three row ranges
- `key_press`: ydotool branch tokenizes combos (space or `+`), maps names→codes, emits
  modifiers held across the key as ONE multi-pair CLI call; unknown name → refuses
  (`False`) instead of silently sending garbage. xdotool branch unchanged.
- `type_text`: ydotool branch uses correct `-d 20` flag (was `--delay`, a silent no-op),
  splits on `\n` and sends Enter between segments with ≥0.3 s gaps (race mitigation).
  xdotool branch unchanged (`--clearmodifiers --delay 20`).
- `mouse_click`: ydotool button map → hex bitmask c0/c1/c2 (was numeric 1/2/3, which in
  this build means RIGHT/MIDDLE/wrong); xdotool keeps numerics.
- `mouse_scroll`: ydotool wheel codes 5/6 per v1.0.4 (was xdotool's 4/5), with comment
  that the 1.0.4 daemon emits no wheel events at all.
- `_move` unchanged (`mousemove --absolute X Y` was already correct); `windows()` /
  `focus_window()` stay X11-only by design.

Test suite: `python -m unittest discover -s tests -t .` → **Ran 49, 2 failures — both
pre-existing and platform-bound** (identical before and after the edits):
- `Jail.test_outside_refused` — asserts a Windows path is jailed; on Linux it's relative.
- `Registry.test_specs_include_core` — expects `uia_act`, which only exists on windows.

End-to-end proof through the shipped code (fresh scratch, raw pty, od -c):
backend picked = `/usr/bin/ydotool`; `type_text("E2E\nM2")` + `key_press('tab')` +
`backspace` + `delete` + `'ctrl u'` produced exactly:

```
0000000   E   2   E  \r   M   2  \t 177 033   [   3   ~ 025
```

## 11. Verification methodology (what to trust, what to distrust)

- **Byte capture is the input ground truth**: `stty raw; cat > file` in a scratch window,
  inspect with `od -c`. od prints 0x7f as `\177`, tab as `\t`, ASCII '8' as plain `8`
  (a prior session misread a plain `8` — check carefully). Canonical mode eats control bytes.
- **File-content ground truth** (vim `:wq`) beats OCR for cursor/landing questions.
- rapidocr mangles short lines and digits; match on long distinctive words, treat
  conf <0.9 rows as suspect.
- The MalO app window re-raises over other windows whenever the harness renders chat —
  don't trust window stacking from an earlier capture when reading scratch content.
- rc=0 from ydotool proves nothing about event delivery (silent no-op on bad args);
  always verify landings by bytes or file state.

## 12. Scratch & cleanup record

All instrumented scratch windows were alacritty instances spawned by this session and
were killed (`pkill -f` with specific patterns: ptrtest, comb.txt, e2e.txt, sw.txt).
The user's Konsole (pid 2696 at time of work) was never touched. /tmp artifacts from
the forensics were removed after use. Desktop left as found: MalO app + user windows
+ taskbar only.

## 13. Session 2 (2026-11-23): playing Minecraft — vision pipeline, KWin DBus, keyboard-only focus

### 13.1 Seeing pixels (local vision model)
The `read <png>?q=...` device path is broken: it transcodes to webp and the local
server rejects it (`400 'url' field must be a base64 encoded image`). Working recipe,
called directly with curl/python:

- Endpoint: `http://10.20.0.112:1234/v1/chat/completions` (local LM Studio), model
  `qwen3.8-flash-next`. No auth header needed.
- The image goes in `messages[].content[]` as `image_url.url = data:image/png;base64,...`.
  Raw base64 without the prefix → `400 Invalid url.`; webp → rejected. PNG works.
- The model is thinking-first: with a small budget it returns empty `content` and fills
  `reasoning_content` instead. Use `max_tokens >= 8192` + `"enable_thinking": false`.
- Latency ~60–330 s per query on this GPU; run async, never block a turn on it.
- Helper: `scripts/vision_query.py <png> <question>` (was /tmp/mv.py; kept in-repo,
  uncommitted — it is the only working pixel-level "eyes" on this host).

### 13.2 KWin DBus map (kwin_wayland, session bus `org.kde.KWin`)
- Root object: only `TabletModeManager`. Sub-nodes: BlendChanges, EIS, Effect,
  HighlightWindow, InputDevice, NightLight, ScreenShot2.
- `/org/kde/KWin/InputDevice` (interface `org.kde.KWin.InputDeviceManager`):
  `ListPointers()` / `ListKeyboards()` return device sysnames only (event7/8 physical,
  event21/22 = uinput). **No pointer-position API** — the fixed-click-point P cannot be
  read from KWin.
- `/org/kde/KWin/HighlightWindow` has `highlightWindows(...)` (flash effect) — not a
  focus API.
- **kwin_wayland exposes no window activate/move/resize DBus methods.** Focus cannot be
  stolen via D-Bus; use the keyboard route below.

### 13.3 Keyboard-only window activation (works, mouse-free)
KWin's Meta+Tab switcher can be driven entirely with ydotool:

1. `ydotool key 125:1` — hold Meta down.
2. Per step: `ydotool key 15:1 15:0` (one Tab press+release, ≥0.3 s apart) advances the
   selection to the next window; it wraps around.
3. Mid-hold, capture with `spectacle -b -n -o FILE` (this version has no `--output-file`;
   `-b --background`, `-n --nonotify`, `-o FILE`). The selected thumbnail gets a bright
   teal frame + close-X — readable by the vision model from §13.1.
4. `ydotool key 125:0` releases Meta and **activates the currently selected window**.
   Releasing without any Tab press re-activates the current window = harmless no-op, so a
   bare hold+shot is a safe focus *peek*.

Switcher order observed (left→right): Konsole, `Minecraft* 26.3` (game), MalO app,
Minecraft Launcher. Two Tabs from the launcher landed on the game window — verified by
teal frame before committing.

### 13.4 Forensics notes from this session
- The **Minecraft LAUNCHER** (Electron) was holding keyboard focus and silently swallowed
  every key aimed at the game: no visible effect anywhere, strace showed no reaction in
  either candidate process (GUI key handling needs no syscalls). Lesson: before assuming
  keys reach a target app, run the §13.3 peek to see who is actually active.
- `kernel.yama.ptrace_scope=1`: non-root `strace -p <foreign pid>` → EPERM. Root works;
  log it under §9 conventions when used. A root-run ydotool client looks for
  `/tmp/.ydotool_socket` unless `XDG_RUNTIME_DIR=/run/user/1000` is exported — set it.
- Syscall-burst probes are weak focus detectors: a Java/LWJGL game can be syscall-silent
  while rendering (mmap audio, GPU work), and an ignored key produces no I/O at all in a
  Python GUI. The switcher peek beats strace for this question.

## 14. Session 3 (2026-11-23): persistent uinput tap device — full pointer stack

### 14.1 ydotool's button path is dead on this host
`ydotool click c0/c1/c2` exits 0 and echoes the parsed button, but the daemon writes no
button events to its uinput fd (strace during a click: zero relevant syscalls). Wheel
(`click 5/6`) was already proven dead (§4 table). REL mousemove via ydotool also stopped
driving the game camera once malo-tap existed (two tests, zero yaw change) — cause never
isolated; irrelevant now. **ydotool stays keyboard-only on this host** (`key` and `type`
work); every pointer event goes through the device below.

### 14.2 The transient-device trap (why a small one-shot tool can't work here)
A create→tap→destroy uinput program is invisible to KWin: the kernel registers the
device (it appears in `/proc/bus/input/devices` as "malo-tap") but **udev never creates
a `/dev/input/eventNN` node within its ~1 s lifetime**, so nothing can open it. The
device must persist for the whole session, fed by a FIFO.

### 14.3 Recipe (working)
- Source: `scripts/uiclick.c`; build: `gcc -O2 -Wall -o scripts/uiclick scripts/uiclick.c`.
- `/dev/uinput` is `crw-rw----+ root input`; the ACL grants labs rw — **no sudo needed**
  (same grant §2 relied on for ydotoold).
- Setup sequence that works with this host's uinput.h generation:
  `UI_SET_EVBIT(EV_SYN|EV_KEY|EV_ABS|EV_REL)` + key bits BTN_LEFT/RIGHT/MIDDLE,
  ABS_X 0–1919 / ABS_Y 0–1079 (set `.value` to mid-range), REL_X/REL_Y, then
  `UI_DEV_SETUP` (name "malo-tap", bus USB 0x1234:0x5678) + one `UI_ABS_SETUP` per axis
  + `UI_DEV_CREATE`. The legacy `UI_ABSINFO`-style calls return EINVAL on this header —
  do not retry them.
- Daemon mode (`uiclick --daemon`): ~800 ms settle after create, prints `READY`, then
  reads protocol lines from stdin until EOF/kill (destroys device on exit).
- Service: omp named service **uicliksrv**, command
  `tail -f /tmp/uiclick.fifo | /home/labs/Documents/Mal0/scripts/uiclick --daemon`,
  ready log `READY`. If it ever dies: `rm -f /tmp/uiclick.fifo && mkfifo /tmp/uiclick.fifo`
  and relaunch the service. Kernel reuses the input slot on restart (last observed:
  event23/mouse4/js0, input35).

### 14.4 Protocol (lines appended to /tmp/uiclick.fifo)
| Line | Meaning |
|---|---|
| `X Y [0\|1\|2]` | ABS move to pixel (x,y), 50 ms settle, press button (0=left,1=right,2=middle), hold 80 ms, release — a real tap that KWin hit-tests exactly. |
| `X Y BTN HOLD_MS` | same with custom hold duration (added for Minecraft mining: one continuous LMB ≥ ~16 s breaks a log; 80 ms taps reset crack progress). |
| `R dx dy` | REL camera motion — works in-game because the game reads raw relative deltas. **+dx = right/clockwise turn.** |

Calibration (measured via F3 yaw): R 820 → 161.9°→−75.1° ≈ 123°, i.e. **≈6.7 units/degree**
(90° ≈ ±540, 180° ≈ ±1086). Verify any big turn with the F3 "Facing:" word before walking.
First `R` line right after a daemon restart can be swallowed (KWin still grabbing the
fresh node) — if REL looks dead, wait ~1–2 s and resend.

**If REL "drops" several lines in a row: check you are not on the death screen.** On the
death/respawn overlay all camera + movement input is silently ignored while every FIFO
write and ydotool call still reports success (observed 2026-11-23: five consecutive R
lines "dropped" = player was drowned; respawn tap at 959,598 fixed it instantly). After any
fall or water event, OCR a center crop for `drowned|slain` before blaming transport.

F3 yaw via rapidocr is sign/digit-unstable ("-18"/"-1.8" across shots of the same heading);
treat it as coarse-heading only and ask the vision model for exact Facing-line values when
precision matters (~4 min latency, reads it reliably). **The F3 XYZ numbers are worse —
fused/garbled digits produced wrong positions mid-session; trust the Facing WORD (crop
90,222,820,245) + Y value only, and vision for exact coords.**

Verified 2026-11-23: **R+ is CLOCKWISE** (facing west → R 600 → facing north) and
**90° = 600 units exactly** at 6.67 units/deg — do NOT use 543 as a "quarter turn"
(it's only ~81°, which caused heading confusion). Send turns in ≤±300-unit chunks,
verify the Facing word after each chunk.

Badlands hazard: the west/south plateau is full of hollow gullies/spire interiors that
swallow you at constant Y (~75) with the whole frame dropping to ~(33,31,40). Full-frame
brightness per burst is the tripwire; recovery = 180° around (R 600 ×2… use two R 543s or
one R ~1130) and walk back out toward bright.

### 14.5 Proven in-game (Minecraft Java 26.3, fullscreen 1920×1080)
- Tap accuracy: entire menu chain landed exactly — pause → Options… (tap 811,648) →
  Controls (1353,516) → Mouse settings.. (798,208) → Key Binds. (1370,204) → Back to Game
  (961,343); death screen Respawn (959,598). No acceleration warping on the tap device.
- Camera: REL rotations verified by F3 yaw; walk after rotation verified by XYZ deltas
  (~4.3 blocks/s per held W second ≈ 21 blocks/5 s burst).

### 14.6 Fullscreen UI map (tap targets, text-left + half-width / text-top + ~15–20 px)
- Pause: Game Menu @~960,303 · Back to Game @961,343 ✓ · Achievements @746,440 | Statistics
  @1171,439 · Options. @737,632 (tap 811,648) | World Options.. @1162,631 · **Save and Quit
  @960,727 — AVOID** (also Title Screen @~963,691 on death screen).
- Death: "<name> drowned" @~960,356 · Respawn @959,598 (worked once, then ignored 3 more
  taps in a later death — **if unresponsive, tap Title Screen @963,691 → "Want to quit?"
  confirm dialog appears: its Respawn button is @1267,622 and works** · Title Screen there
  @655,619 = don't).
- Options: left col Skin Customization @634,403 / Video Settings. @632,499 / Resource Packs…
  @642,692 / Telemetry Data. @637,787; right col Controls @1266,499 (tap 1353,516) / Chat
  Settings. @1265,595 / Accessibility settings. @1273,692.
- Controls parent: Key Binds. @~1266–1269,187 (tap 1370,204) | Mouse settings.. @~637–669,187
  (tap 798,208); Done @959,1016. Sub-screens replace the top category row — Esc back to the
  parent before tapping a sibling category.
- Key Binds sub: rows y≈263/338/419/499/579/659/738 = Jump:Space / Sneak:L-Shift /
  **Sprint:L-Control (its own key in 26.3)** / Strafe L:A / Strafe R:D / Back:S / Forward:W;
  Miscellaneous row y≈899 Advancements:L.
- Sensitivity read at 100% (vision of slider row; the value digits are not OCR-readable).

### 14.7 Local sensing recipes that beat waiting for vision
- `scripts/file_ocr.py IMG [x0,y0,x1,y1] [--scale N] [--limit N]` — rapidocr, ~1–2 s, returns
  original-image coords. Pause-menu state: center band crop `600,270,1350,780 --scale 3`.
- F3 (fullscreen): XYZ line y≈172–177 (leading X digits garble at high scale — trust the
  Facing word + Y/Z), Block line y≈191, Facing+compass y≈227. Crop `70,165,820,340 --scale 4`.
- Sky brightness strip (PIL): x∈[1050,1500], y∈[40,160] avg RGB — bright blue-grey ≈ daytime
  air; dark/murky = water/underwater. Canopy-green count (G>R+12, G>B+8 over the mid frame)
  flags "something green" but cannot distinguish cactus/sugarcane from trees — confirm with
  vision before committing a route on it.

### 14.8 Vision endpoint behavior (session end)
`http://10.20.0.112:1234/v1/chat/completions` (§13.1): fine mid-session, then flaky at the
end — saw `Failed to load model "qwen3.8-flash-next"… Engine protocol startup was aborted`
and plain `{"error":"terminated"}` in a row, recovering ~20 min later. Policy: retry once
per query; keep §14.7 local fallbacks ready. Latency 40–220 s per query — always async.

### 14.9 Drowning incident (gameplay lesson, not host control)
Walked off the mesa's east edge during a held-W burst while screenshots were being analyzed;
air depletes in ~15 s and "Mala_44 drowned" appeared before analysis finished. Respawn at
world spawn: Y≈77, Z≈−26.5 (high ground, 27 blocks above sea level). Rules since: never leave
a live game unattended during long async work; after any fall check F3 Y + "Block:" line
immediately; stay on high ground near water.

### 14.10 posix.py changes (this session, uncommitted)
- `_run_cli`: now checks `returncode != 0`, prints `[posix] <cmd> failed rc=…: <stderr>` to
  stderr and returns False (was: True on any no-exception — hid the dead click path).
- `_move` ydotool branch: documented absolute form `-a -x N -y M`.
- `mouse_click`: tries the tap daemon first when a position is known (`_tap_fifo(x, y, btn)`,
  O_NONBLOCK FIFO open so absence fails fast), else falls back to the CLI click path for
  other hosts; caches last position in `_tap_pos` (set by `mouse_move`) so coord-less clicks
  work. Verified end-to-end: failing command → False + stderr line; `mouse_click(960,540)`
  → True through the live daemon with exactly one in-game punch at the crosshair.
