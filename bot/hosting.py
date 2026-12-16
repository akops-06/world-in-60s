"""Give a rendered video a public URL by attaching it to a GitHub Release.

Needed for the "Instagram API with Instagram Login" flow, which only accepts a
public video_url. Works when the repository is public. Old releases are pruned.
"""

from __future__ import annotations

import os
from pathlib import Path

import requests

API = "https://api.github.com"


def _headers() -> dict:
    return {"Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}",
            "Accept": "application/vnd.github+json"}


def publish_file(path: Path, tag: str, keep: int = 10) -> str:
    repo = os.environ["GITHUB_REPOSITORY"]
    r = requests.post(f"{API}/repos/{repo}/releases", headers=_headers(), timeout=60,
                      json={"tag_name": tag, "name": tag, "body": "Reel video (auto)", "prerelease": True})
    if r.status_code == 422:   # this tag exists already (an earlier, failed attempt): reuse its release
        r = requests.get(f"{API}/repos/{repo}/releases/tags/{tag}", headers=_headers(), timeout=60)
        r.raise_for_status()
        for asset in r.json().get("assets", []):
            if asset["name"] == path.name:
                return asset["browser_download_url"]
    r.raise_for_status()
    rel = r.json()
    upload = rel["upload_url"].split("{")[0]
    with path.open("rb") as f:
        a = requests.post(upload, params={"name": path.name}, data=f, timeout=600,
                          headers={**_headers(), "Content-Type": "video/mp4"})
    a.raise_for_status()
    _prune(repo, keep)
    return a.json()["browser_download_url"]


def _prune(repo: str, keep: int) -> None:
    rels = requests.get(f"{API}/repos/{repo}/releases", params={"per_page": 100},
                        headers=_headers(), timeout=60).json()
    reels = [x for x in rels if str(x.get("tag_name", "")).startswith("reel-")]
    for old in reels[keep:]:
        requests.delete(f"{API}/repos/{repo}/releases/{old['id']}", headers=_headers(), timeout=60)
        requests.delete(f"{API}/repos/{repo}/git/refs/tags/{old['tag_name']}", headers=_headers(), timeout=60)
