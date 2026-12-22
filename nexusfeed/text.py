from __future__ import annotations

import hashlib
import html
import ipaddress
import re
from datetime import UTC, datetime
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

TRACKING_PARAMS = frozenset({"fbclid", "gclid", "mc_cid", "mc_eid", "igshid", "ref", "ref_src", "ref_url", "source"})
STOP_WORDS = frozenset("a an and announces announcing for from in launches new of on releases the to with".split())


def isoformat(value: datetime) -> str:
    return value.astimezone(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def parse_time(value: object) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed.replace(tzinfo=parsed.tzinfo or UTC).astimezone(UTC)


def clean(value: object) -> str:
    """Collapse whitespace and drop characters that cannot be written to HTML, XML or UTF-8."""
    text = re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", "", str(value or ""))
    text = re.sub("[\ud800-\udfff\ufffe\uffff]", "", text)
    return re.sub(r"\s+", " ", text).strip()


def strip_html(value: str) -> str:
    value = re.sub(r"<(script|style)[\s\S]*?</\1>", " ", value or "", flags=re.IGNORECASE)
    return clean(html.unescape(re.sub(r"<[^>]+>", " ", value)))


def truncate(value: str, limit: int) -> str:
    return value if len(value) <= limit else value[: limit - 1].rstrip() + "…"


def canonical_url(url: str) -> str:
    parsed = urlparse(url.strip())
    query = [
        (key, val)
        for key, val in parse_qsl(parsed.query, keep_blank_values=True)
        if not key.lower().startswith("utm_") and key.lower() not in TRACKING_PARAMS
    ]
    path = parsed.path or "/"
    if path != "/":
        path = path.rstrip("/")
    return urlunparse(
        parsed._replace(
            scheme=parsed.scheme.lower() or "https",
            netloc=parsed.netloc.lower(),
            path=path,
            query=urlencode(query, doseq=True),
            fragment="",
        )
    )


def url_hash(url: str) -> str:
    return hashlib.sha256(canonical_url(url).encode("utf-8")).hexdigest()


def is_safe_url(url: str) -> bool:
    """Public http(s) links only."""
    try:
        parsed = urlparse(url.strip())
        host = (parsed.hostname or "").lower()
        _ = parsed.port  # raises for an impossible port
    except ValueError:
        return False
    if parsed.scheme not in {"http", "https"} or "." not in host or host.endswith((".local", ".localhost")):
        return False
    try:
        return ipaddress.ip_address(host).is_global
    except ValueError:
        return True


def title_key(title: str) -> str:
    words = re.sub(r"[^a-z0-9]+", " ", re.sub(r"https?://\S+", " ", title.lower())).split()
    return " ".join(word for word in words if word not in STOP_WORDS)


def same_story(left: str, right: str) -> bool:
    a, b = set(left.split()), set(right.split())
    return bool(a and b) and len(a & b) / max(len(a), len(b)) >= 0.8


def has_term(text: str, term: str) -> bool:
    """Whole-word match (plural allowed), so "ai" does not match inside "repairable"."""
    start = r"(?<![a-z0-9])" if term[0].isalnum() else ""
    end = r"s?(?![a-z0-9])" if term[-1].isalnum() else ""
    return re.search(start + re.escape(term.lower()) + end, text.lower()) is not None
