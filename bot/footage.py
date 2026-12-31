"""Find real, reusable video footage.

Sources (only footage whose license allows commercial reuse):
- Wikimedia Commons videos: public domain (e.g. White House, US military, NASA),
  CC0, CC BY, CC BY-SA (e.g. Kremlin.ru, many government channels).
- NASA Image and Video Library (public domain).
"""

from __future__ import annotations

import os
import re
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

import requests

from .images import BAD_LICENSES, OK_LICENSES, UA, _strip_html, commons_date, commons_search, is_recent, relevant

MAX_BYTES = 200 * 1024 * 1024


@dataclass
class Clip:
    path: Path
    duration: float
    credit: str
    title: str = ""  # human-readable description of the footage
    date: object = None


def _probe_duration(path: Path) -> float:
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                        "-of", "default=nw=1:nk=1", str(path)], capture_output=True, text=True)
    try:
        return float(r.stdout.strip())
    except ValueError:
        return 0.0


def _download(url: str, dest: Path) -> Path | None:
    import time
    for attempt in range(3):
        r = requests.get(url, headers=UA, stream=True, timeout=120)
        if r.status_code != 429:
            break
        r.close()
        time.sleep(5 * (attempt + 1))
    with r:
        if not r.ok:
            print(f"Footage download HTTP {r.status_code}: {url[:120]}")
            return None
        size = 0
        with dest.open("wb") as f:
            for chunk in r.iter_content(1 << 20):
                size += len(chunk)
                if size > MAX_BYTES:
                    return None
                f.write(chunk)
    return dest


def _best_derivative(info: dict) -> str:
    """Prefer a ~720p transcode (smaller, faster) over the original upload."""
    derivs = info.get("derivatives") or []
    scored = []
    for d in derivs:
        if not str(d.get("type", "")).startswith("video/"):
            continue
        h = int(d.get("height") or 0)
        if h >= 360:
            scored.append((abs(h - 720), d["src"]))
    return min(scored)[1] if scored else info["url"]


def from_commons(query: str, work: Path, min_secs: float = 4, recent_days: int | None = None) -> Clip | None:
    params = {
        "action": "query", "format": "json", "generator": "search",
        "gsrnamespace": 6, "gsrsearch": f"{query} filetype:video", "gsrlimit": 10,
        "prop": "videoinfo", "viprop": "url|size|extmetadata|derivatives",
    }
    pages = commons_search(params)
    print(f"Commons video search {query!r}: {len(pages)} results")
    for p in pages:
        info = (p.get("videoinfo") or [{}])[0]
        meta = info.get("extmetadata", {})
        lic = _strip_html(meta.get("LicenseShortName", {}).get("value", ""))
        if not OK_LICENSES.search(lic) or BAD_LICENSES.search(lic):
            print(f"  skip {p['title']}: license {lic!r}")
            continue
        if not relevant(query, p["title"]):
            print(f"  skip {p['title']}: not about {query!r}")
            continue
        date = commons_date(meta)
        if recent_days is not None and not is_recent(date, recent_days):
            print(f"  skip {p['title']}: not from the last {recent_days} days ({date})")
            continue
        if int(info.get("size") or 0) > MAX_BYTES * 4:
            continue
        name = re.sub(r"[^A-Za-z0-9]+", "_", p["title"])[:60]
        dest = work / f"commons_{name}.video"
        try:
            if not _download(_best_derivative(info), dest):
                continue
        except Exception as e:
            print(f"Footage download failed ({p['title']}): {e}")
            continue
        dur = _probe_duration(dest)
        if dur < min_secs:
            print(f"Footage too short or unreadable ({p['title']}): {dur:.1f}s")
            continue
        author = _strip_html(meta.get("Artist", {}).get("value", "")) or "Unknown author"
        title = re.sub(r"^File:|\.(webm|ogv|ogg|mp4|mpg|mpeg)$", "", p["title"], flags=re.I)
        return Clip(dest, dur, f"{author[:80]} / Wikimedia Commons, {lic}", title.replace("_", " "), date)
    return None


def from_nasa(query: str, work: Path, min_secs: float = 4) -> Clip | None:
    r = requests.get("https://images-api.nasa.gov/search",
                     params={"q": query, "media_type": "video"}, headers=UA, timeout=30)
    r.raise_for_status()
    for item in r.json().get("collection", {}).get("items", [])[:5]:
        try:
            files = requests.get(item["href"], headers=UA, timeout=30).json()
        except Exception:
            continue
        mp4s = [f for f in files if f.endswith(".mp4")]
        pick = next((f for k in ("~mobile", "~medium", "~small", "~orig") for f in mp4s if k in f), None)
        if not pick:
            continue
        dest = work / f"nasa_{abs(hash(pick)) % 10**8}.mp4"
        try:
            if not _download(pick.replace("http://", "https://"), dest):
                continue
        except Exception:
            continue
        dur = _probe_duration(dest)
        if dur >= min_secs:
            center = (item.get("data") or [{}])[0].get("center") or "NASA"
            title = (item.get("data") or [{}])[0].get("title", "")
            return Clip(dest, dur, f"{center} / NASA, public domain", title)
    return None


def from_commons_file(spec: str, work: Path, secs: float = 30) -> Clip | None:
    """A specific Commons video chosen by the script writer: 'File:<name>.webm' or
    'File:<name>.webm@<start seconds>'. Only `secs` seconds are fetched, at 1080p when available."""
    spec, _, opts = spec.partition("#")      # '#cb=0.2' crops the bottom 20% (e.g. a stream ticker)
    o = dict(x.split("=", 1) for x in opts.split(",") if "=" in x)
    cb = float(o.get("cb", 0) or 0)
    cx = float(o["cx"]) if "cx" in o else None   # '#cx=0.2' keeps a portrait window centred at 20% width
    vf = []
    if cb:
        vf.append(f"crop=iw:trunc(ih*{1 - cb:.3f}/2)*2:0:0")
    z = float(o.get("z", 1) or 1)               # '#z=2,cy=0.5' zooms in (2x) around (cx, cy)
    cy = float(o.get("cy", 0.5))
    if cx is not None:
        hexpr = f"ih*{float(o['ch']):.3f}" if "ch" in o else f"ih/{z:.3f}"   # ch: crop height as a share of ih
        vf.append(f"crop=w='trunc(min(iw,ih*1.13)/{z:.3f}/2)*2':h='trunc({hexpr}/2)*2':"
                  f"x='max(0,min(iw-ow,iw*{cx:.3f}-ow/2))':y='max(0,min(ih-oh,ih*{cy:.3f}-oh/2))'")
        if z > 1:
            vf.append("scale=1920:-2:flags=lanczos")
    if o.get("fit"):   # '#fit=1' shows the whole (cropped) width over a blurred copy, for wide group shots
        vf.append("split[a][b];[a]scale=270:310:force_original_aspect_ratio=increase,crop=270:310,"
                  "boxblur=10:2,scale=1080:1240[bg];[b]scale=1080:-2[fg];[bg][fg]overlay=0:(H-h)/2")
    title, _, start = spec.partition("@")
    start, _, length = start.partition("+")   # 'File:A.webm@320+11' fetches exactly 11 s
    start_s = float(start) if start else 0.0
    if length:
        secs = float(length)
    pages = commons_search({"action": "query", "format": "json", "titles": title.strip(),
                            "prop": "videoinfo", "viprop": "url|size|extmetadata|derivatives"})
    for p in pages:
        info = (p.get("videoinfo") or [{}])[0]
        if not info:
            continue
        meta = info.get("extmetadata", {})
        lic = _strip_html(meta.get("LicenseShortName", {}).get("value", ""))
        if not OK_LICENSES.search(lic) or BAD_LICENSES.search(lic):
            print(f"  skip {p['title']}: license {lic!r}")
            return None
        derivs = [d for d in info.get("derivatives") or [] if str(d.get("type", "")).startswith("video/")]
        derivs.sort(key=lambda d: abs(int(d.get("height") or 0) - 1080))
        src = derivs[0]["src"] if derivs else info["url"]
        name = re.sub(r"[^A-Za-z0-9]+", "_", p["title"])[:50]
        dest = work / f"cf_{name}_{int(start_s)}.mp4"
        dur = 0
        for attempt in range(5):   # Commons answers 429 when one file is fetched many times at once
            if attempt:
                import time
                time.sleep(10 * attempt)
            r = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-user_agent", UA["User-Agent"],
                                "-ss", f"{start_s:.2f}", "-t", f"{secs:.2f}", "-i", src,
                                *(["-vf", ",".join(vf)] if vf else []),
                                "-c:v", "libx264", "-preset", "veryfast", "-crf", "17", "-c:a", "aac",
                                "-b:a", "160k", str(dest)])
            dur = _probe_duration(dest) if r.returncode == 0 else 0
            if dur >= 3:
                break
        if dur < 3:
            print(f"Commons file fetch failed: {p['title']}")
            return None
        author = _strip_html(meta.get("Artist", {}).get("value", "")) or "Unknown author"
        t = re.sub(r"^File:|\.(webm|ogv|ogg|mp4|mpg|mpeg)$", "", p["title"], flags=re.I).replace("_", " ")
        print(f"Commons file {p['title']} @ {start_s:.0f}s: {dur:.1f}s")
        return Clip(dest, dur, f"{author[:80]} / Wikimedia Commons, {lic}", t, commons_date(meta))
    return None


def from_web(spec: str, work: Path, secs: float = 30) -> Clip | None:
    """A creator's own public post, used with on-screen credit:
    'URL:https://x.com/user/status/1@start+len#credit=@user on X'. Downloaded with yt-dlp."""
    spec, _, opts = spec.partition("#")
    o = dict(x.split("=", 1) for x in opts.split(",") if "=" in x)
    url, _, rng = spec[4:].strip().rpartition("@") if "@" in spec[4:].split("/")[-1] else (spec[4:].strip(), "", "")
    start, _, length = rng.partition("+")
    start_s = float(start) if start else 0.0
    if length:
        secs = float(length)
    raw = work / f"web_{abs(hash(url + o.get('still', '') + o.get('audio', ''))) % 10**8}.mp4"
    if o.get("still"):   # '#still=https://..jpg': an audio recording (e.g. a 911 call) over a photo of the story
        snd, img = raw.with_suffix(".audio"), raw.with_suffix(".still")
        if not (_download(url, snd) and _download(o["still"], img)):
            return None
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-loop", "1", "-framerate", "30", "-i", str(img),
                        "-ss", f"{start_s:.2f}", "-t", f"{secs:.2f}", "-i", str(snd), "-map", "0:v", "-map", "1:a",
                        "-vf", "scale=1920:-2:flags=lanczos,format=yuv420p", "-c:v", "libx264", "-preset",
                        "veryfast", "-crf", "17", "-c:a", "aac", "-shortest", str(raw)])
        start_s = 0.0
    for attempt in range(4):
        if raw.exists():
            break
        if attempt:
            time.sleep(10 * attempt)
        subprocess.run(["yt-dlp", "-q", "--extractor-args", "twitter:api=syndication", "--no-playlist", "--retries", "5", "-f",
                        "bv*[height<=1080]+ba/b[height<=1080]/b", "--merge-output-format", "mp4",
                        "-o", str(raw), url])
    if True:
        if not raw.exists():
            print(f"Web video download failed: {url}")
            return None
    if o.get("audio"):   # '#audio=https://..,as=36.7': sound of the same event (e.g. fire-crew radio) from another clip
        snd = work / f"snd_{abs(hash(o['audio'])) % 10**8}.mp4"
        if not snd.exists():
            subprocess.run(["yt-dlp", "-q", "--extractor-args", "twitter:api=syndication", "--no-playlist", "--retries", "5", "-f", "b[height<=720]/bv*[height<=720]+ba/b",
                            "--merge-output-format", "mp4", "-o", str(snd), o["audio"]])
        if not snd.exists():
            print(f"Audio download failed: {o['audio']}")
            return None
        mix = raw.with_name(f"{raw.stem}_{int(float(o.get('as', 0)) * 10)}.mp4")
        r = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{start_s:.2f}", "-t", f"{secs:.2f}", "-i", str(raw),
                            "-ss", o.get("as", "0"), "-t", f"{secs:.2f}", "-i", str(snd), "-map", "0:v:0", "-map", "1:a:0",
                            "-c:v", "libx264", "-preset", "veryfast", "-crf", "17", "-c:a", "aac", "-b:a", "160k", str(mix)])
        if r.returncode:
            return None
        raw, start_s = mix, 0.0
    # "_crop": the script writer chose the window, so the renderer shows it as is (no vertical-strip cut)
    dest = work / f"{raw.stem}_{int(start_s)}{'_crop' if 'cx' in o else ''}.mp4"
    vf = []
    if "cx" in o:   # '#cx=0.5,z=2' keeps a window centred at cx (e.g. the vertical video inside a 16:9 frame)
        z = float(o.get("z", 1) or 1)
        cy = float(o.get("cy", 0.5))
        hexpr = f"ih*{float(o['ch']):.3f}" if "ch" in o else f"ih/{z:.3f}"   # ch: crop height as a share of ih
        vf.append(f"crop=w='trunc(min(iw,ih*1.13)/{z:.3f}/2)*2':h='trunc({hexpr}/2)*2':"
                  f"x='max(0,min(iw-ow,iw*{float(o['cx']):.3f}-ow/2))':y='max(0,min(ih-oh,ih*{cy:.3f}-oh/2))'")
        vf.append("scale=-2:1920:flags=lanczos")
    r = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{start_s:.2f}", "-t", f"{secs:.2f}",
                        "-i", str(raw), *(["-vf", ",".join(vf)] if vf else []), "-c:v", "libx264", "-preset", "veryfast", "-crf", "17",
                        "-c:a", "aac", "-b:a", "160k", str(dest)])
    dur = _probe_duration(dest) if r.returncode == 0 else 0
    if dur < 2:
        print(f"Web video cut failed: {url}")
        return None
    credit = o.get("credit", url)
    print(f"Web video {url} @ {start_s:.0f}s: {dur:.1f}s ({credit})")
    return Clip(dest, dur, f"{'Audio, photo' if o.get('still') else 'Video'}: {credit}", f"web:{credit}")


def find_clip(query: str, work: Path, space: bool = False, min_secs: float = 4,
              recent_days: int | None = None) -> Clip | None:
    """recent_days: only accept footage shot/uploaded in the last N days (event footage)."""
    if os.getenv("NO_FOOTAGE") == "1":
        return None
    if query.startswith("URL:"):
        try:
            return from_web(query, work, secs=max(30.0, min_secs + 5))
        except Exception as e:
            print(f"Web video failed ({query!r}): {e}")
            return None
    if query.startswith("File:"):
        try:
            return from_commons_file(query, work, secs=max(30.0, min_secs + 5))
        except Exception as e:
            print(f"Commons file failed ({query!r}): {e}")
            return None
    sources = (from_commons,) if recent_days is not None else \
        ((from_nasa, from_commons) if space else (from_commons,))
    for source in sources:
        try:
            clip = source(query, work, min_secs, recent_days) if source is from_commons \
                else source(query, work, min_secs)
        except Exception as e:
            print(f"Footage search failed ({source.__name__}, {query!r}): {e}")
            continue
        if not clip:
            print(f"No footage from {source.__name__} for {query!r}")
        if clip:
            print(f"Footage for {query!r}: {clip.path.name} ({clip.duration:.0f}s)")
            return clip
    return None
