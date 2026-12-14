"""Download free preview clips of popular news-style voices from the ElevenLabs
Voice Library (no credits used). Usage: python tools/voice_previews.py out_dir"""
import os
import re
import sys
from pathlib import Path

import requests

API = "https://api.elevenlabs.io/v1"
H = {"xi-api-key": os.environ["ELEVENLABS_API_KEY"]}
out = Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)
seen, rows = set(), []
for q in ["news anchor", "newsreader", "broadcaster", "news presenter", "journalist"]:
    r = requests.get(f"{API}/shared-voices", headers=H, timeout=30,
                     params={"search": q, "language": "en", "page_size": 30, "sort": "cloned_by_count"})
    for v in r.json().get("voices", []) if r.ok else []:
        if v["voice_id"] not in seen and v.get("preview_url"):
            seen.add(v["voice_id"]); rows.append(v)
rows.sort(key=lambda v: v.get("cloned_by_count") or 0, reverse=True)
for i, v in enumerate(rows[:8], 1):
    name = re.sub(r"[^A-Za-z0-9]+", "-", v["name"]).strip("-")[:40]
    f = out / f"{i}-{name}.mp3"
    f.write_bytes(requests.get(v["preview_url"], timeout=60).content)
    line = (f"{i} | {v['voice_id']} | {v['name']} | {v.get('gender')} {v.get('accent')} | "
            f"users={v.get('cloned_by_count')} | {(v.get('description') or '')[:90]}")
    print(line)
    with open(out / "list.txt", "a") as fh:
        fh.write(line + "\n")
