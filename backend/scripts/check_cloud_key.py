"""Check the OpenRouter key stored in Secret Manager, WITHOUT printing it.

    python scripts/check_cloud_key.py          (from backend/, or give the full path)

Prints only facts about the key (length, unusual characters) and whether OpenRouter accepts it,
with its credit limit. Sends no question and no data. Uses your own gcloud sign-in to read the secret.
"""
import json
import subprocess
import sys
import urllib.error
import urllib.request

SECRET = "voxquery-openrouter-key"
PROJECT = "vaibhav-database-517707"

out = subprocess.run(
    f"gcloud secrets versions access latest --secret {SECRET} --project {PROJECT}",
    capture_output=True, shell=True)
if out.returncode != 0:
    sys.exit("Could not read the secret (are you signed in to gcloud?)")
clean = out.stdout.decode("utf-8", errors="replace").strip()
del out

print("length                     :", len(clean))
print("starts with sk-or-v1-      :", clean.startswith("sk-or-v1-"))
odd = sorted({f"U+{ord(c):04X}" for c in clean if not ((c.isascii() and c.isalnum()) or c in "-_")})
print("hidden or unusual characters:", odd or "none")

req = urllib.request.Request("https://openrouter.ai/api/v1/key", headers={"Authorization": "Bearer " + clean})
del clean
try:
    with urllib.request.urlopen(req, timeout=30) as r:
        d = json.loads(r.read()).get("data", {})
        print("OpenRouter accepts the key :", "yes")
        print("credit limit / remaining   :", d.get("limit"), "/", d.get("limit_remaining"))
except urllib.error.HTTPError as e:
    print("OpenRouter accepts the key : NO, HTTP", e.code, e.read().decode(errors="replace")[:300])
