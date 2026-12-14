"""Find a Voice Library voice by name, add it to My Voices, make a sample.

Usage: python tools/find_voice.py "Tyler" out_dir
"""
import os
import sys
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from bot.tts import _elevenlabs  # noqa: E402

TEXT = ("Twenty of the world's most powerful leaders are meeting at a golf resort owned by the host. "
        "China's Xi Jinping is attending. Vladimir Putin is not. And one member wasn't even invited.")

API = "https://api.elevenlabs.io/v1"
H = {"xi-api-key": os.environ["ELEVENLABS_API_KEY"]}
name, out = sys.argv[1], Path(sys.argv[2])
out.mkdir(parents=True, exist_ok=True)

r = requests.get(f"{API}/shared-voices", headers=H,
                 params={"search": name, "page_size": 30, "language": "en"}, timeout=30)
r.raise_for_status()
voices = r.json().get("voices", [])
for v in voices:
    print(f"{v['voice_id']} | {v['name']} | {v.get('accent')} | users={v.get('cloned_by_count')} "
          f"| {v.get('description', '')[:80]}")
first = name.split()[0].lower()
cands = [v for v in voices if v["name"].lower().startswith(first)]
if not cands:
    sys.exit(f"No voice named {name!r}")
best = max(cands, key=lambda v: v.get("cloned_by_count") or 0)
print("Chosen:", best["voice_id"], best["name"])

mine = requests.get(f"{API}/voices", headers=H, timeout=30).json().get("voices", [])
vid = next((v["voice_id"] for v in mine if v["voice_id"] == best["voice_id"]
            or v["name"] == best["name"]), None)
if not vid:
    r = requests.post(f"{API}/voices/add/{best['public_owner_id']}/{best['voice_id']}",
                      headers=H, json={"new_name": best["name"]}, timeout=30)
    print("add", r.status_code, r.text[:300])
    r.raise_for_status()
    vid = r.json()["voice_id"]
print("VOICE_ID", vid)
(out / "voice_id.txt").write_text(vid + "\n" + best["name"] + "\n")
tag = os.getenv("ELEVENLABS_MODEL", "v2").replace("eleven_", "")
_elevenlabs(TEXT, out / f"6-Tyler-{tag}.mp3", voice_id=vid)
print("sample ok")
