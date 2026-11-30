#!/usr/bin/env python3
"""mv.py <png> <question...> — vision query against local qwen flash model."""
import base64, json, os, subprocess, sys

path = sys.argv[1]
q = " ".join(sys.argv[2:])
b64 = base64.b64encode(open(path, "rb").read()).decode()
base = os.environ.get("MALO_VISION_URL", "http://10.20.0.112:1234")
model = os.environ.get("MALO_VISION_MODEL", "qwen3.8-flash-next")
payload = {"model": model,
           "messages": [{"role": "user", "content": [
               {"type": "image_url",
                "image_url": {"url": "data:image/png;base64," + b64}},
               {"type": "text", "text": q}]}],
           "max_tokens": int(os.environ.get("MALO_VISION_MAX_TOKENS", "8192")),
           "temperature": float(os.environ.get("MALO_VISION_TEMPERATURE", "0.2")),
           "enable_thinking": False}
open("/tmp/_mvp.json", "w").write(json.dumps(payload))
r = subprocess.run(["curl", "-s", base + "/v1/chat/completions",
                    "-H", "Content-Type: application/json",
                    "--data-binary", "@/tmp/_mvp.json"],
                   capture_output=True, text=True)
try:
    d = json.loads(r.stdout)
    m = d["choices"][0]["message"]
    out = (m.get("content") or "").strip()
    if not out and m.get("reasoning_content"):
        print("(no content; reasoning only — raise max_tokens?)")
        print(m["reasoning_content"][-800:])
    else:
        print(out)
except Exception as e:
    print("ERROR:", e, r.stdout[:500], file=sys.stderr)
    sys.exit(1)
