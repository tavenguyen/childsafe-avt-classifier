"""Security helpers: HMAC fingerprinting, constant-time checks, and URL construction."""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import re

from childsafe_api.core.errors import InvalidVideoError

VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
YOUTUBE_WATCH_PREFIX = "https://www.youtube.com/watch?v="


def _hmac_hex16(value: str, salt: str) -> str:
    digest = hmac.new(
        salt.encode("utf-8"),
        value.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return digest[:16]


def compute_owner_fingerprint(client_ip: str, salt: str) -> str:
    """Compute a 16-hex-char HMAC-SHA256 fingerprint binding a session to a client IP."""
    normalized = (client_ip or "").strip() or "unknown"
    return _hmac_hex16(normalized, salt)


def compute_ip_subnet_hash(client_ip: str, salt: str) -> str:
    """Hash the client's IPv4 /24 or IPv6 /48 subnet prefix for Sybil-resistant quorum voting."""
    raw = (client_ip or "").strip()
    if not raw:
        return _hmac_hex16("unknown", salt)
    try:
        ip_obj = ipaddress.ip_address(raw)
        if isinstance(ip_obj, ipaddress.IPv4Address):
            network = ipaddress.ip_network(f"{ip_obj}/24", strict=False)
        else:
            network = ipaddress.ip_network(f"{ip_obj}/48", strict=False)
        subnet_key = str(network)
    except ValueError:
        subnet_key = "unknown"
    return _hmac_hex16(subnet_key, salt)


def verify_constant_time(provided: str, expected: str) -> bool:
    """Compare two strings in constant time to mitigate timing attacks (CWE-208)."""
    return hmac.compare_digest(provided.encode("utf-8"), expected.encode("utf-8"))


def verify_demo_code(provided_code: str | None, configured_code: str) -> bool:
    """Validate optional X-Demo-Code header; returns True when protection is disabled."""
    if not configured_code:
        return True
    if not provided_code:
        return False
    return verify_constant_time(provided_code, configured_code)


def build_youtube_watch_url(video_id: str) -> str:
    """Validate a YouTube video ID and prepend the fixed watch URL prefix (prevents CWE-88)."""
    if not isinstance(video_id, str) or not VIDEO_ID_RE.fullmatch(video_id):
        raise InvalidVideoError("video_id must match ^[A-Za-z0-9_-]{11}$")
    return f"{YOUTUBE_WATCH_PREFIX}{video_id}"
