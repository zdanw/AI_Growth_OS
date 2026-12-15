"""SafeHttpClient: SSRF-hardened outbound client with three-layer IP pin.

Layers:
1. DNS — resolve all A/AAAA; reject if any address is non-global (unless allowlisted).
2. Transport — connect only to an already-validated IP (never re-resolve for dial).
3. TLS/HTTP — SNI + Host (+ cert verify identity) use the original hostname.
"""

from __future__ import annotations

import http.client
import ipaddress
import socket
import ssl
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx

CreateConnection = Callable[..., socket.socket]
Resolver = Callable[[str], Sequence[str]]
SSLContextFactory = Callable[[], ssl.SSLContext]


class SafeHttpError(Exception):
    """Base error for SafeHttpClient."""


class SSRFBlockedError(SafeHttpError):
    """Request blocked by SSRF policy (DNS or literal IP)."""


class RedirectLimitError(SafeHttpError):
    """Too many redirects while re-validating each hop."""


_DEFAULT_MAX_REDIRECTS = 5
_DEFAULT_TIMEOUT = 10.0
_REDIRECT_STATUS = frozenset({301, 302, 303, 307, 308})
# Total wall-clock budget for reading one response body (x per-recv timeout).
READ_DEADLINE_FACTOR = 4.0


def default_resolve(hostname: str) -> list[str]:
    """Resolve hostname to unique IP strings (A/AAAA), preserving order."""
    try:
        infos = socket.getaddrinfo(hostname, None, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise SafeHttpError(f"DNS resolution failed for {hostname!r}") from exc
    ips: list[str] = []
    seen: set[str] = set()
    for info in infos:
        addr = info[4][0]
        # Strip IPv6 zone index if present (e.g. fe80::1%eth0)
        if "%" in addr:
            addr = addr.split("%", 1)[0]
        if addr not in seen:
            seen.add(addr)
            ips.append(addr)
    return ips


# Prefixes that embed an IPv4 in the low 32 bits (SSRF bypass vectors if ignored).
_IPV4_COMPAT_PREFIX = ipaddress.IPv6Network("::/96")  # deprecated IPv4-compatible
_SIIT_PREFIX = ipaddress.IPv6Network("::ffff:0:0:0/96")  # SIIT / translation
_NAT64_WKP = ipaddress.IPv6Network("64:ff9b::/96")  # RFC 6052 well-known NAT64


def _base_address_blocked(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """SSRF deny for a concrete address (no embedding unwrap)."""
    if ip.is_multicast:
        return True
    if ip.is_unspecified or ip.is_loopback or ip.is_link_local or ip.is_private:
        return True
    if getattr(ip, "is_reserved", False):
        return True
    # Catch-all for documentation/benchmark/other non-global space
    if not ip.is_global:
        return True
    return False


def _embedded_ipv4(ip: ipaddress.IPv6Address) -> ipaddress.IPv4Address | None:
    """Extract embedded IPv4 from mapped / compatible / SIIT / NAT64 forms."""
    mapped = ip.ipv4_mapped
    if mapped is not None:
        return mapped

    # IPv4-compatible (::a.b.c.d), excluding :: and ::1 (handled as unspecified/loopback)
    if ip in _IPV4_COMPAT_PREFIX and ip not in (
        ipaddress.IPv6Address("::"),
        ipaddress.IPv6Address("::1"),
    ):
        return ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)

    # SIIT / NAT64 well-known: IPv4 in low 32 bits
    if ip in _SIIT_PREFIX or ip in _NAT64_WKP:
        return ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)

    return None


def _ip_allowlisted(ip: ipaddress.IPv4Address | ipaddress.IPv6Address, allowlist: frozenset[str]) -> bool:
    """Allowlist entries may be single IPs or CIDR ranges (e.g. 198.18.0.0/15)."""
    for entry in allowlist:
        try:
            if "/" in entry:
                if ip in ipaddress.ip_network(entry, strict=False):
                    return True
            elif ip == ipaddress.ip_address(entry):
                return True
        except ValueError:
            # Invalid entries are ignored, never silently allow everything.
            continue
    return False


def is_blocked_ip(ip_str: str, *, allowlist: frozenset[str] | None = None) -> bool:
    if allowlist:
        try:
            ip = ipaddress.ip_address(ip_str)
        except ValueError as exc:
            raise SafeHttpError(f"invalid IP address: {ip_str!r}") from exc
        if _ip_allowlisted(ip, allowlist):
            return False

    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError as exc:
        raise SafeHttpError(f"invalid IP address: {ip_str!r}") from exc

    if _base_address_blocked(ip):
        return True

    # IPv6 embeddings of a blocked IPv4 (mapped / compatible / SIIT / NAT64)
    if isinstance(ip, ipaddress.IPv6Address):
        embedded = _embedded_ipv4(ip)
        if embedded is not None and _base_address_blocked(embedded):
            return True

    return False


def validate_resolved_ips(
    ips: Sequence[str],
    *,
    allowlist: frozenset[str] | None = None,
) -> list[str]:
    if not ips:
        raise SSRFBlockedError("DNS returned no addresses")
    validated: list[str] = []
    for ip in ips:
        if is_blocked_ip(ip, allowlist=allowlist):
            raise SSRFBlockedError(f"blocked address in DNS results: {ip}")
        validated.append(ip)
    return validated


@dataclass(frozen=True)
class _Target:
    scheme: str
    hostname: str
    port: int
    path: str
    url: str


def _parse_target(url: str) -> _Target:
    parsed = urlparse(url)
    scheme = (parsed.scheme or "").lower()
    if scheme not in ("http", "https"):
        raise SafeHttpError(f"unsupported URL scheme: {scheme!r}")
    hostname = parsed.hostname
    if not hostname:
        raise SafeHttpError("URL missing hostname")
    port = parsed.port or (443 if scheme == "https" else 80)
    path = parsed.path or "/"
    if parsed.query:
        path = f"{path}?{parsed.query}"
    return _Target(scheme=scheme, hostname=hostname, port=port, path=path, url=url)


class SafeHttpClient:
    """Outbound HTTP(S) client that pins dial to validated IPs.

    Proxies from environment are ignored (trust_env=False equivalent).
    Redirects re-run the full DNS → pin → TLS/Host pipeline per hop.
    """

    def __init__(
        self,
        *,
        resolver: Resolver | None = None,
        create_connection: CreateConnection | None = None,
        ssl_context_factory: SSLContextFactory | None = None,
        max_redirects: int = _DEFAULT_MAX_REDIRECTS,
        timeout: float = _DEFAULT_TIMEOUT,
        allowlist: set[str] | frozenset[str] | None = None,
        max_body_bytes: int | None = None,
    ) -> None:
        self._resolver = resolver or default_resolve
        self._create_connection = create_connection or socket.create_connection
        self._ssl_context_factory = ssl_context_factory or ssl.create_default_context
        self._max_redirects = max_redirects
        self._timeout = timeout
        self._allowlist = frozenset(allowlist) if allowlist else None
        self._max_body_bytes = max_body_bytes

    def request(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        content: bytes | None = None,
    ) -> httpx.Response:
        current = url
        redirects = 0
        req_headers = dict(headers or {})
        body = content

        while True:
            response = self._request_once(method, current, headers=req_headers, content=body)
            if response.status_code not in _REDIRECT_STATUS:
                return response
            location = response.headers.get("location")
            if not location:
                return response
            if redirects >= self._max_redirects:
                raise RedirectLimitError(
                    f"exceeded max_redirects={self._max_redirects} resolving {url!r}"
                )
            redirects += 1
            current = urljoin(current, location)
            # RFC: 303 switches to GET; 301/302 historically treated as GET for safety
            if response.status_code in (301, 302, 303) and method.upper() not in (
                "GET",
                "HEAD",
            ):
                method = "GET"
                body = None
            # Subsequent hops use empty extra headers beyond Host (set per hop)
            req_headers = {k: v for k, v in req_headers.items() if k.lower() != "host"}

    def get(self, url: str, **kwargs: Any) -> httpx.Response:
        return self.request("GET", url, **kwargs)

    def _resolve_and_validate(self, hostname: str) -> list[str]:
        try:
            ipaddress.ip_address(hostname)
            ips = [hostname]
        except ValueError:
            ips = list(self._resolver(hostname))
        return validate_resolved_ips(ips, allowlist=self._allowlist)

    def _request_once(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str],
        content: bytes | None,
    ) -> httpx.Response:
        target = _parse_target(url)
        validated = self._resolve_and_validate(target.hostname)
        # Pin first validated address; never dial by hostname (DNS change safe)
        pinned_ip = validated[0]

        sock = self._create_connection((pinned_ip, target.port), timeout=self._timeout)
        try:
            if target.scheme == "https":
                ctx = self._ssl_context_factory()
                sock = ctx.wrap_socket(sock, server_hostname=target.hostname)

            # HTTPConnection host = original hostname → correct default Host header
            conn = http.client.HTTPConnection(target.hostname, target.port, timeout=self._timeout)
            conn.sock = sock

            req_headers = {k: v for k, v in headers.items() if k.lower() != "host"}
            # Explicit Host: original hostname (never the pinned IP)
            default_port = 443 if target.scheme == "https" else 80
            if target.port == default_port:
                req_headers.setdefault("Host", target.hostname)
            else:
                req_headers.setdefault("Host", f"{target.hostname}:{target.port}")

            conn.request(method.upper(), target.path, body=content, headers=req_headers)
            raw = conn.getresponse()
            # Read at most max_body_bytes + 1 so callers can detect oversize.
            # Chunked with a wall-clock deadline: a slow-trickle response can
            # otherwise reset the per-recv timeout forever and hang the caller.
            max_len = (
                self._max_body_bytes + 1 if self._max_body_bytes is not None else None
            )
            read_deadline = time.monotonic() + self._timeout * READ_DEADLINE_FACTOR
            chunks: list[bytes] = []
            total = 0
            while True:
                if max_len is not None and total >= max_len:
                    break
                remaining = read_deadline - time.monotonic()
                if remaining <= 0:
                    raise SafeHttpError(
                        f"response read exceeded "
                        f"{self._timeout * READ_DEADLINE_FACTOR:.0f}s deadline"
                    )
                sock.settimeout(min(remaining, self._timeout))
                chunk = raw.read(65536)
                if not chunk:
                    break
                total += len(chunk)
                chunks.append(chunk)
            body = b"".join(chunks)
            status = raw.status
            reason = raw.reason
            resp_headers = httpx.Headers({k: v for k, v in raw.getheaders()})
        finally:
            try:
                sock.close()
            except OSError:
                pass

        request = httpx.Request(method.upper(), url, headers=headers, content=content)
        return httpx.Response(
            status_code=status,
            headers=resp_headers,
            content=body,
            request=request,
            extensions={"reason": reason, "pinned_ip": pinned_ip},
        )
