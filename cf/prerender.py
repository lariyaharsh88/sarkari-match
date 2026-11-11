"""Render the read-only pages to static HTML in public/, so Cloudflare serves them as assets
without starting the Python Worker (which has a multi-second cold start).

Only pages that are the same for every visitor are rendered. Anything with a form result,
query-string prefill, secrets or per-user data (/match, /alerts, /alerts/manage, /admin,
/api, legal pages that show CONTACT_EMAIL) stays dynamic. Run from cf/ after build.sh copies src/.
"""
import json
import os
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC, OUT = HERE / "src", HERE / "public"
cfg = json.loads(re.sub(r"^\s*//.*$", "", (HERE / "wrangler.jsonc").read_text(), flags=re.M))
for k, v in cfg.get("vars", {}).items():
    os.environ.setdefault(k, v)
sys.path.insert(0, str(SRC))

from fastapi.testclient import TestClient  # noqa: E402
from web.app import QUALIFICATION_LEVELS, Data, app  # noqa: E402

client = TestClient(app)
paths = ["/", "/sitemap.xml", "/robots.txt"]
paths += [f"/jobs/{n.slug}" for n in Data.items]
paths += [f"/board/{b}" for b in sorted({n.board for n in Data.items})]
paths += [f"/qualification/{q}" for q in QUALIFICATION_LEVELS]

for p in paths:
    r = client.get(p)
    if r.status_code != 200:
        print(f"[prerender] skip {p}: {r.status_code}")
        continue
    target = OUT / ("index.html" if p == "/" else (p.lstrip("/") + ("" if "." in p.rsplit("/", 1)[-1] else ".html")))
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(r.content)
print(f"[prerender] {len(paths)} pages")
