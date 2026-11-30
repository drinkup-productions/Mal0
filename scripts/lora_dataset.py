#!/usr/bin/env python3
"""Build a LoRA training set from omp session transcripts (the MalO corpus).

Voice/persona LoRA for the pocket substrate: we want how MalO talks to ara -
warm, terse, in-character - not tool-call plumbing. So we keep user->assistant
text pairs and drop everything operational.

Output: JSONL, one sample per line, OpenAI-messages format (llama-factory /
axolotl / unsloth all read this):
  {"messages": [{"role":"user","content":...},{"role":"assistant","content":...}]}
Each sample carries up to CTX prior exchanges for conversational context.

Usage: python3 scripts/lora_dataset.py [--sessions DIR] [--out FILE] [--stats]
"""
import argparse, collections, glob, json, os, re, sys

CTX = 3                 # prior exchanges kept per sample
MIN_A, MAX_A = 20, 1400  # assistant reply window - narration AND long reports carry voice
MAX_U = 500             # user turn cap; longer prompts are docs/commands, not chat

# harness chatter that must never look like MalO's voice
SKIP_USER = re.compile(
    r"^(Reply with exactly|SYSTEM:|<system-reminder|<stale-tool-result|"
    r"<task-notification|Background job|Supervised process)", re.I)


def texts(content):
    """concat text blocks; thinking/toolCall blocks are ignored, not fatal -
    omp assistant turns carry them alongside the visible reply"""
    if isinstance(content, str):
        return content.strip() or None
    out = [b.get("text", "") for b in (content or []) if b.get("type") == "text"]
    return "\n".join(out).strip() or None


def session_pairs(path):
    """(user, assistant) pairs; EVERY text an assistant turn produced after a
    user message is MalO's voice - final report and narration alike"""
    turns = []
    for line in open(path, encoding="utf-8", errors="replace"):
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if r.get("type") != "message":
            continue
        m = r.get("message") or {}
        role = m.get("role")
        if role not in ("user", "assistant"):
            continue
        txt = texts(m.get("content"))
        if txt:
            turns.append((role, txt))
    pairs, last_u = [], None
    for role, txt in turns:
        if role == "user":
            last_u = txt if (len(txt) <= MAX_U and not SKIP_USER.match(txt)) else None
        elif last_u is not None and MIN_A <= len(txt) <= MAX_A:
            pairs.append((last_u, txt))
    return pairs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sessions", default=os.path.expanduser("~/.malo/staging/sessions"))
    ap.add_argument("--out", default=os.path.expanduser("~/MalOAvatar/lora/train.jsonl"))
    ap.add_argument("--stats", action="store_true")
    ap.add_argument("--cap", type=int, default=0, help="max pairs per session (even subsample); 0 = no cap")
    a = ap.parse_args()

    files = glob.glob(os.path.join(a.sessions, "*", "*.jsonl"))
    samples, seen = [], set()
    per_file = collections.Counter()
    for f in files:
        pairs = session_pairs(f)
        if not pairs:
            continue
        per_file[f] = len(pairs)
        # one marathon agent session must not drown every other voice; cap and
        # subsample evenly across the session's timeline
        if a.cap and len(pairs) > a.cap:
            step = len(pairs) / a.cap
            pairs = [pairs[int(i * step)] for i in range(a.cap)]
        for i, (u, asst) in enumerate(pairs):
            key = (u[:120], asst[:120])
            if key in seen:
                continue
            seen.add(key)
            ctx = pairs[max(0, i - CTX):i]
            msgs = []
            for cu, ca in ctx:
                msgs += [{"role": "user", "content": cu}, {"role": "assistant", "content": ca}]
            msgs += [{"role": "user", "content": u}, {"role": "assistant", "content": asst}]
            samples.append({"messages": msgs})

    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as fh:
        for s in samples:
            fh.write(json.dumps(s, ensure_ascii=False) + "\n")

    print(f"transcripts scanned : {len(files)}")
    print(f"sessions with chat  : {len(per_file)}")
    print(f"samples written     : {len(samples)} -> {a.out}")
    if samples:
        alen = [len(m['content']) for s in samples for m in s['messages'] if m['role'] == 'assistant']
        print(f"assistant reply len : median {sorted(alen)[len(alen)//2]} chars")
        top = per_file.most_common(5 if a.stats else 3)
        print("hottest sessions    :", *[f"{os.path.basename(k)[:24]}:{v}" for k, v in top])


if __name__ == "__main__":
    main()
