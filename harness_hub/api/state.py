"""Runtime HubState and shared HTTP constants."""

from __future__ import annotations

import json
import threading
import urllib.request
from pathlib import Path
from typing import Any

from ..config import CACHE_PATH, HUB_ROOT, load_config
from ..paths import path_key
from ..registry import build_unified_index

STUDIO_DIR = HUB_ROOT / "studio"
STUDIO_DIST_DIR = STUDIO_DIR / "dist"
_DIRECT_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class HubState:
    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.cfg = load_config()
        self.index: dict[str, Any] = {}
        self.load_or_scan()

    def load_or_scan(self) -> dict[str, Any]:
        with self.lock:
            self.cfg = load_config()
            if CACHE_PATH.exists():
                try:
                    self.index = json.loads(CACHE_PATH.read_text(encoding="utf-8"))
                    by_h = (self.index.get("stats") or {}).get("by_harness") or {}
                    if self.index.get("projects") is not None and "t3code" in by_h:
                        return self.index
                except Exception:
                    pass
            self.index = build_unified_index(self.cfg, save_cache=True)
            return self.index

    def rescan(self) -> dict[str, Any]:
        with self.lock:
            self.cfg = load_config()
            self.index = build_unified_index(self.cfg, save_cache=True)
            return self.index

    def find_project(self, key_or_id: str) -> dict[str, Any] | None:
        pk = path_key(key_or_id)
        for p in self.index.get("projects", []):
            if p["id"] == key_or_id or p["path_key"] == pk or p["path"] == key_or_id:
                return p
        return None

    def find_conversation(self, uid: str) -> dict[str, Any] | None:
        for c in self.index.get("conversations", []):
            if c["uid"] == uid:
                return c
        return None


