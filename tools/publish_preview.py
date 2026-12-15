"""Publish an already-approved preview video (exactly the file the user watched) to Instagram.

Usage: python tools/publish_preview.py <video.mp4> <caption.txt>
"""
import os
import sys
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from bot import instagram  # noqa: E402

import subprocess  # noqa: E402

src, caption_file = Path(sys.argv[1]), Path(sys.argv[2])
# Same picture and sound; audio re-encoded to Instagram's Reels spec (AAC 128 kbps, 48 kHz).
video = src.with_name("ig-" + src.name)
subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-c:v", "copy", "-c:a", "aac",
                "-b:a", "128k", "-ar", "48000", "-movflags", "+faststart", str(video)], check=True)
override = os.getenv("CAPTION_FILE")
caption = Path(override).read_text().strip() if override else \
    caption_file.read_text().replace("\nPhotos: ", "\nFootage: ")
print("Caption:\n" + caption)
ig_id, token = os.environ["IG_USER_ID"], os.environ["IG_ACCESS_TOKEN"]
print(f"Publishing {video} ({video.stat().st_size / 1e6:.1f} MB)")
if os.getenv("VIA_URL") == "1":
    # Temporary public copy (auto-deleted after 24 h) so Meta can fetch the file itself.
    with video.open("rb") as f:
        r = requests.post("https://litterbox.catbox.moe/resources/internals/api.php",
                          data={"reqtype": "fileupload", "time": "24h"},
                          files={"fileToUpload": (video.name, f, "video/mp4")}, timeout=300)
    r.raise_for_status()
    url = r.text.strip()
    print("Temporary URL:", url)
    media_id = instagram.publish_reel_by_url_fb(url, caption, ig_id, token)
else:
    media_id = instagram.publish_reel(video, caption, ig_id, token)
print(f"Published Reel: {media_id}")
r = requests.get(f"{instagram.GRAPH}/{media_id}", params={"fields": "permalink,timestamp"},
                 headers={"Authorization": f"OAuth {token}"}, timeout=30)
print("Permalink:", r.json())
