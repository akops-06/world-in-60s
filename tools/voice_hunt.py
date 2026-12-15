"""Find natural, human-sounding narrator voices in the ElevenLabs Voice Library and make
samples of one flowing news paragraph through the bot's own TTS path.

  python tools/voice_hunt.py list            -> prints candidates (no credits)
  VOICES="id:Name,id:Name" python tools/voice_hunt.py sample out_dir   (~350 credits per voice)
"""
import os
import sys
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

API = "https://api.elevenlabs.io/v1"
H = {"xi-api-key": os.environ["ELEVENLABS_API_KEY"]}
TEXT = ("Leaders of the world's biggest economies have spent two days at a golf resort near Miami. "
        "The war in Ukraine dominated the talks, with Russia's foreign minister there in Vladimir Putin's place. "
        "Meanwhile, China's Xi Jinping sits down with Donald Trump tonight, and their tariff truce runs out in January.")

if sys.argv[1] == "list":
    seen = {}
    for search, extra in [("news", {}), ("newscaster", {}), ("broadcaster", {}), ("conversational", {}),
                          ("natural", {}), ("documentary", {}), ("podcast", {}), ("reporter", {}),
                          ("", {"use_cases": "informative_educational"}), ("", {"use_cases": "narrative_story"}),
                          ("", {"use_cases": "conversational"})]:
        params = {"page_size": 40, "language": "en", "sort": "cloned_by_count", **extra}
        if search:
            params["search"] = search
        try:
            r = requests.get(f"{API}/shared-voices", headers=H, params=params, timeout=30)
            r.raise_for_status()
        except requests.RequestException as e:
            print("search failed", search, extra, e)
            continue
        for v in r.json().get("voices", []):
            seen.setdefault(v["voice_id"], (v, search or str(extra)))
    rows = sorted(seen.values(), key=lambda x: -(x[0].get("cloned_by_count") or 0))
    for v, q in rows[:120]:
        print(f"{v['voice_id']} | {v['name'][:40]} | {v.get('gender')} {v.get('age')} {v.get('accent')} "
              f"| {v.get('category')} | {v.get('use_case')} | users={v.get('cloned_by_count')} | q={q} "
              f"| {(v.get('description') or '').replace(chr(10), ' ')[:110]}")
    sys.exit(0)

from bot.tts import speak  # noqa: E402
out = Path(sys.argv[2]); out.mkdir(parents=True, exist_ok=True)
mine = {v["voice_id"] for v in requests.get(f"{API}/voices", headers=H, timeout=30).json().get("voices", [])}
for item in [v for v in os.getenv("VOICES", "").split(",") if v.strip()]:
    vid, _, name = item.strip().partition(":")
    if vid not in mine:  # library voice -> add to My Voices so the API can use it
        r = requests.get(f"{API}/shared-voices", headers=H, params={"search": name, "page_size": 50}, timeout=30)
        hit = next((v for v in r.json().get("voices", []) if v["voice_id"] == vid), None)
        if not hit:
            print(f"{name}: not found in library"); continue
        r = requests.post(f"{API}/voices/add/{hit['public_owner_id']}/{vid}", headers=H,
                          json={"new_name": name}, timeout=30)
        print(f"add {name}: {r.status_code} {r.text[:200]}")
        if not r.ok:
            continue
        vid = r.json().get("voice_id", vid)
    os.environ["ELEVENLABS_VOICE_ID"] = vid
    try:
        s = speak(TEXT, out / f"{name}.mp3")
        print(f"{name}: {s.duration:.1f}s")
    except Exception as e:
        print(f"{name}: failed {e}")
