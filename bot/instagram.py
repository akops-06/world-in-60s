"""Publish a Reel to Instagram. Two ways, picked from the token (or IG_LOGIN):

- "facebook": a Facebook Graph token (starts with "EAA", e.g. a Business Manager
  System User token that never expires). Uses graph.facebook.com with a resumable
  upload of the local file, so the repo can stay private.
- "instagram": an Instagram Login token (starts with "IG"). Uses
  graph.instagram.com; Instagram downloads the video from a public URL.

Docs: https://developers.facebook.com/docs/instagram-platform/content-publishing/
"""

from __future__ import annotations

import os
import time
from pathlib import Path

import requests

API_VERSION = "v26.0"
GRAPH = f"https://graph.facebook.com/{API_VERSION}"
RUPLOAD = f"https://rupload.facebook.com/ig-api-upload/{API_VERSION}"


def login_kind(token: str) -> str:
    forced = (os.getenv("IG_LOGIN") or "").strip().lower()
    if forced in ("facebook", "instagram"):
        return forced
    return "instagram" if token.startswith("IG") else "facebook"


def _check(resp: requests.Response) -> dict:
    if not resp.ok:
        raise RuntimeError(f"Instagram API error {resp.status_code}: {resp.text}")
    return resp.json()


def _wait_and_publish(graph: str, cid: str, ig_user_id: str, params_auth: dict,
                      headers: dict, timeout_s: int) -> str:
    deadline = time.time() + timeout_s
    while True:
        status = _check(requests.get(f"{graph}/{cid}", params={"fields": "status_code,status", **params_auth},
                                     headers=headers, timeout=60))
        code = status.get("status_code")
        if code == "FINISHED":
            break
        if code in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"Container failed: {status}")
        if time.time() > deadline:
            raise TimeoutError(f"Container not ready after {timeout_s}s: {status}")
        time.sleep(10)
    result = _check(requests.post(f"{graph}/{ig_user_id}/media_publish",
                                  params={"creation_id": cid, **params_auth}, headers=headers, timeout=60))
    return result["id"]


def publish_reel_from_url(video_url: str, caption: str, ig_user_id: str, token: str,
                          cover_url: str | None = None, timeout_s: int = 900) -> str:
    """Instagram Login flow (graph.instagram.com)."""
    graph = f"https://graph.instagram.com/{API_VERSION}"
    auth = {"access_token": token}
    params = {"media_type": "REELS", "video_url": video_url, "caption": caption,
              "share_to_feed": "true", **auth}
    if cover_url:
        params["cover_url"] = cover_url
    cid = _check(requests.post(f"{graph}/{ig_user_id}/media", params=params, timeout=60))["id"]
    return _wait_and_publish(graph, cid, ig_user_id, auth, {}, timeout_s)


def publish_reel(video: Path, caption: str, ig_user_id: str, token: str,
                 timeout_s: int = 600) -> str:
    auth = {"Authorization": f"OAuth {token}"}

    # 1) Create a resumable REELS container
    container = _check(requests.post(
        f"{GRAPH}/{ig_user_id}/media",
        params={"media_type": "REELS", "upload_type": "resumable",
                "caption": caption, "share_to_feed": "true"},
        headers=auth, timeout=60,
    ))
    cid = container["id"]
    print(f"Container: {container}")
    upload_url = container.get("uri") or f"{RUPLOAD}/{cid}"

    # 2) Upload the bytes
    data = video.read_bytes()
    up = requests.post(upload_url, headers={**auth, "offset": "0", "file_size": str(len(data))},
                       data=data, timeout=600)
    if not up.ok:
        print("Upload failed:", up.status_code, up.text, dict(up.headers))
        st = requests.get(f"{GRAPH}/{cid}", params={"fields": "status_code,status"}, headers=auth, timeout=60)
        print("Container status:", st.text)
        me = requests.get(f"{GRAPH}/{ig_user_id}", params={"fields": "username,account_type"}, headers=auth,
                          timeout=60)
        print("Account:", me.text)
        # Meta sometimes answers the upload with an error although it received the bytes and the
        # container goes on processing; only give up if the container itself does not finish.
        if "IN_PROGRESS" not in st.text and "FINISHED" not in st.text:
            _check(up)

    # 3) Wait for processing
    deadline = time.time() + timeout_s
    while True:
        status = _check(requests.get(
            f"{GRAPH}/{cid}", params={"fields": "status_code,status"},
            headers=auth, timeout=60,
        ))
        code = status.get("status_code")
        print("Container:", status)
        if code == "FINISHED":
            break
        if code in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"Container failed: {status}")
        if time.time() > deadline:
            raise TimeoutError(f"Container not ready after {timeout_s}s: {status}")
        time.sleep(10)

    # 4) Publish
    result = _check(requests.post(
        f"{GRAPH}/{ig_user_id}/media_publish",
        params={"creation_id": cid}, headers=auth, timeout=60,
    ))
    return result["id"]


def publish_reel_by_url_fb(video_url: str, caption: str, ig_user_id: str, token: str,
                           timeout_s: int = 900) -> str:
    """Facebook Login flow, video fetched by Meta from a public URL (no rupload)."""
    auth = {"Authorization": f"OAuth {token}"}
    c = _check(requests.post(f"{GRAPH}/{ig_user_id}/media", headers=auth, timeout=60,
                             params={"media_type": "REELS", "video_url": video_url,
                                     "caption": caption, "share_to_feed": "true"}))
    print("Container:", c)
    return _wait_and_publish(GRAPH, c["id"], ig_user_id, {}, auth, timeout_s)
