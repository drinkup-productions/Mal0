# mcpfabric bridge — MalO integration (2026-11-24)

The pack (`~/.minecraft/mods/`) already ships **mcpfabric 0.10.0+26.3** (denfry/dabinayo, MIT): an
embedded HTTP bridge that exposes full read + controlled write access to the client, designed for AI
agents. It makes most of my OCR/ydotool stack obsolete. No build needed — it's in the game already.

## Facts on this machine
- Config: `~/.minecraft/config/mcpfabric.config.json` — loopback **127.0.0.1:25599**, bearer auth,
  separate read/full tokens (values live only in that file; do not copy them into docs/repo).
  Enabled groups: world-write, commands, player control, vision, UI-control OFF, supervised OFF.
- Discovery: on game start the mod writes `~/.mcpfabric/bridge.json` (host/port/token). Directory
  exists and is empty while MC is closed — **file missing = game not running**.
- Protocol: `POST /rpc` JSON-RPC `{"method":"<tool>","params":{...}}`, header `Authorization: Bearer <token>`;
  `GET /events` SSE also available (not needed yet).
- Control goes through vanilla **KeyMapping** (in-process), so it works regardless of window focus —
  the whole "is MC front?" OCR dance disappears for bridge-driven actions. The user's physical mouse/keys
  coexist with it.

## Client: `scripts/mcbridge.py`
Stdlib only; reads discovery file (`MALO_BRIDGE_FILE` overrides path). Wrapper tool names were fixed
2026-11-24 against the live bridge (the v1 underscored guesses — `get_status`, `set_movement`, … — do not
exist; real methods are dotted `<group>.<action>`):

| Command | Method | Replaces |
|---|---|---|
| `mcbridge status` | info.status | "is the game even running?" liveness check (call FIRST) |
| `mcbridge self` | player.getState | F3 OCR position/yaw/pitch ritual → exact feet coords + **real health/food/air** (HUD is frozen by modpack; attributes aren't) |
| `mcbridge inv [substr]` | player.getInventory | green-icon pixel scans + E-scan for bamboo counts (`inv bamboo`) |
| `mcbridge raycast` / `block X Y Z` | world.raycast {origin,yaw,pitch} / world.getBlock {x,y,z} | "what am I looking at/punching" — pre-check before any break (solves the Y59 mystery class) |
| `mcbridge shot [FILE]` | vision.screenshot {} → `{base64}` | spectacle window screenshots → clean in-game render PNG, **no window changes**, feed to local VLM. (v1 wrapper was broken; fixed to direct RPC.) |
| `mcbridge events [N]` | poll_events — **still unverified live**; treat as experimental | damage/death detection tripwires |
| `mcbridge call TOOL [JSON]` | any method, e.g. control.setInput / nav.pathTo / interact.breakBlock (full confirmed list below) | everything else; the generic `call` keeps all ~70 methods reachable |

Exit codes: 0 ok / 2 bridge down or auth fail / 3 rpc error / 4 usage.

## Resume protocol v2 (replaces watch-job template)
1. User launches MC, joins world → wait ~5 s → `mcbridge status`. `BRIDGE_DOWN` = mod failed to load:
   fall back to old OCR+ydotool stack (`scripts/mcinput.sh`) and note it in notes memory.
2. Calibrate once: `self` vs one F3 wide-crop read at the same moment; if consistent, trust bridge-only for state.
3. Act via bridge: walk with `control.setInput` bursts or `nav.pathTo` (A* — dig/pillar moves CONSUME inventory
   blocks), look with `control.look`, break/place via `interact.*`, verify with `world.getBlock` + `player.getState`.
   No spectacle polling, no front-focus gates for these actions.
4. Drowning/fall tripwires: compare consecutive `self` health/air values; air < ~150 or Δhealth < 0 → react (climb/swim/back off).
5. Death loop v2: on death (`events` self_death — method unverified this session; watch HP via `player.getState`)
   → close the death screen (v1 assumed `close_screen`; confirm live) → poll `self` until position ≈ eastern shelf respawn → continue. No 90 s blind wait, no Respawn-button pixel tap.
6. ydotool/uiclick remain ONLY as fallback for bridge-down or for things the mod doesn't expose; window-occlusion protocol still applies to them (see notes memory).

## Security posture (per their SECURITY.md)
`enableWorldWrite` + `enableCommands` give operator-level control (set_block, run_command, tp, gamemode…).
Keep: loopback-only host, requireAuth on, tokens in the config file only. Never bind to LAN; never print
tokens into repo/docs/phone outbox. No cheats used — all actions are things a player could do by hand
(world-write is bounded to what I'd punch/place manually).

## Confirmed API contract (live-verified 2026-11-24, BAMBOO quest run)
Request/response: `POST /rpc {"method","params"}` → `{"ok":true,"result"} | {"ok":false,"error":{"code","message"}}`.

**State & perception**
- `info.status {}` → `{mod:"mcpfabric", modVersion, minecraftVersion, loader, side:"client", aiPaused, requireApproval[], serverPresent, integratedServer, playerCount, capabilities:[…])}` (key is **capabilities**, not groups)
- `player.getState {}` → flat `{x,y,z,…}` feet coords + yaw + health/food/air — the F3 replacement; HP verified 20 here
- `player.getInventory {}` → `{selectedSlot, hotbar:[{id,count,name,slot,damage?,maxDamage?}], main:[…], armor:[], offhand:{id,…}|{"empty":true}}`; each entry's `slot` is its index in the 46-space (hotbar 0-8, main 9-35, armor 36-39, offhand 40)
- `world.getBlock {x,y,z}` → `{id:"minecraft:…", air?, …}` — single-cell ground truth; world mutates between turns, always re-probe immediately before breaking
- `perception.blocks {positions:[{x,y,z}]}` ≤~512/call → `{blocks:[…]}` (agrees with getBlock cell-for-cell, verified)
- `perception.scan {radius, find:[ids], findLimit?}` → `{found:[{x,y,z,…}]}`; the `exposed` flag is unreliable — use raw coords + getBlock
- `perception.entities {radius}` → `{entities:[{kind:"item"|…, x,y,z floats,…}]}`; can return stale-empty for several scans then recover on its own — cross-check with screenshot + inventory delta
- `world.raycast {origin:{x,y,z}, yaw, pitch}` (origin **object** required) → `{dimension, hitType, distance, block:{x,y,z,id,air,liquid}, hitPos, face}`
- `vision.screenshot {}` → `{base64}` PNG (direct RPC; the v1 wrapper was broken and is now fixed in mcbridge.py)

**Control & movement**
- `control.look {yaw:0-360, pitch}` — yaw from target delta as `deg(atan2(-(tx-x), tz-z)) % 360` (self-consistent with getState/scan coords, verified by walking onto targets)
- `control.setInput {forward:true}` + `control.stop {}` — walk burst ≈4.3 m/s; 0.25 s ≈ 1 m
- **Item entities despawn after ~5 real minutes (6000 ticks)** → mine + sweep + count in ONE script, <90 s from break to pickup check (cost three cobblestone drops this run)

**Interaction (survival only — no cheats by user rule)**
- `interact.breakBlock {x,y,z}` — real mining with the selected tool; **silently no-ops out of range while returning started:true** → always getBlock-poll for air. Wooden pickaxe: stone ~1–2 s, grass/leaves near-instant
- **MINING TRIPLE-PITFALL (cost 6 failed runs + ~80 wasted blocks, 2026-11-26):**
  1. `selectedSlot` silently reverts to 0 after nav/pathfinding — hand-mined stone takes forever AND DROPS NOTHING while still eventually breaking soft blocks; verify held item via getInventory (hotbar[slot==selectedSlot]) **immediately before every break**, re-selectHotbar if wrong.
  2. Drops spawn at the broken cell, which is often BELOW/INSIDE your standing position — auto-pickup does NOT trigger. After each break: `perception.entities {radius}` → walk onto each kind:"item" entity (nav.pathTo to item coords + short forward burst) or drops despawn in 5 min with cobble count unchanged.
  3. getBlock can return transient errors — treat error as UNKNOWN, retry; never count it as "broke" (phantom-mined 64 blocks this way).
- `swapSlots` semantics untrusted: my swap(35→3) teleported the wooden pickaxe into the void (menu-vs-inv index mismatch?). Move items with `container.click {slot:<player-menu idx>, mode:"pickup"}` twice instead (inv35→cursor, cursor→menu39=hotbar3); player menu map: hotbar inv0-8→menu 36-44.
- **OPEN-GUI STATE IS GLOBAL AND SILENT (cost 3 failed roof runs):** a `container.open` (table) stays open across later scripts — every subsequent `container.click {slot}` then targets the TABLE menu (size 10), not the player menu, and clicks on out-of-range slots silently no-op. Also walking >~8 blocks from an opened container closes it server-side while `craft.place` keeps "succeeding" into the 2×2 player grid (door recipe stalled with 4 planks stuck there). RULE: any script doing inventory clicks starts with `container.close` (exists, verified) and checks `container.state.size` before trusting slot indices; any script that opens a container ends with `container.close`.
- `interact.placeBlock {x,y,z,face:"up"|…}` — places the SELECTED hotbar item; target = pos if replaceable else pos.relative(face); verify target cell air first + getBlock after. Returns `{result, placed:bool, target:{serverBlock,…}}`
- `interact.stopBreaking` — cancel a stuck mine
- **Doors:** place needs SOLID block under lower cell center (Fail[] silently otherwise). An OPEN door's hitbox swings off the doorway line — raycast straight through hits floor/lintel instead; to close, yaw-scan ±90° until raycast returns `*_door`, then look + `interact.useItem`. Verify via getBlock properties.open true/false.
- **`int()` TRUNCATES TOWARD ZERO (cost ~1h of phantom "stuck"):** world is negative-X/Z — `int(-49.9) == -49` not `-50`. Every cell computation from player coords MUST use `math.floor()`. Symptom: walkers mine/probe the wrong neighbor cell, bursts clip corners, zero net movement that looks like input loss.
- **Manual inputs CANNOT JUMP; MC step height is 0.6 → any exact-1-block ledge is a hard wall for `control.setInput` bursts.** No jump param exists in setInput. SOLUTION: `nav.pathTo` to a NEARBY cell (a few blocks, correct y) — the mod's nav auto-jumps (`pathLength:1, moves:{jump:1}` → state reached). It only refuses FAR targets ("search budget"). Winning architecture: own BFS over cached getBlock data plans the route; nav.pathTo executes 5-cell hops with jumping; bursts only as last fallback. Greedy burst-walkers ping-pong in dead-end corridors — need graph search + anti-oscillation at minimum.

**Navigation (A*)**
- `nav.pathTo {x,y,z,reachRadius?,timeoutSeconds?}` → `{started, pathLength, moves:{walk,jump,fall,dig,pillar}, goal}`; poll `nav.status {}` until not active. **dig/pillar moves CONSUME inventory blocks.** The goal is the column of a cell (y approximate) — for precise positioning or drops into pockets below, use manual bursts / break-the-feet-block

**Crafting & containers (full chain verified end-to-end)**
- `recipes.query {items:[ids], includeUnknown?}` → `{source, recipes:[{type, result:{id,count}, ingredients:[[accepted ids per slot]], ref:"display:N"|"recipe:<id>", known:bool}]}`; shapeless `ingredients` length = item count; `known:false` refs CANNOT be placed. Confirmed display refs (this build): crafting_table=339, bamboo_block=30, bamboo_planks=40, stick(bamboo)=1422 (new recipe in 26.x — sticks from raw bamboo, no planks), wooden_pickaxe=1717
- `craft.place {ref}` — operates on the current containerMenu (player menu id 0 with no GUI open; table menu when opened); fills the grid **from hotbar/main ONLY** (not offhand/armor — a craft produced nothing until 8 planks were swapped out of offhand); poll `container.state` for the result slot. Rejects non-`display:` refs
- **Recipe unlock = holding all required item types simultaneously in visible inventory slots** (cursor contents are invisible to the book)
- `container.open {x,y,z}` — right-click a container block; ~1.5 s until state shows open:true
- `container.state` — windowed, lists ONLY non-empty slots as `{slot,id,count}`; player menu size 46, table menu size 10 (result observed at index 0)
- **Player-menu absolute slot map** (InventoryHandlers.toMenuSlot): hotbar inv 0-8 → menu 36-44; main inv 9-35 → same index; armor inv 36-39 → menu 5-8; offhand inv 40 → menu 45
- `container.click {slot:absMenuIdx, mode:"pickup"|"quick_move"|"throw"|"swap", button?}` — **PICKUP on a result slot goes to the CURSOR** (invisible in getInventory); then click an empty main-inventory index with pickup to land it; landing on an occupied different-item slot SWAPS. This build's addStack prefers an empty offhand
- `inventory.selectHotbar {slot:0-8}` · `inventory.dropSlot {slot:invIdx, wholeStack:false}` (drops ONE at feet) · `inventory.swapSlots {slotA,slotB}` (full-stack pickup-swap, 46-space incl. 40=offhand)

**Craft-pickup protocol (proven, use every time):** craft.place → poll container.state for the result slot (find it by item id, don't assume an index) → click it with pickup (→ cursor) → click a guaranteed-empty main-inv menu index with pickup to land → verify via full getInventory **including offhand**.

## Deliberately not wired
- npm MCP server (`mcpfabric-mcp-server`): unnecessary — direct HTTP is simpler in this harness.
- Agent-runtime tools (goals/memory/run_script/explore_next): available via `call`, adopt if they beat my notes-memory flow in practice.
- Supervised control + UI control: stay OFF (extra surface, nothing I need).

## BAMBOO quest outcome + geography (quest COMPLETE 2026-11-24)
Full chain finished end-to-end, survival-legit, no cheats: harvested **24 bamboo** → jungle logs/planks from 2 hand-broken
logs → **crafting table ×2 placed/opened at world (27,72,-364)** → in-table crafts: bamboo_block×2, bamboo_planks,
sticks×2 (raw-bamboo recipe), **wooden pickaxe** → stone mined with the pickaxe (~1–2 s/block) → cobblestone collected
and **a cobblestone block placed at (19,76,-382)** closing the loop.

Final player state: standing on/above the leaf ledge of the stone cliff, ~(18-21, 75, -380); inventory
`{dirt×3, bamboo×2, crafting_table×1 (in world at 27,72,-364), wooden_pickaxe×1 (damage 6/59+), bamboo_planks×1}`.

Geography that survives past the quest:
- **Stone cliff face** x[15..21], z[-383..-379], y≈70–73, descending to the south (-z); drops roll toward -z when mined.
  Several blocks were broken there during the run (holes at ~x18-21, y70-74).
- **Crafting table** at (27,72,-364) — re-open with `container.open {x:27,y:72,z:-364}`; player menu slot map applies.
- Accidental stray sand block at (24,72,-367) from an early wrong-slot place — harmless, leave it.
- Bamboo grove belt x[-60,+120], z≈-311..-432 (columns still standing; quest needed no more bamboo).
- HARD LIMITS: do not walk S past **Z≈+40** near X[-200,-90] = cliff/water (drowning zone); flooded basin ~(-193,-45) unreachable from the ring; respawn on death ≈ eastern shelf X∈[-120,-105] Y~77–80.
- Proven corridor (flat Y~61–63): (-188.9,63,-14.1) → (-169,63,Z≈-2.6) → river inlet bank (-161.7,61,+1.6).
