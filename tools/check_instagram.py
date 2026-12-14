"""Check that the Instagram token works, without posting anything."""
import os
import sys

import requests

from bot.instagram import API_VERSION, login_kind

token, ig = os.environ["IG_ACCESS_TOKEN"].strip(), os.environ["IG_USER_ID"].strip()
kind = login_kind(token)
host = "graph.facebook.com" if kind == "facebook" else "graph.instagram.com"
print(f"Token type: {kind} (starts with {token[:3]}...), host: {host}")
ok = True
for path, fields in [(ig, "username,name,followers_count,media_count"),
                     (f"{ig}/content_publishing_limit", "quota_usage,config")]:
    r = requests.get(f"https://{host}/{API_VERSION}/{path}",
                     params={"fields": fields, "access_token": token}, timeout=30)
    print(path.replace(ig, "IG_USER", 1) if path.startswith(ig) else path, r.status_code, r.text[:500])
    ok &= r.ok
if kind == "facebook":
    r = requests.get(f"https://graph.facebook.com/{API_VERSION}/me/permissions",
                     params={"access_token": token}, timeout=30)
    print("permissions", r.status_code, r.text[:500])
    for path, params in [("me", {"fields": "id,name"}),
                         ("debug_token", {"input_token": token}),
                         ("me/accounts", {"fields": "name,instagram_business_account"})]:
        r = requests.get(f"https://graph.facebook.com/{API_VERSION}/{path}",
                         params={**params, "access_token": token}, timeout=30)
        print(path, r.status_code, r.text[:1500])
sys.exit(0 if ok else 1)
