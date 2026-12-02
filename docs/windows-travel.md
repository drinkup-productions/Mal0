# MaloLink on the Windows box (100.89.128.2)

Files installed here on 2026-12-01 (verified: sha256 matches the Linux repo):

```
MalO-Travel/
  malo_link.py      — LAN comms/travel server (stdlib only)
  malo_bundle.py    — pack/verify/push/pull MALO-BUNDLE v1
  malo_travel.py    — vacate / come-home / receive / status
  malo_install.ps1  — PowerShell installer for ~/.malo (idempotent)
  malo_install.sh   — POSIX installer (for reference)
```

## Start MaloLink here

```powershell
cd ~\Documents\MalO-Travel
python malo_link.py
```

First run prints `NEW_TOKEN=<token>` once and stores it at
`~/.config/malo_link_token`. Keep that token private: it is the only
credential in the travel flow and is never bundled (MALO-BUNDLE ships
identity only, never secrets).

## Boundaries

- Binds `0.0.0.0:8377` (env `MALO_LINK_PORT`). The Tailnet reaches it;
  keep it on the trusted network, never open it to the internet.
- The server writes to `~/.malo/data` (inbox/outbox/state; env
  `MALO_DATA`), `~/.malo/staging` (bundle staging; env `MALO_STAGING`)
  and `~/.malo/lease.json`. It never writes to the app's own dirs.
- `malo_link.py` uses `spectacle` for /shot (Linux-only); on Windows
  the endpoint returns 404, everything else works.

## Travel flow (run from the Linux box or from this one)

1. Pack: `python malo_bundle.py pack --out ~/.malo/travel`
2. Push to the LAN: `python malo_bundle.py push --dir ~/.malo/travel --url http://192.168.1.100:8377 --token <dest token>`
3. On the destination: `python malo_travel.py receive --to <target>` — unpack + claim wake.

The FULL migration (vacate/come-home) is a deliberate action and is NOT
run automatically. When Chugs approves the actual migration, the flow is
`vacate --to HOST:PORT` -> receive on the destination -> come-home back.
