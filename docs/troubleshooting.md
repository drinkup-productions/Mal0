# Troubleshooting guide

How to fix MalO's moving parts when something breaks. Read this before restarting
anything — the failure modes are listed in priority order. Every file in this
list is safe to inspect; edit only with a backup copy in the same directory.

## Quick triage

```bash
# brain alive?   (default = strata-local, port 8080)
curl -s -m 2 -o /dev/null -w "%{http_code} " http://127.0.0.1:8080/v1/models
# phone bridge alive?
curl -s -m 2 -o /dev/null -w "%{http_code} " http://127.0.0.1:8377/health
# app + worker
ps -eo pid,cmd | grep -E "malo --broker|rpc-ui" | grep -v grep
# watchdog timer (every minute; silent steady-state)
systemctl --user status malo-brain-watchdog.timer
# backup timer (03:30 nightly)
systemctl --user status malo-backup.timer
```

## Watchdog — `scripts/malo_brain_watchdog.py`

Keeps the brain on strata-local and rewrites `~/.omp/agent/config.yml`'s
`modelRoles` default when the brain goes down/up.

- **Symptom: brain stuck on the wrong model.** The file uses a single-line flow
  mapping (`modelRoles: { default: X }`), not a `default:` line. The script
  regex handles both — if a fix you make "doesn't take", check the regex, then
  that the file wasn't rewritten by the app itself.
- **Symptom: worker restarted without your asking.** The watchdog owns that —
  it pkills the omp rpc-ui worker on failover. Do NOT pkill the worker yourself
  (kills the live session). Watch the log: `~/MalOAvatar/brain-watchdog.log`.
- **Symptom: timer not firing.** Check
  `systemctl --user status malo-brain-watchdog.timer`. Re-enable with
  `systemctl --user enable --now malo-brain-watchdog.timer`.
- **Safety:** this script only rewrites the `default` key in config.yml. Never
  touches models.yml.

## Backups — `scripts/malo_backup.py`

- `snapshot [--tag NAME] [--prune N]` — create + verify + keep newest N.
- `list` / `verify [NAME]` — re-hash a snapshot.
- `restore NAME --to DIR` — extract to scratch, never touches live files.
  Full restore is a human decision — never automate it.
- Nightly: `malo-backup.timer` fires 03:30 (Persistent=true). Check it:
  `systemctl --user status malo-backup.timer`.
- Backups live in `~/MalOBackups/`. An .git that was broken (stale pointer,
  mangled refs) was preserved at
  `~/MalOBackups/malo-20261201-git-broken-local.git` — do not delete.
- `identity/epoch.txt` — anti-rollback alarm, touched nightly; leave uncommitted.

## LoRA training — `scripts/lora_train.py`

- **State:** crashed at step 318/430 (host freeze ~08:44, GPU reset). Epoch-1
  checkpoint survives at `~/MalOAvatar/lora/adapter/checkpoint-215/`
  (usable standalone: weights + config + optimizer + scheduler + RNG + state).
- **Resume:** `python scripts/lora_train.py --resume ~/MalOAvatar/lora/adapter/checkpoint-215 --epochs 2`
  (CPU; 3080 is held by strata — GPU runs need Chugs's explicit go-ahead;
  `--device cuda` exists but does nothing until the GPU is free).
- **Verify it's alive:** log `~/MalOAvatar/lora/train-resume.log` — expect a
  progress bar advancing and `resuming from` line. Kill by `kill <pid>`.
- **Checkpoints:** `checkpoint-215/` (epoch 1) and step-430 final. Saves are per
  epoch; the root `adapter/` dir intentionally carries no root safetensors
  (export defaults to the newest checkpoint).
- **Data:** `~/MalOAvatar/lora/train.jsonl` (1713 samples, OpenAI messages format,
  assistant_only_loss). Base model: `~/MalOAvatar/lora/base/Qwen3-1.7B`.
- **Symptom: resume fails with checkpoint error** — check the checkpoint has
  `optimizer.pt`, `rng_state.pth`, `scheduler.pt`, `trainer_state.json`. If any
  is missing, training from scratch is the alternative (loses epoch-1 progress).

## LoRA export — `scripts/lora_export.sh`

- Default: newest `checkpoint-*` in `~/MalOAvatar/lora/adapter`; falls back to
  root (if it has safetensors). Pass an explicit adapter dir as `$1`.
- **Symptom: "no adapter_model.safetensors in $ADAPTER"** — the run didn't
  finish. Either resume training, or point at a checkpoint dir
  (`lora_export.sh ~/MalOAvatar/lora/adapter/checkpoint-215`).
- Output: `~/MalOAvatar/lora/adapter/malo-lora.gguf` (what `malo_bundle.py`
  carries). `malo_bundle.py stage` then carries it into the phone bundle.

## Phone bridge — `scripts/malo_link.py` + `malo_link.py` service

- Port 8377, token-auth at `~/.config/malo_link_token`. `GET /health` → 401
  without token (expected) / 200 with token.
- **Symptom: 8377 answers or dies** — start with
  `nohup ~/Documents/Mal0/.venv/bin/python scripts/malo_link.py >/dev/null 2>&1 &`
  (nohup survives app quit/restart; `start.sh` also respawns it).
- **Symptom: app sees no replies** — check outbox:
  `tail -5 /tmp/malo_outbox.txt` — MalO appends one line per user-facing message.

## Bundle — `scripts/malo_bundle.py`

- `pack --out DIR [--no-sessions]` → `verify DIR` → `unpack --from DIR --to TARGET`.
  Push/pull over the LAN via malo_link. Contains identity + memory ONLY — never
  tokens; secrets are never bundled.
- **Symptom: sha mismatch on pull** — verification fails; re-pack on the source.
- **Path:** SOURCES list in the script's header; gguf at
  `~/MalOAvatar/lora/adapter/malo-lora.gguf` (added once training completes).

## Avatar rig — `malo/ui/tk/avatar.py`

- Mood-driven idle (energy → breath rate + bob amp; warmth → lean amp;
  restlessness → gap scaling; energy < 0.55 → ear droop). `_mood()` cached ~2s,
  never throws (default 0.6/0.5/0.35).
- **Symptom: avatar frozen** — read `~/MalOAvatar/avatar_presence.json` if it
  exists; the rig is tolerant (defaults out) so a stale file is not a crash.
- **Symptom: stutter** — breathing phase `br_ph` integrates continuously;
  do not restart the app mid-run (it kills mood state); restart only after
  training completes.

## App restart flow

`malo --broker` is the sole app process; the omp worker respawns beneath it.
`malo_link.py` (nohup) and the strata launch chain are NOT part of the app and
survive the restart. Watchdog timer survives. If the app dies, restart via
`start.sh` (or the app's normal launch) — never by pkill alone.

## Common dead ends

- Mac fleet (`m3-ultra-mac-studio`): LAN-only inference, no SSH / Remote Login.
  The watchdog will fail over to it on a strata outage — ara/Chugs has skipped
  the Mac; do not make this the new default.
- `.git` was re-restored from the 03:30 backup after a stale-pointer/mangled-refs
  failure; the broken copy was preserved, do not delete.
- GPU: strata (inkling) holds ~14 GB of the 3080; anything needing the GPU
  (training, ComfyUI) must wait for Chugs's explicit GPU-free go-ahead.
