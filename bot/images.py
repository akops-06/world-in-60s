"""Find a free-to-use photo for a search query.

Only real photographs, never generated graphics. Order:
Wikimedia Commons (real people, places, events; only licenses that allow
commercial reuse) -> NASA Image Library (space/science, public domain)
-> Pexels stock photos (if PEXELS_API_KEY is set) -> None.
Every image comes with a credit line that goes into the Instagram caption.
"""

from __future__ import annotations

import datetime as dt
import io
import os
import re
from dataclasses import dataclass

import requests
from PIL import Image

UA = {"User-Agent": "Globe60secBot/1.0 (https://www.instagram.com/globe60sec/; news reels) python-requests"}
OK_LICENSES = re.compile(r"^(public domain|pd\b|cc0|cc[ -]by(-sa)?[ -]?\d)", re.I)
BAD_LICENSES = re.compile(r"\b(nc|nd)\b", re.I)


@dataclass
class Photo:
    image: Image.Image
    credit: str  # "Author / Source, License"
    date: "dt.date | None" = None


def commons_date(meta: dict) -> "dt.date | None":
    """When the photo/video was taken (DateTimeOriginal), else when it was uploaded."""
    for key in ("DateTimeOriginal", "DateTime"):
        m = re.search(r"(\d{4})-(\d{2})-(\d{2})", _strip_html(meta.get(key, {}).get("value", "")))
        if m:
            try:
                return dt.date(int(m[1]), int(m[2]), int(m[3]))
            except ValueError:
                pass
    return None


def is_recent(d: "dt.date | None", days: int) -> bool:
    return d is not None and (dt.date.today() - d).days <= days


def _strip_html(s: str) -> str:
    return re.sub(r"<[^>]+>", "", s or "").strip()


def _download(url: str) -> Image.Image:
    import time
    for attempt in range(3):
        r = requests.get(url, headers=UA, timeout=60)
        if r.status_code != 429:
            break
        time.sleep(5 * (attempt + 1))
    r.raise_for_status()
    return Image.open(io.BytesIO(r.content)).convert("RGB")


def commons_search(params: dict) -> list[dict]:
    """Commons API search with retries; logs API errors instead of hiding them."""
    import time
    for attempt in range(6):
        time.sleep(1.5)  # be gentle: Commons search throttles bursts
        try:
            r = requests.get("https://commons.wikimedia.org/w/api.php", params=params, headers=UA, timeout=30)
            if r.status_code == 429:
                raise RuntimeError("HTTP 429")
            r.raise_for_status()
            data = r.json()
            if "error" in data:
                raise RuntimeError(data["error"].get("info", data["error"]))
            pages = data.get("query", {}).get("pages", {})
            return sorted(pages.values(), key=lambda p: p.get("index", 99))
        except Exception as e:
            print(f"Commons search error (try {attempt + 1}): {e}")
            time.sleep(min(60, 10 * 2 ** attempt))
    return []


_STOP = {"the", "and", "for", "with", "from", "into", "of", "in", "on", "at", "to", "a", "an",
         "file", "photo", "video", "footage", "remarks", "december", "november", "january"}


def relevant(query: str, title: str) -> bool:
    """Commons search is loose: require at least half of the query's key words in the file title."""
    words = [w for w in re.findall(r"[a-z0-9]+", query.lower())
             if len(w) >= 3 and w not in _STOP and not re.fullmatch(r"(19|20)\d\d", w)]
    if not words:
        return True
    t = re.sub(r"[^a-z0-9]+", " ", title.lower())
    hits = sum(1 for w in words if re.search(rf"\b{re.escape(w)}", t))
    return hits >= max(1, len(words) // 2)


def from_commons(query: str, recent_days: int | None = None, person: bool = False) -> Photo | None:
    """person=True: the file name must contain the person's surname, portraits first."""
    exact = query.startswith("File:")  # an exact file chosen by the script writer (no search needed)
    box = None   # 'File:X.jpg#crop=0,0.08,1,1' keeps that part (fractions x0,y0,x1,y1), e.g. to cut a watermark
    if exact and "#crop=" in query:
        query, _, c = query.partition("#crop=")
        box = [float(v) for v in c.split(",")[:4]]
    params = {
        "action": "query", "format": "json", "generator": "search",
        "gsrnamespace": 6, "gsrsearch": f"{query} filetype:bitmap", "gsrlimit": 20 if person else 10,
        "prop": "imageinfo", "iiprop": "url|extmetadata|size", "iiurlwidth": 1600,
    }
    if exact:
        params = {"action": "query", "format": "json", "titles": query,
                  "prop": "imageinfo", "iiprop": "url|extmetadata|size", "iiurlwidth": 1600}
        person = False
    surname = query.split()[-1].lower() if person else ""
    candidates = []
    for p in commons_search(params):
        info = (p.get("imageinfo") or [{}])[0]
        meta = info.get("extmetadata", {})
        lic = _strip_html(meta.get("LicenseShortName", {}).get("value", ""))
        if not OK_LICENSES.search(lic) or BAD_LICENSES.search(lic):
            continue
        w, h = info.get("width", 0), info.get("height", 0)
        if w < 800 and h < 800:
            continue
        date = commons_date(meta)
        if recent_days is not None and not is_recent(date, recent_days):
            continue
        if person and surname not in p["title"].lower():
            continue
        if not person and not exact and not relevant(query, p["title"]):
            print(f"  skip photo {p['title']}: not about {query!r}")
            continue
        # people: prefer portrait-shaped photos (usually one face, well framed)
        rank = (0 if (not person or h >= 0.9 * w) else 1, p.get("index", 99))
        candidates.append((rank, p, info, meta, lic, date))
    for _, p, info, meta, lic, date in sorted(candidates, key=lambda c: c[0]):
        try:
            img = _download(info.get("thumburl") or info["url"])
        except Exception as e:
            print(f"Photo download failed ({p['title']}): {e}")
            continue
        if box:
            w, h = img.size
            img = img.crop((int(box[0] * w), int(box[1] * h), int(box[2] * w), int(box[3] * h)))
        author = _strip_html(meta.get("Artist", {}).get("value", "")) or "Unknown author"
        print(f"Photo: {p['title']}")
        return Photo(img, f"{author[:80]} / Wikimedia Commons, {lic}", date)
    return None


def from_nasa(query: str) -> Photo | None:
    """NASA Image Library: real space/science photos, generally public domain."""
    r = requests.get("https://images-api.nasa.gov/search",
                     params={"q": query, "media_type": "image"}, headers=UA, timeout=30)
    r.raise_for_status()
    for item in r.json().get("collection", {}).get("items", [])[:5]:
        href = (item.get("links") or [{}])[0].get("href", "")
        if not href:
            continue
        data = (item.get("data") or [{}])[0]
        for url in (href.replace("~thumb", "~large"), href):
            try:
                img = _download(url)
            except Exception:
                continue
            if img.width >= 800:
                return Photo(img, f"{data.get('center') or 'NASA'} / NASA, public domain")
    return None


def from_pexels(query: str) -> Photo | None:
    key = os.getenv("PEXELS_API_KEY")
    if not key:
        return None
    r = requests.get("https://api.pexels.com/v1/search",
                     params={"query": query, "orientation": "portrait", "per_page": 1},
                     headers={"Authorization": key}, timeout=30)
    r.raise_for_status()
    photos = r.json().get("photos", [])
    if not photos:
        return None
    p = photos[0]
    return Photo(_download(p["src"]["large2x"]), f"{p['photographer']} / Pexels")


def from_url(spec: str) -> Photo | None:
    """'URL:https://.../photo.jpg#credit=Fontana Police,crop=x0,y0,x1,y1': an official handout photo
    picked by the script writer, shown with its on-screen credit."""
    url, _, opts = spec[4:].partition("#")
    credit, box = "", None
    for part in re.split(r",(?=[a-z]+=)", opts):
        k, _, v = part.partition("=")
        if k == "credit":
            credit = v
        elif k == "crop":
            box = [float(x) for x in v.split(",")[:4]]
    img = _download(url)
    if box:
        w, h = img.size
        img = img.crop((int(box[0] * w), int(box[1] * h), int(box[2] * w), int(box[3] * h)))
    print(f"Photo: {url}")
    return Photo(img, f"PHOTO: {credit}" if credit else url.split("/")[2])


def find_photo(query: str, space: bool = False, recent_days: int | None = None,
               allow_stock: bool = False, person: bool = False) -> Photo | None:
    """recent_days: only accept photos taken in the last N days (photos of the event itself)."""
    if query.startswith("URL:"):
        try:
            return from_url(query)
        except Exception as e:
            print(f"Photo URL failed ({query!r}): {e}")
            return None
    if recent_days is not None:
        try:
            return from_commons(query, recent_days)
        except Exception as e:
            print(f"Image search failed (recent, {query!r}): {e}")
            return None
    if person:
        try:
            return from_commons(query, person=True)
        except Exception as e:
            print(f"Image search failed (person, {query!r}): {e}")
            return None
    # NASA only for space/science stories, otherwise it returns unrelated space photos.
    sources = (from_nasa, from_commons) if space else (from_commons,)
    if allow_stock:  # generic stock photos only for generic things, never for named people/places
        sources += (from_pexels,)
    for source in sources:
        try:
            photo = source(query)
        except Exception as e:
            print(f"Image search failed ({source.__name__}, {query!r}): {e}")
            continue
        if photo:
            return photo
    return None
