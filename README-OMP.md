# MalO with the OMP backend — setup guide

MalO runs agent turns through a supervised **worker** process. Two backends exist,
chosen by `"backend"` in your data-dir `config.json` (default dir: `$MALO_DATA` or
`~/MalOAvatar`):

| `"backend"` | Worker child | Needs |
|---|---|---|
| `""` (legacy) | `python -m malo.worker` → node bridge → Letta server on ws://127.0.0.1:4500 | node + `npm install` **and** a running Letta (`pip install -U letta-ai`) |
| `"omp"` (recommended) | `omp --mode rpc-ui`, JSONL RPC over stdio, adapted by `malo/core/ompworker.py` | only the `omp` binary — no node bridge, no Letta |

**The one rule: set up OMP with your preferred provider *first*.** MalO's worker spawns
plain `omp --mode rpc-ui`; it inherits OMP's own profile/settings for provider, model
and credentials. MalO never stores or forwards API keys — if OMP can't reach a model on
its own, MalO's turns will fail too (the error is surfaced in the UI and log).

Order of operations: **install OMP → configure your provider in OMP → verify with one
shot → point MalO at it → `./start.sh`.** (`./install.sh` automates everything except
step 2 — that's yours.)

## 1. Install OMP

```sh
curl -fsSL https://omp.sh/install | sh        # prebuilt binary, sha256-verified
omp --version                                  # e.g. "omp v19.0.0"
```

- Installs to `~/.local/bin/omp` (override with `PI_INSTALL_DIR`). Make sure that dir is
  on your login PATH — if a desktop-launched `start.sh` can't find it, set
  `"omp_bin": "/home/<you>/.local/bin/omp"` in MalO's config.json.
- The binary **self-updates** with delta patches; pin a release instead with
  `curl -fsSL https://omp.sh/install | sh -s -- --ref v19.0.0` (source builds: add
  `--source`, repo is [can1357/oh-my-pi](https://github.com/can1357/oh-my-pi)).

## 2. Configure your preferred provider in OMP

OMP's model/provider definitions live in **`~/.omp/agent/models.yml`**:

```yaml
providers:
  my-local-box:                       # any name you like
    baseUrl: http://127.0.0.1:1234/v1   # any OpenAI-compatible endpoint (llama.cpp, vLLM, LM Studio...)
    api: openai-completions
    apiKey: local                     # anything non-empty for local servers; a real key for cloud
    models:
      - id: qwen/qwen3.8-27b
```

- **Cloud providers** (OpenAI, Anthropic, ...): the API key defaults to your shell's
  env var (`OPENAI_API_KEY` etc.) or `--api-key`. Putting it in this file is more
  robust for a GUI-launched app than relying on exported env.
- **Model selection**: models are addressed as `provider/model-id`, e.g.
  `omp --model my-local-box/qwen/qwen3.8-27b` (fuzzy names like "opus" also work).
- **Per-run overlays / profiles**: extra settings via repeatable `--config <file.yml>`;
  fully isolated auth/sessions/settings with `omp --profile work --alias omp-work`.
  MalO can target a profile too — see below.
- You can also just run bare `omp` and set things up interactively in the TUI.

**Verify before launching MalO** (non-interactive one-shot; should print your model's
reply and exit 0):

```sh
omp -p "Reply with exactly: OK"
```

## 3. Point MalO at OMP

In `~/MalOAvatar/config.json`:

```json
{
  "backend": "omp",
  "omp_bin": "",        // "" = omp on PATH; or absolute path if your login PATH lacks ~/.local/bin
  "omp_model": "",      // e.g. "my-local-box/qwen/qwen3.8-27b" ("" = OMP's default model)
  "omp_args": [],       // extra raw CLI args, e.g. ["--profile","work"] or ["--thinking","high"]
  "omp_session": ""     // runtime-managed — leave alone; holds the last session file for resume
}
```

Notes:

- MalO's own `provider` / `base_url` / `model` fields are **ignored** when
  `"backend": "omp"` — OMP uses its provider setup from step 2. (They still matter to
  the legacy Letta path.)
- Env vars you export do reach the worker child, but for a desktop-launched app prefer
  keys in `models.yml`.
- Then just run `./start.sh`. GUI turns and broker jobs both go through OMP.

## What happens at runtime (so surprises read as design)

- **Approval mapping** — MalO's `"confirm"` drives OMP's approval mode per spawn:
  confirm on → `--approval-mode write` (reads/writes auto, execs/approvals prompt in
  your normal MalO dialog); confirm off → `yolo`. Changing it mid-run respawns the
  worker synchronously; turns simply wait.
- **Session continuity** — after ready, OMP's session file (under
  `~/.omp/agent/sessions/<workspace-slug>/*.jsonl`) is persisted into `"omp_session"`
  and resumed via `switch_session` on every respawn or restart. A stale pointer
  auto-falls-back to a fresh session (logged), never wedges.
- **Model pin** — a resumed session comes back on the model it last used, which
  outranks both `--model` and OMP's role default; set `"omp_model"`
  (`"provider/model-id"`) to carry your choice into the resume instead of fighting
  the pin afterwards. If the pinned id is no longer served (model deleted upstream),
  the first turn fails with `model_not_found`, then MalO switches to an id the server
  lists in its own error and logs it — resend that one prompt.
- **Persona** — MalO's `persona.md` is synced to `<workspace>/.omp/AGENTS.md` before
  each spawn; OMP auto-loads it as project context for every turn.
- **Host tools** — after ready, MalO mounts its registry tools (screen capture/OCR,
  vision, memory, MCP servers, ...) via `set_host_tools`, skipping names that collide
  with OMP builtins (`bash`/`read`/`write`/`edit` stay OMP's own). When the model calls
  one of yours it runs through MalO's registry exactly as before (timeout + truncated
  JSON result back to the model, errors flagged).
- **Streaming** — thinking and text arrive per frame into the MalO UI; a turn ends on
  OMP's `prompt_result` (completed/aborted/error) and shows as your normal turn.

## Troubleshooting

| Symptom | Where / what |
|---|---|
| Turn fails, provider/auth error text in the ERROR box | It's OMP's own message — fix step 2 (key/baseUrl/model), restart MalO. Worker lines land in `~/MalOAvatar/malo.log` (`omp <cmd> failed: ...`) |
| Startup prints `omp one-shot check failed` | Same root cause as above, caught earlier: OMP can't reach its model at launch. Start the model server (LM Studio app, or `lms server start`) or fix step 2, then re-run `./start.sh`. The app still launches; every turn will fail until it's fixed. `--skip-omp-check` bypasses during debugging |
| `worker spawn: FileNotFoundError` at startup | start.sh's PATH lacks `omp` → set `"omp_bin"` to the absolute path |
| `omp resume failed (...), new session` in log | saved session file moved/invalid — expected self-heal, conversation starts fresh |
| `400 Invalid model identifier "..." ... code=model_not_found` on every turn | the session's pinned model is not served by that host (deleted/renamed upstream, or a stale id in `models.yml`). MalO switches to a served id after the first failure and logs `omp model repair:`; pin a real one with `"omp_model"` to avoid the lost turn. Check what the host serves: `curl -s <baseUrl>/models` |
| Log shows `omp set_host_tools failed: RPC host tool "x" conflicts` | an OMP builtin took a MalO tool name. Only that tool is dropped now (the rest still mount); rename the registry spec in `malo/tools/registry.py` if you need it back |
| No approval dialog for execs you'd expect | confirm off (yolo) is intentional; or the model used an OMP builtin that write-mode auto-approves |
| Legacy Letta backend instead | `"backend": ""` requires node bridge + a running letta server (`pip install -U letta-ai`, port 4500). `install.sh` sets `backend: "omp"` for you if the key is absent, and never overwrites an explicit value |

Full Linux dependency matrix (capture, OCR, input injection, MCP servers, ...):
[docs/REQUIREMENTS-LINUX.md](docs/REQUIREMENTS-LINUX.md).
