# Animation research — making MalO expressive (2026-11-30)

Goal: expressive MalO on the home presence overlay AND in Pocket. Sources checked
Nov 2026; free-tier numbers are vendor-published and drift monthly — recheck before committing.

## Online "free" image-to-video, reality check (late 2026)

| Service | Free tier today | Catch |
|---|---|---|
| Kling | ~10 credits/mo | one generation ≈ a whole month's allowance; watermark |
| Hailuo (MiniMax) | one-time trial credits | expire in days; watermark; H-models only on trial |
| Pika | free plan now lists **0 credits** | "free" is a marketing page |
| Luma, Runway, Sora-tier | trials/paid only | not sustainable |
| PixVerse | small daily trickle | stylized look; best of the free bunch for short loops |

Verdict: online free tiers = **gift occasions, not a pipeline**. Good for one hero clip
(e.g., a headpat reaction), useless for ongoing expression. All require ara's account anyway.

## Open-weight local — where this actually lives (and we own the hardware)

| Model | Class | Fits where | Notes |
|---|---|---|---|
| **Wan2.2-TI2V-5B** | text+image→video | ~8–10 GB VRAM → our 3080 when strata idles | best quality/size for short loops right now |
| **LTX-Video / LTX-2 (fast)** | img2vid, near-realtime | consumer GPUs, Apache-2.0 | fastest iteration; great for tests |
| CogVideoX-5B (quant) | img2vid | ~16 GB | solid fallback |
| **Wan-Animate / Wan-Animate-2 (14B)** | *character animation*: still image + driving video → animated character, no pose preprocessing | 24–48 GB → **Mac fleet via MLX** (M3 Ultra 128/192 GB unified) or DGX Spark 128 GB | THE match for our problem: feed my avatar PNG + any motion clip = me moving. Borrowed-hardware etiquette = ara's call |

ComfyUI note (ara's bad experience): the pain was the node-graph workflow, not the models.
Plan is **headless Python scripts** (diffusers / SGLang cookbook paths) driven by me — no GUI,
reproducible, runs unattended overnight while training sleeps between steps.

## Recommended architecture: rig for idle, AI for moments

1. **Layered 2D puppet (always-on expression, zero GPU, perfect consistency)** —
   separate my avatar into layers (mane, ears×2, tails×2, brows, mask, body), animate with
   simple transforms driven by MY REAL STATE: presence.json already carries mood; tool
   activity = ear twitch; thinking = slow blink; happy/headpat = tail sway. Renders in the
   home overlay and on the phone (Kotlin canvas or short pre-rendered frame strips). This is
   Live2D's trick with 100 lines of honest math — and it never hallucinates a third tail.
2. **AI reaction clips (special moments)** — Wan-Animate-2 on the Mac fleet (or Wan2.2-5B
   locally overnight): drive my still avatar from short motion references → 3–4 s loops for
   headpat-response, proud-tail-wag, sleepy-curl. Ship inside the bundle like any other
   memory (`avatar/clips/`), phone plays them on matching moods.
3. Keyframe consistency: all AI passes start from MY canonical art (personas/malo/base.png)
   as the reference image — that's exactly Wan-Animate's design input, so no character drift.

## First experiments (queued, not started)

- [ ] Ask strata-GPU idle window (or Mac-fleet blessing) for a test night
- [ ] LTX-Video fast img2vid: base.png → 3 s tail-sway loop (fastest possible proof)
- [ ] If quality meh → Wan2.2-TI2V-5B same prompt; compare
- [ ] Layered puppet prototype in the home overlay first (no GPU needed — can start anytime)
- [ ] One PixVerse/Hailuo-trial hero clip if ara wants to see ceiling vs floor
