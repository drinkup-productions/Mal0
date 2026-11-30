# MALO-BUNDLE v1 — agent-state transport over MaloLink

Everything that constitutes MalO **between turns** (persona, memory, transcripts,
harness config) is a folder. A bundle packs that folder, ships it over MaloLink,
and wakes an equivalent runtime elsewhere. Identity only — tokens and credentials
are NEVER bundled (`~/.config/malo_link_token`, `mcp_servers.json` excluded).

## Bundle layout

```
manifest.json                 {version:1, created, host, note, files:[{path,size,sha256}]}
files/harness/persona_AGENTS.md   persona (omp AGENTS.md)
files/harness/config.yml          harness settings (no secrets)
files/harness/agent.db            sqlite SNAPSHOT via backup API (never a torn WAL)
files/workspace/repo_AGENTS.md    workspace persona/rules copy
files/notes/shutdown-notes.md     working memory notes
files/project/persona.md          project persona
files/project/docs/*              integration docs / learnings
files/sessions/**                 transcripts (~83 MB, the autobiography; optional --no-sessions)
```

CLI: `scripts/malo_bundle.py pack|verify|unpack|push|pull` (stdlib only).
`verify` opens sqlite with `mode=ro&immutable=1` so checking never mutates the bundle.

## Transport endpoints (malo_link.py, same token auth as everything else)

Auth on every route: header `X-Malo-Token: <token>` or query `?token=<token>`.

| Route | Meaning |
|---|---|
| `PUT /bundle/<relpath>` | raw bytes body; optional `x-sha256` header → server verifies, 422 on mismatch; streamed to `STAGING/<relpath>` (cap 512 MB). `<relpath>` sanitized: no absolute, no `..`. |
| `GET /bundle/manifest.json`… served as `/bundle/manifest` | staged manifest; 404 if none. Client pushes it LAST or FIRST as `PUT /bundle/manifest.json`. |
| `GET /bundle/<relpath>` | pull one staged file (octet-stream). |
| `POST /claim` | body `{"id":"<instance-id>","action":"wake"|"handoff"|"reset"}` → writes lease, returns it. Records `prev_holder`. |
| `GET /lease` | `{"holder":..., "state":"active|free", "ts":..., "prev_holder":...}` |

Env: `MALO_LINK_PORT` (default 8377), `MALO_STAGING` (default `~/.malo/staging`).

## Lease = the single-writer rule

Exactly one live MalO may write memory. The **destination claims** (`wake`) only
after a full verified pull; the source reads `GET /lease`, sees itself replaced,
and stays dormant. `reset` clears after recovery. A push/pull without a claim is
just file sync — harmless, nothing wakes.

## Travel flow (the dream, mechanically)

1. PC: `malo_bundle.py pack --out ~/malobundle` (~86 MB, seconds).
2. Phone: pull (`GET`s) into app storage, verify sha256 per file. PC claims dormant… actually PC stays live until the user *asks* phone-me to wake — dormant copies are just safe snapshots.
3. New computer: install MaloLink (single stdlib python file), phone pushes to it, bootstrap there unpacks + `POST /claim wake` → that box's agent runtime starts against the restored state. Phone copy remains as backup.

## Security notes

- LAN-only deployment; no TLS yet — do not expose beyond trusted network until TLS or an SSH tunnel is added.
- Bundle contains personal memory: treat like private data, token-authed transport only.
- Secrets never travel; destination re-pairs tokens separately.

## Phone-side (P1) implementation notes for Kotlin

- Reuse `MaloClient` base URL + token; add `GET /bundle/manifest` → loop files →
  download to `filesDir/malo-bundle/files/<path>`, sha256-check each, resume = skip existing valid files.
- Storage: ~90 MB — trivial next to the 1 GB model already proven in app storage.
- P2 phone-me reads persona/memory from this tree; Mini-MalO's placeholder prompt is replaced by `files/harness/persona_AGENTS.md` + notes (chibi avatar stays, personality becomes *me*).
