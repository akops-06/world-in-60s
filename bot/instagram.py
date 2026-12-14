"""Publish a Reel to Instagram. Two ways, chosen by IG_LOGIN:

- "instagram" (default): Instagram API with Instagram Login (graph.instagram.com).
  No Facebook Page needed. Instagram downloads the video from a public URL.
- "facebook": Facebook Login for Business (graph.facebook.com) with a resumable
  upload of the local file. Needs the account linked to a Facebook Page.

Docs: https://developers.facebook.com/docs/instagram-platform/content-publishing/
"""

from __future__ import annotations

import time
from pathlib import Path

import requests

API_VERSION = "v21.0"
GRAPH = f"https://graph.facebook.com/{API_VERSION}"
RUPLOAD = f"https://rupload.facebook.com/ig-api-upload/{API_VERSION}"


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

    # 2) Upload the bytes
    data = video.read_bytes()
    _check(requests.post(
        f"{RUPLOAD}/{cid}",
        headers={**auth, "offset": "0", "file_size": str(len(data))},
        data=data, timeout=600,
    ))

    # 3) Wait for processing
    deadline = time.time() + timeout_s
    while True:
        status = _check(requests.get(
            f"{GRAPH}/{cid}", params={"fields": "status_code,status"},
            headers=auth, timeout=60,
        ))
        code = status.get("status_code")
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
