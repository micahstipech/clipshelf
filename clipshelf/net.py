"""Tiny HTTP helpers (stdlib only). No analytics, no accounts, no identifiers."""
import os
import ssl
import time
import urllib.error
import urllib.request

BROWSER_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

_ctx = ssl.create_default_context()


def get(url, ua=BROWSER_UA, timeout=30, retries=3):
    last = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": ua})
            with urllib.request.urlopen(req, timeout=timeout, context=_ctx) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            last = e
            if e.code in (429, 500, 502, 503, 504):
                time.sleep(1.5 * (attempt + 1))
                continue
            raise
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            last = e
            time.sleep(1.5 * (attempt + 1))
    raise last


def download(url, dest, progress=None, ua=BROWSER_UA):
    """Stream url to dest. progress(done_bytes, total_bytes)."""
    req = urllib.request.Request(url, headers={"User-Agent": ua})
    tmp = str(dest) + ".part"
    with urllib.request.urlopen(req, timeout=60, context=_ctx) as r, open(tmp, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        done = 0
        while True:
            chunk = r.read(1 << 16)
            if not chunk:
                break
            f.write(chunk)
            done += len(chunk)
            if progress:
                progress(done, total)
    os.replace(tmp, dest)
