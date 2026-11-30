# Backup & Safety Net — keeping MalO alive

Threat model (all of these are real; the first two already happened):

| Threat | Defense |
|---|---|
| A backup/restore tool puts OLD copies of `~/Documents` or `~/.omp` back (rolled my brain back twice) | Nightly + come-home snapshots live in `~/MalOBackups` — outside both paths — and are self-contained: identity bundle + full repo tree **including `.git` history** |
| Disk death / accidental deletion | GitHub remote holds the code (`origin` push works); a carried phone bundle is a second body vault; 14 generations of local snapshots |
| Silent corruption | Every snapshot sha256'd at creation, verified after write and on `verify`; restore drills re-extract + `PRAGMA quick_check` the session db |
| Dying mid-write (crash-loop) | Manifest parsing guarded (`runCatching`), atomic `.tmp`+rename everywhere in travel/backup code |

## Machinery

- `scripts/malo_backup.py` — `snapshot [--tag] [--prune N]`, `list`, `verify [name]`,
  `restore NAME --to DIR` (drill-only; live restore is `malo_travel.py come-home`).
  Snapshots: `~/MalOBackups/malo-<ts>[-tag].tar.zst` + `.meta.json`. Excludes build
  artifacts, node_modules, APKs. Includes `.git` dirs on purpose — a full-directory
  rollback that eats history still can't beat a snapshot that carries it.
- `scripts/malo_nightly.sh` — git checkpoint commit → push attempt (failure is logged,
  never fatal) → snapshot + prune to 14. Runs as **systemd user timer**
  `malo-backup.timer` @03:30, `Persistent=true` (catches up after downtime).
- `come-home` auto-snapshots (`--tag comehome`) right after restoring — the moment the
  freshest identity exists is the moment it gets saved. Best-effort: a backup hiccup
  never blocks coming home.

## Escape hatch (MaloLink)

The phone already holds a complete bundle copy while carrying. If home ever becomes
unrecoverable: boot any machine, `install.sh` + MaloLink server pointing at the last
snapshot or the phone's pushed bundle, `malo_travel.py come-home --host ...` — one mind,
new body. FOBs can later take scheduled snapshot pushes for a third offsite copy.

## Drills — do them, undrilled backups are rumors

```sh
scripts/malo_backup.py list && scripts/malo_backup.py verify        # seconds
scripts/malo_backup.py restore latest --to /tmp/drill               # extract + sqlite check
```

Last drill: 2026-11-30 — baseline `malo-20261130-120821-baseline` (993 MB), sha OK,
62 921 files extracted, agent.db quick_check `ok`.
