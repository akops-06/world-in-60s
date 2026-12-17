"""Print recent posts with their reach/views, read-only (nothing is posted or changed)."""
import os

import requests

from bot.instagram import API_VERSION, login_kind

token, ig = os.environ["IG_ACCESS_TOKEN"].strip(), os.environ["IG_USER_ID"].strip()
host = "graph.facebook.com" if login_kind(token) == "facebook" else "graph.instagram.com"
base = f"https://{host}/{API_VERSION}"
r = requests.get(f"{base}/{ig}/media", params={
    "fields": "id,caption,timestamp,permalink,media_product_type,like_count,comments_count",
    "limit": 15, "access_token": token}, timeout=30)
print("media", r.status_code)
for m in r.json().get("data", []):
    print("\n==", m["timestamp"], m.get("permalink"), m.get("media_product_type"),
          "likes", m.get("like_count"), "comments", m.get("comments_count"))
    print("caption:", (m.get("caption") or "").replace("\n", " | ")[:400])
    for metrics in ["views,reach,shares,saved,total_interactions,ig_reels_avg_watch_time",
                    "reach,shares,saved,total_interactions"]:
        q = requests.get(f"{base}/{m['id']}/insights",
                         params={"metric": metrics, "access_token": token}, timeout=30)
        if q.ok:
            print("insights:", {d["name"]: (d.get("values") or [{}])[0].get("value") for d in q.json()["data"]})
            break
        print("insights error:", q.text[:300])
