"""domain_norm_v1 — eTLD+1 with pinned PRIVATE suffixes (Phase3 D28)."""

from __future__ import annotations

import re
import unicodedata
from urllib.parse import urlsplit

DOMAIN_NORM_VERSION = "domain_norm_v1"
PSL_VERSION = "psl-2026-12-01"
PSL_CONTENT_SHA256 = (
    "29b7fe2c9816743363a3661a60cac7a656cb545b5a658d95075738e5f69eb45b"
)
GSC_AGGREGATE_SENTINEL = "_gsc_aggregate_"

# Multi-part public suffixes commonly needed for golden + GSC-like hosts.
_MULTI_PUBLIC = frozenset(
    {
        "co.uk",
        "org.uk",
        "ac.uk",
        "gov.uk",
        "com.au",
        "net.au",
        "org.au",
        "co.jp",
        "com.br",
        "co.nz",
        "com.sg",
        "com.hk",
        "com.tw",
        "com.mx",
        "co.in",
        "com.cn",
    }
)
# PRIVATE suffixes (include_private=true): registrable is under the private label.
_PRIVATE = frozenset({"github.io"})

_IPV4 = re.compile(r"^\d{1,3}(?:\.\d{1,3}){3}$")
_LABEL = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$", re.I)


class DomainNormError(ValueError):
    """Host rejected by domain_norm_v1."""


def _to_ascii_host(host: str) -> str:
    host = unicodedata.normalize("NFC", host.strip().rstrip(".").lower())
    if not host or " " in host or "/" in host:
        raise DomainNormError("invalid host")
    if _IPV4.match(host):
        raise DomainNormError("ip literal rejected")
    labels = host.split(".")
    out: list[str] = []
    for lab in labels:
        if not lab:
            raise DomainNormError("empty label")
        try:
            out.append(lab.encode("idna").decode("ascii"))
        except UnicodeError as exc:
            raise DomainNormError("idna failed") from exc
    return ".".join(out)


def _registrable(host: str) -> str:
    labels = host.split(".")
    if len(labels) < 2:
        raise DomainNormError("no eTLD+1")
    # PRIVATE: foo.github.io → foo.github.io; a.b.github.io → b.github.io
    for i in range(len(labels) - 1):
        suffix = ".".join(labels[i:])
        if suffix in _PRIVATE:
            if i == 0:
                raise DomainNormError("bare private suffix")
            return ".".join(labels[i - 1 :])
    # MULTI public
    if len(labels) >= 3:
        last2 = ".".join(labels[-2:])
        if last2 in _MULTI_PUBLIC:
            return ".".join(labels[-3:])
    return ".".join(labels[-2:])


def normalize_domain(raw: str) -> str:
    """Return registrable domain or raise DomainNormError / return sentinel."""
    if raw is None:
        raise DomainNormError("null")
    s = str(raw).strip()
    if s == GSC_AGGREGATE_SENTINEL:
        return GSC_AGGREGATE_SENTINEL
    if "://" in s or s.startswith("//"):
        parts = urlsplit(s if "://" in s else f"http:{s}")
        host = parts.hostname or ""
    else:
        # strip path/query if pasted as host/path
        host = s.split("/")[0].split("?")[0].split("#")[0]
        if "@" in host:
            host = host.rsplit("@", 1)[-1]
        if ":" in host and not host.startswith("["):
            host = host.split(":", 1)[0]
    if not host:
        raise DomainNormError("empty host")
    ascii_host = _to_ascii_host(host)
    return _registrable(ascii_host)


__all__ = [
    "DOMAIN_NORM_VERSION",
    "PSL_VERSION",
    "PSL_CONTENT_SHA256",
    "GSC_AGGREGATE_SENTINEL",
    "DomainNormError",
    "normalize_domain",
]
