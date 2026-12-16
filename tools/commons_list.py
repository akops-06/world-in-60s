"""List Wikimedia Commons videos for a search (title, size, length, date, licence). Free."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from bot.images import _strip_html, commons_date, commons_search  # noqa: E402

for q in sys.argv[1:]:
    if q.startswith("img:"):  # image search: print candidate files
        pages = commons_search({"action": "query", "format": "json", "generator": "search", "gsrnamespace": 6,
                                "gsrsearch": f"{q[4:]} filetype:bitmap", "gsrlimit": 25,
                                "prop": "imageinfo", "iiprop": "size|extmetadata"})
        print(f"== {q}: {len(pages)}")
        for p in pages:
            i = (p.get("imageinfo") or [{}])[0]
            lic = _strip_html(i.get("extmetadata", {}).get("LicenseShortName", {}).get("value", ""))
            print(f"{commons_date(i.get('extmetadata', {}))} | {i.get('width')}x{i.get('height')} | {lic} | {p['title']}")
        continue
    pages = commons_search({"action": "query", "format": "json", "generator": "search", "gsrnamespace": 6,
                            "gsrsearch": f"{q} filetype:video", "gsrlimit": 40, "gsrsort": "create_timestamp_desc",
                            "prop": "videoinfo", "viprop": "url|size|extmetadata|mediatype|dimensions"})
    print(f"== {q}: {len(pages)}")
    for p in pages:
        i = (p.get("videoinfo") or [{}])[0]
        m = i.get("extmetadata", {})
        lic = _strip_html(m.get("LicenseShortName", {}).get("value", ""))
        print(f"{commons_date(m)} | {i.get('width')}x{i.get('height')} | {float(i.get('duration') or 0):.0f}s | {lic} | {p['title']}")
