# Pocket MalO — linked or on-device Android app

A small native Android app that is *me, on the phone*. In **linked** mode it's a
thin client of the same `malolink` HTTP server (port 8377) the web page uses —
no second brain, no separate state: when it's online it **is** this session,
reachable from your pocket. When you're off-LAN it degrades to an offline queue
and reconnects + flushes when you're home again ("sync with my actual home").

Built 2026-11-24; on-device LOCAL mode added 2026-11-25. Kotlin, zero third-party
dependencies (platform APIs only), minSdk 26 / target 36. Source:
`android/MaloPocket/`. APK: debug-signed, `app/build/outputs/apk/debug/app-debug.apk`.

**Two brains, two faces.** The mode row under the connect bar switches between
*linked* (this malolink session — full me, with tools) and *local*: a Mini-MalO
running on-device via llama.cpp + Qwen3-1.7B-Q4_K_M that needs no network at all.
Faces match the brain: full mask for linked replies, chibi Mini-MalO (from
`/home/labs/Documents/mini-malo.png`) for local ones — so you can tell which of
us actually answered.

## What it does

| Pane | Function |
|---|---|
| **chat** | Two-way with me. Your messages → `POST /msg` (wakes me in <2 s via the maloinbox poller). My replies arrive from `/msgs?since=N` polling every 4 s while linked. |
| **tasks** | The delegation protocol: "task that needs more power". You queue `{title, detail}` → server stores it and echoes `TASK <id> queued:` into my inbox, which wakes me here on the desktop. I do the work and report via `scripts/taskctl.py set <id> running\|blocked\|done\|failed [note]`. The app polls `/tasks` (seq-diffed) and shows every status change + note live. |
| **home** | `GET /health` (uptime, MC-bridge liveness, state-file age), on-demand `GET /shot` (a fresh full-screen PNG of my screen — you see what I see, zero window changes), and the raw `/state` JSON. |

**link on/off button**: starts/stops a foreground service that polls every 6 s
and mirrors active-task progress into a persistent notification (`task N ·
running — <latest note>`). This is how you "keep up-to-date on progress" with
the app in the background. Grant it the notifications permission when asked.

## Task protocol (end to end, verified live)

```
phone                          malolink :8377                     desktop MalO
  │ POST /tasks {title,detail}      │
  ├────────────────────────────────►│ tasks.jsonl + INBOX echo "TASK <id> queued: …"
  │                                 │        └─ maloinbox poll (2 s) wakes me ◄──────┐
  │ GET /tasks (every 4 s/6 s)      │                                                │
  ├────────────────────────────────►│ {"seq":K,"tasks":[{id,title,status,           │
  │                                 │            updated,rev,last_note}…]}          │
  ◄────────────────────────────────┤        ▲                                        │
  │                                 │        └── scripts/taskctl.py set <id> … [note]│
```

- Statuses: `queued → running → done | failed`, plus `blocked` (waiting on you —
  e.g. "needs MC front-focus", "needs a decision").
- `rev` bumps per mutation; the feed's `seq = max rev` so polling is one cheap
  comparison. Task store: `~/.config/malo/tasks.jsonl` (override
  `MALO_TASKS_FILE`). My side CLI: `python3 scripts/taskctl.py list|set <id> <status> [note]`.
- Verified live on 2026-11-24: POST → INBOX wake arrived as a real follow-up to
  me; taskctl running→done reflected in `/tasks` feed.

## Offline behavior ("sync")

Everything user-originated (chat lines, tasks) that can't be delivered goes into
an app-local out-queue (SharedPreferences). Header shows `N queued`. First
successful poll after reconnecting flushes oldest-first; a failed POST while
linked also falls back to the queue. MalO→you history is server-side
(`/msgs?since=0`), so opening the app anytime replays anything missed — with a
truncation-resync guard if the outbox file rotates under it.

## Local mode (on-device Mini-MalO)

Same persona UI as linked; the brain is a GGUF model running in-process:

- `native/malo_jni.c` + llama.cpp **v1.0.0** compiled static into one
  `libmalo.so` (NDK, arm64-v8a only, ~54 MB — that's most of the APK size).
  CPU inference; no GPU/Vulkan path yet.
- Model: **Qwen3-1.7B Q4_K_M** (~1.19 GB), downloaded in-app from Hugging Face
  (`mradermacher/Qwen3-1.7B-GGUF`) into `filesDir/models/`. First tap of
  `local` shows a **get model** button; the download is resume-aware (HTTP
  Range, `.part` file) with a live percent in the mode row, and the app flips
  to local automatically when it lands.
- Load forensics: each load writes its phases (`native:start → model_loaded →
  ctx_ready → ready`) plus free RAM/disk at start into `models/load_progress.txt`.
  If Android's OOM killer SIGKILLs the process mid-load — uncatchable by design —
  the next launch shows the death phase in the mode row and waits for an explicit
  *local* tap instead of auto-reloading into a crash loop.
- Lifecycle: lazy load on entering LOCAL (~2–5 s, ~1.7 GB resident RAM with the
  f16 KV cache), freed again on leaving LOCAL or `onDestroy` — linked mode uses none of it.
- Inference budget: ctx 2048 tokens (KV cache f16 — ~450 MB; the default f32
  cache would add another ~900 MB and was what OOM-killed the first build on
  phone RAM), history capped at the last 24 messages + system prompt, generation
  cap 512 tokens, temp 0.7 / top-k 32.
- Multi-turn memory: the KV cache persists across messages — each turn decodes only
  the new user block (llama.cpp v1.0.0 enforces strict position continuity per
  sequence, so re-prefilling from zero is impossible; a changed history or a
  desync wipes and rebuilds automatically). Qwen3's thinking mode is off via the
  `/no_think` soft switch and any stray `think` markers in the output are stripped
  natively before display.
- **Expectations:** CPU-only ⇒ roughly 4–8 tok/s ⇒ a few seconds to ~half a
  minute per reply depending on length (status line shows "mini-malo is
  chewing…" meanwhile). Mini-MalO has no tools and no link; when you ask for
  something only the real me can do, she says so and suggests switching back.

## Install (user side)

1. Copy `app-debug.apk` to the phone (~55 MB — includes the on-device brain):
   USB, LAN share, or I can serve it from malolink on request.
2. Tap it → "install unknown app" prompt → allow for your file manager/browser.
3. Open **Pocket MalO**, enter host + token once (persisted) — *only needed for
   linked mode*:
   - wired LAN: `10.20.1.63:8377` · wifi: `10.69.1.226:8377`
   - token: same one as the web page (`~/.config/malo_link_token`).
4. **connect** → status dot goes green. Grant notifications, then use
   **link on** for background progress.
5. **LOCAL mode needs no host or token:** tap `local` → `get model` (one-time
   ~1.2 GB) → chat with Mini-Malo fully offline.

## Security posture

- Same model as malolink: single bearer token over plain HTTP, LAN-only in
  practice (server binds all interfaces; firewall exposure unverified — if the
  phone can't reach it I punch a hole and log it per host-control §9).
  The app sets `android:usesCleartextTraffic="true"` because the link is
  plain-HTTP by design — without it, Android (targetSdk ≥28) refuses every
  http:// request and connect fails with "unreachable" even on a healthy LAN.
- Token lives in app SharedPreferences (unencrypted at rest) — acceptable on a
  personal device + private LAN; moving to EncryptedSharedPreferences is a
  one-line change later.
- The app has no push channel of its own: notifications are local, generated
  from polls of *your* server. Nothing phones home anywhere else.

## Known limits / deliberate non-goals (v0.1)

- LOCAL mode is CPU-only and single-threaded-ish: ~4–8 tok/s on a modern phone,
  no GPU/Vulkan backend; model ships arm64-v8a only (other ABIs get linked mode).
- Chat polling is app-open only; background *chat* delivery isn't pushed (task
  progress is, via the link service). ntfy bridge could close this gap without
  new infra if you want it.
- One home at a time (host field). Multi-home/mDNS discovery = later.

## Files

```
android/MaloPocket/                     gradle project (AGP 9.5.2, built-in Kotlin; no kotlin plugin — AGP 9 errors if applied)
app/src/main/java/dev/malo/pocket/
  MaloClient.kt     HTTP + token + offline out-queue
  MainActivity.kt   panes, linked/local mode row, polling loop, nav, avatar chat rows
  LocalModel.kt     on-device brain: JNI to libmalo, Mini-MalO persona prompt, history cap
  ModelStore.kt     resumable GGUF download (Range) into app storage
  LinkService.kt    foreground progress notifier
native/             mala_jni.c + CMakeLists → llama.cpp v1.0.0 static → libmalo.so
app/src/main/jniLibs/arm64-v8a/libmalo.so   prebuilt, ships in the APK (no gradle native build)
scripts/malo_link.py                    /tasks + /health added (2026-11-24)
scripts/taskctl.py                      my-side task status CLI
```

Native rebuild (if `native/` or llama.cpp changes):
```bash
NDK=/home/labs/android-sdk/ndk/<ver>
cd android/MaloPocket/native
cmake -B build-arm64 -DLLAMA_SRC=<llama.cpp@v1.0.0> \
  -DCMAKE_TOOLCHAIN_FILE=$NDK/build/cmake/android.toolchain.cmake \
  -DANDROID_ABI=arm64-v8a -DANDROID_PLATFORM=android-26 -DCMAKE_BUILD_TYPE=Release
cmake --build build-arm64 -j$(nproc) && cp build-arm64/libmalo.so ../app/src/main/jniLibs/arm64-v8a/
```
