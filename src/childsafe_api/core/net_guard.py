"""Network and filesystem boundary guards (SSRF, RFC-1035 hostname, path traversal)."""

from __future__ import annotations

import ipaddress
import re
import socket
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from childsafe_api.core.errors import UnsafeUrlError

_RFC1035_LABEL_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
_FORBIDDEN_HOST_CHARS = ("/", "?", "@", ":", "\\")
_INTERNAL_SUFFIXES = (".local", ".internal", ".localhost", ".lan")
_ALLOWED_MEDIA_SUFFIX = ".googlevideo.com"

DnsResolver = Callable[[str, int], list[Any]]


def validate_rfc1035_hostname(raw: str) -> str:
    """Validate and normalize a public RFC-1035 hostname (rejects IPs and internal names)."""
    if not isinstance(raw, str):
        raise UnsafeUrlError("Hostname must be a string")

    host = raw.strip().lower().rstrip(".")
    if not host:
        raise UnsafeUrlError("Hostname must not be empty")
    if len(host) > 253:
        raise UnsafeUrlError("Hostname exceeds 253 characters")
    if any(ch.isspace() for ch in host) or any(ch in host for ch in _FORBIDDEN_HOST_CHARS):
        raise UnsafeUrlError("Hostname contains forbidden characters")

    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        raise UnsafeUrlError("IP literals are not allowed")

    if host == "localhost" or host.endswith(_INTERNAL_SUFFIXES):
        raise UnsafeUrlError("Internal hostnames are not allowed")

    labels = host.split(".")
    if len(labels) < 2:
        raise UnsafeUrlError("Hostname must contain at least one dot")

    for label in labels:
        if not _RFC1035_LABEL_RE.fullmatch(label):
            raise UnsafeUrlError("Hostname contains an invalid RFC-1035 label")

    return host


def _default_resolver(host: str, port: int) -> list[Any]:
    return socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)


def _extract_ip_from_addrinfo(entry: Any) -> str:
    if isinstance(entry, str):
        return entry
    # Standard socket.getaddrinfo tuple: (family, type, proto, canonname, sockaddr)
    sockaddr = entry[4]
    return str(sockaddr[0])


def validate_media_stream_url(url: str, resolver: DnsResolver | None = None) -> str:
    """Ensure media CDN URL uses HTTPS, *.googlevideo.com, and resolves only to global IPs."""
    if not isinstance(url, str) or not url.strip():
        raise UnsafeUrlError("Media stream URL must not be empty")

    parsed = urlsplit(url)
    if parsed.scheme.lower() != "https":
        raise UnsafeUrlError("Media stream URL must use https")
    if parsed.username is not None or parsed.password is not None:
        raise UnsafeUrlError("Media stream URL must not contain userinfo")

    hostname = (parsed.hostname or "").lower().rstrip(".")
    if not hostname or not hostname.endswith(_ALLOWED_MEDIA_SUFFIX):
        raise UnsafeUrlError("Media stream hostname is not in the allowed CDN suffix list")

    resolve_fn = resolver if resolver is not None else _default_resolver
    try:
        addr_entries = resolve_fn(hostname, 443)
    except OSError as exc:
        raise UnsafeUrlError("Failed to resolve media stream hostname") from exc

    if not addr_entries:
        raise UnsafeUrlError("Media stream hostname resolved to no addresses")

    for entry in addr_entries:
        ip_str = _extract_ip_from_addrinfo(entry)
        try:
            ip_obj = ipaddress.ip_address(ip_str)
        except ValueError as exc:
            raise UnsafeUrlError("Resolved media address is not a valid IP") from exc
        if not ip_obj.is_global:
            raise UnsafeUrlError("Media stream URL resolved to a non-global IP address")

    return url


def safe_resolve_under_dir(base_dir: Path, candidate: Path) -> Path:
    """Resolve candidate path and guarantee it stays within base_dir (prevents CWE-22)."""
    resolved_base = base_dir.resolve()
    resolved_candidate = candidate.resolve()
    if not resolved_candidate.is_relative_to(resolved_base):
        raise UnsafeUrlError("Path escapes allowed base directory")
    return resolved_candidate
