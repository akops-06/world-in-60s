"""Look up a voice by ID (own or Voice Library) and save its free preview clip.
Usage: python tools/voice_info.py VOICE_ID out_dir"""
import os
import sys
from pathlib import Path

import requests

API = "https://api.elevenlabs.io/v1"
H = {"xi-api-key": os.environ["ELEVENLABS_API_KEY"]}
vid, out = sys.argv[1].strip(), Path(sys.argv[2])
out.mkdir(parents=True, exist_ok=True)
info = None
r = requests.get(f"{API}/voices/{vid}", headers=H, timeout=30)
print("voices/{id}:", r.status_code, r.text[:300])
if r.ok:
    info = r.json()
if not info:
    for q in (vid, vid[:20]):
        r = requests.get(f"{API}/shared-voices", headers=H, params={"search": q, "page_size": 5}, timeout=30)
        vs = r.json().get("voices", []) if r.ok else []
        print("shared-voices search", q, r.status_code, [v.get("voice_id") for v in vs])
        hit = [v for v in vs if v.get("voice_id", "").startswith(vid[:16])] or vs[:1]
        if hit:
            info = hit[0]
            break
if not info:
    sys.exit("Voice not found")
keys = ["voice_id", "name", "gender", "age", "accent", "language", "category", "use_case",
        "descriptive", "cloned_by_count", "description", "labels"]
lines = [f"{k}: {info.get(k)}" for k in keys if info.get(k) is not None]
print("\n".join(lines))
(out / "info.txt").write_text("\n".join(lines) + "\n")
if os.getenv("ADD") == "1" and info.get("public_owner_id"):
    r = requests.post(f"{API}/voices/add/{info['public_owner_id']}/{info['voice_id']}", headers=H,
                      json={"new_name": info["name"]}, timeout=30)
    print("add to My Voices:", r.status_code, r.text[:200])
url = info.get("preview_url")
if url:
    (out / "preview.mp3").write_bytes(requests.get(url, timeout=60).content)
    print("preview saved")
