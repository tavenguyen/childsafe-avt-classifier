"""Layer-2 URL reputation checker (local long-tail blocklist + Google Safe Browsing v4)."""

from __future__ import annotations

import logging
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import httpx

from childsafe_api.core.net_guard import validate_rfc1035_hostname
from childsafe_api.domain.models import UrlCheckOutput
from childsafe_api.domain.protocols import StateStore

logger = logging.getLogger(__name__)

_GSB_ENDPOINT = "https://safebrowsing.googleapis.com/v4/threatMatches:find"
_GSB_THREAT_TYPES = [
    "MALWARE",
    "SOCIAL_ENGINEERING",
    "UNWANTED_SOFTWARE",
    "POTENTIALLY_HARMFUL_APPLICATION",
]


def _load_blocklist(path: Path | None) -> frozenset[str]:
    if path is None or not path.is_file():
        return frozenset()
    entries: set[str] = set()
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            cleaned = line.strip().lower().rstrip(".")
            if not cleaned or cleaned.startswith("#"):
                continue
            entries.add(cleaned)
    except OSError:
        logger.warning("Failed to read long-tail blocklist file")
        return frozenset()
    return frozenset(entries)


def _match_blocklist(hostname: str, blocklist: frozenset[str]) -> bool:
    if hostname in blocklist:
        return True
    parts = hostname.split(".")
    for idx in range(1, len(parts) - 1):
        suffix = ".".join(parts[idx:])
        if suffix in blocklist:
            return True
    return False


class HybridUrlChecker:
    """Checks RFC-1035 hostnames against cache, local blocklist, and GSB v4 proxy."""

    def __init__(
        self,
        *,
        state_store: StateStore,
        blocklist_path: Path | None = None,
        safe_browsing_api_key: str = "",
        max_daily_gsb_calls: int = 500,
        cache_ttl_sec: int = 21_600,
        timeout_sec: float = 3.0,
    ) -> None:
        self._state_store = state_store
        self._blocklist = _load_blocklist(blocklist_path)
        self._api_key = safe_browsing_api_key.strip()
        self._max_daily_gsb_calls = max(0, max_daily_gsb_calls)
        self._cache_ttl_sec = max(1, cache_ttl_sec)
        self._timeout_sec = timeout_sec
        self._gsb_date: date = datetime.now(UTC).date()
        self._gsb_calls: int = 0

    def _consume_gsb_quota(self) -> bool:
        today = datetime.now(UTC).date()
        if today != self._gsb_date:
            self._gsb_date = today
            self._gsb_calls = 0
        if not self._api_key or self._gsb_calls >= self._max_daily_gsb_calls:
            return False
        self._gsb_calls += 1
        return True

    async def _query_gsb(self, hostname: str) -> tuple[bool, str | None] | None:
        body: dict[str, Any] = {
            "client": {"clientId": "childsafe-avt", "clientVersion": "1.0.0"},
            "threatInfo": {
                "threatTypes": _GSB_THREAT_TYPES,
                "platformTypes": ["ANY_PLATFORM"],
                "threatEntryTypes": ["URL"],
                "threatEntries": [{"url": f"https://{hostname}/"}],
            },
        }
        try:
            async with httpx.AsyncClient(
                verify=True,
                follow_redirects=False,
                timeout=self._timeout_sec,
            ) as client:
                response = await client.post(
                    _GSB_ENDPOINT,
                    params={"key": self._api_key},
                    json=body,
                )
            if response.status_code != 200:
                logger.warning("GSB check failed with status %s", response.status_code)
                return None
            data = response.json()
        except (httpx.HTTPError, ValueError):
            logger.warning("GSB lookup failed soft to local blocklist")
            return None

        matches = data.get("matches")
        if isinstance(matches, list) and matches:
            first = matches[0]
            threat_type = str(first.get("threatType", "unsafe")) if isinstance(first, dict) else "unsafe"
            return True, threat_type.lower()
        return False, None

    async def check(self, hostname: str) -> UrlCheckOutput:
        """Check whether a hostname is blocked using cache, blocklist, and optional GSB."""
        normalized = validate_rfc1035_hostname(hostname)
        cache_key = f"url_check:{normalized}"

        cached = await self._state_store.get_url_cache(cache_key)
        if cached is not None:
            return UrlCheckOutput(
                hostname=normalized,
                blocked=bool(cached.get("blocked", False)),
                category=str(cached["category"]) if cached.get("category") is not None else None,
                cache_hit=True,
                source=str(cached.get("source", "cache")),
            )

        if _match_blocklist(normalized, self._blocklist):
            payload = {
                "blocked": True,
                "category": "blocklist_longtail",
                "source": "blocklist",
            }
            await self._state_store.set_url_cache(cache_key, payload, self._cache_ttl_sec)
            return UrlCheckOutput(
                hostname=normalized,
                blocked=True,
                category="blocklist_longtail",
                cache_hit=False,
                source="blocklist",
            )

        if self._consume_gsb_quota():
            gsb_result = await self._query_gsb(normalized)
            if gsb_result is not None:
                blocked, category = gsb_result
                payload = {
                    "blocked": blocked,
                    "category": category,
                    "source": "gsb",
                }
                await self._state_store.set_url_cache(cache_key, payload, self._cache_ttl_sec)
                return UrlCheckOutput(
                    hostname=normalized,
                    blocked=blocked,
                    category=category,
                    cache_hit=False,
                    source="gsb",
                )

        payload = {"blocked": False, "category": None, "source": "local_allow"}
        await self._state_store.set_url_cache(cache_key, payload, self._cache_ttl_sec)
        return UrlCheckOutput(
            hostname=normalized,
            blocked=False,
            category=None,
            cache_hit=False,
            source="local_allow",
        )
