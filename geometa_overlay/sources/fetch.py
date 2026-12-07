"""A polite HTTP client for the data adapters.

Rules:
  - robots.txt is checked before every request; a disallowed URL is never fetched.
    Missing robots.txt follows RFC 9309: a 4xx answer (no file, or a storage bucket that
    answers 403 for any unknown key) means no restrictions; 429, 5xx or no answer at all
    means "assume everything is disallowed";
  - one request at a time per site, with a pause between requests;
  - an honest User-Agent;
  - a disk cache with ETag / Last-Modified: a second run downloads only what changed;
  - retries with backoff on 429 / 5xx, honouring Retry-After;
  - no attempt to get around logins, CAPTCHAs or bot protection.
"""
from __future__ import annotations

import hashlib
import json
import time
import urllib.robotparser
from pathlib import Path
from urllib.parse import urlsplit

import requests

from .. import __version__

USER_AGENT = (f"geometa-overlay/{__version__} (open-source Street View trainer; "
              "personal-use data download; respects robots.txt)")


class Blocked(RuntimeError):
    """robots.txt disallows the URL, or the site refuses automated access."""


class PoliteFetcher:
    def __init__(self, cache_dir: Path, delay: float = 1.5, retries: int = 3, timeout: float = 30,
                 session: requests.Session | None = None):
        self.cache_dir = cache_dir
        self.delay = delay
        self.retries = retries
        self.timeout = timeout
        self.session = session or requests.Session()
        self.session.headers["User-Agent"] = USER_AGENT
        self._robots: dict[str, urllib.robotparser.RobotFileParser] = {}
        self._last: dict[str, float] = {}

    # ------------------------------------------------------------ robots.txt
    def robots(self, url: str) -> urllib.robotparser.RobotFileParser:
        parts = urlsplit(url)
        base = f"{parts.scheme}://{parts.netloc}"
        if base not in self._robots:
            rp = urllib.robotparser.RobotFileParser()
            try:
                r = self.session.get(base + "/robots.txt", timeout=self.timeout)
                if r.status_code == 429 or r.status_code >= 500:
                    rp.disallow_all = True   # unreachable: assume everything is disallowed
                elif r.status_code >= 400:
                    rp.allow_all = True      # unavailable (RFC 9309, 2.3.1.3): no restrictions
                else:
                    rp.parse(r.text.splitlines())
            except requests.RequestException:
                rp.disallow_all = True
            self._robots[base] = rp
        return self._robots[base]

    def allowed(self, url: str) -> bool:
        return self.robots(url).can_fetch(USER_AGENT, url)

    # ------------------------------------------------------------ fetching
    def _wait(self, host: str) -> None:
        last = self._last.get(host)
        if last is not None:
            pause = self.delay - (time.monotonic() - last)
            if pause > 0:
                time.sleep(pause)
        self._last[host] = time.monotonic()

    def _cache_paths(self, url: str) -> tuple[Path, Path]:
        key = hashlib.sha1(url.encode("utf-8")).hexdigest()
        d = self.cache_dir / key[:2]
        return d / key, d / (key + ".json")

    def get(self, url: str, use_cache: bool = True) -> bytes:
        """The body of a URL (from the cache if the server says it did not change)."""
        if not self.allowed(url):
            raise Blocked(f"robots.txt disallows {url}")
        body_path, meta_path = self._cache_paths(url)
        headers = {}
        if use_cache and body_path.exists() and meta_path.exists():
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            if meta.get("etag"):
                headers["If-None-Match"] = meta["etag"]
            if meta.get("last_modified"):
                headers["If-Modified-Since"] = meta["last_modified"]
        host = urlsplit(url).netloc
        for attempt in range(self.retries + 1):
            self._wait(host)
            try:
                r = self.session.get(url, headers=headers, timeout=self.timeout)
            except requests.RequestException:
                if attempt == self.retries:
                    raise
                time.sleep(2 ** attempt)
                continue
            if r.status_code == 304 and body_path.exists():
                return body_path.read_bytes()
            if r.status_code in (429, 500, 502, 503, 504) and attempt < self.retries:
                retry_after = r.headers.get("Retry-After", "")
                time.sleep(float(retry_after) if retry_after.isdigit() else 2 ** (attempt + 1))
                continue
            if r.status_code in (401, 403):
                raise Blocked(f"{url}: HTTP {r.status_code} (the site refuses automated access)")
            r.raise_for_status()
            body_path.parent.mkdir(parents=True, exist_ok=True)
            body_path.write_bytes(r.content)
            meta_path.write_text(json.dumps({"url": url, "etag": r.headers.get("ETag"),
                                             "last_modified": r.headers.get("Last-Modified")}), encoding="utf-8")
            return r.content
        raise RuntimeError(f"giving up on {url}")

    def get_text(self, url: str) -> str:
        return self.get(url).decode("utf-8", errors="replace")

    def download(self, url: str, dest: Path) -> bool:
        """Saves a file once; returns False if it already exists."""
        if dest.exists():
            return False
        data = self.get(url, use_cache=False)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
        return True
