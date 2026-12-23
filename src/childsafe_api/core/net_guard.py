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
_NAT64_WELL_KNOWN_PREFIX = ipaddress.IPv6Network("64:ff9b::/96")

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


def _is_public_unicast_ip(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """Return True only for globally routable unicast IPs (unwraps transition mechanisms)."""
    if isinstance(ip_obj, ipaddress.IPv6Address):
        if ip_obj.ipv4_mapped is not None:
            return _is_public_unicast_ip(ip_obj.ipv4_mapped)
        if ip_obj.sixtofour is not None:
            return _is_public_unicast_ip(ip_obj.sixtofour)
        if ip_obj.teredo is not None:
            server, client = ip_obj.teredo
            return _is_public_unicast_ip(server) and _is_public_unicast_ip(client)
        if ip_obj in _NAT64_WELL_KNOWN_PREFIX:
            embedded_v4 = ipaddress.IPv4Address(int(ip_obj) & 0xFFFFFFFF)
            return _is_public_unicast_ip(embedded_v4)

    return ip_obj.is_global and not (
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
    )


def validate_media_stream_url(url: str, resolver: DnsResolver | None = None) -> str:
    """Ensure media CDN URL uses HTTPS, *.googlevideo.com, and resolves only to public unicast IPs."""
    if not isinstance(url, str) or not url.strip():
        raise UnsafeUrlError("Media stream URL must not be empty")
    if any(ord(ch) <= 0x20 or ord(ch) == 0x7F for ch in url):
        raise UnsafeUrlError("Media stream URL must not contain control characters or whitespace")

    parsed = urlsplit(url)
    if parsed.scheme.lower() != "https":
        raise UnsafeUrlError("Media stream URL must use https")
    if parsed.username is not None or parsed.password is not None:
        raise UnsafeUrlError("Media stream URL must not contain userinfo")
    try:
        port = parsed.port
    except ValueError as exc:
        raise UnsafeUrlError("Media stream URL contains an invalid port") from exc
    if port not in (None, 443):
        raise UnsafeUrlError("Media stream URL must use default HTTPS port 443")

    hostname = validate_rfc1035_hostname(parsed.hostname or "")
    if not hostname.endswith(_ALLOWED_MEDIA_SUFFIX):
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
        if not _is_public_unicast_ip(ip_obj):
            raise UnsafeUrlError("Media stream URL resolved to a non-global IP address")

    return url


def safe_resolve_under_dir(
    base_dir: Path,
    candidate: Path,
    *,
    allow_base: bool = False,
) -> Path:
    """Resolve candidate path and guarantee it stays within base_dir (prevents CWE-22)."""
    resolved_base = base_dir.resolve()
    resolved_candidate = candidate.resolve()
    if not resolved_candidate.is_relative_to(resolved_base):
        raise UnsafeUrlError("Path escapes allowed base directory")
    if not allow_base and resolved_candidate == resolved_base:
        raise UnsafeUrlError("Path must reference an entry inside base directory")
    return resolved_candidate
