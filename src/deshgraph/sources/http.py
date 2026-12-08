"""Cached, polite HTTP for source APIs.

Every response is cached on disk under the data directory (git-ignored), keyed by URL and
parameters with any API key removed, so keys never reach the cache or logs. Set
DESHGRAPH_OFFLINE=1 to forbid network access: a rerun must then be served entirely from
the cache (the brief's Milestone 3 check).
"""

from __future__ import annotations

import hashlib
import json
import os
import time
import urllib.parse
import urllib.request
from pathlib import Path

SECRET_PARAMS = {"api_key", "mailto", "key", "token"}


class OfflineCacheMiss(RuntimeError):
    pass


class CachedClient:
    def __init__(self, cache_dir: Path, min_interval: float = 0.05, headers: dict | None = None, opener=None):
        self.cache_dir = Path(cache_dir)
        self.min_interval = min_interval
        self.headers = headers or {}
        self._last = 0.0
        self._opener = opener or urllib.request.urlopen
        self.hits = 0
        self.misses = 0

    def _key(self, url: str, params: dict) -> Path:
        public = sorted((k, str(v)) for k, v in params.items() if k not in SECRET_PARAMS)
        digest = hashlib.sha256(json.dumps([url, public]).encode()).hexdigest()[:32]
        return self.cache_dir / f"{digest}.json"

    def get_json(self, url: str, params: dict | None = None) -> dict:
        params = {k: v for k, v in (params or {}).items() if v not in (None, "")}
        path = self._key(url, params)
        if path.exists():
            self.hits += 1
            return json.loads(path.read_text(encoding="utf-8"))
        if os.environ.get("DESHGRAPH_OFFLINE") == "1":
            raise OfflineCacheMiss(f"not in cache and DESHGRAPH_OFFLINE=1: {url}")
        wait = self.min_interval - (time.monotonic() - self._last)
        if wait > 0:
            time.sleep(wait)
        full = url + ("?" + urllib.parse.urlencode(params) if params else "")
        req = urllib.request.Request(full, headers=self.headers)
        with self._opener(req, timeout=60) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        self._last = time.monotonic()
        self.misses += 1
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data), encoding="utf-8")
        return data
