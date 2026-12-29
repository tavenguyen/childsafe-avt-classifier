"""Build Chrome MV3 declarativeNetRequest static blocklist and long-tail asset.

Fetches StevenBlack/hosts category lists in priority order (porn -> gambling -> malware),
normalizes and validates RFC-1035 hostnames, collapses subdomains to eTLD+1, strips
essential Google/YouTube domains, caps the static MV3 ruleset at MAX_STATIC_RULES, and
writes overflow domains to the backend long-tail asset file.
"""

from __future__ import annotations

import argparse
import ipaddress
import json
import re
import sys
from collections.abc import Iterable, Sequence
from pathlib import Path
from urllib.parse import urlparse

import httpx

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_STATIC_OUTPUT = REPO_ROOT / "extension" / "rules" / "blocklist_static.json"
DEFAULT_LONGTAIL_OUTPUT = REPO_ROOT / "src" / "childsafe_api" / "assets" / "blocklist_longtail.txt"

MAX_STATIC_RULES = 29_500
FETCH_TIMEOUT_SECONDS = 30.0

# High-traffic global and Vietnamese adult/popunder domains pinned to the front of Layer 1
# so lexicographical sorting never pushes them into the overflow long-tail list.
HIGH_PRIORITY_ADULT_SEED: tuple[str, ...] = (
    "pornhub.com",
    "xnxx.com",
    "xvideos.com",
    "xhamster.com",
    "redtube.com",
    "youporn.com",
    "spankbang.com",
    "eporner.com",
    "beeg.com",
    "txxx.com",
    "tube8.com",
    "hqporner.com",
    "motherless.com",
    "brazzers.com",
    "stripchat.com",
    "chaturbate.com",
    "cam4.com",
    "bongacams.com",
    "livejasmin.com",
    "onlyfans.com",
    "rule34.xxx",
    "rule34ai.art",
    "rule34video.com",
    "rule34.paheal.net",
    "rule34.world",
    "rule34hentai.net",
    "nhentai.net",
    "e-hentai.org",
    "exhentai.org",
    "hitomi.la",
    "gelbooru.com",
    "danbooru.donmai.us",
    "hanime.tv",
    "hentaihaven.xxx",
    "javhd.com",
    "javmost.com",
    "missav.com",
    "jable.tv",
    "supjav.com",
    "vlxx.com",
    "vlxx.tv",
    "vlxx.cc",
    "vlxx.pro",
    "xnhau.org",
    "xnhau.com",
    "xnhau.net",
    "rphang.phd",
    "rphang.com",
    "rphang.net",
    "xxvn.com",
    "phimsex.com",
    "valleymate.site",
    "thiendia.com",
    "thiendia88.com",
    "sextop1.com",
    "phevailoz.com",
    "dam69.com",
    "cliphot.com",
    "gaigoi.com",
    "hentaivn.moe",
    "truyen18.org",
    "truyensex.org",
    "manhwa18.cc",
    "manhwa18.net",
    "sayhentai.tv",
    "hentaicube.xyz",
    "lxmanga.cc",
)

# Priority order matters when trimming above MAX_STATIC_RULES: porn -> gambling -> malware.
STEVENBLACK_SOURCES: tuple[tuple[str, str], ...] = (
    (
        "porn",
        "https://raw.githubusercontent.com/StevenBlack/hosts/master/alternates/porn-only/hosts",
    ),
    (
        "gambling",
        "https://raw.githubusercontent.com/StevenBlack/hosts/master/alternates/gambling-only/hosts",
    ),
    ("malware", "https://raw.githubusercontent.com/StevenBlack/hosts/master/hosts"),
)

ALLOWED_HOSTS_IPS: frozenset[str] = frozenset(
    {str(ipaddress.IPv4Address(0)), str(ipaddress.IPv4Address("127.0.0.1"))}
)

ESSENTIAL_ALLOWLIST: frozenset[str] = frozenset(
    {
        "youtube.com",
        "youtu.be",
        "googlevideo.com",
        "ytimg.com",
        "google.com",
        "gstatic.com",
        "googleapis.com",
        "modal.run",
        "trycloudflare.com",
    }
)

# Shared multi-tenant CDNs / asset hosts that must never be blocked wholesale in MV3 rules.
SHARED_CDN_SAFE_LIST: frozenset[str] = frozenset(
    {
        "b-cdn.net",
        "bunnycdn.com",
        "cloudfront.net",
        "fastly.net",
        "akamaihd.net",
        "cloudflare.com",
        "jsdelivr.net",
        "unpkg.com",
        "githubusercontent.com",
        "githubassets.com",
        "ytimg.com",
        "ggpht.com",
        "hwcdn.net",
        "stackpathcdn.com",
        "edgecastcdn.net",
        "llnwd.net",
        "amazonaws.com",
        "cloudflareinsights.com",
        "fastly-insights.com",
        "googleusercontent.com",
        "gstatic.com",
        "fbcdn.net",
        "twimg.com",
        "redd.it",
        "redditmedia.com",
        "imgur.com",
        "cloudinary.com",
        "imgix.net",
        "wp.com",
        "gravatar.com",
        "wixstatic.com",
        "discord.com",
        "discordapp.com",
        "discordapp.net",
        "vercel.app",
        "netlify.app",
        "pages.dev",
        "azureedge.net",
        "blob.core.windows.net",
        "storage.googleapis.com",
    }
)

# Common multi-label public suffixes handled without adding an external dependency.
TWO_LABEL_PUBLIC_SUFFIXES: frozenset[str] = frozenset(
    {
        "ac.jp",
        "ac.nz",
        "ac.uk",
        "ac.za",
        "asn.au",
        "co.at",
        "co.id",
        "co.il",
        "co.in",
        "co.jp",
        "co.kr",
        "co.nz",
        "co.th",
        "co.uk",
        "co.za",
        "com.ar",
        "com.au",
        "com.br",
        "com.cn",
        "com.co",
        "com.hk",
        "com.mx",
        "com.my",
        "com.pe",
        "com.ph",
        "com.pk",
        "com.pl",
        "com.ru",
        "com.sa",
        "com.sg",
        "com.tr",
        "com.tw",
        "com.ua",
        "com.vn",
        "edu.au",
        "edu.cn",
        "edu.vn",
        "eu.org",
        "gen.nz",
        "go.id",
        "go.jp",
        "go.kr",
        "gov.au",
        "gov.br",
        "gov.cn",
        "gov.in",
        "gov.uk",
        "gov.vn",
        "id.au",
        "in.th",
        "ltd.uk",
        "me.uk",
        "ne.jp",
        "net.au",
        "net.br",
        "net.cn",
        "net.in",
        "net.jp",
        "net.nz",
        "net.tw",
        "net.uk",
        "net.vn",
        "nic.in",
        "nom.co",
        "or.id",
        "or.jp",
        "or.kr",
        "or.th",
        "org.au",
        "org.br",
        "org.cn",
        "org.hk",
        "org.in",
        "org.jp",
        "org.nz",
        "org.tw",
        "org.uk",
        "org.vn",
        "org.za",
        "plc.uk",
        "sch.uk",
    }
)

_LABEL_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")


def _is_ip_literal(value: str) -> bool:
    try:
        ipaddress.ip_address(value)
    except ValueError:
        return False
    return True


def is_valid_hostname(hostname: str) -> bool:
    """Return True if hostname is a valid RFC-1035 FQDN suitable for URL filtering."""
    if not hostname or len(hostname) > 253 or "*" in hostname:
        return False
    if hostname == "localhost" or hostname == "local" or hostname.endswith(".local"):
        return False
    if _is_ip_literal(hostname):
        return False
    labels = hostname.split(".")
    if len(labels) < 2:
        return False
    if not all(_LABEL_RE.match(label) for label in labels):
        return False
    return not labels[-1].isdigit()


def to_etld_plus_one(hostname: str) -> str | None:
    """Collapse a validated hostname to eTLD+1 using built-in 2-label suffix rules."""
    labels = hostname.split(".")
    if len(labels) < 2:
        return None
    if len(labels) >= 3:
        two_label_suffix = f"{labels[-2]}.{labels[-1]}"
        if two_label_suffix in TWO_LABEL_PUBLIC_SUFFIXES:
            return ".".join(labels[-3:])
    # Reject bare 2-label public suffixes such as "co.uk" or "com.vn".
    if len(labels) == 2 and f"{labels[-2]}.{labels[-1]}" in TWO_LABEL_PUBLIC_SUFFIXES:
        return None
    return ".".join(labels[-2:])


def is_essential_domain(domain: str) -> bool:
    """Return True if domain matches or is a subdomain of an allowlisted or shared-CDN domain."""
    allowlist = ESSENTIAL_ALLOWLIST | SHARED_CDN_SAFE_LIST
    return any(domain == allowed or domain.endswith(f".{allowed}") for allowed in allowlist)


def parse_hosts_text(text: str) -> list[str]:
    """Parse StevenBlack-style hosts content into normalized, unique eTLD+1 domains."""
    seen: set[str] = set()
    domains: list[str] = []

    for raw_line in text.splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line:
            continue
        parts = line.split()
        if len(parts) < 2 or parts[0] not in ALLOWED_HOSTS_IPS:
            continue

        candidate = parts[1].strip().lower().rstrip(".")
        if not is_valid_hostname(candidate):
            continue
        if is_essential_domain(candidate):
            continue

        root_domain = to_etld_plus_one(candidate)
        if not root_domain or not is_valid_hostname(root_domain):
            continue
        if is_essential_domain(root_domain):
            continue
        # Do NOT collapse arbitrary tracker/ad subdomains (e.g. pixel.facebook.com)
        # up to eTLD+1, or the entire legitimate parent site gets blocked.
        if candidate != root_domain and candidate != f"www.{root_domain}":
            continue
        if root_domain in seen:
            continue

        seen.add(root_domain)
        domains.append(root_domain)

    return domains


def merge_by_priority(
    category_domains: Sequence[tuple[str, Iterable[str]]],
    seed_domains: Iterable[str] = (),
) -> list[str]:
    """Deduplicate domains across categories while keeping category priority order.

    Validated, non-essential seed domains are placed first in their declared order
    before category domains, which are sorted lexicographically within each category
    for deterministic output.
    """
    seen: set[str] = set()
    ordered: list[str] = []

    for raw_domain in seed_domains:
        domain = raw_domain.strip().lower().rstrip(".")
        if not is_valid_hostname(domain) or is_essential_domain(domain):
            continue
        if domain not in seen:
            seen.add(domain)
            ordered.append(domain)

    for _category, domains in category_domains:
        for domain in sorted(set(domains)):
            if domain not in seen:
                seen.add(domain)
                ordered.append(domain)

    return ordered


def build_mv3_rules(domains: Sequence[str]) -> list[dict[str, object]]:
    """Convert domains to Chrome MV3 declarativeNetRequest static block rules."""
    return [
        {
            "id": index,
            "priority": 1,
            "action": {"type": "block"},
            "condition": {
                "urlFilter": f"||{domain}^",
                "resourceTypes": ["main_frame", "sub_frame"],
            },
        }
        for index, domain in enumerate(domains, start=1)
    ]


def fetch_hosts_list(url: str) -> str:
    """Fetch a hosts file over HTTPS with strict TLS verification and no redirects."""
    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.netloc:
        raise ValueError(f"Refusing non-HTTPS URL: {url}")

    response = httpx.get(url, verify=True, timeout=FETCH_TIMEOUT_SECONDS, follow_redirects=False)
    response.raise_for_status()
    return response.text


def write_outputs(
    static_domains: Sequence[str],
    longtail_domains: Sequence[str],
    static_output: Path,
    longtail_output: Path,
    source_summary: str,
) -> None:
    """Write deterministic MV3 static rules JSON and overflow long-tail text asset."""
    static_output.parent.mkdir(parents=True, exist_ok=True)
    longtail_output.parent.mkdir(parents=True, exist_ok=True)

    rules = build_mv3_rules(static_domains)
    static_output.write_text(json.dumps(rules, indent=2) + "\n", encoding="utf-8")

    header_lines = [
        "# ChildSafe long-tail overflow domain blocklist (domains beyond MV3 static rule cap)",
        f"# Sources: {source_summary}",
        f"# Static cap: {MAX_STATIC_RULES} | Overflow count: {len(longtail_domains)}",
    ]
    body_lines = sorted(longtail_domains)
    longtail_output.write_text("\n".join([*header_lines, *body_lines]) + "\n", encoding="utf-8")


def load_category_domains(input_files: Sequence[Path]) -> tuple[list[tuple[str, list[str]]], str]:
    """Load hosts data from offline files or fetch StevenBlack lists over HTTPS."""
    if input_files:
        loaded: list[tuple[str, list[str]]] = []
        for path in input_files:
            content = path.read_text(encoding="utf-8")
            loaded.append((path.name, parse_hosts_text(content)))
        return loaded, ", ".join(path.name for path in input_files)

    loaded = []
    for category, url in STEVENBLACK_SOURCES:
        content = fetch_hosts_list(url)
        loaded.append((category, parse_hosts_text(content)))
    return loaded, "StevenBlack/hosts (malware, porn, gambling)"


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Build Chrome MV3 static blocklist and backend long-tail domain list."
    )
    parser.add_argument(
        "--input-file",
        dest="input_files",
        type=Path,
        action="append",
        default=[],
        help="Offline hosts file(s) in priority order (can be passed multiple times).",
    )
    parser.add_argument(
        "--static-output",
        type=Path,
        default=DEFAULT_STATIC_OUTPUT,
        help="Output path for Chrome MV3 declarativeNetRequest static ruleset JSON.",
    )
    parser.add_argument(
        "--longtail-output",
        type=Path,
        default=DEFAULT_LONGTAIL_OUTPUT,
        help="Output path for overflow long-tail domains text file.",
    )
    parser.add_argument(
        "--allow-empty-fallback",
        action="store_true",
        help="If network fetch fails, write an empty valid ruleset instead of exiting non-zero.",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)

    try:
        category_domains, source_summary = load_category_domains(args.input_files)
    except (OSError, ValueError, httpx.HTTPError) as exc:
        print(f"ERROR: failed to load blocklist sources: {exc}", file=sys.stderr)
        if not args.allow_empty_fallback:
            return 1
        print(
            "WARNING: --allow-empty-fallback set; writing empty ruleset and long-tail asset.",
            file=sys.stderr,
        )
        write_outputs(
            static_domains=[],
            longtail_domains=[],
            static_output=args.static_output,
            longtail_output=args.longtail_output,
            source_summary="empty-fallback",
        )
        return 0

    for category, domains in category_domains:
        print(f"Parsed {category}: {len(domains)} unique eTLD+1 domains")

    merged = merge_by_priority(category_domains, seed_domains=HIGH_PRIORITY_ADULT_SEED)
    static_domains = merged[:MAX_STATIC_RULES]
    longtail_domains = merged[MAX_STATIC_RULES:]

    write_outputs(
        static_domains=static_domains,
        longtail_domains=longtail_domains,
        static_output=args.static_output,
        longtail_output=args.longtail_output,
        source_summary=source_summary,
    )

    print(
        f"Total deduplicated: {len(merged)} | Static rules: {len(static_domains)} "
        f"(cap {MAX_STATIC_RULES}) | Long-tail overflow: {len(longtail_domains)}"
    )
    print(f"Wrote {args.static_output} ({args.static_output.stat().st_size} bytes)")
    print(f"Wrote {args.longtail_output} ({args.longtail_output.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
