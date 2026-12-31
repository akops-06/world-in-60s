"""Contact sheets of Commons videos so a human/Claude can pick exact moments. Free.

Usage: python tools/commons_frames.py out_dir "File:A.webm@start+len/step" ...
"""
import re
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from bot.images import commons_search  # noqa: E402
from bot.footage import UA  # noqa: E402

out = Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)
for n, spec in enumerate(sys.argv[2:]):
    title, _, rng = spec.rpartition("@") if spec.startswith("URL:") else spec.partition("@")
    m = re.match(r"([\d.]+)\+([\d.]+)/([\d.]+)", rng or "0+300/5")
    start, length, step = map(float, m.groups())
    if title.startswith("URL:"):
        if re.search(r"\.(jpe?g|png|webp)$", title, re.I):   # a photo: save a small copy to look at
            import io
            import requests
            r = requests.get(title[4:], headers=UA, timeout=60)
            if not r.ok:
                print("photo failed", r.status_code, title); continue
            im = Image.open(io.BytesIO(r.content)).convert("RGB")
            size = im.size
            im.thumbnail((1000, 1000))
            im.save(out / f"{n}-photo-{size[0]}x{size[1]}.jpg", quality=80)
            print("photo", n, title, size); continue
        raw = out / f"_web{n}.mp4"
        subprocess.run(["yt-dlp", "-q", "--extractor-args", "twitter:api=syndication", "--no-playlist", "-f", "b[height<=720]/bv*[height<=720]+ba/b",
                        "--merge-output-format", "mp4", "-o", str(raw), title[4:]])
        if not raw.exists():
            print("download failed", title); continue
        info = {"url": str(raw)}
        pages = None
    else:
        pages = commons_search({"action": "query", "format": "json", "titles": title, "prop": "videoinfo",
                            "viprop": "url|derivatives"})
        info = (pages[0].get("videoinfo") or [{}])[0] if pages else {}
    d = sorted([x for x in info.get("derivatives") or [] if str(x.get("type", "")).startswith("video/")],
               key=lambda x: abs(int(x.get("height") or 0) - 480))
    src = d[0]["src"] if d else info.get("url")
    if not src:
        print("not found", title); continue
    tmp = out / f"_{n}"; tmp.mkdir(exist_ok=True)
    ua = [] if title.startswith("URL:") else ["-user_agent", UA["User-Agent"]]
    subprocess.run(["ffmpeg", "-loglevel", "error", *ua, "-ss", str(start),
                    "-t", str(length), "-i", src, "-vf", f"fps=1/{step},scale=320:-2",
                    str(tmp / "%04d.jpg")])
    frames = sorted(tmp.glob("*.jpg"))
    if not frames:
        print("no frames", title); continue
    w, h = Image.open(frames[0]).size
    cols = 6
    sheet = Image.new("RGB", (cols * w, ((len(frames) + cols - 1) // cols) * h))
    for i, f in enumerate(frames):
        im = Image.open(f)
        ImageDraw.Draw(im).text((6, 6), f"{start + i * step:.0f}s", fill=(255, 255, 0))
        sheet.paste(im, ((i % cols) * w, (i // cols) * h))
    name = re.sub(r"[^A-Za-z0-9]+", "_", title)[5:60]
    sheet.save(out / f"{n}-{name}.jpg", quality=80)
    print("sheet", n, title, len(frames))
